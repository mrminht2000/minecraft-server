"""Rank ladder, who may come, spoils by share, and a boss that asks first."""

import random
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.combat_harness import PlayerGearProfile
from src.log_watcher import LogEvent, parse_line_event
from src.pvp_ranks import Rank, group_weights, kill_verdicts, open_groups
from tests.test_spar_and_events import Base, foe


def gear(power: float) -> PlayerGearProfile:
    return PlayerGearProfile(2, False, False, False, False, False, False, 0, 0, power=power)


class TestLadder(unittest.TestCase):
    def test_wins_against_the_own_group_or_a_harder_one_raise_the_rank(self) -> None:
        r = Rank()
        self.assertFalse(r.add("easy", 1.0))
        self.assertTrue(r.add("medium", 1.0))
        self.assertEqual(r.level, 1)
        r.add("easy", 1.0)
        self.assertEqual(r.progress, 0.0, "easy foes teach a Warrior nothing")
        rises = [r.add("medium", 0.6) for _ in range(5)]
        self.assertEqual(rises, [False] * 4 + [True], "0.6 of a win each: three wins need five fights")
        for _ in range(3):
            r.add("hard", 1.0)
        self.assertEqual((r.level, r.add("boss", 1.0)), (3, False))
        for _ in range(5):
            r.add("easy", 0.0)
        self.assertEqual((r.level, r.losses_in_a_row()), (3, 5), "nobody falls back")

    def test_a_few_scratches_are_neither_a_win_nor_a_loss(self) -> None:
        r = Rank()
        r.add("easy", 0.05)
        self.assertEqual((r.recent, r.beaten, r.progress), ([], set(), 0.05))

    def test_groups_open_by_rank_and_power(self) -> None:
        self.assertEqual(open_groups(0, 500), ["easy"])
        self.assertEqual(open_groups(3, 169), ["easy", "medium"])
        self.assertEqual(open_groups(3, 170), ["easy", "medium", "hard"])
        self.assertEqual(open_groups(3, 280), ["easy", "medium", "hard", "boss"])

    def test_the_last_ten_fights_set_the_chances(self) -> None:
        everything = ["easy", "medium", "hard", "boss"]
        self.assertEqual(group_weights([False, False], everything), [30, 45, 22, 3], "too few fights: the middle row")
        self.assertEqual(group_weights([True] * 4 + [False] * 6, everything), [65, 30, 5, 0])
        self.assertEqual(group_weights([True] * 6 + [False] * 4, everything), [30, 45, 22, 3])
        self.assertEqual(group_weights([True] * 7 + [False] * 3, ["easy", "medium"]), [15, 37])


class TestShares(unittest.TestCase):
    def test_own_blows_and_half_of_the_allys(self) -> None:
        def verdicts(own: dict, ally: dict, last: str, total: float = 100.0, mode: str = "BASIC_ONLY", killer: str = "Ann"):
            return kill_verdicts({"total": total, "last": last, "own": own, "ally": ally}, killer, mode)

        self.assertEqual(verdicts({"Ann": 100}, {}, "Ann"), [("Ann", "full", 1.0)])
        self.assertEqual(verdicts({"Ann": 60}, {"Ann": 40}, "Ann"), [("Ann", "full", 0.6)], "the ally struck last: it counts")
        self.assertEqual(verdicts({"Ann": 34, "Ben": 66}, {}, "Ben"), [("Ben", "full", 0.66), ("Ann", "half", 0.34)])
        self.assertEqual([v[1] for v in verdicts({"Ann": 9, "Ben": 91}, {}, "Ann")], ["little", "full"], "last blow or not")
        self.assertEqual(verdicts({}, {"Ann": 100}, "Ann"), [("Ann", "full", 0.0)], "spoils, but no rank for her ally's work")

    def test_a_death_by_nobodys_hand_stays_as_it_was(self) -> None:
        trap = {"total": 100.0, "last": "Ann", "own": {"Ann": 30.0}, "ally": {}}
        fell = {"total": 100.0, "last": "", "own": {"Ann": 90.0}, "ally": {}}
        self.assertEqual(kill_verdicts(trap, "Ann", "BASIC_ONLY"), [("Ann", "little", 0.0)])
        self.assertEqual(kill_verdicts(fell, "Ann", "BASIC_ONLY"), [("Ann", "little", 0.0)])
        self.assertEqual(kill_verdicts(fell, "Ann", "NONE"), [])
        self.assertEqual(kill_verdicts(None, "Ann", "FULL"), [("Ann", "full", 1.0)], "an older mod")

    def test_the_line_of_the_mod(self) -> None:
        line = "[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] FIGHT_SHARES {\"bot\":\"Garrett\"}"
        self.assertEqual(parse_line_event(line), LogEvent("fight_shares", "system", '{"bot":"Garrett"}'))


