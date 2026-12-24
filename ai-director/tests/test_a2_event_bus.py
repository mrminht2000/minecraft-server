"""A2 tests: non-blocking chat dispatch, per-event error isolation, partial-line buffering, safe_int & locks."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from src.guardrails import safe_int
from src.log_watcher import LogEvent, MinecraftLogWatcher
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestA2EventBus(unittest.IsolatedAsyncioTestCase):
    async def test_killed_event_not_blocked_by_5_concurrent_god_chats(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            players = [f"P0{i}" for i in range(1, 6)]
            rcon = FakeRcon(latency=0.0, replies=default_rcon_replies(players=players))
            brain = FakeBrain(delay=1.5)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon, brain=brain)
            try:
                director.online_players.update(players)
                # Dispatch 5 simultaneous @god chats
                for p in players:
                    await director.handle_log_event(LogEvent("chat", p, "@god what time is it?"))

                # Immediately send a KILLED event — must start & finish well under 0.5s!
                t0 = time.monotonic()
                await director.handle_log_event(LogEvent("npc_killed", "P01", "Garrett|FULL"))
                elapsed = time.monotonic() - t0
                self.assertLess(elapsed, 0.5)

                # Wait for all chat tasks to finish and assert Aetherion spawned ONLY ONCE!
                if director._chat_tasks:
                    await asyncio.gather(*list(director._chat_tasks))
                spawns = [c for c in rcon.log if c.startswith("player Aetherion spawn")]
                self.assertEqual(len(spawns), 1)
            finally:
                await mem.close()

    async def test_handler_exception_does_not_drop_subsequent_events(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "latest.log"
            log_file.write_text("", encoding="utf-8")
            seen: list[str] = []

            async def on_event(ev: LogEvent) -> None:
                seen.append(ev.text)
                if ev.text == "boom":
                    raise RuntimeError("simulated handler error")

            watcher = MinecraftLogWatcher(log_file, on_event)
            task = asyncio.create_task(watcher.run())
            await asyncio.sleep(0.1)
            try:
                with log_file.open("a", encoding="utf-8") as fh:
                    fh.write("[12:00:00] [Server thread/INFO]: <P01> boom\n")
                    fh.write("[12:00:01] [Server thread/INFO]: <P01> second\n")
                    fh.write("[12:00:02] [Server thread/INFO]: <P01> third\n")
                    fh.flush()
                await asyncio.sleep(0.35)
                self.assertEqual(seen, ["boom", "second", "third"])
            finally:
                watcher.stop()
                await task

    async def test_partial_line_split_across_writes_processed_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "latest.log"
            log_file.write_text("", encoding="utf-8")
            seen: list[str] = []

            async def on_event(ev: LogEvent) -> None:
                seen.append(ev.text)

            watcher = MinecraftLogWatcher(log_file, on_event)
            task = asyncio.create_task(watcher.run())
            await asyncio.sleep(0.1)
            try:
                with log_file.open("a", encoding="utf-8") as fh:
                    fh.write("[12:00:00] [Server thread/INFO]: <P01> hel")
                    fh.flush()
                await asyncio.sleep(0.25)
                self.assertEqual(seen, [])
                with log_file.open("a", encoding="utf-8") as fh:
                    fh.write("lo world\n")
                    fh.flush()
                await asyncio.sleep(0.25)
                self.assertEqual(seen, ["hello world"])
            finally:
                watcher.stop()
                await task

    async def test_safe_int_and_guardrails_non_numeric_count(self) -> None:
        self.assertEqual(safe_int("vài", 8), 8)
        self.assertEqual(safe_int("3 apples", 1), 3)
        self.assertEqual(safe_int(None, 5), 5)
        self.assertEqual(safe_int(True, 5), 5)
        with tempfile.TemporaryDirectory() as td:
            director, mem, _, _ = await make_director(Path(td))
            try:
                res = await director.guardrails.execute_god_tool(
                    "P01", "grant_blessing", {"item": "bread", "count": "vài"}
                )
                self.assertTrue(res.executed)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
