import asyncio
import pathlib
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

import yaml

from src.combat_harness import PlayerGearProfile, build_adaptive_loadout
from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from src.loot_and_combat import trigger_merchant_retaliation
from src.world_director import ActiveRoamingNpc, ActiveRoleNpc, ActiveWorldEvent
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestC5PvpHumanizationAndMerchants(unittest.IsolatedAsyncioTestCase):
    def test_golden_apple_does_not_overwrite_morrigan_or_sylas_potions(self):
        base = pathlib.Path(__file__).resolve().parents[1] / "personas"
        roaming = yaml.safe_load((base / "roaming_npcs.yaml").read_text(encoding="utf-8"))["npcs"]
        by_id = {n["id"]: n for n in roaming}
        gear = PlayerGearProfile(3, False, True, False, True, True, False, 2, 2)

        for nid in ("morrigan", "sylas"):
            cfg = by_id[nid]
            orig_hotbar = cfg.get("hotbar") or {}
            _eq, hotbar, _stats = build_adaptive_loadout(
                cfg,
                gear,
                {"use_water_mlg": True, "use_milk_cleanse": True, "use_wind_charge": True},
                adaptation_level=1,
            )
            # Every original potion slot must remain intact!
            for slot, item in orig_hotbar.items():
                if "potion" in str(item):
                    self.assertEqual(
                        hotbar.get(slot),
                        item,
                        f"{nid} potion in {slot} was overwritten: {hotbar}",
                    )
            # Bucket and golden apple must coexist without overwriting each other!
            self.assertTrue(
                any("bucket" in str(v) for v in hotbar.values()),
                f"{nid} missing milk/water bucket in hotbar: {hotbar}",
            )
            self.assertTrue(
                any("golden_apple" in str(v) for v in hotbar.values()),
                f"{nid} missing golden_apple in hotbar: {hotbar}",
            )

    async def test_xylar_summons_guards_in_the_end_and_all_merchants_have_unique_retaliation_lines(self):
        base = pathlib.Path(__file__).resolve().parents[1] / "personas"
        roles = yaml.safe_load((base / "special_roles.yaml").read_text(encoding="utf-8"))["npcs"]
        seen_lines: set[str] = set()

        for cfg in roles:
            rcon = FakeRcon()
            nid = cfg["id"]
            await trigger_merchant_retaliation(rcon, nid, cfg, (10.0, 64.0, 20.0), "P01")
            say_cmds = [c for c in rcon.log if "tellraw" in c]
            self.assertTrue(say_cmds, f"{nid} did not speak on retaliation")
            seen_lines.add(say_cmds[0])

            if nid == "xylar":
                summons = [c for c in rcon.log if "summon " in c and "mc1_guard" in c]
                self.assertTrue(summons)
                self.assertTrue(
                    all("execute in minecraft:the_end run summon" in c for c in summons),
                    f"Xylar guards must summon in minecraft:the_end, got: {summons}",
                )

        self.assertEqual(len(seen_lines), len(roles), "Every merchant should have a distinct retaliation line")


