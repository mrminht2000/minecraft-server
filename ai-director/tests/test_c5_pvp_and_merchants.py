import asyncio
import pathlib
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

import yaml

from src.combat_harness import PlayerGearProfile, build_adaptive_loadout
from src.fallback_engine import FallbackContext, fallback_decide
from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from src.loot_and_combat import trigger_merchant_retaliation
from src.trial_desk import ActiveAscensionTrial
from src.world_director import ActiveRoamingNpc, ActiveRoleNpc, ActiveWorldEvent
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


def _foe(npc_id: str, *, stance: str = "hostile", trial: str = "", x: float = 5.0) -> ActiveRoamingNpc:
    now = time.time()
    return ActiveRoamingNpc(
        npc_id=npc_id, mc_name=npc_id.capitalize(), display_name=npc_id, tag=f"mc1_npc_{npc_id}",
        dimension="minecraft:overworld", tier=4, is_bandit=npc_id != "rowan", stance=stance, spawned_at=now - 600.0,
        last_interaction=now, x=x, y=70.0, z=0.0, trial_id=trial,
    )


class TestRoamingEncounters(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        self.d, self.mem, self.rcon, self.brain = await make_director(pathlib.Path(tmp.name), rcon=rcon)
        self.addAsyncCleanup(self.mem.close)
        for p in ("P01", "P02"):
            self.d.online_players.add(p)
            self.d.player_positions[p] = (0.0, 70.0, 0.0, "minecraft:overworld")

    def said(self, text: str) -> bool:
        return any(text in c for c in self.rcon.log)

    def field(self, *ids: str, trial: str = "") -> None:
        for nid in ids:
            self.d.active_roaming[nid] = _foe(nid, trial=trial)

    async def test_trial_is_won_when_one_foe_dies_to_lava_but_not_when_none_was_beaten_or_one_leaves(self) -> None:
        async def play(*events: LogEvent) -> bool:
            self.field("vanguard", "duskshot", trial="t")
            await self.d.memory.set_cooldown("trial:p01:2", 0)  # its reward does not rest
            self.d.active_trials["t"] = ActiveAscensionTrial(
                "t", "P01", 2, "minecraft:overworld", {"vanguard", "duskshot"}, time.time()
            )
            before = (await self.d.memory.get_ascension("P01"))["total_clears"]
            for ev in events:
                await self.d.handle_log_event(ev)
            self.assertEqual(self.d.active_trials, {})
            return (await self.d.memory.get_ascension("P01"))["total_clears"] == before + 1

        lava, killed = LogEvent("npc_killed", "env", "Vanguard|NONE"), LogEvent("npc_killed", "P01", "Duskshot|FULL")
        self.assertTrue(await play(lava, killed))
        self.assertTrue(await play(killed, lava))
        self.assertFalse(await play(lava, LogEvent("npc_killed", "env", "Duskshot|NONE")))
        self.assertFalse(await play(killed, LogEvent("npc_disengage_neutral", "P01", "Vanguard|no_player_60s")))

    async def test_crimson_hunt_pays_after_one_beaten_foe_and_frees_the_slot_otherwise(self) -> None:
        async def hunt(*events: LogEvent) -> bool:
            self.rcon.log.clear()
            self.field("vexia", "corvus")
            self.d.active_world_event = ActiveWorldEvent(
                "e", "crimson_hunt", "P01", "", {"vexia", "corvus"}, time.time(), 0.0, 70.0, 0.0
            )
            for ev in events:
                await self.d.handle_log_event(ev)
            self.assertIsNone(self.d.active_world_event)
            return "give P01 minecraft:diamond 2" in self.rcon.log

        self.assertTrue(await hunt(LogEvent("npc_killed", "P01", "Vexia|FULL"), LogEvent("npc_killed", "env", "Corvus|NONE")))
        self.assertTrue(self.said("Crimson Hunt"))
        self.assertFalse(await hunt(
            LogEvent("npc_killed", "env", "Vexia|NONE"), LogEvent("npc_disengage_neutral", "P01", "Corvus|no_player_60s")
        ))

    async def test_companion_that_lands_the_last_blow_brings_no_grudge(self) -> None:
        for with_ally in (True, False):
            self.d.active_roaming.clear()
            if with_ally:
                sera = _foe("sera", stance="follow")
                sera.is_bandit, sera.is_companion, sera.owner_player = False, True, "P01"
                self.d.active_roaming["sera"] = sera
            before = int((await self.mem.get_relationship("riven", "P01"))["grudge_score"])
            self.field("riven")
            await self.d.handle_log_event(LogEvent("npc_killed", "P01", "Riven|BASIC_ONLY"))
            after = int((await self.mem.get_relationship("riven", "P01"))["grudge_score"])
            self.assertEqual(after > before, not with_ally)

    async def test_npc_promises_peace_only_when_it_goes(self) -> None:
        self.brain.decision = lambda **_kw: NpcDecision("I honor thy wish to pass.", "solemn", "stand_down", {}, 0, "")
        for nid, standing, goes in (("kaelen", 0, False), ("garrett", 0, False), ("kaelen", 30, True)):
            self.rcon.log.clear()
            foe = _foe(nid, stance="warning")
            self.d.active_roaming = {nid: foe}
            if standing:
                await self.mem.adjust_reputation("P01", standing)
            with patch("src.world_director.check_intimidation_yield", return_value=False):
                await self.d._talk_to_roaming_npc("P01", foe, "please let us pass")
            self.assertEqual(self.said("I honor thy wish"), goes, nid)
            self.assertEqual(nid not in self.d.active_roaming, goes, nid)

    async def test_patience_counts_from_the_first_warning_and_waits_for_an_answer(self) -> None:
        foe = _foe("garrett", stance="warning", x=2.0)  # spawned ten minutes ago
        self.d.active_roaming = {"garrett": foe}
        now = time.time()

        async def tick(at: float) -> str:
            async def stop(_sec: float) -> None:
                self.d._stop.set()

            self.d._stop.clear()
            with (
                patch("src.world_director.asyncio.sleep", new=stop),
                patch("src.world_director.time.time", return_value=at),
                patch.object(self.d, "refresh_world_snapshot", new=AsyncMock(return_value=True)),
                patch.object(self.d, "get_roaming_pos", new=AsyncMock(return_value=(2.0, 70.0, 0.0))),
            ):
                await self.d.run_director_loop()
            return foe.stance

        self.assertEqual(await tick(now), "warning", "the demand itself")
        self.assertEqual(await tick(now + 3.0), "warning", "time to answer")
        self.d._player_chat_busy.update({"p01", "p02"})
        self.assertEqual(await tick(now + 60.0), "warning", "an answer is on its way")
        self.d._player_chat_busy.clear()
        self.assertEqual(await tick(now + 60.0), "hostile")

    async def test_abilities_hit_the_opponent_not_the_bystander_and_use_the_real_dimension(self) -> None:
        self.d.player_positions = {"P01": (15.0, 70.0, 0.0, "minecraft:overworld"), "P02": (4.0, 70.0, 0.0, "minecraft:overworld")}
        foe = _foe("ignis")
        self.assertEqual(self.d._fight_foe(foe, "P02", 1.0)[0], "P02", "unknown opponent")
        foe.fight_target = "P01"
        self.assertEqual(self.d._fight_foe(foe, "P02", 1.0), ("P01", 10.0))
        self.d.player_positions.pop("P01")
        self.assertEqual(self.d._fight_foe(foe, "P02", 1.0)[0], "P02", "the opponent is gone")

        from src.loot_and_combat import run_tactical_combat_tick
        rcon = FakeRcon(replies={"data get entity Ignis Health": "Ignis has the following entity data: 5.0f"})
        await run_tactical_combat_tick(
            rcon, "ignis", "Ignis", {**self.d.roaming_cfgs["ignis"], "dimension": foe.dimension}, (5.0, 70.0, 0.0), "P01", 5.0,
            {"max_health": 60.0},
        )
        summons = [c for c in rcon.log if "summon minecraft:blaze" in c]
        self.assertEqual(len(summons), 2)
        self.assertTrue(all(c.startswith("execute in minecraft:overworld ") for c in summons), summons)

    async def test_rowan_never_becomes_a_nemesis(self) -> None:
        await self.mem.promote_nemesis("rowan", "P01")
        await self.mem.promote_nemesis("riven", "P01")
        await self.mem.forgive_nemeses(["rowan"])
        self.assertEqual([n["npc_id"] for n in await self.mem.get_active_nemeses_for_player("P01")], ["riven"])
        self.d.active_roaming["rowan"] = _foe("rowan")
        await self.d.handle_log_event(LogEvent("npc_victory", "P01", "Rowan"))
        self.assertIsNone(await self.mem.get_nemesis("rowan", "P01"))
        self.assertGreater(self.d.post_death_grace_until["p01"], time.time() + 800.0)

    def test_refusals_and_questions_never_pay_the_toll_offline(self) -> None:
        for npc, msg, tool in (
            ("garrett", "không trả sắt đâu", "escalate_combat"), ("garrett", "tôi không nộp phí", "escalate_combat"),
            ("malakor", "I won't pay you", "escalate_combat"), ("malakor", "I have no gold", "none"),
            ("garrett", "how much do I pay you?", "none"), ("garrett", "don't fight me", "none"),
            ("kaelen", "I do not accept", "none"), ("sera", "don't leave me", "none"),
            ("garrett", "ok đồng ý", "pay_toll"), ("garrett", "here you go, 3 iron", "pay_toll"),
            ("garrett", "tôi trả sắt", "pay_toll"), ("malakor", "here is the gold", "pay_toll"),
            ("garrett", "fight me", "escalate_combat"), ("kaelen", "I accept", "escalate_combat"),
        ):
            self.assertEqual(fallback_decide(FallbackContext(npc_id=npc, player="P01", message=msg), "").tool, tool, f"{npc}: {msg}")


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
