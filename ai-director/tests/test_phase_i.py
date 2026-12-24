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


if __name__ == "__main__":
    unittest.main()
