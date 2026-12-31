"""Ascension Trials: waves, going on after a defeat, the place, all at once, more fighters, announced boss moves."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.combat_power import FOLLOW_AT, npc_power, ratio_for
from src.log_watcher import LogEvent, parse_line_event
from src.loot_and_combat import run_tactical_combat_tick
from src.trial_desk import TRIAL_SHARE, TRIAL_WAITS_SEC, TRIAL_WIN, trial_tier, trial_way
from src.worker_chat import is_trial_order
from src.world_director import ActiveRoamingNpc
from tests.fakes import FakeRcon, default_rcon_replies, make_director

GOOD = "ARENA columns=441 open=430 drop=0 lava=0 water=0 built=0 beds=0"
ARENA = "execute in minecraft:overworld run humanai arena"


class TestTrials(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.health: dict[str, float] = {}
        self.kit = (329.0, 4)  # combat power and armour grade of the player
        await self.boot()

    async def boot(self) -> None:
        replies = default_rcon_replies()
        base = replies["data get entity "]
        replies["data get entity "] = lambda c: (
            f"x has the following entity data: {self.health[c.split()[3]]}f"
            if c.endswith("Health") and c.split()[3] in self.health else base(c)
        )
        replies[ARENA] = GOOD
        self.d, self.mem, self.rcon, _ = await make_director(Path(self.td.name), rcon=FakeRcon(replies=replies))
        self.addAsyncCleanup(self.mem.close)
        self.d.player_positions = {"P01": (0.5, 70.0, 0.5, "minecraft:overworld")}
        self.d.online_players = {"P01"}

        self.d.player_power = AsyncMock(side_effect=lambda _p: self.kit[0])
        self.d._armor_look = lambda _p: self.kit[1]
        self.shares: dict[str, float] = {}

        async def spawn(*, player, cfg, trial_id="", squad_id="", forced_stance="", share=1.0, **_):
            self.shares[cfg["id"]] = share
            act = ActiveRoamingNpc(
                cfg["id"], str(cfg["mc_name"]), cfg["display_name"], "", "minecraft:overworld", 3, True, forced_stance,
                time.time(), time.time(), 0, 70, 0, squad_id=squad_id, trial_id=trial_id,
                combat_state={"max_health": 40.0}, fight_target=player,
                built_for=self.kit[0], built_look=self.kit[1],
                equipment={s: f"minecraft:{('leather', 'chainmail', 'iron', 'diamond', 'netherite')[self.kit[1]]}_{p}" for s, p in (("chest", "chestplate"), ("legs", "leggings"), ("feet", "boots"))},
            )
            self.d.active_roaming[cfg["id"]] = act
            return act

        self.d._spawn_adaptive_fake_player = spawn

    async def unlock(self, tier: int) -> None:
        await self.mem.record_ascension_clear("P01", tier)

    async def kill(self, name: str) -> None:
        await self.d.handle_log_event(LogEvent("npc_killed", "P01", f"{name}|FULL"))

    async def tick(self, after: float = 0.0) -> None:
        await self.d._cleanup_stale_trials(time.time() + after)

    def foes(self) -> set[str]:
        return {n for n, a in self.d.active_roaming.items() if a.trial_id}

    def said(self, text: str) -> bool:
        return any(text in c for c in self.rcon.log)

    async def test_the_same_foe_brings_one_bounty_a_day(self) -> None:
        await self.unlock(2)
        for way in ("in waves", "one on one", "in waves"):
            await self.d.start_ascension_trial("P01", 3, message=way)
            self.assertIn("vanguard", self.foes(), way)
            await self.kill("Vanguard")
            tr = self.d._trial_of("P01")
            await self.d._pause_trial(tr.trial_id, "")
        self.assertEqual(await self.mem.count_unclaimed_bounties("P01"), 1)

    async def test_second_foe_joins_at_half_health(self) -> None:
        await self.unlock(1)
        await self.d.start_ascension_trial("P01", 2, message="in waves")
        self.assertTrue(self.said("Trial II: Vanguard, joined by Duskshot at half health"))
        self.assertTrue(self.said("Tide Armor Trim"), "the prize is told before the fight")
        self.health["Vanguard"] = 25.0
        await self.tick()
        self.assertEqual(self.foes(), {"vanguard"})
        self.health["Vanguard"] = 19.0
        await self.tick()
        self.assertEqual(self.foes(), {"vanguard", "duskshot"})
        await self.kill("Vanguard")
        self.assertTrue(self.d.active_trials)
        await self.kill("Duskshot")
        self.assertFalse(self.d.active_trials)
        self.assertEqual((await self.mem.get_ascension("P01"))["highest_tier"], 2)

    async def test_second_foe_comes_even_when_the_first_falls_at_once(self) -> None:
        await self.unlock(1)
        await self.d.start_ascension_trial("P01", 2, message="in waves")
        await self.kill("Vanguard")
        self.assertEqual(self.foes(), {"duskshot"})

    async def test_boss_waits_twenty_seconds_and_the_prize_is_paid_once(self) -> None:
        await self.unlock(3)
        await self.d.start_ascension_trial("P01", 4, message="in waves")
        self.assertEqual(self.foes(), {"ignis"})
        await self.kill("Ignis")
        self.assertTrue(self.said("Wave 1 of 2 is down. Eat and mend: 20 seconds."))
        self.assertTrue(self.d._awaited_in_trial("valkyr"), "no random visit takes him away")
        await self.tick(15)
        self.assertEqual(self.foes(), set())
        await self.tick(21)
        self.assertEqual(self.foes(), {"valkyr"})
        await self.kill("Valkyr")
        gives = [c for c in self.rcon.log if c == "give P01 minecraft:netherite_upgrade_smithing_template 1"]
        self.assertEqual(len(gives), 1)
        self.assertEqual(await self.mem.get_owed(), [])
        self.assertFalse((await self.mem.check_cooldown("trial:p01:4"))[0])

    async def test_lost_trial_goes_on_at_its_wave_also_after_a_restart(self) -> None:
        await self.unlock(2)
        await self.d.start_ascension_trial("P01", 3, message="in waves")
        await self.kill("Vanguard")
        await self.tick(1)
        self.assertEqual(self.foes(), {"duskshot", "acolyte"})
        await self.d.handle_log_event(LogEvent("death", "P01", "P01 was slain by Duskshot"))
        self.assertEqual(self.foes(), set())
        self.assertTrue(self.said("P01 fell.\\nTrial III waits at wave 2 of 2 (Duskshot and Acolyte) for 10 minutes."))
        await self.d.start_ascension_trial("P01")
        self.assertEqual(self.foes(), {"duskshot", "acolyte"})
        self.assertTrue(self.said("goes on at wave 2 of 2"))

        await self.mem.close()  # killed in the middle of wave 2
        await self.boot()
        await self.d._load_trial_desk()
        self.assertTrue(self.said("player Duskshot kill"))
        await self.tick()
        self.assertTrue(self.said("Trial III waits at wave 2 of 2"))
        await self.d.start_ascension_trial("P01")
        self.assertEqual(self.foes(), {"duskshot", "acolyte"})
        await self.d._trial_player_fell("P01")
        self.d._trial_saves["p01"]["until"] -= TRIAL_WAITS_SEC + 1
        await self.d.start_ascension_trial("P01", 3, message="in waves")
        self.assertEqual(self.foes(), {"vanguard"}, "after ten minutes it starts anew")

    async def test_ranks_and_mercy_stay_out_and_a_foe_leaves_its_gear_once_a_day(self) -> None:
        await self.unlock(1)
        await self.d.start_ascension_trial("P01", 2, message="in waves")
        await self.d._promise_mercy(self.d.active_roaming["vanguard"], "P01")
        self.assertFalse(self.said("humanai mercy arm"))
        with patch.object(self.d, "_drop_roaming_loot", wraps=self.d._drop_roaming_loot) as loot:
            await self.kill("Vanguard")
            self.assertFalse(loot.call_args.kwargs["basic_only"])
            await self.d.handle_log_event(LogEvent("death", "P01", "P01 was slain by Duskshot"))
            await self.d.handle_log_event(LogEvent("npc_victory", "P01", "Duskshot"))
            for order in ("start trial", "trial 2 all at once", "trial 2 1v1", "trial 2 in waves"):  # going on, other ways, anew
                self.d._trial_saves.pop("p01", None) if order == "trial 2 in waves" else None
                await self.d.start_ascension_trial("P01", 2, message=order)
                await self.kill("Vanguard")
                self.assertTrue(loot.call_args.kwargs["basic_only"], order)
                await self.d._trial_player_fell("P01")
        self.assertEqual(self.d._rank("P01").recent, type(self.d._rank("P01"))().recent)

    async def test_walking_away_pauses_the_trial(self) -> None:
        await self.d.start_ascension_trial("P01", 1)
        self.d.player_positions["P01"] = (90.0, 70.0, 0.5, "minecraft:overworld")
        await self.tick()
        self.assertTrue(self.foes(), "a moment outside is fine")
        await self.tick(11)
        self.assertFalse(self.foes())
        self.assertIsNotNone(self.d._waiting_trial("P01"))

    async def test_a_fight_that_drifts_away_goes_on(self) -> None:
        await self.d.start_ascension_trial("P01", 1)
        self.d.player_positions["P01"] = (90.0, 70.0, 0.5, "minecraft:overworld")
        self.d.active_roaming["kaelen"].x = 70.0
        for after in (0, 11, 22):
            await self.tick(after)
        self.assertTrue(self.foes(), "he chases his foe, he does not run")
        self.assertTrue(self.said("humanai arena 90 70 0 64 "), "no block changes where they fight now")

    async def test_kill_counts_when_the_body_is_gone_before_the_news(self) -> None:
        await self.d.start_ascension_trial("P01", 1)
        with patch.object(self.d, "get_roaming_pos", return_value=None):
            await self.d._director_tick(1)
        await self.kill("Kaelen")
        self.assertEqual((await self.mem.get_ascension("P01"))["highest_tier"], 1)

    async def test_prize_noted_before_a_crash_is_not_won_twice(self) -> None:
        await self.d.start_ascension_trial("P01", 1)
        with patch.object(self.d, "_finish_win", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            await self.d._win_trial(self.d._trial_of("P01"))
        await self.mem.close()
        await self.boot()
        await self.d._load_trial_desk()
        self.assertEqual((await self.mem.get_ascension("P01"))["highest_tier"], 1)
        self.assertFalse((await self.mem.check_cooldown("trial:p01:1"))[0])
        self.assertEqual(len(await self.mem.get_owed()), 3)

    async def test_a_trial_can_be_fought_at_once_again_but_pays_nothing(self) -> None:
        await self.d.start_ascension_trial("P01", 1)
        await self.kill("Kaelen")
        paid, clears = await self.mem.get_reputation("P01"), await self.mem.get_ascension("P01")
        _, wait = await self.mem.check_cooldown("trial:p01:1")
        for _ in range(2):
            self.rcon.log.clear()
            await self.d.start_ascension_trial("P01", 1)
            self.assertEqual(self.foes(), {"kaelen"})
            self.assertTrue(self.said("No prize, no spoils this time: the reward rests for 24h 0m") or self.said("the reward rests for 23h 59m"))
            self.assertFalse(self.said("Spire Armor Trim"))
            await self.kill("Kaelen")
            self.assertFalse(self.d.active_trials)
            self.assertTrue(self.said("P01 beat Trial I again."))
            self.assertFalse([c for c in self.rcon.log if c.startswith(("give ", "xp add")) or "summon minecraft:item" in c or "experience_orb" in c])
        self.assertEqual(await self.mem.get_reputation("P01"), paid)
        self.assertEqual(await self.mem.get_ascension("P01"), clears)
        self.assertEqual(await self.mem.count_unclaimed_bounties("P01"), 1)
        self.assertLessEqual((await self.mem.check_cooldown("trial:p01:1"))[1], wait, "a win that pays nothing starts no new wait")
        self.assertEqual(self.d._trial_saves, {})
        await self.mem.set_cooldown("trial:p01:1", 0)
        await self.d.start_ascension_trial("P01", 1)
        await self.kill("Kaelen")
        self.assertTrue(self.said("give P01 minecraft:spire_armor_trim_smithing_template 1"), "rested: it pays again")

    async def test_place_is_judged_and_the_answer_says_what_to_do(self) -> None:
        for look, words in (
            ("open=430 drop=0 lava=5 water=0 built=0 beds=0", "lava beside you"),
            ("open=300 drop=40 lava=0 water=0 built=0 beds=0", "deep fall"),
            ("open=200 drop=0 lava=0 water=200 built=0 beds=0", "Too much water"),
            ("open=90 drop=0 lava=0 water=0 built=0 beds=0", "only 20 percent"),
            ("open=430 drop=0 lava=0 water=0 built=30 beds=1", "start trial anyway"),
        ):
            self.rcon.log.clear()
            self.rcon.replies[ARENA] = f"ARENA columns=441 {look}"
            await self.d.start_ascension_trial("P01", 1)
            self.assertTrue(self.said(words), words)
            self.assertFalse(self.foes())
        await self.d.start_ascension_trial("P01", 1, message="start trial here anyway")
        self.assertEqual(self.foes(), {"kaelen"})
        self.assertTrue(self.said("humanai arena 0 70 0 64 "), "no NPC changes a block on this ground")

    async def test_an_order_is_never_met_with_silence(self) -> None:
        with patch.object(self.d, "get_player_pos", side_effect=[None, (0.5, 70.0, 0.5, "minecraft:overworld")] * 2):
            await self.d.start_ascension_trial("P01", 1)
        self.assertEqual(self.foes(), {"kaelen"})
        await self.d._trial_player_fell("P01")
        with patch.object(self.d, "get_player_pos", return_value=None):
            await self.d.start_ascension_trial("P01", 1)
        self.assertTrue(self.said("Ask again"))

    async def test_older_mod_cannot_look_at_the_place(self) -> None:
        self.rcon.replies[ARENA] = "Unknown or incomplete command"
        await self.d.start_ascension_trial("P01", 1)
        self.assertEqual(self.foes(), {"kaelen"})

    async def test_all_at_once_pays_more(self) -> None:
        await self.unlock(4)
        await self.d.start_ascension_trial("P01", 5, message="trial 5 all at once")
        self.assertEqual(self.foes(), {"vanguard", "acolyte", "malrec"})
        self.assertTrue(self.said("best with two fighters or more"))
        for foe in ("Malrec", "Vanguard", "Acolyte"):
            await self.kill(foe)
        for item in ("heavy_core", "netherite_ingot", "Crownbreaker of P01"):
            self.assertTrue(any("give P01" in c and item in c for c in self.rcon.log), item)

    async def test_iron_wins_no_netherite_and_a_better_kit_for_the_last_foe_changes_nothing(self) -> None:
        await self.unlock(3)
        self.kit = (100.0, 2)
        await self.d.start_ascension_trial("P01", 4, message="in waves")
        self.assertTrue(self.said("Netherite and the Heavy Core need foes in netherite: they dress like you."))
        self.assertFalse(self.said("Netherite Upgrade Template"), "nothing is promised that he will not get")
        await self.kill("Ignis")
        self.kit = (329.0, 4)
        await self.tick(21)
        await self.d._trial_player_fell("P01")
        await self.d.start_ascension_trial("P01")
        await self.kill("Valkyr")
        self.assertTrue(self.said("give P01 minecraft:golden_apple 3"))
        self.assertFalse(any("give" in c and "netherite" in c for c in self.rcon.log))

    async def test_who_comes_back_better_equipped_wins_the_whole_prize(self) -> None:
        await self.unlock(3)
        self.kit = (100.0, 2)
        await self.d.start_ascension_trial("P01", 4, message="in waves")
        await self.d._trial_player_fell("P01")
        self.kit = (329.0, 4)
        await self.d.start_ascension_trial("P01")
        await self.kill("Ignis")
        await self.tick(21)
        await self.kill("Valkyr")
        self.assertTrue(self.said("give P01 minecraft:netherite_upgrade_smithing_template 1"))

    async def test_half_health_follows_what_the_mod_added_for_a_helper(self) -> None:
        """The mod alone raises the health for further fighters; doing it here as well made 1.96 times of it."""
        await self.unlock(1)
        self.rcon.replies["attribute Vanguard minecraft:max_health get"] = "Base value of attribute Max Health for entity Vanguard is 56.0"
        await self.d.start_ascension_trial("P01", 2, message="in waves")
        self.health["Vanguard"] = 29.0
        await self.tick()
        self.assertEqual(self.foes(), {"vanguard"})
        self.health["Vanguard"] = 28.0
        await self.tick()
        self.assertEqual(self.foes(), {"vanguard", "duskshot"})
        self.assertFalse(self.said("max_health base set"))

    async def test_foes_are_built_for_the_target_of_the_trial_and_change_no_other_odds(self) -> None:
        await self.unlock(3)
        await self.d.start_ascension_trial("P01", 4, message="in waves")
        await self.kill("Ignis")
        await self.tick(21)
        for nid in ("ignis", "valkyr"):  # one is a boss, the other only hard: the trial makes them equal
            group = self.d.roaming_cfgs[nid]["difficulty"]
            self.assertAlmostEqual(npc_power(FOLLOW_AT, group, share=self.shares[nid]) / FOLLOW_AT, TRIAL_SHARE[4][nid] * ratio_for(TRIAL_WIN[4]), 2)
        for won in (True, False):
            await self.d.handle_log_event(LogEvent("match_report", "system", json.dumps({"bot": "Valkyr", "player": "P01", "won": won})))
        self.assertEqual(await self.mem.recent_results("P01"), [])
        self.d._trial_fights.clear()
        await self.d.handle_log_event(LogEvent("match_report", "system", '{"bot": "Valkyr", "player": "P01", "won": true}'))
        self.assertEqual(await self.mem.recent_results("P01"), [1])

    async def test_opener_asks_which_way_and_one_on_one_brings_them_one_by_one(self) -> None:
        await self.unlock(4)
        await self.d._handle_chat("P01", "!trial 5")
        self.assertFalse(self.foes())
        self.assertTrue(self.said("In waves, one on one with a rest between, or all at once"))
        self.assertTrue(self.said("best with two fighters or more"))
        await self.d._handle_chat("P01", "đánh tay đôi nhé")
        for k, foe in enumerate(("vanguard", "acolyte", "malrec")):
            if k:
                self.assertTrue(self.said(f"Foe {k} of 3 is down. Eat and mend: 20 seconds."))
                await self.tick(15)
                self.assertEqual(self.foes(), set(), "a rest before everybody")
                await self.tick(21)
            self.assertEqual(self.foes(), {foe})
            if foe == "acolyte":  # lost and restarted: the same way, the same foe
                await self.d._trial_player_fell("P01")
                await self.mem.close()
                await self.boot()
                await self.d._load_trial_desk()
                await self.d._handle_chat("P01", "!trial")
                self.assertEqual(self.foes(), {foe})
                self.assertTrue(self.said("goes on at foe 2 of 3"))
            await self.kill(foe.capitalize())
        self.assertTrue(any("Crownbreaker" in c for c in self.rcon.log))
        self.assertFalse(any("netherite_ingot" in c for c in self.rcon.log), "the larger prize is for all at once")

    async def test_words_for_the_way_and_the_number_of_the_trial(self) -> None:
        for text, tier, way in (
            ("!trial 3 1v1", 3, "duel"), ("start trial 1 vs 1", None, "duel"), ("trial 2 one at a time", 2, "duel"),
            ("mở trial 3 lần lượt từng người", 3, "duel"), ("từng người một", None, "duel"), ("đánh tay đôi", None, "duel"),
            ("1 chọi 1", None, "duel"), ("duel them", None, "duel"), ("one on one", None, "duel"),
            ("trial 5 in waves", 5, "waves"), ("in turns", None, "waves"), ("luân phiên", None, "waves"), ("theo đợt", None, "waves"),
            ("trial 4 all at once", 4, "together"), ("tất cả cùng lúc", None, "together"), ("start trial 2 here", 2, ""),
        ):
            self.assertEqual((trial_tier(text), trial_way(text)), (tier, way), text)
        for text in ("trial 3 1v1", "trial 3 one on one", "trial 2 theo đợt", "mở trial 3 1v1 ở đây"):
            self.assertTrue(is_trial_order(text), text)

    async def test_other_talk_and_a_no_after_the_question_open_nothing(self) -> None:
        await self.unlock(1)
        await self.d.start_ascension_trial("P01", 2)
        for text in ("what is one on one?", "nice weather"):
            await self.d._handle_chat("P01", text)
            self.assertFalse(self.foes(), text)
        await self.d._handle_chat("P01", "no")
        self.assertTrue(self.said("The trial will keep"))
        await self.d._handle_chat("P01", "one on one")
        self.assertFalse(self.foes(), "the question is closed")
        await self.d.start_ascension_trial("P01", 2)
        await self.d._handle_chat("P01", "yes")
        self.assertEqual(self.foes(), {"vanguard"})
        self.assertTrue(self.said("joined by Duskshot at half health"), "a plain yes takes the waves")
        await self.d.start_ascension_trial("P01", 1)

    async def test_god_opens_a_trial_where_the_player_stands(self) -> None:
        for text in ("@god open the trial here", "@god mở trial ở đây"):
            await self.d._handle_chat("P01", text)
            self.assertEqual(self.foes(), {"kaelen"}, text)
            await self.d._trial_player_fell("P01")

    async def test_wishing_to_win_a_trial_opens_none(self) -> None:
        for text in ("@god I want to win the trial", "@god how do I open a trial?", "@god tôi muốn thắng thử thách"):
            await self.d._handle_chat("P01", text)
            self.assertFalse(self.foes(), text)

    async def test_absent_herald_is_called_by_letter(self) -> None:
        await self.d._handle_chat("P01", "Valen, open a trial here")
        self.assertFalse(self.foes())
        self.assertEqual(self.d._pending_hire_offers["p01"]["tool"], "letter")

    async def test_boss_effects_are_announced_and_missed_from_afar(self) -> None:
        cfg = self.d.roaming_cfgs["malrec"]
        self.d.active_roaming["malrec"] = act = await self.d._spawn_adaptive_fake_player(player="P01", cfg=cfg)
        self.rcon.replies["humanai warn "] = "WARN_OK Malrec spell_dark"

        async def ability() -> None:
            self.rcon.log.clear()
            await run_tactical_combat_tick(self.rcon, "malrec", "Malrec", cfg, (0, 70, 0), "P01", 3.0, act.combat_state)

        self.health["Malrec"] = 40.0
        await ability()
        self.assertTrue(self.said("humanai warn Malrec 20 spell_dark"))
        self.assertFalse(self.said("effect give"))
        line = "[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] BIG_MOVE Malrec spell_dark LAND"
        await self.d.handle_log_event(parse_line_event(line))
        self.assertIn("execute at Malrec run effect give @a[name=P01,distance=..5.5] minecraft:darkness 4 0 false", self.rcon.log)
        await self.d.handle_log_event(parse_line_event(line))
        self.assertEqual(sum("darkness" in c for c in self.rcon.log), 1)

        self.health["Malrec"] = 20.0  # a heavy blow breaks off the collapse, so he tries again
        await ability()
        await self.d.handle_log_event(parse_line_event(line.replace("spell_dark LAND", "spell_collapse CANCEL")))
        self.assertFalse(self.said("levitation"))
        await ability()
        await self.d.handle_log_event(parse_line_event(line.replace("spell_dark", "spell_collapse")))
        self.assertTrue(self.said("levitation"))

    async def test_older_mod_still_warns_and_kaelen_calls_one_wraith(self) -> None:
        cfg = self.d.roaming_cfgs["kaelen"]
        self.health["Kaelen"] = 10.0
        self.rcon.replies["humanai warn "] = "Unknown or incomplete command"
        with patch("src.loot_and_combat.asyncio.sleep") as wait:
            await run_tactical_combat_tick(self.rcon, "kaelen", "Kaelen", cfg, (0, 70, 0), "P01", 3.0, {"max_health": 40.0})
        wait.assert_any_call(1.0)
        self.assertEqual(sum("summon minecraft:skeleton" in c for c in self.rcon.log), 1)


if __name__ == "__main__":
    unittest.main()
