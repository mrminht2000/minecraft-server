"""RED->GREEN unit tests for Phase HO Odette Merchant Broker Python integration."""

from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

import yaml

from src.config import Settings
from src.log_watcher import parse_line_event
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.worker_config import WorkerConfigCatalog
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_ho_director(
    tmp_dir: Path,
    *,
    worker_odette: bool = True,
    message_lang: str = "en",
    rcon: FakeRcon | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon]:
    settings = Settings(
        db_path=tmp_dir / "ho.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_odette=worker_odette,
        message_lang=message_lang,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
    d = WorldDirector(settings, rc, mem, FakeBrain())  # type: ignore[arg-type]
    d.online_players = {"P01", "P02"}
    d.player_positions["P01"] = (10.0, 64.0, 10.0, "minecraft:overworld")
    d.player_positions["P02"] = (12.0, 64.0, 10.0, "minecraft:overworld")
    return d, mem, rc


class TestHoOdetteConfigAndIntents(unittest.TestCase):
    def test_log_watcher_parses_odette_events(self) -> None:
        e1 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_ENCOUNTER P01 fee=30 cap=32 tier=1 x=10 y=64 z=20")
        self.assertIsNotNone(e1)
        self.assertEqual(e1.kind, "odette_encounter")
        self.assertEqual(e1.player, "P01")
        e2 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_TIER_UP P01 tier=3 fee=20 cap=128")
        self.assertIsNotNone(e2)
        self.assertEqual(e2.kind, "odette_tier_up")
        e3 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_PAYBOX_FULL odette P01")
        self.assertIsNotNone(e3)
        self.assertEqual(e3.kind, "odette_paybox_full")
        e4 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_QUEST_PROGRESS P01 odq1 5/5")
        self.assertIsNotNone(e4)
        self.assertEqual(e4.kind, "odette_quest_progress")

    def test_bilingual_broker_intents(self) -> None:
        self.assertEqual(detect_worker_chat_intent("bán lúa mì, chừa 2 stack"), "allow_sell")
        self.assertEqual(detect_worker_chat_intent("sell wheat keep 1 stack"), "allow_sell")
        self.assertEqual(detect_worker_chat_intent("hôm nay có việc gì không"), "daily_quest")
        self.assertEqual(detect_worker_chat_intent("any task today?"), "daily_quest")
        self.assertEqual(detect_worker_chat_intent("đổi việc khác đi"), "reroll_quest")
        self.assertEqual(detect_worker_chat_intent("reroll task"), "reroll_quest")
        self.assertEqual(detect_worker_chat_intent("hôm nay bán bao nhiêu"), "broker_status")
        self.assertEqual(detect_worker_chat_intent("how much sold today"), "broker_status")

    def test_ho5_bad_odette_yaml_warns_and_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "workers.yaml"
            data = yaml.safe_load((PERSONAS_DIR / "workers.yaml").read_text(encoding="utf-8"))
            data["worker_types"]["odette"]["tiers"] = [
                {"min_points": 0, "fee_pct": 95, "daily_cap": 32},
                {"min_points": 0, "fee_pct": 20, "daily_cap": 64},
            ]
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            with self.assertLogs("mc1.workers", level=logging.WARNING) as cm:
                cat = WorkerConfigCatalog(p)
            joined = "\n".join(cm.output)
            self.assertIn("odette", joined.lower())
            tiers = cat.get_odette_tiers()
            self.assertEqual(len(tiers), 5)
            self.assertEqual(tiers[0]["fee_pct"], 30)
            self.assertEqual(tiers[4]["daily_cap"], 0)


class TestHoOdetteDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_ho14_flag_off_syncs_false_ignores_encounter_and_blocks_chat(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=False, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai odette flag false" in c for c in rc.log))

            rc.log.clear()
            await d._handle_odette_encounter("P01", fee=30, cap=32, tier=1, x=10, y=64, z=20)
            self.assertFalse(any("player Odette spawn" in c for c in rc.log))

            await d._handle_odette_chat("P01", "@odette xin chào")
            self.assertFalse(any("humanai worker create odette" in c for c in rc.log))
        finally:
            await mem.close()

    async def test_old_jar_unknown_odette_cmd_swallowed(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith(("humanai odette ", "humanai worker ", "humanai mira ", "humanai tomas ")):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai odette flag true" in c for c in rc.log))
            self.assertTrue(any("humanai odette synccfg " in c for c in rc.log))
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
