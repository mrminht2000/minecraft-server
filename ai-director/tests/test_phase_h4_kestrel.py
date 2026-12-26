"""RED->GREEN unit tests for Phase H4 Kestrel Scout Python integration & God locate restriction."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.config import Settings
from src.log_watcher import parse_line_event
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h4_director(
    tmp_dir: Path,
    *,
    worker_kestrel: bool = True,
    message_lang: str = "en",
    rcon: FakeRcon | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon]:
    settings = Settings(
        db_path=tmp_dir / "h4.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_kestrel=worker_kestrel,
        message_lang=message_lang,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01"]))
    d = WorldDirector(settings, rc, mem, FakeBrain())  # type: ignore[arg-type]
    d.online_players = {"P01"}
    d.player_positions["P01"] = (0.0, 64.0, 0.0, "minecraft:overworld")
    return d, mem, rc


class TestH4KestrelIntentsAndLogs(unittest.TestCase):
    def test_log_watcher_parses_kestrel_events(self) -> None:
        e1 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] KESTREL_HINT kt-1 P01 North 1200")
        self.assertIsNotNone(e1)
        self.assertEqual(e1.kind, "kestrel_hint")
        e2 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] KESTREL_MAP_GIVEN kt-2 P01 minecraft:buried_treasure")
        self.assertIsNotNone(e2)
        self.assertEqual(e2.kind, "kestrel_map_given")
        e3 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] KESTREL_GUIDE_ARRIVED kt-3 P01")
        self.assertIsNotNone(e3)
        self.assertEqual(e3.kind, "kestrel_guide_arrived")

    def test_bilingual_scout_intents(self) -> None:
        self.assertEqual(detect_worker_chat_intent("dò tin stronghold"), "scout_hint")
        self.assertEqual(detect_worker_chat_intent("scout ocean monument"), "scout_hint")
        self.assertEqual(detect_worker_chat_intent("vẽ bản đồ kho báu"), "treasure_map")
        self.assertEqual(detect_worker_chat_intent("buried treasure map"), "treasure_map")
        self.assertEqual(detect_worker_chat_intent("bản đồ chỉ đường mansion"), "explorer_map")
        self.assertEqual(detect_worker_chat_intent("mở bản đồ vùng này"), "map_fill")
        self.assertEqual(detect_worker_chat_intent("dẫn đường tới làng"), "guide_escort")


class TestH4KestrelDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_flag_off_syncs_false_and_god_locate_unrestricted(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=False, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai kestrel flag false" in c for c in rc.log))
            self.assertFalse(d.guardrails.kestrel_enabled)
        finally:
            await mem.close()

    async def test_flag_on_restricts_god_locate_to_biome_and_village(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=True, rcon=rc)
        try:
            self.assertTrue(d.guardrails.kestrel_enabled)
            # Non-village structure blocked when Kestrel is ON
            res_mon = await d.guardrails.execute_god_tool(
                "P01", "locate_hint", {"kind": "structure", "target": "minecraft:monument"}
            )
            self.assertFalse(res_mon.executed)
            self.assertIn("kestrel", res_mon.note.lower())

            # Village still allowed
            res_vil = await d.guardrails.execute_god_tool(
                "P01", "locate_hint", {"kind": "structure", "target": "minecraft:village_plains"}
            )
            self.assertNotIn("kestrel", res_vil.note.lower())
        finally:
            await mem.close()

    async def test_locked_target_refuses_zero_charge_and_unlocked_charges_upfront(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai kestrel dispatch "):
                if "end_city" in cmd and " false " in cmd:
                    return "ERR locked adv=minecraft:end/kill_dragon aff=80"
                return "KESTREL_DISPATCH id=kt-1 service=SCOUT_HINT target=minecraft:buried_treasure dim=minecraft:overworld found=true dist=500 mode=FOOT_BOAT durSec=200 cost=4"
            if cmd.startswith("execute if entity @a[name=P01,advancements="):
                return "Test failed"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=True, message_lang="vi", rcon=rc)
        try:
            await mem.set_kv("worker_unlocked:kestrel:p01", True)
            with patch.object(d.guardrails, "take_item", new=AsyncMock(return_value=True)) as mock_take:
                # Locked End City -> refused with lore hint & ZERO Emeralds taken!
                await d._handle_kestrel_chat("P01", "@kestrel dò tin end city")
                mock_take.assert_not_awaited()
                self.assertTrue(any("Rồng" in c or "dragon" in c.lower() for c in rc.log), rc.log)

                # Unlocked buried treasure -> takes 4 Emeralds & dispatches!
                rc.log.clear()
                await d._handle_kestrel_chat("P01", "@kestrel dò tin kho báu")
                mock_take.assert_awaited_once_with("P01", "minecraft:emerald", 4)
                self.assertTrue(any("humanai kestrel dispatch P01 scout_hint" in c for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_locate_cooldown_refunds_emeralds_and_map(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai kestrel dispatch "):
                return "ERR locate_cooldown sec=45"
            if cmd.startswith("execute if entity @a[name=P01,advancements="):
                return "Test passed"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=True, message_lang="en", rcon=rc)
        try:
            await mem.set_kv("worker_unlocked:kestrel:p01", True)
            with patch.object(d.guardrails, "take_item", new=AsyncMock(return_value=True)):
                await d._handle_kestrel_chat("P01", "@kestrel treasure map")
            self.assertTrue(any(c == "give P01 minecraft:emerald 12" for c in rc.log), rc.log)
            self.assertTrue(any(c == "give P01 minecraft:map 1" for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_affinity_unlocks_end_city_without_dragon_advancement(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai kestrel affinity "):
                return "KESTREL_AFFINITY player=P01 value=80"
            if cmd.startswith("execute if entity @a[name=P01,advancements="):
                return "Test failed"
            if cmd.startswith("humanai kestrel dispatch "):
                return "KESTREL_DISPATCH id=kt-9 service=SCOUT_HINT target=minecraft:end_city dim=minecraft:the_end found=true dist=1500 mode=ELYTRA durSec=180 cost=4"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=True, message_lang="en", rcon=rc)
        try:
            await mem.set_kv("worker_unlocked:kestrel:p01", True)
            with patch.object(d.guardrails, "take_item", new=AsyncMock(return_value=True)) as mock_take:
                await d._handle_kestrel_chat("P01", "@kestrel scout end city")
                mock_take.assert_awaited_once_with("P01", "minecraft:emerald", 4)
                self.assertTrue(any("minecraft:end_city" in c and "humanai kestrel dispatch" in c for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_advancement_rcon_error_fails_closed_zero_charge(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("execute if entity @a[name=P01,advancements="):
                raise RuntimeError("rcon down")
            if cmd.startswith("humanai kestrel affinity "):
                return "KESTREL_AFFINITY player=P01 value=0"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=True, message_lang="en", rcon=rc)
        try:
            await mem.set_kv("worker_unlocked:kestrel:p01", True)
            with patch.object(d.guardrails, "take_item", new=AsyncMock(return_value=True)) as mock_take:
                await d._handle_kestrel_chat("P01", "@kestrel scout stronghold")
                mock_take.assert_not_awaited()
                self.assertFalse(any(c.startswith("humanai kestrel dispatch ") for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_hire_kestrel_gates_flag_and_traitor(self) -> None:
        d_off, mem_off, _ = await _make_h4_director(self.tmp_dir / "off", worker_kestrel=False)
        try:
            ok, _ = await d_off._hire_kestrel("P01", via_aldric=True)
            self.assertFalse(ok)
        finally:
            await mem_off.close()

        d_on, mem_on, _ = await _make_h4_director(self.tmp_dir / "on", worker_kestrel=True)
        try:
            await mem_on.adjust_reputation("P01", -25, "valoria_guild")
            ok, _ = await d_on._hire_kestrel("P01", via_aldric=True)
            self.assertFalse(ok)
        finally:
            await mem_on.close()

    async def test_god_locate_allows_biome_when_kestrel_on(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=True, rcon=rc)
        try:
            res_bio = await d.guardrails.execute_god_tool(
                "P01", "locate_hint", {"kind": "biome", "target": "minecraft:cherry_grove"}
            )
            self.assertNotIn("kestrel", res_bio.note.lower())
        finally:
            await mem.close()

    async def test_old_jar_unknown_kestrel_cmd_swallowed(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith(("humanai kestrel ", "humanai dorin ", "humanai odette ", "humanai worker ", "humanai mira ", "humanai tomas ")):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h4_director(self.tmp_dir, worker_kestrel=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai kestrel flag true" in c for c in rc.log))
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