class TestDirector(Base):
    async def kill(self, npc: str = "garrett", mode: str = "FULL", by: str = "P01", shares: str = "") -> None:
        self.d.active_roaming[npc] = foe(npc, stance="hostile")
        if shares:
            await self.d.handle_log_event(LogEvent("fight_shares", "system", shares))
        await self.d.handle_log_event(LogEvent("npc_killed", by, f"{npc.capitalize()}|{mode}"))

    async def test_rank_is_kept_shown_and_announced(self) -> None:
        await self.kill()
        self.assertFalse(self.said("rank_up", rank="Warrior", group="medium"))
        await self.kill()
        self.assertTrue(self.said("rank_up", rank="Warrior", group="medium"))
        await self.d._handle_chat("P01", "!rep", bypass_cooldown=True)
        self.assertTrue(any("Warrior, 0 of 3 wins against medium foes to become Veteran" in c for c in self.rcon.log))
        self.d.ranks = {}
        await self.d._load_ranks()
        self.assertEqual(self.d.player_rank("p01"), 1)

    async def test_old_fights_give_the_starting_rank_once(self) -> None:
        for npc, npc_won in (("garrett", False), ("riven", False), ("riven", True), ("riven", False), ("vexia", False)):
            await self.mem.record_match_history(npc, "P02", npc_won, 0.0, {}, {})
        await self.d._load_ranks()
        self.assertEqual((self.d.player_rank("P02"), self.d._rank("P02").progress), (1, 2.0))
        await self.mem.record_match_history("vexia", "P02", False, 0.0, {}, {})
        await self.d._load_ranks()
        self.assertEqual(self.d._rank("P02").progress, 2.0)

    async def test_two_losses_bring_an_hour_of_peace_and_an_easier_foe(self) -> None:
        r = self.d._rank("P01")
        r.level = 2
        now = time.time()
        for n in (1, 2):
            await self.d.handle_log_event(LogEvent("npc_victory", "P01", "Riven"))
            self.d.post_death_grace_until.clear()
            protected = await self.d._is_player_protected_from_pvp_spawn("P01", now + 60)
            self.assertEqual(protected, (n == 2, "peace" if n == 2 else ""))
        self.assertTrue(self.said("peace_begins"))
        self.assertFalse((await self.d._is_player_protected_from_pvp_spawn("P01", now + 3700))[0])
        cfgs = [self.d.roaming_cfgs[n] for n in ("garrett", "riven", "vexia")]
        with patch.object(self.d, "player_power", new=AsyncMock(return_value=250.0)):
            met = {(await self.d.choose_opponent("P01", cfgs))[0]["id"] for _ in range(60)}
        self.assertEqual(met, {"garrett", "riven"}, "never the hard one, whatever was drawn")

    async def test_an_eased_foe_pays_that_much_less(self) -> None:
        foe = lambda eased: SimpleNamespace(npc_id="riven", power=200.0, form=0.0, eased=eased)
        full, less = self.d._foe_pay(foe(0.0)), self.d._foe_pay(foe(0.3))
        self.assertEqual([round(b / a, 3) for a, b in zip(full, less)], [0.7, 0.7])

    async def test_the_shield_hint_comes_once_and_only_to_those_who_need_it(self) -> None:
        cfg = self.d.roaming_cfgs["riven"]
        for report in ({"duration": 20, "blocks": 60}, {"duration": 4, "blocks": 0}):
            await self.d._shield_hint(cfg, "P01", report)
            self.assertFalse(self.said("shield_hint"), report)
        await self.d._shield_hint(cfg, "P01", {"duration": 20, "blocks": 2})
        self.assertTrue(self.said("shield_hint"))
        self.rcon.log.clear()
        await self.d._shield_hint(cfg, "P01", {"duration": 20, "blocks": 2})
        self.assertFalse(self.said("shield_hint"), "once in half an hour")

    async def test_friendly_visitors_still_come_in_an_hour_of_peace(self) -> None:
        self.d._rank("P01").peace_until = self.d._rank("P02").peace_until = time.time() + 3600
        with patch.object(self.d, "spawn_roaming_near_player", new=AsyncMock(return_value=True)) as spawn:
            self.assertTrue(await self.d._maybe_spawn_roaming_npc(time.time()))
        self.assertTrue(spawn.await_args.kwargs["friendly_only"])

    async def test_a_recruit_meets_only_easy_foes_and_no_pack(self) -> None:
        random.seed(4)
        self.d.first_player_seen_at = 1.0
        met: list[str] = []

        async def body(**kw: object) -> None:
            met.append(kw["cfg"]["id"])  # type: ignore[index]

        with patch.object(self.d, "_spawn_adaptive_fake_player", new=body), \
                patch.object(self.d, "player_power", new=AsyncMock(return_value=480.0)), \
                patch.object(self.d, "_is_undefeated_master", new=AsyncMock(return_value=True)), \
                patch.object(self.d, "role_cfgs", {"barnaby": self.d.role_cfgs["barnaby"]}), \
                patch.object(self.d, "_is_player_protected_from_pvp_spawn", new=AsyncMock(return_value=(False, ""))):
            await self.mem.set_kv("world_era", "ascendant")
            for _ in range(60):
                await self.d.spawn_roaming_near_player("P01")
            for daytime in (6000, 18000):
                with patch.object(self.d, "_query_daytime", new=AsyncMock(return_value=daytime)):
                    self.d.last_world_event_at = self.d.active_world_event = None or 0.0
                    self.d.active_roles.clear()
                    await self.d._maybe_trigger_world_event(5000.0)
            self.assertEqual(set(met), {"garrett", "pip"})
            await self.d.spawn_roaming_near_player("P01", friendly_only=True)
        self.assertEqual(set(met), {"garrett", "pip", "rowan"})
        self.assertFalse(self.d._boss_dares)

    async def test_a_group_is_met_for_its_strongest_member(self) -> None:
        self.d._rank("P02").level = 2
        targets: list[str] = []

        async def body(**kw: object) -> None:
            targets.append(kw["player"])  # type: ignore[arg-type]

        with patch.object(self.d, "_spawn_adaptive_fake_player", new=body), \
                patch.object(self.d, "player_power", new=AsyncMock(side_effect=lambda p: {"P01": 100.0, "P02": 250.0}[p])):
            await self.d.spawn_roaming_near_player("P01")
            self.d.post_death_grace_until["p02"] = time.time() + 600
            await self.d.spawn_roaming_near_player("P01")
        self.assertEqual(targets, ["P02", "P01"], "unless that one is left in peace")

    async def boss_calls(self) -> None:
        self.d._rank("P01").level = 3
        self.d._rank("P01").recent = [True] * 10
        self.d.online_players = {"P01"}
        self.rcon.log.clear()
        with patch.object(self.d, "choose_opponent", new=AsyncMock(return_value=[self.d.roaming_cfgs["kaelen"]])):
            self.assertTrue(await self.d.spawn_roaming_near_player("P01"))
        self.assertNotIn("kaelen", self.d.active_roaming, "he only calls")
        self.assertTrue(self.said("boss_dare_how", npc=self.d.roaming_cfgs["kaelen"]["display_name"]))

    async def test_a_boss_waits_for_a_yes(self) -> None:
        await self.boss_calls()
        await self.d._handle_chat("P01", "hello there", bypass_cooldown=True)
        await self.d._handle_chat("P01", "accept", bypass_cooldown=True)
        self.assertIn("kaelen", self.d.active_roaming)

    async def test_no_or_silence_costs_nothing(self) -> None:
        for answer, wait in (("no", 0.0), ("yes", 61.0)):
            await self.boss_calls()
            self.d._boss_dares["p01"]["at"] -= wait
            await self.d._handle_chat("P01", answer, bypass_cooldown=True)
            self.assertNotIn("kaelen", self.d.active_roaming)
            self.assertFalse(self.d._boss_dares)

    async def test_beside_a_friend_a_bare_yes_is_not_for_the_boss(self) -> None:
        await self.boss_calls()
        self.d.online_players.add("P02")
        self.d.player_positions["P02"] = (900.0, 70.0, 0.0, "minecraft:overworld")
        for word in ("ok", "yes"):  # the chat reaches everybody, however far
            await self.d._handle_chat("P01", word, bypass_cooldown=True)
            self.assertNotIn("kaelen", self.d.active_roaming)
        await self.d._handle_chat("P01", "@kaelen yes", bypass_cooldown=True)
        self.assertIn("kaelen", self.d.active_roaming)

    async def test_at_home_an_accepted_boss_stays_away_and_says_why(self) -> None:
        home = {"humanai activity ": "ACTIVITY state=ACTIVE idle_sec=0 stationary_sec=0 in_combat=false hostile_near=false sanctuary=true bell=1,2,3 responded=false"}
        away = {"humanai activity ": home["humanai activity "].replace("ACTIVE", "AFK").replace("sanctuary=true", "sanctuary=false")}
        for replies, peace, why in ((home, 0.0, "bell"), (away, 0.0, "rest"), ({}, 3600.0, "peace")):
            with self.subTest(why), patch.dict(self.rcon.replies, replies):
                await self.boss_calls()
                self.d._rank("P01").peace_until = time.time() + peace
                self.d._bell_probe.clear()
                await self.d._handle_chat("P01", "accept", bypass_cooldown=True)
                self.assertNotIn("kaelen", self.d.active_roaming)
                self.assertTrue(self.said(f"boss_dare_{why}", npc=self.d.roaming_cfgs["kaelen"]["display_name"]))
        self.d._rank("P01").peace_until = 0.0
        self.rcon.replies["execute in minecraft:overworld positioned"] = "The nearest minecraft:meeting is at [5, 70, 5] (7 blocks away)"
        await self.boss_calls()
        self.d._bell_probe.clear()
        await self.d._handle_chat("P01", "accept", bypass_cooldown=True)
        self.assertNotIn("kaelen", self.d.active_roaming, "the mod does not know this Bell yet, the server does")

    async def test_better_things_put_on_for_the_fight_cost_spoils_and_credit(self) -> None:
        for wears, progress, message in ((120.0, 1.0, False), (160.0, 0.62, True), (480.0, 0.0, True)):
            with self.subTest(wears), patch.object(self.d, "player_power", new=AsyncMock(return_value=wears)):
                self.d.ranks.clear()
                self.rcon.log.clear()
                act = self.d.active_roaming["garrett"] = foe("garrett", stance="hostile")
                act.built_for, act.power = 100.0, 60.0
                await self.d.handle_log_event(LogEvent("npc_killed", "P01", "Garrett|FULL"))
                self.assertAlmostEqual(self.d._rank("P01").progress, progress, 1)
                name = self.d.roaming_cfgs["garrett"]["display_name"]
                self.assertEqual(self.said("spoils_hidden_kit", npc=name), message)
                self.assertFalse(self.said("npc_wilds_death", npc=name) or self.said("spoils_half", npc=name), "no other reason is given")
                self.assertEqual((await self.mem.get_relationship("garrett", "P01"))["grudge_score"], 0, "it was no trap")

    async def test_the_kit_is_looked_at_when_the_fight_begins(self) -> None:
        act = self.d.active_roaming["garrett"] = foe("garrett")
        act.built_for = 100.0
        self.d._power_seen.clear()
        await self.d.handle_log_event(LogEvent("npc_provoked", "P01", "Garrett|WARNING"))
        self.assertTrue(self.d._power_seen.get("p01"))

    async def test_everybody_is_paid_for_his_own_share(self) -> None:
        with patch("src.loot_and_combat.random.random", return_value=0.0), patch("src.world_director.random.random", return_value=0.0):
            await self.kill(shares='{"bot":"Garrett","total":50,"last":"P01","own":{"P01":36,"P02":14}}')
        self.assertTrue(self.sent("give P02 "), "the helper gets his own spoils")
        self.assertEqual((self.d._rank("P01").progress, self.d._rank("P02").progress), (0.72, 0.28))
        self.assertFalse(self.d._fight_shares)

    async def test_the_allys_last_blow_wins_the_fight(self) -> None:
        await self.kill(mode="NONE", by="P01", shares='{"bot":"Garrett","total":50,"last":"P01","lastAlly":true,"own":{"P01":15},"ally":{"P01":35}}')
        self.assertTrue(self.said("pvp_defeated", npc=self.d.roaming_cfgs["garrett"]["display_name"]))
        self.assertEqual(self.d._rank("P01").progress, 0.3)

    async def test_half_the_spoils_say_so(self) -> None:
        self.d.together = False  # Private-mode payout; shared/full payout is covered in test_together.
        await self.kill(shares='{"bot":"Garrett","total":100,"last":"P01","own":{"P01":20,"P02":80}}')
        self.assertTrue(self.said("spoils_half", npc=self.d.roaming_cfgs["garrett"]["display_name"]))

    async def test_a_trial_changes_no_rank(self) -> None:
        self.d.active_roaming["garrett"] = foe("garrett", stance="hostile", trial="t1")
        await self.d.handle_log_event(LogEvent("npc_killed", "P01", "Garrett|FULL"))
        self.d.active_roaming["garrett"] = foe("garrett", stance="hostile", trial="t1")
        await self.d.handle_log_event(LogEvent("npc_victory", "P01", "Garrett"))
        self.assertEqual(self.d._rank("P01").recent, [])

    async def test_thorne_tells_how_spoils_and_rank_work(self) -> None:
        line = await self.d._hire_offer_line("P01", "hire_companion", {"companion_id": "sera"})
        self.assertIn(self.d.messages.format("offer_companion_spoils"), line)


if __name__ == "__main__":
    unittest.main()
