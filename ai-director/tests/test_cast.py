"""Rosalind's duel by agreement, Pip who gives up, pairs, and the captain's boat race and shipwreck."""

import time
import unittest
from unittest.mock import AsyncMock, patch

from src.cast_desk import PAIRS
from src.combat_kits import build_loadout
from src.log_watcher import LogEvent, parse_line_event
from tests.test_spar_and_events import Base, foe

LINE = "[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] "


class CastCase(Base):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.d.online_players = {"P01"}
        self.d.player_positions["P02"] = (900.0, 70.0, 0.0, "minecraft:overworld")
        self.rcon.replies.update({"humanai race start ": "RACE_STARTED marks=5", "humanai wreck ": "WRECK 300 -400"})

    def here(self, npc: str, **kw: object):
        act = self.d.active_roaming[npc] = foe(npc, **kw)  # type: ignore[arg-type]
        act.power = 100.0
        return act

    async def say(self, text: str) -> None:
        await self.d._handle_chat("P01", text, bypass_cooldown=True)

    def paid(self) -> list[str]:
        return [c for c in self.rcon.log if " give P01 " in f" {c}" or "summon minecraft:item" in c or c.startswith("xp add")]


class TestLines(unittest.TestCase):
    def test_what_the_mod_reports(self) -> None:
        self.assertEqual(
            parse_line_event(LINE + "SURRENDERED Pip TO P01 MODE FULL AT 1.00 64.00 2.00 DIM minecraft:overworld"),
            LogEvent("npc_surrendered", "P01", "Pip|FULL|1.00|64.00|2.00|minecraft:overworld"))
        self.assertEqual(parse_line_event(LINE + "DUEL_STRUCK Rosalind BY P01"), LogEvent("duel_struck", "P01", "Rosalind"))
        self.assertEqual(parse_line_event(LINE + "RACE_END Thalassa VS P01 WON"), LogEvent("race_end", "P01", "Thalassa|WON"))


