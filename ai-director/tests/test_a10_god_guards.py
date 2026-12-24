"""A10 tests: God P5 player privacy (no coords, rounded 100m), Tether End re-check on accept, in-combat blessing blocks, no 'oh god' trigger."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.fallback_engine import FallbackContext, fallback_decide
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestA10GodGuards(unittest.IsolatedAsyncioTestCase):
    async def test_other_player_coords_never_in_prompt_or_guide_trail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pos = {"P01": (10.0, 70.0, 10.0), "P02": (347.0, 64.0, -219.0)}
            rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"], positions=pos))
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                prompt_text, snap = await director._build_live_world_snapshot("P01", include_god_cds=True)
                self.assertNotIn("347", prompt_text)
                self.assertNotIn("-219", prompt_text)

                res = await director.guardrails.execute_god_tool("P01", "guide_trail", {"target": "P02"}, live_world=snap)
                self.assertTrue(res.executed)
                self.assertNotIn("347", res.note)
                self.assertNotIn("-219", res.note)
                self.assertIn("400m", res.note)
                self.assertFalse(any(c.startswith("humanai godtrail ") for c in rcon.log))

                fb = fallback_decide(FallbackContext(npc_id="god_aetherion", player="P01", message="where is everyone?", live_world=snap), "Peace.")
                self.assertNotIn("347", fb.speech)
                self.assertNotIn("-219", fb.speech)
            finally:
                await mem.close()

    async def test_tether_rejects_if_target_entered_end_before_accept_without_taking_items(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 10, "minecraft:ender_pearl": 4}}
            dims = {"P01": "minecraft:overworld", "P02": "minecraft:overworld"}
            rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"], dimensions=dims, inventories=inv))
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                _, snap = await director._build_live_world_snapshot("P01")
                req_res = await director.guardrails.execute_god_tool("P01", "astral_tether", {"target": "P02"}, live_world=snap)
                self.assertTrue(req_res.executed)
                # P02 jumps into The End before typing 'accept'!
                dims["P02"] = "minecraft:the_end"
                ok, note = await director.guardrails.complete_pending_tether("P02")
                self.assertFalse(ok)
                self.assertIn("End", note)
                self.assertEqual(inv["P01"]["minecraft:emerald"], 10)
                self.assertEqual(inv["P01"]["minecraft:ender_pearl"], 4)
            finally:
                await mem.close()

    async def test_combat_blocks_heal_buff_ward_and_oh_god_does_not_summon(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies()
            replies["humanai combatcheck "] = "COMBAT true 3"
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                self.assertNotIn("oh god", director.god_cfg["summon_triggers"])
                for tool, args in (
                    ("heal_and_feed", {}),
                    ("buff_minor", {"effect": "speed", "duration": 60}),
                    ("clear_hostile_nearby", {}),
                ):
                    res = await director.guardrails.execute_god_tool("P01", tool, args)
                    self.assertFalse(res.executed, f"{tool} should be blocked in combat!")
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
