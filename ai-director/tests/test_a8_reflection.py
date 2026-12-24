"""A8 tests: non-blocking reflection kickoff with dedup/timeout and job_type-scoped mark_reflection_done."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.memory_store import MemoryStore
from tests.fakes import make_director


class TestA8Reflection(unittest.IsolatedAsyncioTestCase):
    async def test_kick_reflection_is_nonblocking_and_deduplicates_inflight(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, _, brain = await make_director(Path(td))
            brain.is_ready = True
            started = asyncio.Event()
            calls = 0

            async def slow_drain(_mem, _brain):
                nonlocal calls
                calls += 1
                started.set()
                await asyncio.sleep(60.0)

            try:
                with patch("src.world_director.drain_one_reflection", side_effect=slow_drain):
                    t0 = time.monotonic()
                    director._kick_reflection()
                    director._kick_reflection()  # Must be ignored while first is inflight
                    await asyncio.wait_for(started.wait(), timeout=1.0)
                    self.assertLess(time.monotonic() - t0, 0.5)
                    self.assertEqual(calls, 1)
                    if director._reflection_task:
                        director._reflection_task.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await director._reflection_task
            finally:
                await mem.close()

    async def test_mark_reflection_done_preserves_other_job_type(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mem = MemoryStore(Path(td) / "mem.db")
            await mem.init()
            try:
                await mem.enqueue_reflection("riven", "Riven", "P01", {"won": False}, job_type="combat")
                await mem.enqueue_reflection("riven", "Riven", "P01", {"trigger": "dialogue"}, job_type="memory")
                # Fetch memory job id directly and mark it done -> combat job MUST remain pending!
                assert mem._db is not None
                async with mem._db.execute(
                    "SELECT id FROM reflection_queue WHERE job_type = 'memory'"
                ) as cur:
                    row = await cur.fetchone()
                self.assertIsNotNone(row)
                await mem.mark_reflection_done(int(row["id"]))

                async with mem._db.execute(
                    "SELECT job_type, status FROM reflection_queue ORDER BY id ASC"
                ) as cur:
                    rows = [(r["job_type"], r["status"]) for r in await cur.fetchall()]
                self.assertEqual(rows, [("combat", "pending"), ("memory", "done")])
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