class TestRosalind(CastCase):
    async def meet(self, mate: str = "") -> None:
        self.rcon.log.clear()
        self.d._rank("P01").level = 1
        act = self.here("rosalind", stance="friendly", squad="duo_1" if mate else "")
        if mate:
            self.here(mate, stance="friendly", squad="duo_1").offered = "P01"
        await self.d._make_offer(act, "P01")

    async def end(self, result: str, bot: str = "Rosalind") -> None:
        await self.d.handle_log_event(LogEvent("spar_end", "P01", f"{bot}|{result}"))

    async def test_yes_starts_a_duel_in_which_nobody_dies(self) -> None:
        await self.meet()
        self.assertTrue(self.said("duel_how", npc="Rosalind"))
        await self.say("yes")
        self.assertIn("humanai spar start Rosalind P01", self.rcon.log)
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            await self.end("WON")
        self.assertTrue(self.paid())
        self.assertEqual(self.d._rank("P01").progress, 1.0, "it counts like any fight")
        self.assertNotIn("rosalind", self.d.active_roaming)

    async def test_only_the_first_win_of_a_day_pays(self) -> None:
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            for n in (1, 2):
                await self.meet()
                await self.say("yes")
                await self.end("WON")
        self.assertFalse(self.paid())
        self.assertTrue(self.said("spoils_daily", npc="rosalind"))
        self.assertEqual(self.d._rank("P01").progress, 2.0)

    async def test_a_bare_yes_in_company_needs_her_name(self) -> None:
        self.d.online_players.add("P02")
        await self.meet()
        await self.say("yes")
        self.assertFalse(self.sent("humanai spar start"))
        self.assertTrue(self.said("yes_needs_name", npc="Rosalind", target="rosalind"))
        await self.say("@rosalind yes")
        self.assertTrue(self.sent("humanai spar start"))

    async def test_no_and_silence_are_free(self) -> None:
        for answer in ("no", ""):
            await self.meet()
            if answer:
                await self.say(answer)
            else:
                self.d._offers["p01"]["at"] -= 61
                await self.d._tick_offers(time.time())
            self.assertNotIn("rosalind", self.d.active_roaming)
            self.assertFalse(self.sent("humanai spar start"))
        self.assertEqual(self.d._rank("P01").recent, [])

    async def test_who_wants_quiet_is_not_asked(self) -> None:
        self.rcon.replies["execute if entity @a[name=P01,tag=!mc1_quiet]"] = "Test failed"
        await self.meet()
        self.assertFalse(self.d._offers)
        await self.d._tick_offers(time.time() + 100)
        self.assertIn("rosalind", self.d.active_roaming, "she simply walks her way")

    async def test_a_blow_or_harsh_words_start_the_duel_too(self) -> None:
        await self.meet()
        await self.d.handle_log_event(LogEvent("duel_struck", "P01", "Rosalind"))
        self.assertEqual(len(self.sent("humanai spar start")), 1)
        await self.end("LOST")
        self.assertEqual(self.d._rank("P01").recent, [False])
        await self.meet()
        await self.d._escalate_roaming_to_combat(self.d.active_roaming["rosalind"], "P01")
        self.assertEqual(len(self.sent("humanai spar start")), 1)
        self.assertFalse(self.sent("humanai stance"))

    async def test_a_newer_question_of_anybody_takes_the_bare_yes(self) -> None:
        ask = {
            "quest": lambda: self.d._arm_quest_abandon("P01", {"id": 1, "npc_id": "orin", "npc_name": "Orin"}, "cmd"),
            "tether": lambda: self.d.guardrails.on_question("P01"),
        }
        for what, question in ask.items():
            with self.subTest(what):
                await self.meet()
                time.sleep(0.02)
                question()
                await self.say("yes")
                self.assertFalse(self.sent("humanai spar start"))
        await self.meet()
        time.sleep(0.02)
        with patch.object(self.d, "_own_chests", new=AsyncMock(return_value={})):
            await self.d._ask_chest({"id": "dorin-p01", "type": "dorin", "owner": "P01", "worker": "dorin"}, "pay")
        self.assertFalse(await self.d._answer_offer("P01", "yes"))

    async def test_an_order_to_a_worker_does_not_send_her_away(self) -> None:
        await self.meet()
        self.assertFalse(await self.d._answer_offer("P01", "don't dig the ores"))
        self.assertIn("rosalind", self.d.active_roaming)
        self.assertTrue(await self.d._answer_offer("P01", "@rosalind don't"))
        self.assertNotIn("rosalind", self.d.active_roaming)

    async def test_she_never_comes_or_grows_hostile_by_herself(self) -> None:
        met: dict[str, object] = {}

        async def body(**kw: object) -> None:
            met[kw["cfg"]["id"]] = kw["forced_stance"]  # type: ignore[index]

        for npc in ("rosalind", "garrett"):
            await self.mem.adjust_grudge(npc, "P01", 90, "words")
            with patch.object(self.d, "_spawn_adaptive_fake_player", new=body):
                await self.d.spawn_roaming_near_player("P01", forced_id=npc)
        self.assertEqual((met["rosalind"] or "", met["garrett"]), ("", "hostile"), "a feud makes others hostile, not her")
        await self.meet()
        act = self.d.active_roaming["rosalind"]
        act.stance = "warning"  # as the last version adopted her after a restart
        act.warned_players.add("P01")
        act.warned_at["P01"] = time.time() - 500
        self.d.player_positions["P01"] = (5.0, 70.0, 1.0, "minecraft:overworld")
        self.d._stop.clear()
        await self.one_tick()
        self.assertFalse(self.sent("humanai spar start"))

    async def test_an_eased_duel_counts_less(self) -> None:
        await self.meet()
        self.d.active_roaming["rosalind"].eased = 0.3
        await self.say("yes")
        await self.end("WON")
        self.assertEqual(self.d._rank("P01").progress, 0.7)

    async def test_two_against_one_in_practice(self) -> None:
        await self.meet("pip")
        self.assertTrue(self.said("duel_pair_how", npc="Rosalind", name="Pip"))
        await self.say("@rosalind yes")
        self.assertIn("humanai spar start Rosalind P01 Pip", self.rcon.log)
        await self.end("WON", "Pip")  # he was the last one standing
        self.assertFalse(self.d.active_roaming)
        self.assertEqual(self.d._rank("P01").progress, 1.0)

    async def test_the_mod_is_told_before_anybody_can_hit_her(self) -> None:
        act = await self.d._spawn_adaptive_fake_player(
            player="P01", cfg=self.d.roaming_cfgs["rosalind"], dim="minecraft:overworld", anchor=(0, 70, 0), min_d=5, max_d=9,
            gear=await self.gear())
        self.assertEqual(act.stance, "friendly")
        self.assertIn("humanai peaceful Rosalind true", self.rcon.log)

    async def gear(self):
        from src.combat_harness import inspect_player_gear
        return await inspect_player_gear(self.rcon, "P01")