class TestMerchantManners(unittest.IsolatedAsyncioTestCase):
    """Real scripted fallback behind a real director: what a player pays, hears and loses."""

    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.bag = {"minecraft:emerald": 64}
        self.rcon = FakeRcon(replies=default_rcon_replies(players=["P01"], inventories={"P01": self.bag}))
        self.brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        self.d, self.mem, _, _ = await make_director(pathlib.Path(tmp.name), rcon=self.rcon, brain=self.brain)
        self.addAsyncCleanup(self.mem.close)
        self.d.online_players = {"P01"}
        self.d.player_positions = {"P01": (0.5, 70.0, 0.5, "minecraft:overworld")}

    def visit(self, npc_id: str) -> None:
        cfg = self.d.role_cfgs[npc_id]
        self.d.active_roles[npc_id] = ActiveRoleNpc(
            npc_id=npc_id, display_name=cfg["display_name"], tag=f"mc1_role_{npc_id}", dimension="minecraft:overworld",
            spawned_at=time.time(), depart_at=time.time() + 900, x=0.5, y=70.0, z=0.5, mc_name=cfg["mc_name"],
        )

    async def say(self, npc_id: str, text: str) -> str:
        """Everything the player reads as an answer."""
        self.rcon.log.clear()
        await self.d._talk_to_role_npc("P01", npc_id, text)
        return "\n".join(c for c in self.rcon.log if "tellraw" in c)

    async def test_questions_and_refusals_cost_nothing_and_a_yes_buys(self) -> None:
        for npc_id, text, price in (
            ("barnaby", "how much to buy a saddle?", "Saddle: 6 Emeralds"),
            ("barnaby", "mua yên bao nhiêu emerald", "Saddle: 6 Emeralds"),
            ("cedric", "I want to ask what a bell does", "Sanctuary Bell: 10 Emeralds"),
            ("cedric", "chuông giá bao nhiêu", "Sanctuary Bell: 10 Emeralds"),
            ("eldrin", "what is a curse?", "8 Emeralds"),
        ):
            with self.subTest(text=text):
                self.assertIn(price, await self.say(npc_id, text))
                self.assertEqual(self.bag["minecraft:emerald"], 64)
        for text in ("I don't want to buy a saddle", "tôi không muốn mua yên"):
            self.assertIn("My wares can wait", await self.say("barnaby", text))
            self.assertEqual(self.bag["minecraft:emerald"], 64)
        await self.say("barnaby", "how much is a saddle?")
        await self.say("barnaby", "yes")
        self.assertEqual((self.bag["minecraft:emerald"], self.bag.get("minecraft:saddle")), (58, 1))
        await self.say("barnaby", "yes")
        self.assertEqual(self.bag["minecraft:emerald"], 58, "one yes buys once")

    async def test_language_model_cannot_sell_on_a_question_either(self) -> None:
        self.brain.decision = NpcDecision("Sold!", "friendly", "execute_trade", {"trade_id": "saddle"}, 0, "", provider="qwen")
        self.assertIn("Saddle: 6 Emeralds", await self.say("barnaby", "can I buy a saddle?"))
        self.assertEqual(self.bag["minecraft:emerald"], 64)

    async def test_talking_about_the_trial_starts_none(self) -> None:
        with patch.object(self.d, "start_ascension_trial", new=AsyncMock()) as start:
            for npc_id in ("valen", "orin"):
                for text in ("what is the challenge?", "thử thách là gì", "I died in the trial yesterday"):
                    self.assertIn("start trial", await self.say(npc_id, text), (npc_id, text))
                self.assertIn("No shame", await self.say(npc_id, "I'm not ready for the trial"))
            start.assert_not_awaited()
            for text, tier in (("start trial", None), ("trial 3", 3), ("mở thử thách", None)):
                start.reset_mock()
                await self.say("valen", text)
                await asyncio.sleep(0)
                self.assertEqual(start.await_args.kwargs["requested_tier"], tier, text)
            start.reset_mock()
            await self.say("valen", "what is the challenge?")
            await self.say("valen", "yes")
            await asyncio.sleep(0)
            start.assert_awaited_once()

    async def test_first_blow_warns_second_is_punished_and_rescuers_are_spared(self) -> None:
        blow = LogEvent("merchant_assault", "P01", "Barnaby")
        self.visit("barnaby")
        await self.d.handle_log_event(blow)
        self.assertEqual(await self.mem.get_reputation("P01"), 0)
        self.assertTrue(any("Mind thy blade" in c for c in self.rcon.log))
        self.assertFalse(any("mc1_guard" in c for c in self.rcon.log))
        self.d.active_world_event = ActiveWorldEvent("e", "merchant_ambush", "P01", "barnaby", {"riven"}, time.time(), 0, 70, 0)
        await self.d.handle_log_event(blow)
        self.assertEqual(await self.mem.get_reputation("P01"), 0)
        self.d.active_world_event = None
        await self.d.handle_log_event(blow)
        self.assertEqual(await self.mem.get_reputation("P01"), -20)
        self.assertTrue(any("mc1_guard" in c for c in self.rcon.log))

    async def test_a_slain_merchant_has_no_position(self) -> None:
        self.visit("barnaby")
        found = self.rcon.replies["data get entity "]
        self.rcon.replies["data get entity "] = lambda c: "No entity was found" if " Barnaby " in c else found(c)
        self.assertIsNone(await self.d.get_role_pos("barnaby"))

    async def test_rescuer_gets_the_promised_deal_even_as_a_newcomer(self) -> None:
        self.visit("barnaby")
        cfg = self.d.roaming_cfgs["riven"]
        bandit = ActiveRoamingNpc(
            npc_id="riven", mc_name=cfg["mc_name"], display_name=cfg["display_name"], tag="mc1_riven",
            dimension="minecraft:overworld", tier=1, is_bandit=True, stance="hostile", spawned_at=0, last_interaction=0,
            x=0.5, y=70.0, z=0.5,
        )
        self.d.active_world_event = ActiveWorldEvent("e", "merchant_ambush", "P01", "barnaby", {"riven"}, time.time(), 0, 70, 0)
        await self.mem.set_kv(f"special_deal:barnaby:p01:{self.d._today_key()}", {"active": False, "used": False})
        await self.d._drop_roaming_loot(bandit, "P01")
        deal, _ = await self.d._get_or_roll_special_deal("barnaby", "P01", 0, False, None)
        self.assertTrue(deal and deal["active"])
        self.assertTrue(any("SPECIAL DEAL" in c for c in self.rcon.log))

    async def test_no_fourth_task_on_the_same_day(self) -> None:
        for _ in range(3):
            await self.mem.set_cooldown("quest_daily:cedric:p01", 0)
        ok, _, reason, _ = await self.d._offer_dynamic_quest_detailed("P01", "cedric", "Master Cedric")
        self.assertEqual((ok, reason), (False, "daily_cap"))

    async def test_vietnamese_apology_counts(self) -> None:
        for text in ("sorry", "tôi xin lỗi", "toi xin loi", "tha thứ cho tôi"):
            await self.mem.touch_relationship("orin", text, trust_delta=-30)
            trust, _ = await self.d._post_chat_memory_update("orin", "Orin", text, text, "Hmph.", "")
            self.assertGreater(trust, 0, text)

    async def test_quick_follow_up_is_answered_after_the_cooldown(self) -> None:
        object.__setattr__(self.d.settings, "chat_cooldown_sec", 0.4)
        self.visit("barnaby")
        with patch.object(self.d, "_talk_to_role_npc", new=AsyncMock()) as talk:
            started = time.monotonic()
            await self.d._handle_chat("P01", "@barnaby hello")
            await self.d._handle_chat("P01", "yes")
            self.assertEqual([c.args[2] for c in talk.await_args_list], ["@barnaby hello", "yes"])
            self.assertGreaterEqual(time.monotonic() - started, 0.35)


if __name__ == "__main__":
    unittest.main()
