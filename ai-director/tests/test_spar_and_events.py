"""Practice duels, trial progress, reasons for low loot, short standoffs and the real merchant ambush."""

import pathlib
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src import combat_kits
from src.log_watcher import LogEvent, parse_line_event
from src.spar_desk import parse_spar
from src.worker_chat import asks_trial_status
from src.trial_desk import ActiveAscensionTrial
from src.world_director import ActiveRoamingNpc
from tests.fakes import FakeRcon, default_rcon_replies, make_director

OLD_JAR = "Unknown or incomplete command, see below for error"


def foe(npc_id: str, *, stance: str = "warning", trial: str = "", x: float = 5.0, squad: str = "") -> ActiveRoamingNpc:
    now = time.time()
    return ActiveRoamingNpc(
        npc_id=npc_id, mc_name=npc_id.capitalize(), display_name=npc_id, tag=f"mc1_npc_{npc_id}",
        dimension="minecraft:overworld", tier=1, is_bandit=npc_id != "rowan", stance=stance, spawned_at=now,
        last_interaction=now, x=x, y=70.0, z=0.0, trial_id=trial, squad_id=squad,
    )


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        replies = default_rcon_replies(players=["P01", "P02"])
        replies.update({"humanai spar check ": "SPAR_READY", "humanai spar start ": "SPAR_STARTED"})
        self.rcon = FakeRcon(replies=replies)
        self.d, self.mem, _, self.brain = await make_director(pathlib.Path(tmp.name), rcon=self.rcon)
        self.addAsyncCleanup(self.mem.close)
        for p in ("P01", "P02"):
            self.d.online_players.add(p)
            self.d.player_positions[p] = (0.0, 70.0, 0.0, "minecraft:overworld")
        nap = patch("src.world_director.asyncio.sleep", new=AsyncMock())
        nap.start()
        self.addCleanup(nap.stop)

    def said(self, key: str, **kw: object) -> bool:
        text = self.d.messages.format(key, **{"player": "P01", **kw}).replace("\n", "\\n")  # as JSON writes it
        return any(text in c for c in self.rcon.log)

    def sent(self, start: str) -> list[str]:
        return [c for c in self.rcon.log if c.startswith(start)]

    async def one_tick(self) -> None:
        async def stop(_now: float) -> None:
            self.d.stop()

        with patch.object(self.d, "refresh_world_snapshot", new=AsyncMock(return_value=True)), \
                patch.object(self.d, "_tick_builder_contracts", new=stop), \
                patch.object(self.d, "_maybe_spawn_natural_role_npc", new=AsyncMock()), \
                patch.object(self.d, "_maybe_spawn_roaming_npc", new=AsyncMock()), \
                patch.object(self.d, "_maybe_trigger_world_event", new=AsyncMock()), \
                patch.object(self.d, "get_roaming_pos", new=AsyncMock(return_value=(5.0, 70.0, 0.0))):
            await self.d.run_director_loop()


class TestSparWords(unittest.TestCase):
    NAMES = {"garrett": "garrett", "riven": "riven"}

    def test_only_an_order_starts_a_duel(self) -> None:
        for text, want in {
            "spar with me": ("order", "", 2),
            "I want to spar with Riven level 4": ("order", "riven", 4),
            "@valen let's spar, garrett, 5": ("order", "garrett", 5),
            "Riven, spar with me!": ("order", "riven", 2),
            "can you spar with me?": ("order", "", 2),
            "đấu tập với Riven mức 2": ("order", "riven", 2),
            "ta muốn đấu tập": ("order", "", 2),
            "cho toi dau tap muc 3": ("order", "", 3),
            "how does sparring work?": ("ask", "", 2),
            "đấu tập với Riven có mất đồ không?": ("ask", "riven", 2),
            "đấu tập là gì": ("ask", "", 2),
            "can you tell me about sparring": ("ask", "", 2),
        }.items():
            self.assertEqual(parse_spar(text, self.NAMES), want, text)
        for text in ("I don't want to spar", "đừng đấu tập", "he was sparring with Riven", "start trial 2", "hello", "spare me"):
            got = parse_spar(text, self.NAMES)
            self.assertTrue(got is None or got[0] == "ask", (text, got))

    def test_trial_question(self) -> None:
        for text in ("how long left?", "@valen how much time do I have?", "còn bao lâu nữa", "còn mấy tên nữa?"):
            self.assertTrue(asks_trial_status(text), text)
        self.assertFalse(asks_trial_status("long live the king"))


