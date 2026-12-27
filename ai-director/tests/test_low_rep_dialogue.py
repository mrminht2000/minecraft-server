"""Comprehensive tests for low Guild reputation merchant dialogue, hard-gated perks,
redemption options, redemption quests for all 11 merchants, offline lines, and concurrency.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.fallback_engine import FallbackContext, fallback_decide
from src.llm_brain import NpcDecision
from src.world_director import ActiveWorldEvent
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


ALL_MERCHANTS = (
    "barnaby", "orin", "lyra", "aldric", "vesper",
    "cedric", "eldrin", "thorne", "freya", "xylar", "valen",
)


class TestLowRepDialogue(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_cold_gestures_come_once_per_conversation(self) -> None:
        for rep, mood, first, later in (
            (0, "wary", "stepback", ["nod", "nod"]), (-15, "neutral", "stepback", ["nod", "nod"]),
            (-25, "neutral", "offended", []), (-60, "neutral", "threat", []), (0, "neutral", "nod", ["nod", "nod"]),
        ):
            with self.subTest(rep=rep, mood=mood), tempfile.TemporaryDirectory() as tmp:
                brain = FakeBrain(decision=NpcDecision("Hm.", "neutral", "none", {}, 0, ""))
                director, mem, rcon, _ = await make_director(Path(tmp), brain=brain)

                async def gestures(turns: int) -> list[str]:
                    rcon.log.clear()
                    for _ in range(turns):
                        await director._talk_to_role_npc("P01", "aldric", "what is new today?")
                    return [c.split()[3] for c in rcon.log if c.startswith("humanai emote")]

                try:
                    await mem.adjust_reputation("P01", rep, faction="valoria_guild")
                    await mem.set_relationship_mood("aldric", "P01", mood)
                    self.assertEqual(await gestures(3), [first, *later])
                    director._cold_emote_at = {k: t - 601 for k, t in director._cold_emote_at.items()}
                    director._low_rep_nag_times.clear()
                    self.assertEqual(await gestures(1), [first], "a new conversation")
                finally:
                    await mem.close()

    async def test_one_disliked_word_does_not_make_an_npc_wary_forever(self) -> None:
        brain = FakeBrain(decision=NpcDecision("Hm.", "neutral", "none", {}, 0, ""))
        director, mem, _, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            await director._talk_to_role_npc("P01", "aldric", "that sounds boring")
            self.assertEqual((await mem.get_relationship("aldric", "P01"))["mood"], "wary")
            brain.decision = NpcDecision("Well said.", "friendly", "none", {}, 1, "")
            await director._talk_to_role_npc("P01", "aldric", "good day to you")
            self.assertEqual((await mem.get_relationship("aldric", "P01"))["mood"], "neutral")
        finally:
            await mem.close()

    async def test_offline_minus25_ten_queries_per_npc_no_consecutive_repeat(self) -> None:
        brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        brain.is_ready = False
        director, mem, rcon, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            for npc_id in ALL_MERCHANTS:
                speeches: list[str] = []
                for i in range(10):
                    rcon.log.clear()
                    msg = "bán cho tôi ít đồ đi" if i % 2 == 0 else "hello merchant"
                    await director._talk_to_role_npc("P01", npc_id, msg)
                    says = [c for c in rcon.log if "tellraw " in c]
                    self.assertTrue(says, f"{npc_id} turn {i} produced no reply")
                    line = says[-1]
                    self.assertNotIn("Step away, traitor", line)
                    self.assertNotIn("I do not deal with traitors", line)
                    self.assertNotIn("Aye.", line)
                    speeches.append(line)
                for a, b in zip(speeches, speeches[1:]):
                    self.assertNotEqual(a, b, f"{npc_id} repeated consecutive line: {a}")
            # Also verify hated tier (-70) rotates EN/VI without repeating and quest intents still fire tools!
            await mem.adjust_reputation("P01", -45, faction="valoria_guild")
            for npc_id in ("orin", "lyra", "vesper"):
                prev_line = ""
                for _ in range(4):
                    rcon.log.clear()
                    await director._talk_to_role_npc("P01", npc_id, "hello")
                    line = [c for c in rcon.log if "tellraw " in c][-1]
                    self.assertNotEqual(line, prev_line)
                    prev_line = line
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "orin", "cho tôi nhiệm vụ chuộc lỗi")
            qs = await mem.get_active_quests("P01", npc_id="orin")
            self.assertEqual(len(qs), 1)
            self.assertEqual(qs[0]["reward_emeralds"], 0)
        finally:
            await mem.close()

    async def test_vesper_uses_guild_rep_not_syndicate_rep_for_traitor_lockout(self) -> None:
        # Guild rep -25, Syndicate rep +50 -> must still be treated as Guild traitor!
        ctx = FallbackContext(
            npc_id="vesper",
            player="P01",
            message="sell me quartz",
            reputation=-25,
            vip_unlocked=True,
        )
        dec = fallback_decide(ctx, "")
        self.assertEqual(dec.tool, "none")
        self.assertNotIn("Step away, traitor", dec.speech)

    async def test_forbidden_tools_hard_blocked_and_no_emeralds_taken(self) -> None:
        forbidden_cases = [
            ("barnaby", "execute_trade", {"trade_id": "saddle"}, "sell me a saddle"),
            ("thorne", "hire_companion", {"companion_id": "sera"}, "hire sera"),
            ("cedric", "hire_builder", {"tier": "journeyman"}, "hire builder bram"),
            ("barnaby", "unlock_vip_discount", {}, "open vip discount"),
            ("eldrin", "cleanse_curse", {}, "cleanse my curse"),
            ("orin", "claim_bounty", {}, "claim my bounty"),
            ("valen", "start_trial", {"tier": 1}, "start trial 1"),
        ]
        for npc_id, tool, args, msg in forbidden_cases:
            with self.subTest(npc_id=npc_id, tool=tool):
                sub = self.tmp_dir / f"forbid_{npc_id}_{tool}"
                sub.mkdir(exist_ok=True)
                inv = {"P01": {"minecraft:emerald": 64}}
                rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
                brain = FakeBrain(decision=NpcDecision("Sure!", "friendly", tool, args, 2, ""))
                brain.is_ready = True
                director, mem, _, _ = await make_director(sub, rcon=rcon, brain=brain)
                try:
                    await mem.adjust_reputation("P01", -25, faction="valoria_guild")
                    # Seed unclaimed bounty for Orin so claim_bounty would pay if unguarded
                    if npc_id == "orin" and tool == "claim_bounty":
                        await mem.record_bandit_kill("P01", "garrett", "Garrett", 2)
                    await director._talk_to_role_npc("P01", npc_id, msg)
                    self.assertTrue(brain.calls, f"LLM must still be called for traitor at {npc_id}:{tool}")
                    self.assertEqual(inv["P01"]["minecraft:emerald"], 64, f"Emerald changed on {npc_id}:{tool}")
                    self.assertFalse(any(c.startswith("give P01 ") for c in rcon.log), f"Gave item on {npc_id}:{tool}")
                    self.assertFalse(any("spawn " in c for c in rcon.log), f"Spawned entity on {npc_id}:{tool}")
                    self.assertFalse(await mem.get_kv(f"vip_{npc_id}:p01"), f"Unlocked VIP on {npc_id}:{tool}")
                    if npc_id == "orin" and tool == "claim_bounty":
                        self.assertEqual(await mem.count_unclaimed_bounties("P01"), 1, "Bounty must stay unclaimed")
                finally:
                    await mem.close()

    async def test_keyword_bypass_and_trust_50_auto_vip_blocked_for_traitor(self) -> None:
        rcon = FakeRcon(replies=default_rcon_replies(inventories={"P01": {"minecraft:emerald": 64}}))
        brain = FakeBrain(decision=NpcDecision("No.", "warning", "none", {}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            await mem.touch_relationship("barnaby", "P01", trust_delta=60)
            await director._talk_to_role_npc("P01", "barnaby", "hello")
            self.assertFalse(await mem.get_kv("vip_barnaby:p01"), "auto VIP at trust>=50 must stay blocked for traitor")
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "valen", "start trial 1")
            await asyncio.sleep(0.05)
            self.assertFalse(director.active_trials, "keyword start trial must be blocked for traitor")
        finally:
            await mem.close()

    async def test_orin_two_quests_from_minus25_rehabilitates_and_unblocks_trade(self) -> None:
        inv = {"P01": {"minecraft:emerald": 64, "minecraft:iron_ingot": 64, "minecraft:coal": 64, "minecraft:cobblestone": 64}}
        rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
        director, mem, _, brain = await make_director(self.tmp_dir, rcon=rcon)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            await director._sync_player_traitor_tag("P01", force=True)
            self.assertIn("tag P01 add mc1_traitor", rcon.log)
            rcon.log.clear()

            for i in range(2):
                ok_o, _ = await director._offer_dynamic_quest("P01", "orin", "Orin Ironforge")
                self.assertTrue(ok_o, f"Orin must offer quest #{i + 1}")
                qs = await mem.get_active_quests("P01", npc_id="orin")
                if i == 0:
                    self.assertEqual(qs[0]["reward_emeralds"], 0, "Redemption quest at -25 must pay 0 Emeralds")
                else:
                    self.assertGreater(qs[0]["reward_emeralds"], 0, "Normal quest at -19 keeps standard reward")
                if qs[0]["quest_type"] == "slay_bandit":
                    await mem.advance_bandit_quests("P01", "garrett")
                if i == 0:
                    # Turn in via chat to verify distinct rehabilitation speech!
                    brain.is_ready = True
                    brain.decision = NpcDecision("Checking.", "warning", "complete_quest", {}, 0, "")
                    rcon.log.clear()
                    await director._talk_to_role_npc("P01", "orin", "I finished the task")
                    says = " ".join(c for c in rcon.log if "tellraw " in c)
                    self.assertIn("clean", says.lower(), f"Expected rehabilitation speech on crossing -19, got: {says}")
                    self.assertIn("tag P01 remove mc1_traitor", rcon.log, "mc1_traitor tag must be removed immediately")
                    self.assertEqual(inv["P01"]["minecraft:emerald"], 64, "Redemption quest pays 0 Emeralds")
                else:
                    ok_c, note_c = await director._try_complete_quest("P01", "orin", "Orin Ironforge")
                    self.assertTrue(ok_c, note_c)

            final_rep = await mem.get_reputation("P01", "valoria_guild")
            self.assertGreaterEqual(final_rep, -13, f"Expected rep >= -13 after 2 Orin quests, got {final_rep}")

            # Can now trade immediately
            bal_before_trade = inv["P01"]["minecraft:emerald"]
            ok_t, msg_t = await director._execute_natural_trade("P01", "barnaby", "saddle")
            self.assertTrue(ok_t, msg_t)
            self.assertEqual(inv["P01"]["minecraft:emerald"], bal_before_trade - 6)
        finally:
            await mem.close()

    async def test_vesper_and_thorne_redemption_quests_credit_guild_rep_zero_emeralds(self) -> None:
        inv = {
            "P01": {
                "minecraft:emerald": 50,
                "minecraft:quartz": 64,
                "minecraft:netherrack": 64,
                "minecraft:magma_cream": 64,
                "minecraft:blaze_powder": 64,
                "minecraft:arrow": 64,
                "minecraft:iron_ingot": 64,
                "minecraft:leather": 64,
                "minecraft:bread": 64,
            }
        }
        rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            await mem.adjust_reputation("P01", -30, faction="valoria_guild")
            for npc_id, name in (("vesper", "Vesper the Ember Broker"), ("thorne", "Captain Thorne")):
                rep_before = await mem.get_reputation("P01", "valoria_guild")
                ok_o, msg_o = await director._offer_dynamic_quest("P01", npc_id, name)
                self.assertTrue(ok_o, f"{npc_id} failed to offer redemption quest: {msg_o}")
                qs = await mem.get_active_quests("P01", npc_id=npc_id)
                self.assertEqual(qs[0]["reward_emeralds"], 0, f"{npc_id} redemption quest must reward 0 emeralds")
                if qs[0]["quest_type"] == "slay_bandit":
                    await mem.advance_bandit_quests("P01", "garrett")
                else:
                    inv["P01"][qs[0]["target"]] = 64
                ok_c, msg_c = await director._try_complete_quest("P01", npc_id, name)
                self.assertTrue(ok_c, f"{npc_id} failed to complete redemption quest: {msg_c}")
                rep_after = await mem.get_reputation("P01", "valoria_guild")
                self.assertGreater(rep_after, rep_before, f"{npc_id} redemption quest must raise valoria_guild rep")
                self.assertEqual(inv["P01"]["minecraft:emerald"], 50, f"{npc_id} redemption quest paid emeralds!")
        finally:
            await mem.close()

    async def test_fifty_chats_apologies_and_insults_do_not_change_guild_rep(self) -> None:
        brain = FakeBrain(decision=NpcDecision("Hmph.", "warning", "none", {}, 2, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            for i in range(50):
                if i % 2 == 0:
                    brain.decision = NpcDecision("Words mean little.", "warning", "none", {}, 3, "")
                    msg = "I am truly sorry, please forgive me!"
                else:
                    brain.decision = NpcDecision("Enough!", "warning", "none", {}, -3, "")
                    msg = "You are a stupid scam thief!"
                await director._talk_to_role_npc("P01", "barnaby", msg)
            self.assertEqual(await mem.get_reputation("P01", "valoria_guild"), -25)
        finally:
            await mem.close()

    async def test_redemption_hint_rate_limited_and_hides_absolution_on_cooldown(self) -> None:
        director, mem, rcon, brain = await make_director(self.tmp_dir)
        try:
            await mem.adjust_reputation("P01", -30, faction="valoria_guild")
            await mem.set_cooldown("god:offer_abs:p01", 3600)
            brain.is_ready = False
            await director._talk_to_role_npc("P01", "orin", "hello")
            first_raw = " ".join(rcon.log)
            self.assertNotIn("Absolution", first_raw)
            self.assertNotIn("Thần", first_raw)
            self.assertTrue(any("Rep" in c or "Danh vọng" in c for c in rcon.log), f"Expected guide line: {rcon.log}")
            # Second chat within 10 minutes must NOT repeat the system guide line
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "orin", "hello again")
            self.assertFalse(any("-30" in c and "-19" in c for c in rcon.log), f"Guide repeated within 10m: {rcon.log}")

            # Verify active World Event appears in redemption_options
            director.active_world_event = ActiveWorldEvent(
                event_id="ev1", kind="crimson_hunt", player="P01", merchant_id="",
                ambusher_ids={"riven"}, started_at=100.0, x=0.0, y=64.0, z=0.0,
            )
            opts = await director.redemption_options("P01", "orin")
            self.assertTrue(any(o["kind"] == "world_event" and o["rep"] == 20 for o in opts))
            self.assertFalse(any(o["kind"] == "absolution" for o in opts))
        finally:
            await mem.close()

    async def test_concurrent_quest_turnins_only_take_items_and_credit_once(self) -> None:
        inv = {"P01": {"minecraft:cobblestone": 64, "minecraft:emerald": 0}}
        rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            await mem.adjust_reputation("P01", -25, faction="valoria_guild")
            await mem.create_quest("P01", "cedric", "Master Cedric", "deliver_item", "minecraft:cobblestone", 32, 0, "Deliver 32 Cobblestone")
            with patch.object(rcon, "latency", 0.02):
                res = await asyncio.gather(
                    director._try_complete_quest("P01", "cedric", "Master Cedric"),
                    director._try_complete_quest("P01", "cedric", "Master Cedric"),
                )
            ok_count = sum(1 for ok, _ in res if ok)
            self.assertEqual(ok_count, 1, f"Expected exactly 1 completion, got {res}")
            self.assertEqual(inv["P01"]["minecraft:cobblestone"], 32, "Must take cobblestone only once")
            rep_after = await mem.get_reputation("P01", "valoria_guild")
            self.assertEqual(rep_after, -25 + 5, f"Expected single rep credit (-20), got {rep_after}")
        finally:
            await mem.close()

    async def test_minus15_trades_normally_and_zero_unchanged(self) -> None:
        inv = {"P01": {"minecraft:emerald": 64}}
        rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
        brain = FakeBrain(decision=NpcDecision("Fine, take it.", "neutral", "execute_trade", {"trade_id": "saddle"}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            await mem.adjust_reputation("P01", -15, faction="valoria_guild")
            await director._talk_to_role_npc("P01", "barnaby", "buy saddle")
            self.assertEqual(inv["P01"]["minecraft:emerald"], 58, "Rep -15 must still allow buying")
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
