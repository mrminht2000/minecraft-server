"""RED->GREEN unit tests for Phase H1 Mira storage sorter Python integration."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.config import Settings
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h1_director(
    tmp_dir: Path,
    *,
    worker_mira: bool = True,
    worker_mode: str = "rotate",
    extra_pct: int = 50,
    rcon: FakeRcon | None = None,
    brain: FakeBrain | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon, FakeBrain]:
    settings = Settings(
        db_path=tmp_dir / "h1.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_mira=worker_mira,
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


class TestH1MiraIntents(unittest.TestCase):
    def test_bilingual_storage_intents(self) -> None:
        self.assertEqual(detect_worker_chat_intent("rương này để gỗ và đá"), "label_chest")
        self.assertEqual(detect_worker_chat_intent("put redstone and ores in this chest"), "label_chest")
        self.assertEqual(detect_worker_chat_intent("rương này là rương chung"), "mark_drop_chest")
        self.assertEqual(detect_worker_chat_intent("mark this chest as drop chest"), "mark_drop_chest")
        self.assertEqual(detect_worker_chat_intent("đề xuất cách chia kho"), "propose_layout")
        self.assertEqual(detect_worker_chat_intent("suggest a storage layout"), "propose_layout")
        self.assertEqual(detect_worker_chat_intent("đồng ý"), "confirm_yes")
        self.assertEqual(detect_worker_chat_intent("confirm"), "confirm_yes")
        self.assertEqual(detect_worker_chat_intent("thôi hủy"), "confirm_no")


class TestH1MiraDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_traitor_blocked_even_when_flag_on(self) -> None:
        d, mem, rc, _ = await _make_h1_director(self.tmp_dir, worker_mira=True)
        try:
            await mem.adjust_reputation("P01", -30, "valoria_guild")
            ok, _note = await d._hire_mira("P01", via_barnaby=True)
            self.assertFalse(ok)
            self.assertFalse(any("humanai worker create mira" in c for c in rc.log))
            ok2, _ = await d._hire_mira("P01", via_barnaby=False)
            self.assertFalse(ok2)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
