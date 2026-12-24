"""Regression tests for PR #2 (6458807) review findings."""

from __future__ import annotations

import asyncio
import pathlib
import tempfile
import time
import unittest
from unittest.mock import patch

from src.llm_brain import LLMBrain, _ProviderSlot
from src.world_director import ActiveRoamingNpc
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class _SlowHealthySlot(_ProviderSlot):
    """Healthy mock slot that always returns valid JSON after `delay` seconds."""

    def __init__(self, delay: float = 1.6) -> None:
        super().__init__(
            name="primary",
            api_style="openai",
            base_url="http://mock.local/v1",
            raw_keys="k1",
            model="mock-chat",
            timeout_sec=10.0,
            fail_threshold=1,
            open_sec=90,
        )
        self.delay = delay

    async def complete_raw(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        *,
        max_tokens: int = 220,
        temperature: float = 0.65,
        json_schema: dict | None = None,
        require_json: bool = False,
    ) -> str:
        await asyncio.sleep(self.delay)
        self.record_success(int(self.delay * 1000))
        return '{"speech": "Hail, traveler!", "emotion": "friendly", "action": {"tool": "none", "args": {}}, "reputation_delta": 0, "memory_note": ""}'


class TestPr2MustFixRegressions(unittest.IsolatedAsyncioTestCase):
    async def test_1_fourth_quest_in_day_does_not_take_items(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:cobblestone": 32, "minecraft:emerald": 0}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                for _ in range(3):
                    await mem.set_cooldown("quest_daily:cedric:p01", 0)
                await mem.create_quest(
                    "P01", "cedric", "Master Cedric",
                    "deliver_item", "minecraft:cobblestone", 32, 6,
                    "Deliver 32 Cobblestone to Master Cedric",
                )
                ok, msg = await director._try_complete_quest("P01", "cedric", "Master Cedric")
                self.assertFalse(ok)
                self.assertIn("3 quests", msg)
                self.assertEqual(inv["P01"]["minecraft:cobblestone"], 32)
                self.assertEqual(inv["P01"]["minecraft:emerald"], 0)
            finally:
                await mem.close()

    async def test_2_concurrent_companion_hire_only_charges_one_player(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {
                "P01": {"minecraft:emerald": 20},
                "P02": {"minecraft:emerald": 20},
            }
            rcon = FakeRcon(latency=0.02, replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                with patch.object(director, "_place_on_safe_ground", return_value=(10.0, 70.0, 10.0)):
                    res1, res2 = await asyncio.gather(
                        director._hire_companion("P01", "sera"),
                        director._hire_companion("P02", "sera"),
                    )
                successes = [r for r in (res1, res2) if r[0]]
                failures = [r for r in (res1, res2) if not r[0]]
                self.assertEqual(len(successes), 1, f"Expected exactly 1 success: {res1}, {res2}")
                self.assertEqual(len(failures), 1, f"Expected exactly 1 failure: {res1}, {res2}")
                total_remaining = inv["P01"]["minecraft:emerald"] + inv["P02"]["minecraft:emerald"]
                self.assertEqual(total_remaining, 28, f"Expected only 12E spent total, got inv={inv}")
            finally:
                await mem.close()

    async def test_3_newly_spawned_npc_missing_from_snapshot_falls_back_to_data_get(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies()
            replies["data get entity Riven Pos"] = "Riven has the following entity data: [42.5d, 68.0d, -19.5d]"
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                director._snapshot_supported = True
                director._snapshot_ts = time.time()
                director._snapshot_bot_positions = {}  # Riven just spawned after last snapshot
                active = ActiveRoamingNpc(
                    npc_id="riven", display_name="Riven", tag="mc1_roam_riven", mc_name="Riven",
                    is_fake_player=True, is_bandit=True, tier=2, dimension="minecraft:overworld",
                    stance="hostile", x=0.0, y=70.0, z=0.0, spawned_at=time.time(), last_interaction=time.time(),
                )
                pos = await director.get_roaming_pos(active)
                self.assertEqual(pos, (42.5, 68.0, -19.5))
                self.assertIn("data get entity Riven Pos", rcon.log)
            finally:
                await mem.close()

    async def test_4_bram_contract_survives_two_transient_misses_cancels_on_third(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies()
            pos_toggle = {"ok": False}

            def _bram_pos(_cmd: str) -> str:
                if pos_toggle["ok"]:
                    return "Bram has the following entity data: [5.0d, 70.0d, 5.0d]"
                return "No entity was found"

            replies["data get entity Bram Pos"] = _bram_pos
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                now = time.time()
                director.active_builders["p01"] = {
                    "owner": "P01", "tier": "journeyman", "mc_name": "Bram", "expires_at": now + 1500.0
                }
                # Two transient misses must keep the contract alive
                await director._tick_builder_contracts(now)
                self.assertIn("p01", director.active_builders)
                await director._tick_builder_contracts(now + 3)
                self.assertIn("p01", director.active_builders)

                # Valid lookup resets miss streak
                pos_toggle["ok"] = True
                await director._tick_builder_contracts(now + 6)
                self.assertEqual(director.active_builders["p01"]["missing_streak"], 0)

                # Three consecutive misses cancel contract
                pos_toggle["ok"] = False
                await director._tick_builder_contracts(now + 9)
                await director._tick_builder_contracts(now + 12)
                self.assertIn("p01", director.active_builders)
                await director._tick_builder_contracts(now + 15)
                self.assertNotIn("p01", director.active_builders)
            finally:
                await mem.close()

    async def test_5_twelve_concurrent_chats_do_not_trip_healthy_llm_circuit_breaker(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, _, _ = await make_director(pathlib.Path(td))
            try:
                brain = LLMBrain(director.settings)
                slot = _SlowHealthySlot(delay=1.6)
                brain.chat_combo = [slot]
                brain._chat_sem = asyncio.Semaphore(4)

                results = await asyncio.gather(*[
                    brain.decide("sys", [], f"hi {i}", "Fallback.") for i in range(12)
                ])
                live_ok = [r for r in results if r.speech == "Hail, traveler!"]
                fallbacks = [r for r in results if r.speech == "Fallback."]
                self.assertGreaterEqual(len(live_ok), 4, f"Expected live responses, got {len(live_ok)}")
                self.assertGreaterEqual(len(fallbacks), 1, f"Expected queued overflow fallbacks, got {len(fallbacks)}")
                self.assertTrue(slot.is_available(), "Healthy LLM slot circuit breaker should NOT open from queue wait!")
                self.assertEqual(slot.consecutive_failures, 0)
            finally:
                await mem.close()

    async def test_r2_1_god_roaming_and_vesper_offline_fallback_no_name_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rcon = FakeRcon(replies=default_rcon_replies())
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                offline_brain = LLMBrain(director.settings)
                offline_brain.chat_combo = []
                director.brain = offline_brain

                # 1. God offline fallback (previously raised NameError: syn_rep/npc_id undefined)
                await director._talk_to_god("P01", "hello aetherion")
                self.assertTrue(
                    any("tellraw" in cmd and "Aetherion" in cmd for cmd in rcon.log),
                    f"Expected God fallback tellraw reply, got: {rcon.log}",
                )

                # 2. Roaming NPC offline fallback (previously raised NameError: npc_id undefined)
                rcon.log.clear()
                rcfg = director.roaming_cfgs["riven"]
                active = ActiveRoamingNpc(
                    npc_id="riven", display_name=rcfg["display_name"], tag="mc1_roam_riven", mc_name="Riven",
                    is_fake_player=True, is_bandit=True, tier=2, dimension="minecraft:overworld",
                    stance="warning", x=0.5, y=70.0, z=0.5, spawned_at=time.time(), last_interaction=time.time(),
                )
                director.active_roaming["riven"] = active
                await director._talk_to_roaming_npc("P01", active, "xin chào")
                self.assertTrue(
                    any("tellraw" in cmd and "Riven" in cmd for cmd in rcon.log),
                    f"Expected Riven fallback tellraw reply, got: {rcon.log}",
                )

                # 3. Vesper offline fallback still uses Syndicate rep (15) to unlock VIP without NameError
                rcon.log.clear()
                await mem.adjust_reputation("P01", 15, faction="shadow_syndicate")
                await director._talk_to_role_npc("P01", "vesper", "vip deal")
                self.assertTrue(
                    bool(await mem.get_kv("vip_vesper:p01")),
                    f"Expected Vesper offline fallback to unlock VIP at Syndicate rep 15; rcon={rcon.log}",
                )
            finally:
                await mem.close()

    async def test_r2_2_periodic_db_maintenance_uses_path_creates_backup_and_retries(self) -> None:
        import contextlib
        import sqlite3
        from unittest.mock import AsyncMock

        with tempfile.TemporaryDirectory() as td:
            director, mem, _, _ = await make_director(pathlib.Path(td))
            try:
                await mem.adjust_reputation("P01", 42)
                now = time.time()

                # Part A: default backup_dir=None must construct Path("/mc-data/ai-director-backup") (proves Path import)
                spy = AsyncMock(return_value=pathlib.Path("/mc-data/ai-director-backup/memory.db"))
                director._last_db_backup_at = 0.0
                director._last_db_prune_at = now
                with patch.object(mem, "backup_to", spy):
                    await director._maybe_run_db_maintenance(now)
                spy.assert_awaited_once_with(pathlib.Path("/mc-data/ai-director-backup"))
                self.assertEqual(director._last_db_backup_at, now)

                # Part B: real SQLite snapshot creation via _maybe_run_db_maintenance
                bdir = pathlib.Path(td) / "backups"
                director._last_db_backup_at = 0.0
                await director._maybe_run_db_maintenance(now, backup_dir=bdir)
                snap = bdir / "memory.db"
                self.assertTrue(snap.exists())
                with contextlib.closing(sqlite3.connect(str(snap))) as conn:
                    rows = conn.execute("SELECT player, score FROM reputation").fetchall()
                self.assertEqual(rows, [("p01", 42)])

                # Part C: backup error sets 5m retry backoff instead of 6h wait
                director._last_db_backup_at = 0.0
                with patch.object(mem, "backup_to", AsyncMock(side_effect=OSError("disk full"))):
                    await director._maybe_run_db_maintenance(now, backup_dir=bdir)
                self.assertEqual(director._last_db_backup_at, now - 21600.0 + 300.0)
            finally:
                await mem.close()


class TestPr2ShouldFixRegressions(unittest.IsolatedAsyncioTestCase):
    async def test_11_bell_disengage_event_switches_active_roaming_to_patrol(self) -> None:
        from src.log_watcher import LogEvent, MinecraftLogWatcher

        events: list[LogEvent] = []

        async def on_ev(ev: LogEvent) -> None:
            events.append(ev)

        watcher = MinecraftLogWatcher(pathlib.Path("/tmp/none.log"), on_ev)
        await watcher._handle_line("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] BELL_DISENGAGE Riven FROM P01")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "npc_bell_disengage")

        with tempfile.TemporaryDirectory() as td:
            director, mem, _, _ = await make_director(pathlib.Path(td))
            try:
                cfg = director.roaming_cfgs["riven"]
                director.active_roaming["riven"] = ActiveRoamingNpc(
                    npc_id="riven", display_name=cfg["display_name"], tag="mc1_roam_riven", mc_name="Riven",
                    is_fake_player=True, is_bandit=True, tier=2, dimension="minecraft:overworld",
                    stance="hostile", x=0.0, y=70.0, z=0.0, spawned_at=0.0, last_interaction=0.0,
                )
                await director.handle_log_event(events[0])
                self.assertEqual(director.active_roaming["riven"].stance, "patrol")
            finally:
                await mem.close()

    def test_14_bram_estimate_error_speech_distinguishes_causes(self) -> None:
        from src.world_director import WorldDirector

        s_large, _ = WorldDirector._builder_estimate_error_speech("P01", "flatten", "none", "ERR too_large")
        s_dim, _ = WorldDirector._builder_estimate_error_speech("P01", "flatten", "none", "ERR wrong_dimension")
        s_nosel, _ = WorldDirector._builder_estimate_error_speech("P01", "flatten", "none", "ERR no_selection")
        self.assertIn("too big", s_large.lower())
        self.assertIn("dimension", s_dim.lower())
        self.assertIn("wand", s_nosel.lower())

    def test_15_16_fallback_thorne_prices_and_vesper_syndicate_vip(self) -> None:
        from src.fallback_engine import FallbackContext, fallback_decide

        dec_elara = fallback_decide(FallbackContext(npc_id="thorne", player="P01", message="hire elara"), "")
        dec_garrick = fallback_decide(FallbackContext(npc_id="thorne", player="P01", message="hire garrick"), "")
        self.assertIn("12", dec_elara.speech)
        self.assertNotIn("14", dec_elara.speech)
        self.assertIn("12", dec_garrick.speech)
        self.assertNotIn("16", dec_garrick.speech)

        # Vesper offline VIP should check the reputation value passed in (now Syndicate rep from world_director)
        dec_no = fallback_decide(FallbackContext(npc_id="vesper", player="P01", message="vip deal", reputation=14), "")
        dec_yes = fallback_decide(FallbackContext(npc_id="vesper", player="P01", message="vip deal", reputation=15), "")
        self.assertEqual(dec_no.tool, "none")
        self.assertEqual(dec_yes.tool, "unlock_vip_discount")

    async def test_20_cleanse_curse_awards_valoria_guild_not_arcane_circle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 20}}
            replies = default_rcon_replies(inventories=inv)
            replies["humanai cleanse P01"] = "CLEANSED 1"
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                ok, _ = await director._cleanse_curse("P01")
                self.assertTrue(ok)
                self.assertEqual(await mem.get_reputation("P01", "valoria_guild"), 2)
                self.assertEqual(await mem.get_reputation("P01", "arcane_circle"), 0)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
