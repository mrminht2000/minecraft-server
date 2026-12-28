"""Letters to Guild merchants, settling in the village, return for finished tasks, real prices (A1, A4, B3, B4)."""

import pathlib
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from src.guild_desk import GAME_DAY_SEC, LETTER_FEE, RESIDENT_MAX, parse_call, parse_settling
from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from src.world_director import ActiveRoamingNpc, ActiveRoleNpc, ActiveWorldEvent
from tests.fakes import FakeRcon, default_rcon_replies, make_director

OW = "minecraft:overworld"
EM = "minecraft:emerald"


class GuildCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.bags = {"P01": {EM: 20}, "P02": {EM: 20}}
        self.where = {"P01": (0.5, 70.0, 0.5), "P02": (3.5, 70.0, 0.5)}
        self.dims = {"P01": OW, "P02": OW}
        self.beds = "BEDS 4,70,4,0"
        self.window = "PRICES set"
        self.rcon = FakeRcon(replies=default_rcon_replies(
            players=["P01", "P02"], positions=self.where, dimensions=self.dims, inventories=self.bags))
        self.rcon.replies[f"execute in {OW} run humanai beds"] = lambda _c: self.beds
        self.rcon.replies["humanai merchantprice"] = lambda _c: self.window
        real_sleep = patch("src.world_director.asyncio.sleep", new=AsyncMock())
        real_sleep.start()
        self.addCleanup(real_sleep.stop)
        self.path = pathlib.Path(tmp.name)
        self.d, self.mem, _, self.brain = await make_director(self.path, rcon=self.rcon)
        self.addAsyncCleanup(self.mem.close)
        self.where.update({str(c["mc_name"]): (9e4, 70.0, 0.5) for c in self.d.role_cfgs.values()})  # nobody is near
        self.online("P01", "P02")

    def online(self, *names: str) -> None:
        self.d.online_players = set(names)
        self.d.player_positions = {n: (*self.where[n], self.dims[n]) for n in names}
        self.d.first_player_seen_at = time.time() - 1000.0

    async def say(self, text: str, player: str = "P01") -> str:
        """What everybody was told in answer to this line."""
        self.rcon.log.clear()
        await self.d._handle_chat(player, text, bypass_cooldown=True)
        return self.told()

    def told(self) -> str:
        return "\n".join(c for c in self.rcon.log if c.startswith(("tellraw", "execute at")) or "tellraw" in c)

    def coins(self, player: str = "P01") -> int:
        return self.bags[player].get(EM, 0)

    def visit(self, npc: str, x: float = 2.0) -> ActiveRoleNpc:
        cfg = self.d.role_cfgs[npc]
        self.where[cfg["mc_name"]] = (x, 70.0, 0.5)
        role = ActiveRoleNpc(npc, cfg["display_name"], f"mc1_role_{npc}", cfg.get("dimension", OW), time.time(),
                             time.time() + 1200.0, x, 70.0, 0.5, mc_name=cfg["mc_name"])
        self.d.active_roles[npc] = role
        return role

    async def reload(self) -> None:
        """A director restart: only the database is left."""
        self.d._init_guild_desk()
        await self.d._load_guild_desk()


class TestWords(unittest.TestCase):
    def test_packing_goods_is_no_move(self) -> None:
        self.assertEqual(parse_settling("can you pack up the diamonds?"), "")
        self.assertEqual(parse_settling("please pack your things"), "leave")

    def test_calls(self) -> None:
        for text in ("invite Cedric", "please invite master Cedric", "gọi Cedric", "mời bác Cedric tới đây được không?",
                     "goi cedric den day", "Cedric ơi tới đây nhé", "can you invite Cedric?", "send a letter to Cedric"):
            self.assertEqual(parse_call(text)[0], "cedric", text)
        for text in ("@cedric come here", "@cedric lại đây", "@cedric can you come here?"):
            self.assertEqual(parse_call(text)[0], "*", text)
        for text in ("don't invite Cedric", "đừng mời Cedric", "should we invite Cedric?", "call Cedric a thief",
                     "who invited Cedric", "is Cedric coming here", "gọi Cedric chưa"):
            self.assertEqual(parse_call(text)[0], "", text)

    def test_settling(self) -> None:
        for text in ("live here", "stay in our village", "ở lại đây luôn đi", "o lai day luon di", "định cư ở đây được không?"):
            self.assertEqual(parse_settling(text), "settle", text)
        for text in ("move out", "you can leave now", "rời làng đi", "dọn đi"):
            self.assertEqual(parse_settling(text), "leave", text)
        for text in ("do you live here?", "don't live here", "I live here", "tôi sống ở đây", "đừng ở lại đây", "leave me alone"):
            self.assertEqual(parse_settling(text), "", text)