class TestGivingUp(CastCase):
    async def yields(self) -> None:
        self.rcon.log.clear()
        self.here("pip", stance="hostile")
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            await self.d.handle_log_event(LogEvent("fight_shares", "system", '{"bot":"Pip","total":20,"last":"P01","own":{"P01":20}}'))
            await self.d.handle_log_event(LogEvent("npc_surrendered", "P01", "Pip|FULL|1.0|70.0|2.0|minecraft:overworld"))

    async def test_surrender_wins_like_a_kill_and_he_walks_off(self) -> None:
        await self.yields()
        self.assertTrue(self.paid())
        self.assertEqual(self.d._rank("P01").progress, 1.0)
        self.assertEqual(self.d.active_roaming["pip"].stance, "leaving", "still in sight")
        self.assertTrue(any(line[:20] in c for line in self.d.roaming_cfgs["pip"]["surrender_line"] for c in self.rcon.log))
        await self.d.handle_log_event(LogEvent("npc_disengage_neutral", "P01", "Pip|surrender"))
        self.assertNotIn("pip", self.d.active_roaming)
        await self.yields()
        self.assertFalse(self.paid(), "the second win of the day pays nothing")
        self.assertEqual(await self.mem.count_unclaimed_bounties("P01"), 1)
        self.assertEqual(self.d.player_rank("P01"), 1, "but it counts")

    async def test_the_mod_knows_when_he_gives_up(self) -> None:
        act = self.here("pip")
        await self.d._cast_arrives(act)
        self.assertIn("humanai yield Pip 25", self.rcon.log)
        act.spar_player = "P01"
        self.rcon.log.clear()
        await self.d._cast_arrives(act)
        self.assertFalse(self.rcon.log, "not in a practice duel")


class TestPairs(CastCase):
    async def falls(self, npc: str, last: str = "P01") -> None:
        await self.d.handle_log_event(LogEvent("fight_shares", "system", f'{{"bot":"{npc}","total":20,"last":"P01","own":{{"P01":20}}}}'))
        await self.d.handle_log_event(LogEvent("npc_killed", "P01", f"{npc.capitalize()}|FULL"))

    async def test_when_brute_falls_doc_gives_up_and_it_was_one_win(self) -> None:
        self.d._rank("P01").level = 2
        self.here("brute", stance="hostile", squad="duo_1")
        self.here("doc", stance="hostile", squad="duo_1")
        await self.falls("brute")
        self.assertIn("humanai endfight Doc surrender", self.rcon.log)
        self.rcon.log.clear()
        await self.d.handle_log_event(LogEvent("npc_surrendered", "P01", "Doc|BASIC_ONLY|1.0|70.0|2.0|minecraft:overworld"))
        self.assertFalse(self.paid(), "the pair pays once")
        self.assertEqual(self.d._rank("P01").progress, 1.0)

    async def test_one_flees_the_other_fights_on(self) -> None:
        self.d._rank("P01").level = 1
        self.here("garrett", stance="hostile", squad="duo_1")
        self.here("riven", stance="hostile", squad="duo_1")
        await self.falls("garrett")
        self.assertFalse(self.sent("humanai endfight"), "Riven fights on")
        self.assertEqual(self.d._rank("P01").recent, [], "not over yet")
        await self.falls("riven")
        self.assertEqual(self.d._rank("P01").recent, [True])
        self.here("garrett", stance="hostile", squad="duo_2")
        self.here("riven", stance="hostile", squad="duo_2")
        await self.falls("riven")
        self.assertIn("humanai endfight Garrett fled", self.rcon.log)
        self.assertEqual(self.d._rank("P01").recent, [True, True])

    async def test_who_travels_together(self) -> None:
        r = self.d._rank("P01")
        with patch.object(self.d, "player_power", new=AsyncMock(return_value=300.0)), patch("src.cast_desk.random.random", return_value=0.0):
            self.assertEqual(await self.d._partner_for("P01", "garrett"), "", "never for a recruit")
            r.level = 1
            self.assertEqual(await self.d._partner_for("P01", "garrett"), "riven")
            self.assertEqual(await self.d._partner_for("P01", "riven"), "garrett", "Vexia is still locked")
            self.assertEqual(await self.d._partner_for("P01", "rosalind"), "pip")
            self.assertEqual(await self.d._partner_for("P01", "pip"), "")
            r.recent = [False, False]
            self.assertEqual(await self.d._partner_for("P01", "garrett"), "", "nor after two losses")
            r.recent, r.level = [], 3
            for loner in ("kaelen", "zahir", "bjorn"):
                self.assertEqual(await self.d._partner_for("P01", loner), "")
        with patch("src.cast_desk.random.random", return_value=0.5):
            self.assertEqual(await self.d._partner_for("P01", "garrett"), "")
            self.assertEqual(await self.d._partner_for("P01", "brute"), "doc", "he never goes without him")

    async def test_both_come_with_the_strength_of_a_pair(self) -> None:
        self.d._rank("P01").level = 2
        with patch.object(self.d, "player_power", new=AsyncMock(return_value=250.0)):
            self.assertTrue(await self.d.spawn_roaming_near_player("P01", forced_id="brute"))
        pair = [self.d.active_roaming[n] for n in ("brute", "doc")]
        self.assertEqual(len({a.squad_id for a in pair}), 1)
        self.assertTrue(pair[0].squad_id.startswith("duo_"))
        alone = build_loadout(self.d.roaming_cfgs["brute"], 250.0)[2]["power"]
        self.assertLess(pair[0].power, 0.85 * alone)
        self.assertEqual(self.d._count_active_roaming_encounters(), 1)

    def test_every_partner_exists(self) -> None:
        for name in {n for p in PAIRS for n in p}:
            self.assertFalse(self.d.roaming_cfgs[name].get("offers_duel"), name)