class TestTrialWords(unittest.TestCase):
    def test_other_how_long_questions_are_not_about_the_trial(self) -> None:
        for text in ("how long left?", "còn bao lâu nữa", "how many are left?", "how much time do I have"):
            self.assertTrue(asks_trial_status(text), text)
        for text in ("how long will the tunnel take?", "bao lâu nữa thì xong hầm?", "how long does the job last"):
            self.assertFalse(asks_trial_status(text), text)


class TestSpar(Base):
    async def test_order_brings_a_safe_opponent_and_the_end_gives_nothing(self) -> None:
        await self.d._handle_chat("P01", "!spar garrett 3")
        act = self.d.active_roaming["garrett"]
        self.assertEqual((act.spar_player, act.stance, act.fight_target), ("P01", "hostile", "P01"))
        self.assertIn("humanai spar start Garrett P01", self.rcon.log)
        # Never hostile before the mod protects the player, no camp, no spawn clock
        self.assertEqual(self.sent("humanai attach Garrett ")[0].split()[4], "patrol")
        self.assertFalse(self.sent("humanai stance Garrett hostile"))
        self.assertFalse(self.sent("humanai camp Garrett"))
        self.assertNotIn("p01", self.d.roaming_spawn_times)
        self.assertEqual(await self.d._is_player_protected_from_pvp_spawn("P01", time.time()), (True, "practice_duel"))
        self.assertTrue(self.said("spar_begins"))

        rep = await self.mem.get_reputation("P01")
        self.rcon.log.clear()
        await self.d.handle_log_event(LogEvent("spar_end", "P01", "Garrett|LOST"))
        self.assertEqual(self.d.active_roaming, {})
        self.assertIn("player Garrett kill", self.rcon.log)
        self.assertTrue(self.said("spar_lost"))
        self.assertFalse([c for c in self.rcon.log if c.startswith(("give ", "xp ")) or "summon minecraft:item" in c])
        self.assertEqual(await self.mem.get_reputation("P01"), rep)
        self.assertEqual(await self.mem.get_active_nemeses_for_player("P01"), [])
        self.assertNotIn("p01", self.d.post_death_grace_until)

        await self.d._handle_chat("P01", "!spar garrett 3")
        self.assertEqual(self.d.active_roaming, {}, "catch your breath first")

    async def test_the_level_not_the_gear_decides(self) -> None:
        hp = []
        for level in range(1, 6):
            self.rcon.log.clear()
            await self.mem.set_cooldown("spar:p01", 0)
            await self.d._handle_chat("P01", f"!spar riven {level}")
            hp.append(float(self.sent("attribute Riven minecraft:max_health")[0].split()[-1]))
            await self.d.handle_log_event(LogEvent("spar_end", "P01", "Riven|WON"))
        self.assertEqual(hp, sorted(set(hp)))

    async def test_old_jar_and_refusals_never_bring_anybody(self) -> None:
        for reply, key in ((OLD_JAR, "spar_unavailable"), ("", "spar_unavailable"), ("ERR in_combat", "spar_in_combat"),
                           ("ERR ground", "spar_ground"), ("ERR too_far", "spar_no_ground")):
            self.rcon.log.clear()
            self.rcon.replies["humanai spar check "] = reply
            await self.d._handle_chat("P01", "!spar riven 1")
            self.assertTrue(self.said(key), key)
            self.assertFalse(self.sent("player Riven spawn"))
        self.rcon.replies["humanai spar check "] = "SPAR_READY"
        self.rcon.replies["humanai spar start "] = OLD_JAR
        await self.d._handle_chat("P01", "!spar riven 1")
        self.assertEqual(self.d.active_roaming, {}, "an opponent the mod does not control is sent away")
        self.assertIn("humanai detach Riven", self.rcon.log)

    async def test_yielding_works_whoever_was_spoken_to_last_and_big_talk_ends_nothing(self) -> None:
        await self.d._handle_chat("P01", "!spar garrett 1")
        self.d._update_chat_session("P01", "role", "valen", "hello", time.time())
        for word, ends in (("enough", True), ("i yield", True), ("stop", True), ("dừng lại", True),
                           ("I will never surrender!", False), ("@garrett you are not good enough", False),
                           ("đừng hòng ta đầu hàng", False), ("@garrett enough", True)):
            self.rcon.log.clear()
            await self.d._handle_chat("P01", word, bypass_cooldown=True)
            self.assertEqual(bool(self.sent("humanai spar stop P01")), ends, word)

    async def test_no_practice_with_somebody_who_waits_for_his_toll(self) -> None:
        who = foe("garrett", stance="warning")
        who.warned_players.add("P01")
        self.d.active_roaming["garrett"] = who
        await self.d.start_spar("P01", "garrett", 1)
        self.assertTrue(self.said("spar_unsettled", npc=self.d.roaming_cfgs["garrett"]["display_name"]))
        self.assertIs(self.d.active_roaming["garrett"], who)

    async def test_list_busy_and_far_opponents(self) -> None:
        for order in ("!spar", "!spar nobody 3", "!spar riven 9", "!spar rowan", "!spar @a[distance=..5] 1"):
            self.rcon.log.clear()
            await self.d._handle_chat("P01", order)
            self.assertTrue(self.said("spar_help"), order)
            self.assertTrue(any("Garrett" in c for c in self.sent("tellraw P01")))
            self.assertFalse(self.sent("humanai spar"))
        self.d.active_roaming["riven"] = foe("riven", trial="t")
        await self.d._handle_chat("P01", "!spar riven")
        self.assertTrue(self.said("ascension_busy", npc=self.d.roaming_cfgs["riven"]["display_name"]))
        self.d.active_roaming["riven"] = foe("riven", x=200.0)
        await self.d._handle_chat("P01", "!spar riven")
        self.assertTrue(self.said("spar_elsewhere", npc=self.d.roaming_cfgs["riven"]["display_name"]))
        self.assertFalse(self.sent("humanai spar start"))

    async def test_words_to_a_bandit_and_to_valen(self) -> None:
        self.d.active_roaming["garrett"] = foe("garrett")
        await self.d._talk_to_roaming_npc("P01", self.d.active_roaming["garrett"], "do you spar with travelers?")
        self.assertTrue(self.said("spar_explained", npc="Garrett"))
        self.assertFalse(self.sent("humanai spar"))
        await self.d._talk_to_roaming_npc("P01", self.d.active_roaming["garrett"], "đấu tập với ta mức 4")
        self.assertEqual(self.d.active_roaming["garrett"].spar_player, "P01")
        await self.d._talk_to_role_npc("P02", "valen", "đấu tập với Riven mức 2")
        self.assertEqual(self.d.active_roaming["riven"].spar_player, "P02")
        self.assertEqual(self.brain.calls, [])

    async def test_only_the_challenger_ends_it_and_a_trial_waits(self) -> None:
        await self.d._handle_chat("P01", "!spar riven")
        act = self.d.active_roaming["riven"]
        await self.d._talk_to_roaming_npc("P02", act, "enough")
        await self.d._talk_to_roaming_npc("P01", act, "is that enough?")
        self.assertFalse(self.sent("humanai spar stop"))
        await self.d.start_ascension_trial("P01", 1)
        self.assertEqual(self.d.active_trials, {})
        await self.d._talk_to_roaming_npc("P01", act, "chịu thua")
        await self.d._handle_chat("P01", "!spar stop")
        self.assertEqual(self.sent("humanai spar stop"), ["humanai spar stop P01"] * 2)

    async def test_the_loop_leaves_a_duel_alone_but_ends_a_forgotten_one(self) -> None:
        await self.d._handle_chat("P01", "!spar garrett")
        self.rcon.log.clear()
        await self.one_tick()
        self.assertIn("garrett", self.d.active_roaming)
        self.assertFalse(self.sent("execute at Garrett run tellraw"), "no toll, no threat")
        self.d._stop.clear()
        self.d.active_roaming["garrett"].spawned_at -= 500.0
        await self.one_tick()
        self.assertEqual(self.d.active_roaming, {})

    async def test_a_restart_ends_the_duel_and_sends_the_npc_home(self) -> None:
        def stop(_cmd: str) -> str:
            self.rcon.replies["list"] = "There are 1 of a max of 20 players online: P01"
            return "SPAR_STOPPED Riven"

        self.rcon.replies.update({"list": "There are 2 of a max of 20 players online: P01, Riven", "humanai spar stop": stop})
        await self.d.startup_cleanup()
        self.assertIn("player Riven kill", self.rcon.log)
        self.assertNotIn("riven", self.d.active_roaming)

    def test_log_line(self) -> None:
        ev = parse_line_event("[12:00:00] [Server thread/INFO] (mc1-human-ai) [MC1-HUMAN-AI] SPAR_END Riven VS P01 WON")
        self.assertEqual((ev.kind, ev.player, ev.text), ("spar_end", "P01", "Riven|WON"))
        fake = parse_line_event("[12:00:00] [Server thread/INFO]: <P02> [MC1-HUMAN-AI] SPAR_END Riven VS P01 WON")
        self.assertEqual(fake.kind, "chat")