class TestLetters(GuildCase):
    async def test_letter_is_quoted_paid_after_a_yes_and_brings_him_for_a_normal_visit(self) -> None:
        said = await self.say("mời Cedric tới")
        self.assertIn(str(LETTER_FEE), said)
        self.assertEqual((self.coins(), self.d._letters), (20, {}), "a quote takes nothing")
        await self.say("yes")
        self.assertEqual(self.coins(), 20 - LETTER_FEE)
        letter = self.d._letters["p01"]
        self.assertTrue(110 <= letter["arrive_at"] - time.time() <= 300)

        await self.d._tick_letters(time.time())
        self.assertNotIn("cedric", self.d.active_roles, "not before his time")
        await self.reload()
        due = time.time() + 301.0
        self.d.first_player_seen_at = due - 1000.0
        await self.d._tick_letters(due)
        role = self.d.active_roles["cedric"]
        self.assertFalse(role.permanent)
        self.assertAlmostEqual(role.depart_at, due + self.d.settings.special_stay_sec, delta=2.0)
        self.assertEqual((self.coins(), self.d._letters, await self.mem.get_kv("guild_letters")), (20 - LETTER_FEE, {}, {}))
        self.d.active_roles.clear()
        self.assertIn("still fresh", await self.say("invite Orin"), "one game day between two letters")
        self.assertEqual(await self.mem.get_owed(), [])

    async def test_no_yes_no_letter(self) -> None:
        for answer in ("no", "how much is a saddle?", "@orin yes"):
            await self.say("invite Cedric")
            await self.say(answer)
            await self.say("yes")
            self.assertEqual((self.coins(), self.d._letters), (20, {}), answer)
        await self.say("don't invite Cedric")
        await self.say("yes")
        self.assertEqual(self.d._letters, {})

    async def test_he_cannot_come_and_the_fee_returns_exactly_once(self) -> None:
        async def send(npc: str) -> None:
            await self.mem.set_cooldown("guild_letter:p01", 0)
            await self.say(f"invite {npc}")
            await self.say("yes")
            self.assertEqual(self.coins(), 20 - LETTER_FEE, npc)

        due = time.time() + 301.0
        await send("Cedric")
        self.d.player_positions["P01"] = (0.5, 70.0, 0.5, "minecraft:the_nether")
        await self.d._tick_letters(due)
        await self.d._tick_letters(due + 5)
        self.assertEqual((self.coins(), self.d._letters), (20, {}), "other dimension")

        self.online("P01", "P02")
        await send("Cedric")
        self.where["P01"] = (0.5, 20.0, 0.5)  # deep in a mine: he waits for a while
        self.online("P01", "P02")
        await self.d._tick_letters(due)
        self.assertIn("p01", self.d._letters)
        await self.d._tick_letters(due + 400)
        self.assertEqual((self.coins(), self.d._letters), (20, {}), "no safe place")

        self.where["P01"] = (0.5, 70.0, 0.5)
        self.online("P01", "P02")
        await send("Lyra")
        self.online("P02")
        self.rcon.replies["give P01"] = "No player was found"
        await self.d._tick_letters(due)
        self.assertEqual((self.coins(), self.d._letters), (20 - LETTER_FEE, {}), "offline: owed until he is back")
        del self.rcon.replies["give P01"]
        self.online("P01", "P02")
        await self.d._tick_owed_items()
        await self.d._tick_owed_items()
        self.assertEqual(self.coins(), 20)

    async def test_who_gets_no_letter(self) -> None:
        self.visit("cedric", x=60.0)
        said = await self.say("invite Cedric")
        self.assertIn("60 blocks east", said)
        self.assertIn("the Nether", await self.say("invite Vesper"))
        self.assertIn("@god", await self.say("invite God"))
        self.assertIn("Thorne", await self.say("mời Sera"))
        self.assertIn("roam", await self.say("invite Garrett"))
        self.assertEqual(await self.say("invite Steve"), "")
        await self.d._keep_merchant_away("orin")
        self.assertIn("no letters for now", await self.say("invite Orin"))
        await self.mem.adjust_reputation("P01", -40)
        self.assertIn("Mend your name", await self.say("invite Lyra"))
        self.assertEqual((self.coins(), self.d._pending_hire_offers), (20, {}))

    async def test_no_coin_and_one_letter_per_merchant(self) -> None:
        self.bags["P01"][EM] = 1
        await self.say("invite Cedric")
        self.assertIn("too few", await self.say("yes"))
        self.assertEqual((self.coins(), self.d._letters), (1, {}))
        await self.say("invite Cedric", "P02")
        await self.say("yes", "P02")
        self.assertIn("on the road", await self.say("invite Cedric"))
        self.assertIn("cedric", self.d._merchants_taken(), "no random visit elsewhere meanwhile")

    async def test_absent_merchant_and_directory_mention_the_letter(self) -> None:
        self.assertIn("invite Cedric", await self.say("@cedric hello"))
        self.visit("aldric")
        await self.say("@aldric where is Lyra?")
        self.assertIn("invite Lyra", self.brain.calls[-1]["user_context"])
        self.visit("cedric")
        await self.say("@cedric come here")
        self.assertTrue(any(c.startswith("humanai walkto Cedric P01") for c in self.rcon.log), "present: he walks over")

    def walks(self) -> list[str]:
        return [c for c in self.rcon.log if c.startswith("humanai walkto")]

    async def test_called_by_name_across_the_yard_he_answers_and_comes(self) -> None:
        self.visit("orin", x=30.0)
        said = await self.say("@orin hello")
        self.assertIn("Orin Ironforge", said)
        self.assertNotIn("does not hear you", said)
        self.assertIn("distance=..33", said, "the caller stands farther off than the usual 28 blocks")
        self.assertEqual(self.walks(), ["humanai walkto Orin P01"])
        self.online("P01")
        self.assertIn("Orin Ironforge", await self.say("how are you?"), "the talk goes on while he walks")
        self.visit("orin", x=6.0)
        self.assertIn("Orin Ironforge", await self.say("how are you?"))
        self.visit("orin", x=30.0)
        self.assertEqual(await self.say("let us go"), "", "he has come; now walking off ends the talk")
        self.d._chat_sessions.clear()
        self.assertEqual(await self.say("how are you?"), "", "nobody was called")
        self.assertNotIn("already in the land", await self.say("@orin come here"))
        self.assertTrue(self.walks())
        self.assertIn("Orin Ironforge", await self.say("Orin, come here"))
        self.assertTrue(self.walks(), "his bare name calls him as well")
        self.visit("orin", x=10.0)
        await self.say("@orin hello")
        self.assertEqual(self.walks(), [], "near enough to talk from there")
        self.visit("orin", x=60.0)
        self.assertIn("does not hear you", await self.say("@orin hello"))
        self.assertEqual(self.walks(), [])

    async def test_residents_and_merchants_under_attack_answer_from_where_they_are(self) -> None:
        self.visit("orin", x=30.0)
        self.d._residents["orin"] = {"bed": [30, 70, 0], "home": [30.0, 70.0, 0.5], "bedless": 0}
        self.assertIn("Orin Ironforge", await self.say("@orin hello"))
        self.assertEqual(self.walks(), [])
        self.d._residents.clear()
        self.d.active_world_event = ActiveWorldEvent("e", "merchant_ambush", "P01", "orin", {"garrett"}, 0.0, 30.0, 70.0, 0.5)
        await self.say("@orin hello")
        self.assertEqual(self.walks(), [])

    async def test_a_friend_comes_too_but_no_outlaw(self) -> None:
        for npc, friendly in (("rowan", True), ("garrett", False)):
            cfg = self.d.roaming_cfgs[npc]
            self.where[cfg["mc_name"]] = (30.0, 70.0, 0.5)
            self.d.active_roaming[npc] = ActiveRoamingNpc(
                npc, cfg["mc_name"], cfg["display_name"], f"mc1_{npc}", OW, 2, not friendly, "friendly" if friendly else "warning", 0, 0, 30.0, 70.0, 0.5)
            said = await self.say(f"@{npc} hello")
            self.assertEqual("not within earshot" in said, not friendly, said)
            self.assertEqual(bool(self.walks()), friendly)

    async def test_the_guest_walks_to_the_writer_of_the_letter(self) -> None:
        await self.say("invite Cedric")
        await self.say("yes")
        self.d.first_player_seen_at = due = time.time() + 301.0
        self.d.first_player_seen_at -= 1000.0
        await self.d._tick_letters(due)
        self.assertEqual(self.walks(), ["humanai walkto Cedric P01"])

    async def test_restart_with_an_empty_server_waits_for_the_sender(self) -> None:
        await self.say("invite Cedric")
        await self.say("yes")
        self.online("P02")
        self.d.first_player_seen_at = due = time.time() + 301.0
        await self.d._tick_letters(due + 5)
        self.assertIn("p01", self.d._letters)


