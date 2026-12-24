"""Unit tests for Phase I (I1-I8 natural dialogue, coalescing, immediate reaction, interruption, God, variety, Vietnamese)."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from src.llm_brain import NpcDecision
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestI1Session(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_five_followup_chats_without_tag_and_bystander_block(self) -> None:
        from src.world_director import ActiveRoleNpc

        brain = FakeBrain(decision=NpcDecision("Aye, friend.", "friendly", "none", {}, 0, ""))
        replies = default_rcon_replies(
            players=["P01", "P02"],
            positions={
                "P01": (0.5, 70.0, 0.5),
                "P02": (50.5, 70.0, 0.5),  # far away initially
                "Barnaby": (3.5, 70.0, 0.5),
            },
        )
        # Look away so gaze-focus NEVER fires — only I1 session can route!
        replies["data get entity P01 Rotation"] = "P01 has the following entity data: [180.0f, 0.0f]"
        rcon = FakeRcon(replies=replies)
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            director.online_players = {"P01", "P02"}
            director.player_positions = {
                "P01": (0.5, 70.0, 0.5, "minecraft:overworld"),
                "P02": (50.5, 70.0, 0.5, "minecraft:overworld"),
            }
            director.active_roles["barnaby"] = ActiveRoleNpc(
                npc_id="barnaby", display_name="Barnaby", tag="mc1_role_barnaby",
                dimension="minecraft:overworld", spawned_at=time.time(), depart_at=time.time() + 600.0,
                x=3.5, y=70.0, z=0.5, mc_name="Barnaby",
            )
            director._snapshot_bot_positions["barnaby"] = (3.5, 70.0, 0.5, "minecraft:overworld")
            director._snapshot_ts = time.time()

            # 1st message tags @barnaby -> opens 45s/8m session
            await director._handle_chat("P01", "@barnaby hello there")
            # Next 4 messages WITHOUT @barnaby or gaze -> all routed to Barnaby!
            for idx in range(4):
                await director._handle_chat("P01", f"follow up question {idx + 1}")
            self.assertEqual(len(brain.calls), 5)

            # Move P02 within 12 blocks -> auto-routing MUST stop!
            director.player_positions["P02"] = (10.0, 70.0, 0.5, "minecraft:overworld")
            await director._handle_chat("P01", "private chat with friend")
            self.assertEqual(len(brain.calls), 5)

            # Move P02 away, move P01 > 8m from Barnaby -> session ends!
            director.player_positions["P02"] = (50.5, 70.0, 0.5, "minecraft:overworld")
            director.player_positions["P01"] = (13.0, 70.0, 0.5, "minecraft:overworld")
            await director._handle_chat("P01", "too far now")
            self.assertEqual(len(brain.calls), 5)

            # Back close, re-open session, expire > 45s -> ends!
            director.player_positions["P01"] = (0.5, 70.0, 0.5, "minecraft:overworld")
            await director._handle_chat("P01", "@barnaby hello again")
            self.assertEqual(len(brain.calls), 6)
            director._chat_sessions["p01"]["expires_at"] = time.time() - 1.0
            await director._handle_chat("P01", "after timeout")
            self.assertEqual(len(brain.calls), 6)

            # Re-open, say farewell -> session closes!
            await director._handle_chat("P01", "@barnaby hi")
            self.assertEqual(len(brain.calls), 7)
            await director._handle_chat("P01", "goodbye")
            self.assertEqual(len(brain.calls), 8)
            await director._handle_chat("P01", "talking to myself")
            self.assertEqual(len(brain.calls), 8)
        finally:
            await mem.close()


class TestI2Coalescing(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_four_messages_coalesce_to_two_replies_and_commands_bypass(self) -> None:
        from src.log_watcher import LogEvent

        brain = FakeBrain(delay=0.25, decision=NpcDecision("Heard you.", "solemn", "none", {}, 0, ""))
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            director.online_players = {"P01", "P02"}
            director.guardrails.pending_tethers["p01"] = ("P02", time.time() + 30.0, {})

            t0 = time.monotonic()
            await director.handle_log_event(LogEvent("chat", "P01", "@god first message"))
            await asyncio.sleep(0.03)
            # Send 3 rapid follow-ups while 1st LLM call is running
            await director.handle_log_event(LogEvent("chat", "P01", "@god second detail"))
            await director.handle_log_event(LogEvent("chat", "P01", "@god third detail"))
            await director.handle_log_event(LogEvent("chat", "P01", "@god fourth detail"))
            # `!safe` command AND Tether `accept` while busy MUST bypass coalescing and NOT be dropped!
            await director.handle_log_event(LogEvent("chat", "P01", "!safe"))
            await director.handle_log_event(LogEvent("chat", "P01", "accept"))

            if director._chat_tasks:
                await asyncio.gather(*list(director._chat_tasks))
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 1.5)
            # 1st call = first message; 2nd call = coalesced messages 2+3+4
            self.assertEqual(len(brain.calls), 2, f"Expected 2 LLM calls, got {len(brain.calls)}")
            second_ctx = brain.calls[1]["user_context"]
            self.assertIn("second detail", second_ctx)
            self.assertIn("third detail", second_ctx)
            self.assertIn("fourth detail", second_ctx)
            # `!safe` executed immediately without waiting for coalesced queue
            self.assertTrue(any("Sanctuary & Protection" in c for c in rcon.log))
            # Tether `accept` was NOT dropped (consumed pending_tethers)
            self.assertNotIn("p01", director.guardrails.pending_tethers)
        finally:
            await mem.close()

    async def test_coalesced_turn_ignores_chat_cooldown_4s_with_1_5s_llm(self) -> None:
        import dataclasses
        from src.log_watcher import LogEvent

        brain = FakeBrain(delay=1.5, decision=NpcDecision("Heard all.", "solemn", "none", {}, 0, ""))
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            director.settings = dataclasses.replace(director.settings, chat_cooldown_sec=4.0)
            director.online_players = {"P01"}

            await director.handle_log_event(LogEvent("chat", "P01", "@god first"))
            await asyncio.sleep(0.05)
            await director.handle_log_event(LogEvent("chat", "P01", "@god second"))
            await asyncio.sleep(0.05)
            await director.handle_log_event(LogEvent("chat", "P01", "@god third"))
            await asyncio.sleep(0.05)
            await director.handle_log_event(LogEvent("chat", "P01", "@god fourth"))

            if director._chat_tasks:
                await asyncio.gather(*list(director._chat_tasks))

            self.assertEqual(len(brain.calls), 2, f"Expected 2 LLM calls even with 4s cooldown, got {len(brain.calls)}")
            second_ctx = brain.calls[1]["user_context"]
            self.assertIn("second", second_ctx)
            self.assertIn("third", second_ctx)
            self.assertIn("fourth", second_ctx)
        finally:
            await mem.close()

    async def test_chat_turn_error_still_drains_buffered_messages(self) -> None:
        from unittest.mock import patch
        from src.log_watcher import LogEvent

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            seen: list[str] = []

            async def flaky_handle(player, message, received_at=None, *, bypass_cooldown=False):
                seen.append(message)
                if len(seen) == 1:
                    await asyncio.sleep(0.05)
                    raise RuntimeError("transient chat failure")

            with patch.object(director, "_handle_chat", side_effect=flaky_handle):
                await director.handle_log_event(LogEvent("chat", "P01", "first failing msg"))
                await asyncio.sleep(0.01)
                await director.handle_log_event(LogEvent("chat", "P01", "second queued msg"))
                if director._chat_tasks:
                    await asyncio.gather(*list(director._chat_tasks))

            self.assertEqual(seen, ["first failing msg", "second queued msg"])
            self.assertNotIn("p01", director._player_chat_busy)
            self.assertFalse(director._player_chat_buffer.get("p01"))
        finally:
            await mem.close()


class TestI3ImmediateReaction(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_fast_llm_looks_immediately_with_zero_thinking_bubble(self) -> None:
        from src.world_director import ActiveRoleNpc

        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        look_sent_before_decide = {"ok": False}

        class _CheckingBrain(FakeBrain):
            async def decide(self, **kwargs):
                await asyncio.sleep(0.05)
                look_sent_before_decide["ok"] = any(c.startswith("humanai look Barnaby P01") for c in rcon.log)
                return NpcDecision("Quick reply!", "friendly", "none", {}, 0, "")

        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=_CheckingBrain())
        try:
            director.active_roles["barnaby"] = ActiveRoleNpc(
                npc_id="barnaby", display_name="Barnaby", tag="mc1_role_barnaby",
                dimension="minecraft:overworld", spawned_at=time.time(), depart_at=time.time() + 600.0,
                x=2.0, y=70.0, z=0.5, mc_name="Barnaby",
            )
            await director._talk_to_role_npc("P01", "barnaby", "hi")
            await asyncio.sleep(0.05)
            self.assertTrue(look_sent_before_decide["ok"], f"Expected humanai look before decide: {rcon.log}")
            thinking_bubbles = [c for c in rcon.log if "summon minecraft:text_display" in c and "\\n..." in c]
            self.assertEqual(thinking_bubbles, [], f"Fast reply must NOT show '...' bubble: {thinking_bubbles}")
        finally:
            await mem.close()

    async def test_slow_llm_shows_thinking_bubble_after_1_2s(self) -> None:
        from src.world_director import ActiveRoleNpc

        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        brain = FakeBrain(delay=1.35, decision=NpcDecision("Thoughtful reply.", "friendly", "none", {}, 0, ""))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            director.active_roles["barnaby"] = ActiveRoleNpc(
                npc_id="barnaby", display_name="Barnaby", tag="mc1_role_barnaby",
                dimension="minecraft:overworld", spawned_at=time.time(), depart_at=time.time() + 600.0,
                x=2.0, y=70.0, z=0.5, mc_name="Barnaby",
            )
            await director._talk_to_role_npc("P01", "barnaby", "deep question")
            self.assertTrue(any(c.startswith("humanai look Barnaby P01") for c in rcon.log))
            thinking_bubbles = [c for c in rcon.log if "summon minecraft:text_display" in c and "\\n..." in c]
            self.assertEqual(len(thinking_bubbles), 1, f"Slow reply (>1.2s) must show '...' bubble: {rcon.log}")
        finally:
            await mem.close()


class TestI4WorkerInterruption(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_worker_interrupted_log_parsed_and_injected_for_120s_only(self) -> None:
        from src.log_watcher import LogEvent, MinecraftLogWatcher

        seen: list[LogEvent] = []

        async def _capture(ev: LogEvent) -> None:
            seen.append(ev)

        watcher = MinecraftLogWatcher(self.tmp_dir / "latest.log", _capture)
        await watcher._handle_line("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] WORKER_INTERRUPTED Bram owner=P01 reason=mob_attack")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].kind, "worker_interrupted")
        self.assertEqual(seen[0].player, "P01")
        self.assertEqual(seen[0].text, "Bram|mob_attack")

        brain = FakeBrain(decision=NpcDecision("Got ambushed!", "wary", "none", {}, 0, ""))
        director, mem, _, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            director.active_builders["p01"] = {
                "owner": "P01", "tier": "journeyman", "mc_name": "Bram", "expires_at": time.time() + 1800.0
            }
            await director.handle_log_event(seen[0])
            await director._handle_builder_chat("P01", "what happened?")
            self.assertIn("mob_attack", brain.calls[-1]["user_context"])

            # Another contract owner (P02) MUST NOT see P01's interruption!
            director.active_builders["p02"] = {
                "owner": "P02", "tier": "journeyman", "mc_name": "Bram", "expires_at": time.time() + 1800.0
            }
            await director._handle_builder_chat("P02", "what happened?")
            self.assertNotIn("Recent Interruption", brain.calls[-1]["user_context"])
            self.assertNotIn("mob_attack", brain.calls[-1]["user_context"])

            # Expire past 120s -> must NOT appear in next prompt context for P01 either
            director._worker_last_interruption["bram"]["at"] = time.time() - 121.0
            await director._handle_builder_chat("P01", "how is it going?")
            self.assertNotIn("mob_attack", brain.calls[-1]["user_context"])
        finally:
            await mem.close()


class TestI6MultiPlayerGod(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_concurrent_end_caller_gets_ethereal_reply_without_moving_or_dismissing_god(self) -> None:
        replies = default_rcon_replies(
            players=["P01", "P02"],
            positions={"P01": (0.5, 70.0, 0.5), "P02": (10.5, 65.0, 10.5)},
            dimensions={"P01": "minecraft:overworld", "P02": "minecraft:the_end"},
        )
        rcon = FakeRcon(replies=replies)
        brain = FakeBrain(decision=NpcDecision("Hear my voice.", "solemn", "none", {}, 0, ""))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            director.online_players = {"P01", "P02"}
            # P01 summons God in Overworld
            await director._talk_to_god("P01", "@god greetings")
            self.assertTrue(director.god_active)
            self.assertEqual(director.god_summoner, "P01")
            self.assertEqual(director.god_dimension, "minecraft:overworld")

            # P02 in The End calls @god within 60s -> MUST get reply, 0 tp/godhover to P02!
            rcon.log.clear()
            await director._talk_to_god("P02", "@god hear me from the end")
            self.assertEqual(director.god_summoner, "P01")
            self.assertEqual(director.god_dimension, "minecraft:overworld")
            self.assertFalse(any("tp Aetherion" in c for c in rcon.log), f"Must NOT tp God to P02: {rcon.log}")
            self.assertFalse(any("godhover Aetherion P02" in c for c in rcon.log), f"Must NOT move hover to P02: {rcon.log}")
            self.assertTrue(any("tellraw P02 " in c and "Hear my voice." in c for c in rcon.log))

            # Ethereal P02 saying farewell MUST NOT dismiss P01's physical God!
            brain.decision = NpcDecision("Farewell.", "solemn", "dismiss", {}, 0, "")
            await director._talk_to_god("P02", "@god farewell")
            self.assertTrue(director.god_active)
            self.assertEqual(director.god_summoner, "P01")

            # After 60s quiet -> P02 summons physical God to The End!
            director.god_last_active = time.time() - 61.0
            brain.decision = NpcDecision("I descend.", "solemn", "none", {}, 0, "")
            rcon.log.clear()
            await director._talk_to_god("P02", "@god descend now")
            self.assertEqual(director.god_summoner, "P02")
            self.assertEqual(director.god_dimension, "minecraft:the_end")
            self.assertTrue(any("godhover Aetherion P02" in c for c in rcon.log))
        finally:
            await mem.close()


class TestI7LineVariety(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_all_personas_have_at_least_3_variants_and_no_consecutive_repeats(self) -> None:
        import yaml

        personas_dir = Path(__file__).resolve().parents[1] / "personas"
        director, mem, _, brain = await make_director(self.tmp_dir)
        try:
            for fn, fields in (
                ("roaming_npcs.yaml", ("encounter_line", "death_line")),
                ("special_roles.yaml", ("arrival_line", "departure_line")),
            ):
                npcs = yaml.safe_load((personas_dir / fn).read_text(encoding="utf-8"))["npcs"]
                for cfg in npcs:
                    nid = cfg["id"]
                    for fld in fields:
                        val = cfg.get(fld)
                        self.assertIsInstance(val, list, f"{fn}:{nid}.{fld} should be a list")
                        self.assertGreaterEqual(len(val), 3, f"{fn}:{nid}.{fld} needs >=3 variants")
                        last = None
                        for _ in range(50):
                            picked = director._pick_variant(nid, fld, val, "default")
                            self.assertNotEqual(picked, last, f"Consecutive duplicate for {nid}.{fld}")
                            last = picked

            # Legacy single-string persona still works cleanly
            self.assertEqual(director._pick_variant("legacy", "encounter_line", "Only line.", "fb"), "Only line.")

            # Ambient banter YAML checks
            banter_path = personas_dir / "ambient_banter.yaml"
            self.assertTrue(banter_path.is_file(), "Missing ambient_banter.yaml")
            templates = yaml.safe_load(banter_path.read_text(encoding="utf-8"))["templates"]
            self.assertGreaterEqual(len(templates), 10)
            contextual = [t for t in templates if t.get("condition", "any") in {"day", "night", "event"}]
            self.assertGreaterEqual(len(contextual), 4)
            rain_templates = [t for t in templates if t.get("condition") == "rain"]
            self.assertEqual(rain_templates, [], "Dead rain templates should be removed without real weather query")

            # 50 consecutive banter picks never repeat adjacent & 0 LLM calls & never fabricate events
            last_id = None
            for _ in range(50):
                t = director._pick_ambient_banter_template(
                    is_night=False, recent_event=None
                )
                self.assertIsNotNone(t)
                assert t is not None
                self.assertNotEqual(t["id"], last_id)
                self.assertNotEqual(t.get("condition"), "event", "Must NOT pick event template without real DB event!")
                last_id = t["id"]
            self.assertEqual(len(brain.calls), 0)

            # Real DB event unlocks "event" templates
            seen_event = False
            for _ in range(120):
                t = director._pick_ambient_banter_template(
                    is_night=False, recent_event="Zygardoge slew Malakor"
                )
                assert t is not None
                if t.get("condition") == "event":
                    seen_event = True
                    break
            self.assertTrue(seen_event, "Expected event template to become eligible when real event exists")
        finally:
            await mem.close()

    async def test_maybe_ambient_npc_banter_uses_yaml_without_llm(self) -> None:
        from unittest.mock import AsyncMock, patch
        from src.world_director import ActiveRoleNpc

        director, mem, rcon, brain = await make_director(self.tmp_dir)
        try:
            director.player_positions["P01"] = (0.0, 64.0, 0.0, "minecraft:overworld")
            director.active_roles["barnaby"] = ActiveRoleNpc(
                npc_id="barnaby", display_name="Barnaby the Peddler", tag="mc1_role_barnaby",
                dimension="minecraft:overworld", spawned_at=0.0, depart_at=9999.0,
                x=4.0, y=64.0, z=0.0, mc_name="Barnaby",
            )
            director.active_roles["orin"] = ActiveRoleNpc(
                npc_id="orin", display_name="Orin Ironforge", tag="mc1_role_orin",
                dimension="minecraft:overworld", spawned_at=0.0, depart_at=9999.0,
                x=8.0, y=64.0, z=0.0, mc_name="Orin",
            )
            await mem.log_world_event("boss_slain", "P01 vanquished Sir Kaelen", actor="P01")
            with patch("src.world_director.asyncio.sleep", new=AsyncMock()):
                await director._maybe_ambient_npc_banter(time.time())
            self.assertEqual(len(brain.calls), 0)
            says = [c for c in rcon.log if "tellraw " in c]
            self.assertEqual(len(says), 2, f"Expected 2 banter lines, got: {says}")

            # Event older than 30 minutes (1860s ago) must NOT be passed to template picker; 10m ago MUST be!
            now_ts = time.time()
            seen_recent_args: list[str | None] = []
            orig_pick = director._pick_ambient_banter_template

            def spy_pick(**kw):
                seen_recent_args.append(kw.get("recent_event"))
                return orig_pick(**kw)

            with (
                patch.object(director, "_pick_ambient_banter_template", side_effect=spy_pick),
                patch("src.world_director.asyncio.sleep", new=AsyncMock()),
            ):
                await mem._db.execute("UPDATE world_events SET created_at = ?", (now_ts - 1860.0,))
                await mem._db.commit()
                await director._maybe_ambient_npc_banter(now_ts)
                await mem._db.execute("UPDATE world_events SET created_at = ?", (now_ts - 600.0,))
                await mem._db.commit()
                await director._maybe_ambient_npc_banter(now_ts)
            self.assertIsNone(seen_recent_args[0], "Stale (>30m) world event must be ignored!")
            self.assertEqual(seen_recent_args[1], "P01 vanquished Sir Kaelen")
        finally:
            await mem.close()


class TestI8VietnameseDetection(unittest.TestCase):
    def test_unaccented_vietnamese_gaming_and_english_collision_guards(self) -> None:
        from src.fallback_engine import _is_vietnamese

        vi_cases = (
            "cong nap vang",
            "cho troi sang di",
            "toi muon cong nap",
            "hoi mau cho toi",
            "xay nha giup toi",
            "don kho giup toi",
            "mua do",
            "ban cho toi",
            "chào bạn",
            "cống nạp vàng",
            "kho\u0302ng",
            "troi mua to",
            "ban la ai",
            "hom nay co gi moi",
            "xin it do an",
            "mo kho vip",
            "met qua",
            "doi qua cuu voi",
            "cho xin cai giuong",
        )
        en_cases = (
            "make it day in this urban area",
            "please offer gold",
            "sort my chests",
            "no",
            "ban him",
            "ban an account",
            "don't go to ban him today",
            "kill them and take a nap on the hay",
            "do an experiment",
            "we met in LA about AI",
            "vip room",
            "kho",
            "mua",
            "to",
            "an",
            "",
        )
        for sample in vi_cases:
            with self.subTest(expected="vi", sample=sample):
                self.assertTrue(_is_vietnamese(sample), f"Expected Vietnamese: {sample!r}")
        for sample in en_cases:
            with self.subTest(expected="en", sample=sample):
                self.assertFalse(_is_vietnamese(sample), f"Expected non-Vietnamese: {sample!r}")


if __name__ == "__main__":
    unittest.main()
