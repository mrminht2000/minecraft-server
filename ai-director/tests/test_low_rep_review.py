"""RED->GREEN regression tests for all 7 low-rep dialogue review findings."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.fallback_engine import FallbackContext, fallback_decide
from src.llm_brain import NpcDecision
from src.world_director import ActiveRoamingNpc
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


ALL_MERCHANTS = (
    "barnaby", "orin", "lyra", "aldric", "vesper",
    "cedric", "eldrin", "thorne", "freya", "xylar", "valen",
)


class TestLowRepReviewFixes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_bug1_all_11_npcs_prompt_override_and_full_quest_loop(self) -> None:
        """All 11 merchants at -25 send prompt containing offer_quest & complete_quest override,
        Orin & Lyra normal personas also list both, and a prompt-constrained LLM completes the loop.
        """
        inv = {
            "P01": {
                "minecraft:emerald": 50,
                "minecraft:white_wool": 64, "minecraft:leather": 64,
                "minecraft:iron_ingot": 64, "minecraft:redstone": 64,
                "minecraft:amethyst_shard": 64, "minecraft:paper": 64,
                "minecraft:ink_sac": 64, "minecraft:quartz": 64,
                "minecraft:netherrack": 64, "minecraft:magma_cream": 64,
                "minecraft:cobblestone": 64, "minecraft:clay_ball": 64,
                "minecraft:lapis_lazuli": 64, "minecraft:arrow": 64,
                "minecraft:wheat": 64, "minecraft:apple": 64,
                "minecraft:end_stone": 64, "minecraft:chorus_fruit": 64,
            }
        }
        rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
        captured_prompts: list[tuple[str, str]] = []

        def constrained_llm(**kw):
            sp = kw["system_prompt"]
            uc = kw["user_context"]
            captured_prompts.append((sp, uc))
            # Strict LLM: only allowed to call tool names present in system_prompt!
            if "offer_quest" in sp and "complete_quest" in sp:
                if "Active quest:" in uc or "Current task:" in uc or "progress" in uc.lower():
                    return NpcDecision("Turning it in.", "warning", "complete_quest", {}, 0, "")
                return NpcDecision("Take this task.", "warning", "offer_quest", {}, 0, "")
            return NpcDecision("Cannot help.", "warning", "none", {}, 0, "")

        brain = FakeBrain(decision=constrained_llm)
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            # Orin and Lyra must have offer_quest & complete_quest even in normal persona prompt
            for nid in ("orin", "lyra"):
                self.assertIn("offer_quest", director.role_cfgs[nid]["system_prompt"])
                self.assertIn("complete_quest", director.role_cfgs[nid]["system_prompt"])

            for npc_id in ALL_MERCHANTS:
                with self.subTest(npc_id=npc_id):
                    # Reset rep to -25 and clear quests before each merchant
                    cur_rep = await mem.get_reputation("P01", "valoria_guild")
                    await mem.adjust_reputation("P01", -25 - cur_rep, faction="valoria_guild")
                    captured_prompts.clear()

                    # Step 1: Offer quest
                    await director._talk_to_role_npc("P01", npc_id, "give me a task")
                    sp1, _uc1 = captured_prompts[-1]
                    self.assertIn("OVERRIDE", sp1.upper(), f"{npc_id} missing override block")
                    self.assertIn("offer_quest", sp1)
                    self.assertIn("complete_quest", sp1)
                    if npc_id == "orin":
                        self.assertIn("start_ascension_trial", sp1)
                    qs = await mem.get_active_quests("P01", npc_id=npc_id)
                    self.assertEqual(len(qs), 1, f"{npc_id} did not assign quest")
                    if qs[0]["quest_type"] == "slay_bandit":
                        await mem.advance_bandit_quests("P01", "garrett")

                    # Step 2: Turn in quest — prompt must contain active quest & progress
                    await director._talk_to_role_npc("P01", npc_id, "done with task")
                    _sp2, uc2 = captured_prompts[-1]
                    self.assertIn(qs[0]["summary"], uc2)
                    self.assertIn("0/" if qs[0]["quest_type"] == "deliver_item" else "1/1", uc2)
                    self.assertEqual(len(await mem.get_active_quests("P01", npc_id=npc_id)), 0)
        finally:
            await mem.close()

    async def test_bug2_extract_low_rep_reasons_strict_event_type_and_exact_actor(self) -> None:
        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            # Real crime by Minh (older than 6 newest server events!)
            await mem.log_world_event("guild_assault", "Minh assaulted Freya (-20 Reputation)!", "Minh")
            # Crime by MinhPro (must NOT match Minh!)
            await mem.log_world_event("guild_assault", "MinhPro assaulted Orin (-20 Reputation)!", "MinhPro")
            # Non-crime events involving Minh (push Minh's real crime past LIMIT 6!)
            await mem.log_world_event("player_death", "Minh was slain by Garrett", "Minh")
            await mem.log_world_event("nemesis_vanquished", "Minh slew Nemesis Kaelen!", "Minh")
            await mem.log_world_event("player_death", "Minh was killed by Zombie", "Minh")
            await mem.log_world_event("bandit_defeated", "Minh vanquished Riven", "Minh")
            await mem.log_world_event("player_join", "Other1 joined", "Other1")
            await mem.log_world_event("player_join", "Other2 joined", "Other2")
            await mem.log_world_event("player_join", "Other3 joined", "Other3")

            # Verify get_events_for_actor exists and finds Minh's real crime, ignoring MinhPro & non-crimes
            ev_minh = await mem.get_events_for_actor("Minh", ("guild_assault", "ally_attacked", "innocent_slain"), limit=5)
            self.assertEqual(len(ev_minh), 1)
            self.assertIn("Freya", ev_minh[0]["summary"])

            # Verify _extract_low_rep_reasons rejects MinhPro, bandit/zombie deaths, nemesis, and free-text memories
            bad_events = [
                {"event_type": "guild_assault", "actor": "MinhPro", "summary": "MinhPro assaulted Orin"},
                {"event_type": "player_death", "actor": "Minh", "summary": "Minh was killed by Zombie"},
                {"event_type": "nemesis_vanquished", "actor": "Minh", "summary": "Minh slew Nemesis Kaelen"},
                {"event_type": "npc_killed", "actor": "Minh", "summary": "Minh killed random bandit"},
            ]
            bad_memories = ["Minh betrayed me in a rumor"]
            self.assertEqual(director._extract_low_rep_reasons("Minh", bad_events, bad_memories), [])
            # Innocent_slain with exact actor IS included
            good = [{"event_type": "innocent_slain", "actor": "Minh", "summary": "Minh slew Rowan"}]
            self.assertEqual(director._extract_low_rep_reasons("Minh", good, bad_memories), ["Minh slew Rowan"])
        finally:
            await mem.close()

    async def test_bug3_offline_intents_and_whole_word_quest_guard(self) -> None:
        # Must NOT match "quest" inside "question" or "request"
        for benign in ("I have a question for you", "a simple request please"):
            dec = fallback_decide(FallbackContext(npc_id="orin", player="P01", message=benign, reputation=-25), "")
            self.assertEqual(dec.tool, "none", f"False quest trigger for {benign!r}")

        # Must offer quest on ALL requested phrases (accented & unaccented)
        ask_phrases = (
            "nhận việc", "nhan viec",
            "xin việc", "xin viec",
            "làm việc", "lam viec",
            "gỡ án", "go an",
            "chuộc tội", "chuoc toi",
            "sửa sai", "sua sai",
            "làm sao tăng danh vọng", "lam sao tang danh vong",
            "chore", "what do I need to do",
            "task", "errand", "work",
        )
        for phrase in ask_phrases:
            dec = fallback_decide(FallbackContext(npc_id="orin", player="P01", message=phrase, reputation=-25), "")
            self.assertEqual(dec.tool, "offer_quest", f"Expected offer_quest for {phrase!r}, got {dec.tool}")

    async def test_bug4_blocked_tool_replaces_speech_and_wipes_memory_note(self) -> None:
        rcon = FakeRcon(replies=default_rcon_replies(inventories={"P01": {"minecraft:emerald": 64}}))
        brain = FakeBrain(
            decision=NpcDecision(
                "Sold! Enjoy your saddle!", "friendly", "execute_trade",
                {"trade_id": "saddle"}, 1, "Sold a saddle to P01", ["trade", "sold"],
            )
        )
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            await director._talk_to_role_npc("P01", "barnaby", "sell me a saddle")
            says = " ".join(c for c in rcon.log if "tellraw " in c)
            self.assertNotIn("Sold!", says)
            mems = await mem.recall_memories("barnaby", "P01", query_text="sold saddle", limit=10)
            self.assertFalse(any("sold" in m.lower() for m in mems), f"Memory wrongly recorded blocked trade: {mems}")
        finally:
            await mem.close()

    async def test_bug5_specific_bilingual_failure_reasons_via_pick_variant(self) -> None:
        inv = {"P01": {"minecraft:emerald": 10, "minecraft:iron_ingot": 2}}
        rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
        brain = FakeBrain(decision=NpcDecision("Checking.", "warning", "complete_quest", {}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            # 1) Missing items (VI) — check NPC bubble line specifically AND variant rotation!
            await mem.create_quest("P01", "orin", "Orin", "deliver_item", "minecraft:iron_ingot", 8, 0, "Deliver 8 Iron Ingots")
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "orin", "tôi xong rồi")
            npc_vi_1 = [c for c in rcon.log if "execute at " in c and "tellraw " in c][-1]
            self.assertIn("6", npc_vi_1)
            self.assertIn("iron ingot", npc_vi_1.lower())
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "orin", "tôi xong rồi")
            npc_vi_2 = [c for c in rcon.log if "execute at " in c and "tellraw " in c][-1]
            self.assertNotEqual(npc_vi_1, npc_vi_2, "Failure speech must rotate via _pick_variant")
            await mem.complete_quest((await mem.get_active_quests("P01", npc_id="orin"))[0]["id"])

            # 2) Bandit not slain (EN)
            await mem.create_quest("P01", "orin", "Orin", "slay_bandit", "any", 1, 0, "Slay 1 brigand")
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "orin", "I finished")
            npc_en = [c for c in rcon.log if "execute at " in c and "tellraw " in c][-1]
            self.assertTrue("bandit" in npc_en.lower() or "brigand" in npc_en.lower(), npc_en)
            await mem.complete_quest((await mem.get_active_quests("P01", npc_id="orin"))[0]["id"])

            # 3) Max 2 active quests (VI) — check NPC bubble AND Vietnamese system notice
            await mem.create_quest("P01", "cedric", "Cedric", "deliver_item", "minecraft:cobblestone", 32, 0, "Deliver 32 Cobble")
            await mem.create_quest("P01", "freya", "Freya", "deliver_item", "minecraft:wheat", 16, 0, "Deliver 16 Wheat")
            brain.decision = NpcDecision("Ok.", "warning", "offer_quest", {}, 0, "")
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "orin", "cho tôi việc đi")
            npc_cap = [c for c in rcon.log if "execute at " in c and "tellraw " in c][-1]
            sys_cap = [c for c in rcon.log if c.startswith("tellraw P01 ") and "Danh vọng" not in c][-1]
            self.assertIn("2", npc_cap)
            self.assertIn("2 nhiệm vụ", sys_cap)

            # 4) Daily cap 3/day/NPC (VI)
            for _ in range(3):
                await mem.set_cooldown("quest_daily:barnaby:p01", 0)
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "barnaby", "xin việc đi")
            npc_day = [c for c in rcon.log if "execute at " in c and "tellraw " in c][-1]
            sys_day = [c for c in rcon.log if c.startswith("tellraw P01 ") and "Danh vọng" not in c][-1]
            self.assertIn("3", npc_day)
            self.assertIn("3 nhiệm vụ", sys_day)
        finally:
            await mem.close()

    async def test_bug6_redemption_hint_recomputed_after_tool_runs(self) -> None:
        rcon = FakeRcon(replies=default_rcon_replies(inventories={"P01": {"minecraft:emerald": 10}}))
        brain = FakeBrain(decision=NpcDecision("Take it.", "warning", "offer_quest", {}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            await mem.adjust_reputation("P01", -30, faction="valoria_guild")
            await director._talk_to_role_npc("P01", "orin", "give me a task")
            # Hint must reflect active quest (missing / finish / slay), NOT "take a redemption task"
            hints = [c for c in rcon.log if "Guild Rep: -30" in c]
            self.assertTrue(hints, f"Expected hint notice in {rcon.log}")
            self.assertNotIn("take a redemption task", hints[-1].lower(), hints[-1])
        finally:
            await mem.close()

    async def test_bug7_nagging_not_counted_while_holding_npc_quest(self) -> None:
        brain = FakeBrain(decision=NpcDecision("Work on it.", "warning", "none", {}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            await mem.create_quest("P01", "orin", "Orin", "deliver_item", "minecraft:iron_ingot", 8, 0, "Deliver 8 Iron Ingots")
            for _ in range(5):
                await director._talk_to_role_npc("P01", "orin", "hello")
            self.assertEqual(len(director._low_rep_nag_times.get(("orin", "p01"), [])), 0)
        finally:
            await mem.close()

    async def test_supplemental_valen_start_trial_actually_starts_when_unguarded(self) -> None:
        """Full preconditions so removing `not is_traitor` from `wants_trial` would spawn a real Trial."""
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"], positions={"P01": (0.0, 70.0, 0.0)}))
        brain = FakeBrain(decision=NpcDecision("No.", "warning", "none", {}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            director.player_positions = {"P01": (0.0, 70.0, 0.0, "minecraft:overworld")}
            director.online_players = {"P01"}
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")

            async def fake_spawn_roam(player, cfg, dim, anchor, min_d, max_d, gear, **kw):
                act = ActiveRoamingNpc(
                    npc_id=cfg["id"], mc_name=cfg["mc_name"], display_name=cfg["display_name"],
                    tag=f"mc1_{cfg['id']}", dimension=dim, tier=int(cfg.get("tier", 1)),
                    is_bandit=True, stance="hostile", spawned_at=100.0, last_interaction=100.0,
                    x=anchor[0], y=anchor[1], z=anchor[2],
                )
                director.active_roaming[cfg["id"]] = act
                return act

            with (
                patch.object(director, "get_player_pos", new=AsyncMock(return_value=(0.0, 70.0, 0.0, "minecraft:overworld"))),
                patch.object(director, "_spawn_adaptive_fake_player", side_effect=fake_spawn_roam),
                patch.object(director, "_query_world_difficulty", new=AsyncMock(return_value="normal")),
            ):
                # Sanity check: direct call CAN start a Trial with these preconditions
                await director.start_ascension_trial("P01", requested_tier=1)
                self.assertEqual(len(director.active_trials), 1, "Precondition sanity failed: Trial must be able to start")
                director.active_trials.clear()
                director.active_roaming.clear()

                # Traitor chatting "start trial 1" to Valen MUST be blocked!
                await director._talk_to_role_npc("P01", "valen", "start trial 1")
                await asyncio.sleep(0.08)
                self.assertEqual(len(director.active_trials), 0, "Traitor must not start Trial via Valen keyword")
        finally:
            await mem.close()

    def test_has_any_restored_and_has_word_plural_and_quest_guard(self) -> None:
        # Rep 0 offline: plurals and inflections must keep matching across all NPCs
        normal_cases = [
            ("orin", "any quests?", "offer_quest"),
            ("eldrin", "this item is cursed", "cleanse_curse"),
            ("thorne", "buy arrows", "execute_trade"),
            ("god_aetherion", "find villages nearby", "locate_hint"),
            ("sera", "guarding", "companion_guard"),
            ("garrett", "friends?", "stand_down"),
        ]
        for npc_id, msg, expected_tool in normal_cases:
            with self.subTest(rep=0, npc_id=npc_id, msg=msg):
                with patch("src.fallback_engine.random.random", return_value=0.0):
                    dec = fallback_decide(FallbackContext(npc_id=npc_id, player="P01", message=msg, reputation=0), "")
                self.assertEqual(dec.tool, expected_tool, f"{npc_id} {msg!r} -> {dec.tool!r}")

        # Rep -25, all 11 merchants: plural quest words must still trigger offer_quest
        for npc_id in ALL_MERCHANTS:
            for msg in ("any quests?", "any tasks for me", "got any jobs?", "errands?"):
                with self.subTest(rep=-25, npc_id=npc_id, msg=msg):
                    dec = fallback_decide(FallbackContext(npc_id=npc_id, player="P01", message=msg, reputation=-25), "")
                    self.assertEqual(dec.tool, "offer_quest", f"{npc_id} {msg!r} -> {dec.tool!r}")

        # False-positive guard at BOTH rep 0 and rep -25
        for rep in (0, -25):
            for benign in ("I have a question", "a simple request please"):
                with self.subTest(rep=rep, msg=benign):
                    dec = fallback_decide(FallbackContext(npc_id="orin", player="P01", message=benign, reputation=rep), "")
                    self.assertNotEqual(dec.tool, "offer_quest", f"rep={rep} {benign!r} wrongly triggered offer_quest")


if __name__ == "__main__":
    unittest.main()
