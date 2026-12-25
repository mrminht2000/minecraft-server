"""Unit tests for Phase E1 (5-minute METRICS logging)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.llm_brain import LLMBrain, NpcDecision
from src.log_watcher import LogEvent
from src.world_director import _percentile
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestE1Metrics(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_100_samples_exact_p50_p95_and_no_pii(self) -> None:
        director, mem, rcon, brain = await make_director(self.tmp_dir)
        try:
            director.online_players = {"SecretAlice", "SecretBob"}
            director.god_active = True
            director._latest_mspt = 18.45
            director._last_metrics_at = 1000.0
            director._last_metrics_rcon_count = 10
            rcon.metrics_cmd_count = 70  # 60 cmds over 5 minutes = 12.0 cmds/min

            for v in range(1, 101):
                director._reply_latencies_ms.append(float(v))
                brain.metrics_llm_ms.append(float(v) * 2.0)
                rcon.metrics_latencies_ms.append(float(v) * 0.5)
                brain.metrics_fallback_outcomes.append(1 if v % 4 == 0 else 0)

            with self.assertLogs("mc1.director", level="INFO") as logs:
                payload = director._maybe_emit_metrics(1300.0)

            self.assertIsNotNone(payload)
            assert payload is not None
            expected_keys = {
                "reply_ms_p50",
                "reply_ms_p95",
                "llm_ms_p50",
                "llm_ms_p95",
                "fallback_rate",
                "rcon_cmds_per_min",
                "rcon_ms_p95",
                "players",
                "npcs",
                "mspt",
                "bark_llm",
                "bark_static",
                "bark_llm_dropped",
            }
            self.assertEqual(set(payload.keys()), expected_keys)
            self.assertEqual(payload["reply_ms_p50"], 50.0)
            self.assertEqual(payload["reply_ms_p95"], 95.0)
            self.assertEqual(payload["llm_ms_p50"], 100.0)
            self.assertEqual(payload["llm_ms_p95"], 190.0)
            self.assertEqual(payload["fallback_rate"], 0.25)
            self.assertEqual(payload["rcon_cmds_per_min"], 12.0)
            self.assertEqual(payload["rcon_ms_p95"], 47.5)
            self.assertEqual(payload["players"], 2)
            self.assertEqual(payload["npcs"], 1)
            self.assertEqual(payload["mspt"], 18.45)
            self.assertEqual(payload["bark_llm"], 0)
            self.assertEqual(payload["bark_static"], 0)
            self.assertEqual(payload["bark_llm_dropped"], 0)

            metric_lines = [ln for ln in logs.output if "METRICS " in ln]
            self.assertEqual(len(metric_lines), 1)
            raw_json = metric_lines[0].split("METRICS ", 1)[1]
            parsed = json.loads(raw_json)
            self.assertEqual(parsed, payload)
            self.assertNotIn("SecretAlice", raw_json)
            self.assertNotIn("SecretBob", raw_json)
        finally:
            await mem.close()

    async def test_no_metrics_emitted_when_zero_players_online(self) -> None:
        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            director.online_players = set()
            director._last_metrics_at = 1000.0
            director._last_metrics_rcon_count = 0
            rcon.metrics_cmd_count = 50

            with self.assertNoLogs("mc1.director", level="INFO"):
                res = director._maybe_emit_metrics(1305.0)
            self.assertIsNone(res)
            # Window advances cleanly so idle commands do not inflate the next online window
            self.assertEqual(director._last_metrics_at, 1305.0)
            self.assertEqual(director._last_metrics_rcon_count, 50)
        finally:
            await mem.close()

    async def test_interval_gate_and_deque_maxlen_500(self) -> None:
        director, mem, rcon, brain = await make_director(self.tmp_dir)
        try:
            self.assertEqual(director._reply_latencies_ms.maxlen, 500)
            self.assertEqual(rcon.metrics_latencies_ms.maxlen, 500)
            self.assertEqual(brain.metrics_llm_ms.maxlen, 500)
            self.assertEqual(brain.metrics_fallback_outcomes.maxlen, 500)

            director.online_players = {"P01"}
            self.assertIsNone(director._maybe_emit_metrics(1000.0))  # baseline init
            self.assertIsNone(director._maybe_emit_metrics(1299.9))  # < 300s
            self.assertIsNotNone(director._maybe_emit_metrics(1300.0))  # == 300s
            self.assertIsNone(_percentile([], 50))
        finally:
            await mem.close()

    async def test_chat_and_rcon_record_metrics_and_snapshot_parses_mspt(self) -> None:
        replies = default_rcon_replies(players=["P01"])
        replies["humanai snapshot 1"] = (
            "SNAPSHOT page=1/1 mspt=14.75 | P:P01,0.5,70.0,0.5,minecraft:overworld,ACTIVE,0"
        )
        rcon = FakeRcon(latency=0.005, replies=replies)
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            ok = await director.refresh_world_snapshot()
            self.assertTrue(ok)
            self.assertEqual(director._latest_mspt, 14.75)

            await director.handle_log_event(LogEvent(kind="chat", player="P01", text="@god hello secret-phrase"))
            if director._chat_tasks:
                await asyncio.gather(*list(director._chat_tasks))

            self.assertEqual(len(director._reply_latencies_ms), 1)
            self.assertGreater(director._reply_latencies_ms[0], 0.0)
            self.assertGreater(rcon.metrics_cmd_count, 0)
            self.assertGreater(len(rcon.metrics_latencies_ms), 0)

            director._last_metrics_at = time.time() - 301.0
            with self.assertLogs("mc1.director", level="INFO") as logs:
                payload = director._maybe_emit_metrics(time.time())
            self.assertIsNotNone(payload)
            raw_json = [ln for ln in logs.output if "METRICS " in ln][0].split("METRICS ", 1)[1]
            self.assertNotIn("secret-phrase", raw_json)
            self.assertNotIn("P01", raw_json)
        finally:
            await mem.close()

    async def test_llm_brain_records_only_successful_llm_latency(self) -> None:
        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            brain = LLMBrain(director.settings)
            self.assertEqual(brain.metrics_llm_ms.maxlen, 500)
            self.assertEqual(brain.metrics_fallback_outcomes.maxlen, 500)

            async def _fake_ok(*_args, **_kwargs):
                await asyncio.sleep(0.01)
                return ('{"speech":"Greetings.","emotion":"solemn","action":{"tool":"none","args":{}}}', "mock_slot")

            async def _fake_fail(*_args, **_kwargs):
                return (None, "offline")

            with patch.object(brain, "_route_combo", side_effect=_fake_ok):
                await brain.decide("sys", [], "ctx", "fb")
            with patch.object(brain, "_route_combo", side_effect=_fake_fail):
                await brain.decide("sys", [], "ctx", "fb")

            self.assertEqual(len(brain.metrics_llm_ms), 1)
            self.assertGreater(brain.metrics_llm_ms[0], 0.0)
            self.assertEqual(list(brain.metrics_fallback_outcomes), [0, 1])
        finally:
            await mem.close()


class TestE2Cleanups(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_zero_pvp_free_and_d5_safe_zone_wording(self) -> None:
        cand_root = Path(__file__).resolve().parents[2]
        repo_root = cand_root if (cand_root / "mods-src").is_dir() else Path("/repo")
        hits: list[str] = []
        for sub in ("ai-director/src", "ai-director/personas", "mods-src"):
            root = repo_root / sub
            for path in root.rglob("*"):
                if not path.is_file() or path.suffix not in {".py", ".yaml", ".yml", ".java"}:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                if "pvp-free" in text.lower():
                    hits.append(str(path.relative_to(repo_root)))
        self.assertEqual(hits, [], f"Found forbidden 'pvp-free' wording in: {hits}")

        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            await director._handle_chat("P01", "!safe")
            tellraws = [cmd for cmd in rcon.log if cmd.startswith("tellraw P01 ")]
            self.assertTrue(tellraws, "Expected !safe notice")
            joined = " ".join(tellraws).lower()
            self.assertNotIn("pvp-free", joined)
            self.assertIn("spawn", joined)
            self.assertIn("fight", joined)
        finally:
            await mem.close()

    async def test_thorne_prompt_all_four_companions_no_dup(self) -> None:
        import yaml

        personas_path = Path(__file__).resolve().parents[1] / "personas" / "special_roles.yaml"
        npcs = yaml.safe_load(personas_path.read_text(encoding="utf-8"))["npcs"]
        thorne = next(n for n in npcs if n["id"] == "thorne")
        prompt = thorne["system_prompt"]
        self.assertIn("sera|finn|elara|garrick", prompt)
        finn_bullets = [ln for ln in prompt.splitlines() if "* `finn`:" in ln]
        self.assertEqual(len(finn_bullets), 1, f"Duplicate finn bullets found: {finn_bullets}")

    async def test_god_failed_tool_saves_actual_spoken_speech(self) -> None:
        brain = FakeBrain(
            decision=NpcDecision(
                speech="Thy blessing is granted immediately!",
                emotion="solemn",
                tool="heal_and_feed",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        )
        director, mem, rcon, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            await mem.set_cooldown("god:heal:p01", 3600)
            await director._talk_to_god("P01", "@god heal me please")
            turns = await mem.get_recent_turns("god_aetherion", "P01", limit=4)
            assistant_turns = [t["content"] for t in turns if t["role"] == "assistant"]
            self.assertTrue(assistant_turns)
            saved = assistant_turns[-1]
            self.assertNotIn("granted immediately", saved.lower())
            self.assertIn("cooldown", saved.lower())
            npc_says = [c for c in rcon.log if "Seraph Aetherion" in c and "tellraw " in c]
            self.assertTrue(npc_says)
            self.assertIn("cooldown", npc_says[-1].lower())
        finally:
            await mem.close()

    async def test_vip_unlock_unqualified_refusal_en_and_vi(self) -> None:
        for npc_id, faction, req_rep, msg, is_vi in (
            ("barnaby", "valoria_guild", 10, "unlock vip please", False),
            ("barnaby", "valoria_guild", 10, "cho tôi mở kho VIP nhé", True),
            ("vesper", "shadow_syndicate", 15, "open vip stock for me", False),
            ("vesper", "shadow_syndicate", 15, "mở hàng VIP cho tôi đi", True),
        ):
            with self.subTest(npc=npc_id, is_vi=is_vi):
                sub_dir = self.tmp_dir / f"{npc_id}_{'vi' if is_vi else 'en'}"
                sub_dir.mkdir(exist_ok=True)
                brain = FakeBrain(
                    decision=NpcDecision(
                        speech="Here you go, VIP stock is unlocked!",
                        emotion="friendly",
                        tool="unlock_vip_discount",
                        args={},
                        reputation_delta=0,
                        memory_note="",
                    )
                )
                director, mem, rcon, _ = await make_director(sub_dir, brain=brain)
                try:
                    if faction == "valoria_guild":
                        await mem.adjust_reputation("P01", 5)
                    else:
                        await mem.adjust_reputation("P01", 5, faction="shadow_syndicate")
                    await director._talk_to_role_npc("P01", npc_id, msg)
                    self.assertFalse(bool(await mem.get_kv(f"vip_{npc_id}:p01")))
                    says = [c for c in rcon.log if "tellraw " in c and "unlocked" not in c.lower()]
                    self.assertTrue(says, f"Expected refusal speech without claiming unlocked: {rcon.log}")
                    combined = " ".join(c for c in rcon.log if "tellraw " in c)
                    self.assertNotIn("VIP stock is unlocked", combined)
                    if is_vi:
                        self.assertIn("danh vọng", combined.lower())
                    else:
                        self.assertIn("reputation", combined.lower())

                    # Now qualify and confirm unlock works
                    rcon.log.clear()
                    if faction == "valoria_guild":
                        await mem.adjust_reputation("P01", req_rep - 5)
                    else:
                        await mem.adjust_reputation("P01", req_rep - 5, faction="shadow_syndicate")
                    await director._talk_to_role_npc("P01", npc_id, msg)
                    self.assertTrue(bool(await mem.get_kv(f"vip_{npc_id}:p01")))
                finally:
                    await mem.close()

    async def test_bram_give_wand_daily_limit_3_en_and_vi(self) -> None:
        brain = FakeBrain(
            decision=NpcDecision(
                speech="Here is a fresh wand!",
                emotion="friendly",
                tool="give_wand",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        )
        director, mem, rcon, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            director.active_builders["p01"] = {
                "owner": "P01",
                "tier": "journeyman",
                "mc_name": "Bram",
                "expires_at": time.time() + 1800.0,
            }
            for _ in range(3):
                await director._handle_builder_chat("P01", "give me a wand")
            wand_gives = [c for c in rcon.log if c.startswith("give P01 minecraft:stick")]
            self.assertEqual(len(wand_gives), 3)

            # 4th call EN -> refused
            rcon.log.clear()
            await director._handle_builder_chat("P01", "another wand please")
            self.assertEqual([c for c in rcon.log if c.startswith("give P01 minecraft:stick")], [])
            en_reply = " ".join(c for c in rcon.log if "tellraw " in c).lower()
            self.assertIn("3", en_reply)
            self.assertIn("today", en_reply)

            # 5th call VI -> refused in Vietnamese
            rcon.log.clear()
            await director._handle_builder_chat("P01", "cho tôi thêm cây gậy nữa")
            self.assertEqual([c for c in rcon.log if c.startswith("give P01 minecraft:stick")], [])
            vi_reply = " ".join(c for c in rcon.log if "tellraw " in c).lower()
            self.assertIn("3", vi_reply)
            self.assertIn("hôm nay", vi_reply)
        finally:
            await mem.close()


class TestE3TraitorGuiBlock(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_traitor_tag_threshold_minus20_vs_minus19_and_no_redundant_cmds(self) -> None:
        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            # -19 -> NOT a traitor
            await mem.adjust_reputation("P01", -19)
            await director._sync_player_traitor_tag("P01")
            self.assertIn("tag P01 remove mc1_traitor", rcon.log)
            self.assertNotIn("tag P01 add mc1_traitor", rcon.log)

            # Unchanged state -> 0 redundant RCON commands
            rcon.log.clear()
            await director._sync_player_traitor_tag("P01")
            self.assertEqual(rcon.log, [])

            # Drop to -20 -> add mc1_traitor
            await mem.adjust_reputation("P01", -1)
            await director._sync_player_traitor_tag("P01")
            self.assertIn("tag P01 add mc1_traitor", rcon.log)

            # Unchanged traitor -> 0 redundant RCON commands
            rcon.log.clear()
            await director._sync_player_traitor_tag("P01")
            self.assertEqual(rcon.log, [])

            # Redeem rep to -10 -> 60s periodic sync removes tag
            await mem.adjust_reputation("P01", 10)
            director.online_players = {"P01"}
            director._last_traitor_sync_at = 100.0
            await director._maybe_sync_traitor_tags(159.0)
            self.assertEqual(rcon.log, [])
            await director._maybe_sync_traitor_tags(160.0)
            self.assertIn("tag P01 remove mc1_traitor", rcon.log)
        finally:
            await mem.close()

    async def test_startup_cleanup_resyncs_online_players_and_rcon_error_retries(self) -> None:
        from src.rcon_client import RconError

        replies = default_rcon_replies(players=["P01", "P02"])
        rcon = FakeRcon(replies=replies)
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            await mem.adjust_reputation("P01", -25)
            await mem.adjust_reputation("P02", 5)

            # Restart path (no active bots, only real players online)
            await director.startup_cleanup()
            self.assertIn("tag P01 add mc1_traitor", rcon.log)
            self.assertIn("tag P02 remove mc1_traitor", rcon.log)

            # RCON error must NOT poison cache so next sync retries
            rcon.log.clear()
            await mem.adjust_reputation("P02", -30)
            orig_cmd = rcon.command

            async def _fail_tag(cmd: str) -> str:
                if cmd.startswith("tag P02 "):
                    raise RconError("transient failure")
                return await orig_cmd(cmd)

            rcon.command = _fail_tag  # type: ignore[method-assign]
            await director._sync_player_traitor_tag("P02")
            rcon.command = orig_cmd  # type: ignore[method-assign]
            await director._sync_player_traitor_tag("P02")
            self.assertIn("tag P02 add mc1_traitor", rcon.log)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