class TestTrialProgress(Base):
    async def test_progress_question_and_reminder(self) -> None:
        for nid in ("vanguard", "duskshot", "acolyte"):
            self.d.active_roaming[nid] = foe(nid, stance="hostile", trial="t")
        trial = ActiveAscensionTrial(
            "t", "P01", 3, "minecraft:overworld", {"vanguard", "duskshot", "acolyte"}, time.time() - 299.0, total=3
        )
        self.d.active_trials["t"] = trial
        await self.d.handle_log_event(LogEvent("npc_killed", "P01", "Vanguard|FULL"))
        await self.d.handle_log_event(LogEvent("npc_killed", "env", "Duskshot|NONE"))
        bars = self.sent("title P01 actionbar")
        self.assertIn("1 of 3 down, 16 minutes left.", bars[0])
        self.assertIn("2 of 3 down, 16 minutes left.", bars[1])
        for ask in ("!trial", "how long left?"):
            self.rcon.log.clear()
            await self.d._handle_chat("P01", ask)
            self.assertTrue(self.said("ascension_progress", down=2, total=3, wave=1, waves=1, Step="Wave", time="16 minutes"), ask)
        self.rcon.log.clear()
        await self.d._handle_chat("P02", "how long left?")
        self.assertFalse(self.sent("tellraw"))
        trial.started_at = time.time() - 1021.0
        await self.d._cleanup_stale_trials(time.time())
        await self.d._cleanup_stale_trials(time.time())
        self.assertEqual(len(self.sent("tellraw P01")), 1, "one reminder")
        self.assertTrue(self.said("ascension_reminder", down=2, total=3, time="3 minutes"))


