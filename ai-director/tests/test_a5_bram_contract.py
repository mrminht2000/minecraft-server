"""A5 tests: Bram contract expiration/extension, KV soft-reload adoption, BRAM_MOVE_ENABLED gate, and arg sanitization."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from src.llm_brain import NpcDecision
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestA5BramContract(unittest.IsolatedAsyncioTestCase):
    async def test_expired_idle_builder_released_and_active_working_extended(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies(players=["P01", "P02", "Bram"])
            replies["humanai builder status Bram"] = "WORKING 50/100"
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                ok, _ = await director._hire_builder("P01", "journeyman")
                self.assertTrue(ok)
                # Force expiry while WORKING -> must extend +300s, NOT cancel!
                now = time.time()
                director.active_builders["p01"]["expires_at"] = now - 5.0
                await director._tick_builder_contracts(now)
                self.assertIn("p01", director.active_builders)
                self.assertGreater(director.active_builders["p01"]["expires_at"], now + 200.0)

                # Now switch status to IDLE & expire -> must release Bram so P02 can hire!
                rcon.replies["humanai builder status Bram"] = "IDLE"
                director.active_builders["p01"]["expires_at"] = now - 5.0
                await director._tick_builder_contracts(now)
                self.assertNotIn("p01", director.active_builders)
                ok2, _ = await director._hire_builder("P02", "apprentice")
                self.assertTrue(ok2)
                self.assertIn("p02", director.active_builders)
            finally:
                await mem.close()

    async def test_soft_reload_restores_bram_and_companion_without_putting_bram_in_roaming(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies(players=["P01", "Bram", "Sera"])
            rcon = FakeRcon(replies=replies)
            director1, mem1, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                await director1._hire_builder("P01", "grandmaster")
                ok_c, _ = await director1._hire_companion("P01", "sera")
                self.assertTrue(ok_c)
            finally:
                await mem1.close()

            # Simulate fresh ai-director restart while P01, Bram & Sera are still online!
            director2, mem2, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                await director2.startup_cleanup()
                self.assertIn("p01", director2.active_builders)
                self.assertNotIn("bram", director2.active_roaming)
                self.assertIn("sera", director2.active_roaming)
                self.assertTrue(director2.active_roaming["sera"].is_companion)
                self.assertEqual(director2.active_roaming["sera"].owner_player, "P01")
            finally:
                await mem2.close()

    async def test_move_disabled_by_default_and_injection_rotation_sanitized(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rcon = FakeRcon()
            dec_move = NpcDecision("Moving!", "friendly", "start_move", {"here": True}, 0, "")
            brain = FakeBrain(decision=dec_move)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon, brain=brain)
            try:
                await director._hire_builder("P01", "journeyman")
                rcon.log.clear()
                await director._handle_builder_chat("P01", "move my house here")
                self.assertFalse(any("builder start" in c or "builder estimate" in c for c in rcon.log))

                # Injection attempt in rotation & blueprint
                brain.decision = NpcDecision(
                    "Checking!", "friendly", "estimate_cost",
                    {"mode": "evil\nop x", "blueprint": "cabin;op x", "rotation": "north\nop x"}, 0, "",
                )
                rcon.log.clear()
                await director._handle_builder_chat("P01", "estimate cabin")
                est_cmds = [c for c in rcon.log if c.startswith("humanai builder estimate ")]
                self.assertEqual(len(est_cmds), 1)
                self.assertEqual(est_cmds[0], "humanai builder estimate P01 blueprint cabinop_x north")
                self.assertNotIn("\n", est_cmds[0])
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