class TestLettersAmongOthers(GuildCase):
    async def test_one_yes_answers_one_question_and_the_sender_hears_of_the_arrival(self) -> None:
        self.d._pending_worker_confirms["p01"] = {"wtype": "dorin", "kind": "stop", "expires_at": time.time() + 60.0}
        self.d._update_chat_session("P01", "worker", "dorin", "end the contract", time.time())
        await self.say("invite Cedric")
        self.assertNotIn("p01", self.d._pending_worker_confirms)
        self.assertNotIn("p01", self.d._chat_sessions)
        await self.say("yes")
        self.assertEqual(self.coins(), 17)
        self.d._letters["p01"]["arrive_at"] = 0.0

        async def comes(_player: str, npc: str, **_kw: object) -> bool:
            self.visit(npc)
            return True

        self.rcon.log.clear()
        with patch.object(self.d, "spawn_single_role_npc_near", new=comes):
            await self.d._tick_letters(time.time())
        lines = [c for c in self.rcon.log if c.startswith("tellraw P01 ")]
        self.assertTrue(any("answered your letter" in c for c in lines), self.rcon.log)

    async def test_somebody_who_serves_already_needs_no_letter(self) -> None:
        self.d.active_builders["p01"] = {"owner": "P01"}
        self.assertIn("serves you already", await self.say("invite Bram"))
        self.assertNotIn("serves you already", await self.say("invite Sera"))


