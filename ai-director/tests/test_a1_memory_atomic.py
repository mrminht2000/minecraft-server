"""A1 tests: atomic read-modify-write serialization in MemoryStore."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from src.memory_store import MemoryStore


class TestA1MemoryAtomic(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_reputation_updates_exact(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mem = MemoryStore(Path(td) / "mem.db")
            await mem.init()
            try:
                await asyncio.gather(*(mem.adjust_reputation("P01", 5) for _ in range(10)))
                rep = await mem.get_reputation("P01")
                self.assertEqual(rep, 50)
            finally:
                await mem.close()

    async def test_concurrent_divine_favor_no_deadlock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mem = MemoryStore(Path(td) / "mem.db")
            await mem.init()
            try:
                await asyncio.wait_for(
                    asyncio.gather(*(mem.adjust_divine_favor("P01", 3) for _ in range(10))),
                    timeout=5.0,
                )
                fav = await mem.get_divine_favor("P01")
                self.assertEqual(fav, 30)
            finally:
                await mem.close()

    async def test_concurrent_grudge_and_relationships_exact(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mem = MemoryStore(Path(td) / "mem.db")
            await mem.init()
            try:
                await asyncio.gather(*(mem.adjust_grudge("riven", "P01", 4, "hit") for _ in range(10)))
                rel = await mem.get_relationship("riven", "P01")
                self.assertEqual(rel["grudge_score"], 40)

                await asyncio.gather(*(mem.touch_relationship("cedric", "P01", trust_delta=1) for _ in range(8)))
                rel2 = await mem.get_relationship("cedric", "P01")
                self.assertEqual(rel2["interactions"], 8)
                self.assertEqual(rel2["trust_score"], 8)

                await asyncio.gather(*(mem.set_cooldown("test:daily", 0) for _ in range(5)))
                ok, wait = await mem.check_cooldown("test:daily", daily_limit=5)
                self.assertFalse(ok)
                self.assertEqual(wait, -1)

                await asyncio.gather(*(mem.record_ascension_clear("P01", 1) for _ in range(4)))
                asc = await mem.get_ascension("P01")
                self.assertEqual(asc["total_clears"], 4)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
