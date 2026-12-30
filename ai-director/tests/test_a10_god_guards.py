"""A10 tests: God P5 player privacy (no coords, rounded 100m), Tether End re-check on accept, in-combat blessing blocks, no 'oh god' trigger."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.fallback_engine import _GOD_TERMS, FallbackContext, fallback_decide
from src.guardrails import SkyVoteState
from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestA10GodGuards(unittest.IsolatedAsyncioTestCase):
    async def test_other_player_coords_never_in_prompt_or_guide_trail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pos = {"P01": (10.0, 70.0, 10.0), "P02": (347.0, 64.0, -219.0)}
            rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"], positions=pos))
            director, mem, _, _ = await make_director(Path(td), rcon=rcon, settings_overrides={"play_together": False})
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


class TestGodWaitsForAnOrder(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        self.brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        self.d, self.mem, _, _ = await make_director(Path(tmp.name), rcon=self.rcon, brain=self.brain)
        self.addAsyncCleanup(self.mem.close)
        self.d.online_players = {"P01", "P02"}

    @staticmethod
    def scripted(text: str) -> tuple[str, str]:
        dec = fallback_decide(FallbackContext(npc_id="god_aetherion", player="P01", message=text, live_world={}), "")
        return dec.tool, dec.speech

    def test_questions_and_refusals_get_terms_and_the_named_order_works(self) -> None:
        for text in (
            "@god what can you offer me?", "@god how do offerings work?", "@god what is absolution?",
            "@god do you recall my name?", "@god how do I set my respawn point?", "@god how is the weather",
            "@god don't recall me", "@god đừng dịch chuyển về nhà", "@god can you recall me?",
            "@god cần bao nhiêu emerald", "@god tôi có thể mua đồ ở đâu", "@god toi muon mua do", "@god where should I go now",
        ):
            self.assertEqual(self.scripted(text)[0], "none", text)
        for text, tool in (
            ("@god can you heal me?", "heal_and_feed"), ("@god cho tôi bánh mì được không?", "grant_blessing"),
            ("@god hồi máu", "heal_and_feed"), ("@god trời mưa quá", "set_weather_clear"), ("@god cho tôi gỗ", "grant_blessing"),
            ("@god where is a village?", "locate_hint"), ("@god đưa tôi về nhà", "astral_recall"),
        ):
            self.assertEqual(self.scripted(text)[0], tool, text)
        for kind, (_, _, order) in _GOD_TERMS.items():
            order = order.replace("{power}", "fire resistance" if kind == "buff_minor" else "bread")
            dec = fallback_decide(FallbackContext(npc_id="god_aetherion", player="P01", message=f"@god {order}", live_world={}), "")
            self.assertEqual(dec.args.get("kind", dec.tool), kind, order)

    async def test_language_model_cannot_charge_for_a_question(self) -> None:
        self.brain.decision = NpcDecision("Away!", "solemn", "astral_recall", {}, 0, "", provider="qwen")
        await self.d._talk_to_god("P01", "@god what does recall cost?")
        self.assertFalse(any(c.startswith(("humanai recall", "clear ")) for c in self.rcon.log))
        self.assertTrue(any("4 Emeralds or 8 Gold" in c for c in self.rcon.log))

    async def test_follow_prints_no_internal_code(self) -> None:
        await self.d._talk_to_god("P01", "@god follow me")
        self.assertEqual(self.d.god_mode, "follow")
        self.assertFalse(any("GOD_MODE" in c for c in self.rcon.log if "tellraw" in c))

    async def test_no_decree_and_none_spent_with_two_tasks(self) -> None:
        for npc in ("cedric", "freya"):
            await self.mem.create_quest("P01", npc, npc, "deliver_item", "minecraft:wheat", 1, 1, npc)
        res = await self.d.guardrails.execute_god_tool("P01", "celestial_decree", {})
        self.assertFalse(res.executed)
        self.assertEqual(await self.mem.get_daily_count("god:decree:p01"), 0)

    async def test_nothing_healed_or_found_spends_no_cooldown(self) -> None:
        guard = self.d.guardrails
        self.assertFalse((await guard.execute_god_tool("P01", "heal_and_feed", {})).executed)
        self.assertTrue((await self.mem.check_cooldown("god:heal:p01"))[0])
        found = self.rcon.replies["data get entity "]
        self.rcon.replies["data get entity "] = lambda c: "P01 has the following entity data: 7.5f" if c.endswith("Health") else found(c)
        self.assertTrue((await guard.execute_god_tool("P01", "heal_and_feed", {})).executed)
        self.assertFalse((await self.mem.check_cooldown("god:heal:p01"))[0])
        village = {"kind": "structure", "target": "village_plains"}
        self.assertFalse((await guard.execute_god_tool("P01", "locate_hint", village)).executed)
        self.assertTrue((await self.mem.check_cooldown("god:locate:p01"))[0])
        self.rcon.replies["execute at P01 run locate"] = "The nearest is at [100, ~, 200] (223 blocks away)"
        self.assertTrue((await guard.execute_god_tool("P01", "locate_hint", village)).executed)
        self.assertFalse((await self.mem.check_cooldown("god:locate:p01"))[0])

    async def test_yes_and_no_reach_the_one_who_asked(self) -> None:
        guard = self.d.guardrails
        guard.pending_tethers["p01"] = ("P02", time.time() - 1.0, "minecraft:overworld")
        self.assertFalse(guard.accepts_tether("P01", "accept"))
        self.assertNotIn("p01", guard.pending_tethers)
        guard.pending_tethers["p01"] = ("P02", time.time() + 30.0, "minecraft:overworld")
        self.assertFalse(guard.accepts_tether("P01", "yes"))
        self.assertTrue(guard.accepts_tether("P01", "Đồng ý"))

        vote = SkyVoteState("set_time_day", "P02", {"p01"}, set(), 2, time.time() + 20, asyncio.Event())
        guard.active_sky_vote = vote
        with patch.object(self.d, "_run_chat_task", new=AsyncMock()) as chat:
            await self.d.handle_log_event(LogEvent("chat", "P01", "khong"))
            self.assertEqual(vote.objectors, {"p01"})
            chat.assert_not_called()
            self.d._pending_hire_offers["p01"] = {"npc_id": "orin"}
            await self.d.handle_log_event(LogEvent("chat", "P01", "no"))
            chat.assert_called_once()
        guard.active_sky_vote = None


if __name__ == "__main__":
    unittest.main()