class TestResidents(GuildCase):
    async def settle(self, npc: str = "cedric") -> None:
        if await self.mem.get_reputation("P01") < 20:
            await self.mem.adjust_reputation("P01", 20)
        self.visit(npc)
        await self.say(f"@{npc} live here")
        await self.say(f"@{npc} yes")

    async def test_he_names_what_he_needs_and_moves_in_only_after_a_yes(self) -> None:
        self.visit("cedric")
        self.assertIn("standing", await self.say("@cedric ở lại đây luôn đi"))
        await self.mem.adjust_reputation("P01", 20)
        self.beds = "BEDS 4,70,4,1"
        self.assertIn("free bed under a roof", await self.say("@cedric live here"))
        self.beds = "BEDS 9,70,9,0 4,70,4,0"
        self.assertIn("X 4, Z 4", await self.say("@cedric live here"))
        self.assertEqual(self.d._residents, {})
        await self.say("@cedric no")
        await self.say("@cedric yes")
        self.assertEqual(self.d._residents, {})
        await self.say("@cedric live here")
        self.assertIn("my home now", await self.say("@cedric yes"))
        self.assertEqual(self.d._residents["cedric"]["bed"], [4, 70, 4])
        self.assertTrue(self.d.active_roles["cedric"].permanent)

    async def test_older_server_mod_answers_as_before(self) -> None:
        self.beds = "Unknown or incomplete command, see below for error"
        await self.mem.adjust_reputation("P01", 20)
        self.visit("cedric")
        self.assertIn("Aye.", await self.say("@cedric live here"))
        self.assertEqual((self.d._residents, self.d._pending_hire_offers), ({}, {}))
        self.d._residents["cedric"] = {"bed": [4, 70, 4], "home": [2.0, 70.0, 0.5], "bedless": 0}
        await self.d._tick_residents(time.time())
        self.assertEqual(self.d._residents["cedric"]["bedless"], 0)

    async def test_present_only_near_players_and_never_twice(self) -> None:
        await self.settle()
        now = time.time()
        self.where["P01"] = self.where["P02"] = (300.0, 70.0, 0.5)
        self.online("P01", "P02")
        await self.d._tick_residents(now)
        self.assertNotIn("cedric", self.d.active_roles)
        self.assertIn("At home, 298 blocks west", await self.say("invite Cedric"))
        self.assertIn("At home", await self.say("@cedric hello"))
        self.assertIn("cedric", self.d._merchants_taken())

        await self.reload()
        self.where["P01"] = (40.0, 70.0, 0.5)
        self.online("P01", "P02")
        self.rcon.log.clear()
        await self.d._tick_residents(now)
        self.assertTrue(self.d.active_roles["cedric"].permanent)
        log = self.rcon.log
        self.assertLess(log.index("player Cedric kill"), next(i for i, c in enumerate(log) if c.startswith("player Cedric spawn at 2.00 70.00 0.50")))
        self.rcon.log.clear()
        await self.d._tick_residents(now)
        self.assertFalse(any("spawn" in c for c in self.rcon.log))

    async def test_the_director_loop_drives_letters_and_residents(self) -> None:
        await self.settle()
        self.d.active_roles.clear()  # as after a server restart
        await self.say("invite Orin")
        await self.say("yes")
        self.d._letters["p01"]["arrive_at"] = 0.0

        async def last(_sec: float) -> None:
            if _sec == 3.0:
                self.d._stop.set()

        with (
            self.assertNoLogs("mc1.director", "WARNING"),
            patch("src.world_director.asyncio.sleep", new=last),
            patch.object(self.d, "refresh_world_snapshot", new=AsyncMock(return_value=True)),
            patch.object(self.d, "_maybe_run_db_maintenance", new=AsyncMock()),
        ):
            await self.d.run_director_loop()
        self.assertEqual(set(self.d.active_roles), {"cedric", "orin"})
        self.assertEqual({n for n, r in self.d.active_roles.items() if r.permanent}, {"cedric"})

    async def test_residents_take_no_visitor_slot_and_have_a_maximum(self) -> None:
        for i, npc in enumerate(("cedric", "orin", "lyra", "freya", "barnaby")):
            self.beds = " ".join(["BEDS", *(f"{4 + n},70,4,0" for n in range(i + 1))])
            await self.settle(npc)
        self.assertEqual(len(self.d._residents), RESIDENT_MAX)
        self.assertEqual(len({tuple(r["bed"]) for r in self.d._residents.values()}), RESIDENT_MAX, "one bed each")
        self.d.active_roles.pop("barnaby")
        self.assertTrue(self.d._visitor_slot_free())
        with patch.object(self.d, "spawn_single_role_npc_near", new=AsyncMock(return_value=True)) as spawn:
            self.d.priority_special_queue = ["lyra"]
            self.assertTrue(await self.d._maybe_spawn_natural_role_npc(time.time()))
        self.assertNotIn(spawn.await_args.args[1], self.d._residents)

    async def test_lost_bed_gives_him_one_day_of_presence(self) -> None:
        await self.settle()
        now = time.time()
        self.beds = "BEDS"
        self.rcon.log.clear()
        await self.d._tick_residents(now)
        self.assertIn("bed is gone", self.told())
        self.beds = "BEDS 6,70,6,1"
        await self.d._tick_residents(now + 61)
        self.assertEqual((self.d._residents["cedric"]["bed"], self.d._residents["cedric"]["bedless"]), ([6, 70, 6], 0))
        self.beds = "BEDS"
        for i in range(2, 2 + int(GAME_DAY_SEC / 60)):
            await self.d._tick_residents(now + 61 * i)
        self.assertIn("cedric", self.d._residents)
        await self.d._tick_residents(now + 61 * 30)
        self.assertEqual((self.d._residents, await self.mem.get_kv("guild_residents")), ({}, {}))
        self.assertFalse(self.d.active_roles["cedric"].permanent)

    async def test_slain_he_returns_after_the_pause_and_moves_out_on_request(self) -> None:
        await self.settle()
        await self.d.handle_log_event(LogEvent("death", "Cedric", "Cedric was slain by Zombie"))
        self.d.active_roles.pop("cedric")
        now = time.time()
        await self.reload()
        await self.d._tick_residents(now + 60)
        self.assertNotIn("cedric", self.d.active_roles)
        await self.d._tick_residents(now + self.d.settings.special_visit_interval_sec + 5)
        self.assertIn("cedric", self.d.active_roles)

        await self.say("@cedric do you leave us?")
        self.assertEqual(self.d._pending_hire_offers, {})
        self.assertIn("leave your village", await self.say("@cedric dọn đi"))
        self.assertIn("cedric", self.d._residents)
        await self.say("@cedric yes")
        self.assertEqual(self.d._residents, {})
        self.assertGreater(self.d._merchant_away_until["cedric"], time.time())