class TestLowLoot(Base):
    async def kill(self, mode: str, by: str = "P01") -> list[str]:
        self.rcon.log.clear()
        self.d.active_roaming["garrett"] = foe("garrett", stance="hostile")
        with patch("src.world_director.roll_loot_drops", return_value=[]):
            await self.d.handle_log_event(LogEvent("npc_killed", by, f"Garrett|{mode}"))
        return self.sent("tellraw P01")

    async def test_one_reason_per_kill(self) -> None:
        npc = self.d.roaming_cfgs["garrett"]["display_name"]
        self.d._rank("P01").level = 3  # a new rank is told in a line of its own
        self.assertEqual(len(await self.kill("FULL")), 2)
        self.assertTrue(self.said("pvp_defeated", npc=npc))
        self.assertEqual(len(await self.kill("FULL")), 2, "outcome and spoils, no third line")
        self.assertTrue(self.said("spoils_thin", npc=npc))
        await self.kill("BASIC_ONLY")
        self.assertTrue(self.said("npc_wilds_death", npc=npc))
        self.assertEqual(len(await self.kill("NONE")), 1)
        self.assertTrue(self.said("spoils_none", npc="garrett"))
        self.assertEqual(await self.kill("NONE", by="env"), [], "nobody fought it")
        ally = foe("sera", stance="follow")
        ally.is_companion, ally.owner_player = True, "P01"
        self.d.active_roaming["sera"] = ally
        self.assertEqual(len(await self.kill("NONE", by="env")), 1, "his companion did the work")


