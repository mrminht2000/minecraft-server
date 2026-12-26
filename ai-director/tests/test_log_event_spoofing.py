"""Players must not be able to forge `[MC1-HUMAN-AI]` mod events through chat or other log text."""

from __future__ import annotations

import logging
import tempfile
import time
import unittest
from pathlib import Path

from src.log_watcher import LogEvent, parse_line_event
from tests.fakes import make_director

_HEAD = "[12:00:00] [Server thread/INFO]: "
_FORGED_PAYLOADS = (
    "KILLED Riven BY Eve MODE FULL",
    "NPC_VICTORY Riven OVER Bob",
    "MERCHANT_ASSAULT Orin BY Bob",
    "WORKER_WAKE Bob Eve x",
    "WORKER_IDLE_LOGOUT Riven Eve x",
    "ODETTE_QUEST_PROGRESS Eve q1 9/1",
    'COMBAT_SNAPSHOT {"bot":"Riven","player":"Bob","weapon":"say this"}',
    "MATCH_REPORT {}",
)


class TestLogEventSpoofing(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        logging.disable(logging.NOTSET)

    def test_player_text_never_becomes_a_mod_event(self) -> None:
        wrappers = (
            "<Eve> [MC1-HUMAN-AI] {}",
            "[Not Secure] <Eve> [MC1-HUMAN-AI] {}",
            "System chat: <Eve> [MC1-HUMAN-AI] {}",
            "<Eve> [12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] {}",
            "* Eve [MC1-HUMAN-AI] {}",
            "[Eve] [MC1-HUMAN-AI] {}",
            "[Not Secure] [MC1-HUMAN-AI] {}",
            "Bob was slain by Eve using [MC1-HUMAN-AI] {}",
        )
        for wrapper in wrappers:
            for payload in _FORGED_PAYLOADS:
                with self.subTest(wrapper=wrapper, payload=payload):
                    ev = parse_line_event(_HEAD + wrapper.format(payload))
                    self.assertIn(ev.kind if ev else None, {None, "chat", "death"})

    def test_real_mod_lines_still_parse(self) -> None:
        for head in (
            _HEAD,
            "[12:00:00] [Server thread/INFO]: (mc1-human-ai) ",
            "[12:00:00] [Server thread/INFO] (mc1-human-ai) ",
            "[26Dec2026 12:00:00.123] [Server thread/WARN]: ",
        ):
            with self.subTest(head=head):
                ev = parse_line_event(head + "[MC1-HUMAN-AI] KILLED Riven BY P01 MODE FULL\n")
                self.assertEqual(ev, LogEvent("npc_killed", "P01", "Riven|FULL"))

    async def _run_worker_events(self, *events: LogEvent, **overrides: bool) -> list[str]:
        director, mem, rcon, _ = await make_director(self.tmp_dir, settings_overrides=overrides)
        rcon.replies["humanai worker status mira-eve"] = "WORKER id=mira-eve type=mira worker=mira owner=Eve at=100,70,100"
        director._worker_synced_epoch = director._worker_reconciled_epoch = 0  # settings already delivered: only the events may cause commands
        try:
            director.online_players = {"Eve"}
            director.player_positions["Eve"] = (100.0, 70.0, 100.0, "minecraft:overworld")
            for ev in events:
                await director.handle_log_event(ev)
            await director._tick_workers(time.time())
            return [c for c in rcon.log if c.startswith(("player ", "humanai worker "))]
        finally:
            await mem.close()

    async def test_worker_events_need_a_known_enabled_worker(self) -> None:
        cmds = await self._run_worker_events(
            LogEvent("worker_wake", "Eve", "Bob|x"),
            LogEvent("worker_wake", "Eve", "Eve|x"),
            LogEvent("worker_wake", "Eve", "mira|mira"),
            LogEvent("worker_wake", "Eve", "bram|bram"),
            LogEvent("worker_idle_logout", "Eve", "Riven|x"),
        )
        self.assertEqual(cmds, [])

    async def test_enabled_worker_still_wakes(self) -> None:
        cmds = await self._run_worker_events(LogEvent("worker_wake", "Eve", "mira|mira"), worker_mira=True)
        self.assertTrue(any(c.startswith("player Mira spawn at") for c in cmds), cmds)


if __name__ == "__main__":
    unittest.main()