class TestQuestReturn(GuildCase):
    async def quest(self, player: str, npc: str) -> int:
        self.bags[player]["minecraft:clay_ball"] = 16
        return await self.mem.create_quest(player, npc, npc.capitalize(), "deliver_item", "minecraft:clay_ball", 16, 8, "Clay")

    async def test_nobody_comes_for_a_task_handed_in_or_to_a_sleeper(self) -> None:
        now = time.time()
        qid = await self.quest("P01", "cedric")
        spawn = AsyncMock(return_value=True)
        with patch.object(self.d, "spawn_single_role_npc_near", new=spawn):
            self.d._quest_returns = {("cedric", "P01"): qid}
            self.d._snapshot_activity["p01"] = {"state": "AFK"}
            await self.d._tick_quest_returns(now)
            self.assertIn(("cedric", "P01"), self.d._quest_returns, "asked again when he is back")
            self.d._snapshot_activity.clear()
            self.d._quest_returns = {("cedric", "P01"): qid + 1}
            await self.d._tick_quest_returns(now)
            spawn.assert_not_awaited()
            self.d._quest_returns = {("cedric", "P01"): qid}
            await self.d._tick_quest_returns(now)
            spawn.assert_awaited_once()

    async def test_he_comes_back_once_for_one_player_at_a_time(self) -> None:
        await self.quest("P01", "cedric")
        await self.quest("P02", "orin")
        await self.mem.set_kv("quest_ravens:p01", False)
        now = time.time()
        await self.d._tick_quest_ravens(now, force_item_check=True)
        self.assertEqual({k for k in self.d._quest_returns}, {("cedric", "P01"), ("orin", "P02")})
        await self.d._tick_quest_returns(now)
        first = set(self.d.active_roles)
        self.assertEqual(len(first), 1)
        await self.d._tick_quest_returns(now + 10)
        self.assertEqual(set(self.d.active_roles), first, "no pile")
        await self.d._tick_quest_returns(now + 200)
        self.assertEqual(set(self.d.active_roles), {"cedric", "orin"})

        self.d.active_roles.clear()
        await self.d._tick_quest_ravens(now + 400, force_item_check=True)
        await self.d._tick_quest_returns(now + 800)
        self.assertEqual(self.d.active_roles, {}, "no loop while the task stays open")

    async def test_not_when_unfinished_slain_or_living_here(self) -> None:
        await self.quest("P01", "cedric")
        now = time.time()
        self.bags["P01"]["minecraft:clay_ball"] = 3
        await self.d._tick_quest_ravens(now, force_item_check=True)
        self.assertEqual(self.d._quest_returns, {})
        self.bags["P01"]["minecraft:clay_ball"] = 16
        await self.d._tick_quest_ravens(now, force_item_check=True)
        await self.d._keep_merchant_away("cedric")
        await self.d._tick_quest_returns(now + 1)
        self.d._merchant_away_until.clear()
        self.d._residents["cedric"] = {"bed": [4, 70, 4], "home": [200.0, 70.0, 0.5], "bedless": 0}
        await self.d._tick_quest_returns(now + 1)
        self.assertEqual(self.d.active_roles, {})