class TestStandoffAndAmbush(Base):
    async def test_standoff_ends_after_two_quiet_minutes(self) -> None:
        self.d.player_positions["P02"] = (900.0, 70.0, 0.0, "minecraft:overworld")
        self.d.player_positions["P01"] = (20.0, 70.0, 0.0, "minecraft:overworld")
        for quiet, met, stays in ((60.0, True, True), (130.0, False, True), (130.0, True, False)):
            act = self.d.active_roaming["garrett"] = foe("garrett")
            if met:
                act.warned_players = {"P01", "P02"}
                act.warned_at = {"P01": time.time(), "P02": time.time()}
            else:
                self.d.player_positions["P01"] = (60.0, 70.0, 0.0, "minecraft:overworld")
            act.last_interaction -= quiet
            self.d._stop.clear()
            await self.one_tick()
            self.assertEqual("garrett" in self.d.active_roaming, stays, (quiet, met))
        self.assertTrue(self.said("bandit_slipped_away", npc=self.d.roaming_cfgs["garrett"]["display_name"]))
        friend = foe("rowan", stance="friendly")
        friend.warned_players, friend.last_interaction = {"P01"}, time.time() - 600.0
        self.assertFalse(self.d._standoff_is_over(friend, time.time()))

    async def test_bandits_strike_the_merchant_and_stop_when_the_event_fades(self) -> None:
        self.d.first_player_seen_at = 1.0
        self.d.last_world_event_at = 1.0
        self.d.role_cfgs = {"barnaby": self.d.role_cfgs["barnaby"]}
        self.d._rank("P01").level = self.d._rank("P02").level = 1
        with patch.object(self.d, "player_power", new=AsyncMock(return_value=200.0)), \
                patch.object(self.d, "_is_player_protected_from_pvp_spawn", new=AsyncMock(return_value=(False, ""))), \
                patch.object(self.d, "_is_player_near_bell", new=AsyncMock(return_value=False)):
            await self.d._maybe_trigger_world_event(time.time())
            event = self.d.active_world_event
            self.assertEqual(event.kind, "merchant_ambush")
            alone = combat_kits.build_loadout(self.d.roaming_cfgs["garrett"], 200.0)[2]["power"]
            self.assertLess(self.d.active_roaming["garrett"].power, 0.8 * alone, "two at once, neither at full strength")
            self.assertEqual(
                {c.split()[2] for c in self.sent("humanai raid") if c.endswith(" Barnaby")}, {"Garrett", "Riven"}
            )
            act = self.d.active_roaming["garrett"]
            act.warned_players, act.last_interaction = {"P01"}, 1.0
            self.assertFalse(self.d._standoff_is_over(act, time.time()), "the assault goes on")
            self.rcon.log.clear()
            event.started_at -= 601.0
            await self.d._maybe_trigger_world_event(time.time())
        self.assertIsNone(self.d.active_world_event)
        self.assertEqual(set(self.sent("humanai raid")), {"humanai raid Garrett none", "humanai raid Riven none"})
        self.assertIn("barnaby", self.d.active_roles)

    async def test_squads_and_the_crimson_hunt_respect_rank_and_power(self) -> None:
        self.d.first_player_seen_at = 1.0
        await self.mem.set_kv("world_era", "ascendant")  # another player got this far
        met: list[tuple[str, int]] = []

        async def body(**kw: object) -> None:
            met.append((kw["cfg"]["id"], kw.get("ascension_tier", 0)))  # type: ignore[index]

        with patch.object(self.d, "_is_player_protected_from_pvp_spawn", new=AsyncMock(return_value=(False, ""))), \
                patch.object(self.d, "_is_player_near_bell", new=AsyncMock(return_value=False)), \
                patch.object(self.d, "_query_daytime", new=AsyncMock(return_value=18000)), \
                patch.object(self.d, "_spawn_adaptive_fake_player", new=body), \
                patch("src.world_director.random.random", return_value=0.0), \
                patch("src.world_director.random.sample", side_effect=lambda pool, _n: list(pool)):
            for rank, power, squad, hunters in (
                (0, 480.0, False, set()), (2, 159.0, False, {"corvus", "riven"}), (3, 480.0, True, {"vexia", "corvus", "duskshot", "riven"}),
            ):
                with self.subTest(rank=rank), patch.object(self.d, "player_power", new=AsyncMock(return_value=power)):
                    self.d._rank("P01").level = self.d._rank("P02").level = rank
                    met.clear()
                    await self.d.spawn_roaming_near_player("P01", now=time.time())
                    self.assertEqual(("vanguard", 3) in met, squad)
                    self.assertTrue(met or self.d._boss_dares, "somebody still comes")
                    met.clear()
                    self.d.last_world_event_at = 0.0
                    with patch.object(self.d, "role_cfgs", {}):
                        await self.d._maybe_trigger_world_event(time.time())
                    self.assertEqual({n for n, _ in met}, hunters)

    async def test_an_event_that_brings_nobody_is_tried_again_soon(self) -> None:
        self.d.first_player_seen_at = self.d.last_world_event_at = 1.0
        asked: list[str] = []
        ground = False

        async def merchant(_player: str, npc_id: str, **_kw: object) -> bool:
            asked.append(npc_id)
            if ground:
                self.d.active_roles[npc_id] = SimpleNamespace(x=30.0, y=70.0, z=0.0)
            return ground

        now = time.time()
        with patch.object(self.d, "_is_player_protected_from_pvp_spawn", new=AsyncMock(return_value=(False, ""))), \
                patch.object(self.d, "_is_player_near_bell", new=AsyncMock(return_value=False)), \
                patch.object(self.d, "_spawn_adaptive_fake_player", new=AsyncMock(return_value=None)), \
                patch.object(self.d, "spawn_single_role_npc_near", new=merchant), \
                patch("src.world_director.random.random", return_value=0.0), \
                patch("src.world_director.random.sample", side_effect=lambda pool, _n: list(pool)[-2:]):
            await self.d._maybe_trigger_world_event(now)
            self.assertIsNone(self.d.active_world_event)
            tries = len(asked)
            await self.d._maybe_trigger_world_event(now + 60.0)
            self.assertEqual(len(asked), tries, "not on every tick")
            ground = True
            await self.d._maybe_trigger_world_event(now + 301.0)
            self.assertEqual(self.d.active_world_event.kind, "grand_caravan")
            self.assertEqual(self.d.last_world_event_at, now + 301.0)
        self.assertNotIn("vesper", asked, "she trades in the Nether")

    async def test_a_merchant_without_bandits_uses_up_the_event(self) -> None:
        self.d.first_player_seen_at = self.d.last_world_event_at = 1.0
        now = time.time()

        async def merchant(_player: str, npc_id: str, **_kw: object) -> bool:
            self.d.active_roles[npc_id] = SimpleNamespace(x=30.0, y=70.0, z=0.0)
            return True

        with patch.object(self.d, "_is_player_protected_from_pvp_spawn", new=AsyncMock(return_value=(False, ""))), \
                patch.object(self.d, "_is_player_near_bell", new=AsyncMock(return_value=False)), \
                patch.object(self.d, "_spawn_adaptive_fake_player", new=AsyncMock(return_value=None)), \
                patch.object(self.d, "spawn_single_role_npc_near", new=merchant), \
                patch("src.world_director.random.random", return_value=0.9):
            for later in (0.0, 301.0, 602.0):
                await self.d._maybe_trigger_world_event(now + later)
        self.assertEqual(len(self.d.active_roles), 1, "no second merchant every five minutes")


if __name__ == "__main__":
    unittest.main()