class TestSea(CastCase):
    async def test_a_race_and_its_prize_once_a_day(self) -> None:
        self.rcon.replies["data get entity P01 RootVehicle"] = 'P01 has the following entity data: "minecraft:oak_boat"'
        act = self.here("thalassa")
        await self.d._make_offer(act, "P01")
        self.assertTrue(self.said("race_how", npc="Thalassa"))
        await self.say("yes")
        self.assertIn("humanai race start Thalassa P01", self.rcon.log)
        self.assertEqual(act.stance, "racing")
        for n in (1, 2):
            self.rcon.log.clear()
            await self.d.handle_log_event(LogEvent("race_end", "P01", "Thalassa|WON"))
            self.assertEqual(len([c for c in self.rcon.log if "run give P01 " in c]), 3 if n == 1 else 0)
        self.assertEqual(act.stance, "friendly")

    async def test_no_race_out_of_a_real_fight_and_none_without_end(self) -> None:
        self.rcon.replies["data get entity P01 RootVehicle"] = 'P01 has the following entity data: "minecraft:oak_boat"'
        act = self.here("thalassa")
        await self.d._make_offer(act, "P01")
        act.stance = "hostile"
        await self.say("yes")
        self.assertFalse(self.sent("humanai race start"))
        self.assertEqual(act.stance, "hostile")
        for ago, stance in ((200, "racing"), (241, "friendly")):
            act.stance, act.last_interaction = "racing", time.time() - ago
            self.d._stop.clear()
            await self.one_tick()
            self.assertEqual(act.stance, stance, "the line that ends a race got lost")

    async def test_no_race_without_a_boat(self) -> None:
        self.rcon.replies["humanai race start "] = "ERR no_boat"
        act = self.here("thalassa")
        await self.d._make_offer(act, "P01")
        self.assertFalse(self.d._offers, "he stands on the beach")
        await self.say("@thalassa let's race!")
        self.assertTrue(self.said("race_no_boat"))

    async def test_she_asks_when_he_boards_later(self) -> None:
        act = self.here("thalassa")
        self.d.player_positions["P01"] = (8.0, 70.0, 0.0, "minecraft:overworld")
        for boat, asked in ((False, False), (True, True)):
            self.rcon.replies["data get entity P01 RootVehicle"] = 'P01 has the following entity data: "minecraft:oak_boat"' if boat else "Found no elements"
            self.d._stop.clear()
            await self.one_tick()
            self.assertIn("P01", act.warned_players)
            self.assertEqual("p01" in self.d._offers, asked)

    async def test_the_way_to_a_wreck_and_the_duel_there(self) -> None:
        self.here("thalassa")
        self.d._rank("P01").level = 1
        await self.say("@thalassa do you know a shipwreck?")
        self.assertTrue(self.said("wreck_told", dir="NE", dist=500) or any("500 blocks" in c for c in self.rcon.log))
        self.assertEqual(await self.mem.get_kv("wrecks"), self.d._wrecks, "kept over a restart")
        self.d.online_players = set()
        await self.d._tick_wrecks(time.time())
        self.d.online_players = {"P01"}
        await self.d._tick_wrecks(time.time())
        self.assertTrue(any("actionbar" in c and "500 blocks" in c for c in self.rcon.log))
        self.d.player_positions["P01"] = (290.0, 63.0, -390.0, "minecraft:overworld")
        await self.d._tick_wrecks(time.time())
        self.assertTrue(self.said("wreck_duel"))
        self.assertFalse(self.d._wrecks)
        self.rcon.log.clear()
        await self.say("@thalassa another wreck please")
        self.assertFalse(self.sent("humanai wreck"), "one in half an hour")

    async def test_a_recruit_only_finds_the_wreck(self) -> None:
        self.here("thalassa")
        await self.say("@thalassa where is a shipwreck?")
        self.d.player_positions["P01"] = (300.0, 63.0, -400.0, "minecraft:overworld")
        await self.d._tick_wrecks(time.time())
        self.assertTrue(self.said("wreck_reached"))
        self.assertFalse(self.said("wreck_duel"))


if __name__ == "__main__":
    unittest.main()