class TestRealPrices(GuildCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.visit("barnaby")

    def sent(self) -> list[str]:
        return [c for c in self.rcon.log if c.startswith("humanai merchantprice")]

    async def test_window_quote_and_charge_are_one_price(self) -> None:
        await self.mem.touch_relationship("barnaby", "P01", trust_delta=-15)
        await self.mem.touch_relationship("barnaby", "P01", trust_delta=-15)
        rel = await self.mem.get_relationship("barnaby", "P01")
        need = self.d._ware_price("barnaby", self.d.role_cfgs["barnaby"]["trades"][0], rel)[0]
        self.assertGreater(need, 6)
        await self.d._tick_window_prices()
        mine = next(c for c in self.sent() if " P01 " in c)
        self.assertTrue(mine.startswith(f"humanai merchantprice mc1_role_barnaby P01 {need}-"), mine)
        self.assertTrue(any(c.endswith(" P02 6-5-4-10-2") for c in self.sent()), "prices differ per player")
        self.rcon.log.clear()
        await self.d._tick_window_prices()
        self.assertEqual(self.sent(), [], "only a change is sent")

        self.brain.decision = NpcDecision("Here you go.", "neutral", "execute_trade", {"trade_id": "saddle"}, 0, "")
        self.assertIn(f"{need} Emeralds", await self.say("@barnaby buy a saddle"))
        self.assertEqual(self.coins(), 20, "a surcharge is said before it is taken")
        said = await self.say("@barnaby yes")
        self.assertEqual(self.coins(), 20 - need)
        self.assertIn(f"({need} Emeralds)", said)
        self.assertEqual(self.bags["P01"]["minecraft:saddle"], 1)

    async def test_list_price_is_sold_on_a_plain_order(self) -> None:
        self.brain.decision = NpcDecision("Here you go.", "neutral", "execute_trade", {"trade_id": "saddle"}, 0, "")
        await self.say("@barnaby buy a saddle")
        self.assertEqual(self.coins(), 14)

    async def test_special_deal_shows_in_the_window_and_is_used_once(self) -> None:
        key = f"special_deal:barnaby:p01:{self.d._today_key()}"
        deal = {"active": True, "used": False, "token": "t1", "trade_id": "saddle", "discount_pct": 30, "orig_cost": 6,
                "deal_cost": 4, "label": "Saddle"}
        await self.mem.set_kv(key, deal)
        await self.d._sync_window_prices("barnaby", "P01")
        self.assertTrue(self.sent()[-1].endswith("P01 6-5-4-10-2 0 4 t1"))
        ok, _ = await self.d._execute_natural_trade("P01", "barnaby", "saddle")
        self.assertEqual((ok, self.coins()), (True, 16))
        self.assertTrue(self.sent()[-1].endswith("P01 6-5-4-10-2"), "the window offers the deal no more")
        await self.d._execute_natural_trade("P01", "barnaby", "saddle")
        self.assertEqual(self.coins(), 10)

        await self.mem.set_kv(key, dict(deal, token="t3"))
        await self.d._sync_window_prices("barnaby", "P01")
        self.window = "PRICES deal_used"
        await self.d._sync_window_prices("barnaby", "P01")  # the next look of the director, nobody has talked
        self.assertTrue((await self.mem.get_kv(key))["used"])

        await self.mem.set_kv(key, dict(deal, token="t2"))
        await self.d._execute_natural_trade("P01", "barnaby", "saddle")
        self.assertEqual(self.coins(), 4)
        self.assertTrue((await self.mem.get_kv(key))["used"])

    async def test_older_server_mod_and_lost_connection_change_nothing(self) -> None:
        self.window = "Unknown or incomplete command, see below for error"
        await self.d._execute_natural_trade("P01", "barnaby", "saddle")
        self.assertEqual(self.coins(), 14)

        def broken(_cmd: str) -> str:
            raise ConnectionError("rcon")

        self.rcon.replies["humanai merchantprice"] = broken
        await self.d._execute_natural_trade("P01", "barnaby", "saddle")
        self.assertEqual(self.coins(), 8)


if __name__ == "__main__":
    unittest.main()
