"""RED->GREEN unit tests for Phase H2 Tomas farmhand & herd tender Python integration."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.config import Settings
from src.log_watcher import parse_line_event
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h2_director(
    tmp_dir: Path,
    *,
    worker_tomas: bool = True,
    worker_mode: str = "rotate",
    extra_pct: int = 50,
    rcon: FakeRcon | None = None,
    brain: FakeBrain | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon, FakeBrain]:
    settings = Settings(
        db_path=tmp_dir / "h2.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_tomas=worker_tomas,
        worker_mode=worker_mode,
        worker_extra_price_percent=extra_pct,
        worker_max_per_type=2,
        worker_max_online=6,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
    br = brain or FakeBrain()
    d = WorldDirector(settings, rc, mem, br)  # type: ignore[arg-type]
    d.online_players = {"P01", "P02"}
    d.player_positions["P01"] = (10.0, 64.0, 10.0, "minecraft:overworld")
    d.player_positions["P02"] = (12.0, 64.0, 10.0, "minecraft:overworld")
    return d, mem, rc, br


class TestH2TomasIntentsAndEvents(unittest.TestCase):
    def test_bilingual_farm_and_herd_intents(self) -> None:
        self.assertEqual(detect_worker_chat_intent("đừng dùng bone meal nữa"), "bonemeal_off")
        self.assertEqual(detect_worker_chat_intent("don't use bone meal"), "bonemeal_off")
        self.assertEqual(detect_worker_chat_intent("no bone meal"), "bonemeal_off")
        self.assertEqual(detect_worker_chat_intent("dùng bone meal đi"), "bonemeal_on")
        self.assertEqual(detect_worker_chat_intent("use bone meal"), "bonemeal_on")
        self.assertEqual(detect_worker_chat_intent("cho thú ăn đi"), "feeding_on")
        self.assertEqual(detect_worker_chat_intent("feed the animals"), "feeding_on")
        self.assertEqual(detect_worker_chat_intent("ngừng cho thú ăn"), "feeding_off")
        self.assertEqual(detect_worker_chat_intent("stop feeding animals"), "feeding_off")
        self.assertEqual(detect_worker_chat_intent("giới hạn chuồng 12 con"), "set_pen_cap")
        self.assertEqual(detect_worker_chat_intent("cap the pen at 18"), "set_pen_cap")
        self.assertEqual(detect_worker_chat_intent("thêm ruộng này"), "add_field")
        self.assertEqual(detect_worker_chat_intent("add this field"), "add_field")
        self.assertEqual(detect_worker_chat_intent("đồng ý"), "confirm_yes")
        self.assertEqual(detect_worker_chat_intent("thôi hủy"), "confirm_no")

    def test_log_watcher_parses_worker_produce_full(self) -> None:
        ev = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] WORKER_PRODUCE_FULL tomas Alice")
        self.assertIsNotNone(ev)
        self.assertEqual(ev.kind, "worker_produce_full")
        self.assertEqual(ev.player, "Alice")
        self.assertEqual(ev.text, "tomas")


class TestH2TomasDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_traitor_blocked_even_when_flag_on(self) -> None:
        d, mem, rc, _ = await _make_h2_director(self.tmp_dir, worker_tomas=True)
        try:
            await mem.adjust_reputation("P01", -30, "valoria_guild")
            ok, _ = await d._hire_tomas("P01", via_freya=True)
            self.assertFalse(ok)
            self.assertFalse(any("humanai worker create tomas" in c for c in rc.log))
            ok2, _ = await d._hire_tomas("P01", via_freya=False)
            self.assertFalse(ok2)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
