"""Caving with a hired Dorin: words, price, payment and refund, reports. The trip itself runs in the mod (CavePolicyTest)."""

from __future__ import annotations

import asyncio
import time
import unittest

from src.cave_desk import parse_cave_order, parse_minutes
from src.worker_chat import detect_worker_chat_intent, parse_companion_order
from tests.test_worker_desk import WorkerCase

START = "humanai dorin cave start"
DO = "humanai dorin cave do"


def order(text: str, active: bool = True) -> str:
    return parse_cave_order(text, detect_worker_chat_intent(text), active)


class TestCaveWords(unittest.TestCase):
    def test_orders_in_both_languages(self) -> None:
        wanted = {
            "take me up": "up", "get us out": "up", "way out?": "up", "đưa ta lên mặt đất": "up", "tìm đường ra": "up", "tim duong ra": "up",
            "can you take me to the surface?": "up", "how do I get out?": "up",
            "give me the ore": "give", "đưa quặng đây": "give", "hand it over": "give", "give me everything": "giveall", "can you give me the ore?": "give",
            "dig it": "dig", "mine it for me": "dig", "đào giúp ta": "dig", "mine the diamonds please": "dig",
            "that's enough caving": "end", "enough": "end", "go back to work": "end", "về đi": "end", "stop caving": "end", "ve di": "end",
            "stop": "halt", "dừng lại": "halt", "wait here": "stay", "đợi ở đây": "stay", "follow me": "follow", "đi theo ta": "follow", "continue": "follow",
            "status": "status", "how long left?": "status", "còn bao lâu nữa": "status", "how many torches do you have?": "status",
            "stay another 20 minutes": "more", "thêm 1 tiếng": "more", "20 more minutes": "more", "extend": "more", "come caving with me": "follow",
        }
        for text, want in wanted.items():
            with self.subTest(text=text):
                self.assertEqual(order(text), want)

    def test_going_is_an_order_only_when_it_is_one(self) -> None:
        for text in ("come caving with me", "explore this cave with me", "đi hang với tôi", "khám phá hang cùng ta 1 tiếng",
                     "let's go caving", "can you come caving with me?", "di hang voi toi", "I want you to come caving"):
            self.assertEqual(order(text, active=False), "go", text)
        for text in ("don't come caving with me", "đừng đi hang", "how does caving work?", "what does caving cost?", "is this cave deep?",
                     "I found diamonds in a cave", "come out of the cave", "đi hàng khác xem", "đi hang không?", "dig north 100 blocks",
                     "mine ores", "stop", "follow me", "take me up", "dig it", "that's enough", "how long left?"):
            self.assertEqual(order(text, active=False), "", text)

    def test_questions_and_refusals_do_not_act_during_a_trip(self) -> None:
        for text in ("don't take me up", "don't dig it", "should I dig it?", "did you give me the ore?", "is that enough?", "không về",
                     "dig north 100 blocks", "đào hầm hướng bắc 50 khối", "mine ores", "you're fired", "how much for another hour?"):
            self.assertNotIn(order(text), {"up", "dig", "give", "giveall", "end", "more", "follow", "go"}, text)

    def test_the_trip_ends_only_when_the_player_says_so(self) -> None:
        for text in ("khi nào về hầm?", "đừng về hầm", "không về hầm", "đuốc đủ rồi", "đủ rồi hả?", "you can go first", "you can go left",
                     "you can leave the torches"):
            self.assertNotEqual(order(text), "end", text)
        for text in ("đủ rồi", "du roi nhe", "you can go now", "we're done caving", "I'm done caving", "không đi hang nữa", "về hầm đi"):
            self.assertEqual(order(text), "end", text)
        for text in ("wait for me", "wait", "wait 5 minutes", "đợi ta"):
            self.assertEqual(order(text), "stay", text)
        for text in ("let's leave the cave", "help me leave this cave"):
            self.assertEqual(order(text), "up", text)

    def test_minutes(self) -> None:
        for text, want in (("for 40 minutes", 40), ("1 tiếng", 60), ("2h", 120), ("another hour", 60), ("nửa tiếng", 30), ("20 more minutes", 20),
                           ("hai tiếng", 120), ("0 minutes", 0), ("99999 hours", 99999 * 60), ("come caving", None)):
            self.assertEqual(parse_minutes(text), want, text)

    def test_companions_keep_their_words(self) -> None:
        self.assertEqual(parse_companion_order("@sera follow me"), "follow")
        self.assertEqual(parse_companion_order("@sera về đi"), "dismiss")


class CaveCase(WorkerCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.hire("dorin")
        self.contract = self.server.contracts["dorin-p01"]
        self.contract["funds"] = 20
        self.server.log.clear()

    async def go(self, text: str = "@dorin come caving with me") -> str:
        """Asks and says yes; returns both answers."""
        return await self.say(text) + await self.say("@dorin yes")

    async def lose_connection(self, before: str = "", after: str = "") -> None:
        """The trip is ordered while the line to the server dies: he hears nothing, then it is back."""
        self.server.down_before, self.server.down_after = before, after
        with self.assertRaises(RuntimeError):
            await self.go()
        self.server.down, self.server.down_before, self.server.down_after = False, "", ""

    async def emeralds(self) -> int:
        loose = await self.d.guardrails._count_item("P01", "minecraft:emerald")
        return loose + 9 * await self.d.guardrails._count_item("P01", "minecraft:emerald_block")


class TestCaveTrip(CaveCase):
    async def test_price_first_and_only_a_yes_starts(self) -> None:
        shown = await self.say("@dorin khám phá hang cùng ta 1 tiếng")
        self.assertIn("60 minutes for 18 Emeralds", shown)
        self.assertEqual(self.server.ran(START), [])
        await self.say("@dorin no")
        await self.say("@dorin what does caving cost?")
        await self.say("@dorin yes")
        self.assertEqual(self.server.ran(START), [])
        shown = await self.go("@dorin come caving with me for 30 minutes")  # full periods only
        self.assertIn("40 minutes", shown)
        self.assertEqual(self.contract["cave"], 40)
        self.assertEqual(self.contract["funds"], 8)
        self.assertEqual(await self.emeralds(), 64)

    async def test_bad_times_are_refused_before_any_charge(self) -> None:
        for text in ("0 minutes", "4 hours", "99999 minutes"):
            self.assertIn("three hours at most", await self.go(f"@dorin come caving with me for {text}"))
        self.assertEqual(self.server.ran(START), [])

    async def test_without_a_contract_the_usual_hire_is_explained(self) -> None:
        self.assertIn("Orin", await self.say("@dorin come caving with me", player="P02"))
        self.assertEqual(self.server.ran(START), [])

    async def test_the_player_pays_when_the_pay_chest_cannot(self) -> None:
        self.contract["funds"] = 0
        await self.go()
        self.assertEqual(self.contract["cave"], 20)
        self.assertEqual(await self.emeralds(), 58)
        self.assertEqual(await self.mem.get_kv("cave_claims"), [])
        self.assertEqual(await self.mem.get_purchase_claims(), [])

    async def test_nobody_can_pay(self) -> None:
        self.contract["funds"] = 0
        await self.server.command("clear P01 minecraft:emerald 64")
        self.assertIn("6 Emeralds", await self.go())
        self.assertEqual(self.contract["cave"], 0)
        self.assertFalse(await self.mem.get_kv("cave_claims"))

    async def test_a_refused_start_gives_the_payment_back_once(self) -> None:
        self.contract["funds"] = 0
        self.server.refuse[f"{START} dorin-p01 20 6 true"] = "ERR cave_world"
        self.assertIn("Overworld and the Nether", await self.go())
        await self.d._settle_cave_claims()
        await self.d._deliver_owed_items()
        self.assertEqual(await self.emeralds(), 64)
        self.assertEqual(self.contract["cave"], 0)

    async def test_lost_reply_neither_loses_nor_doubles_anything(self) -> None:
        for before, after, minutes, left in (
            (f"run {START} dorin-p01 20 6 true", "", 0, 64),  # the connection died before the trip began ...
            ("", f"run {START} dorin-p01 20 6 true", 20, 58),  # ... or only the answer got lost
        ):
            with self.subTest(before=bool(before)):
                self.contract["funds"] = 0
                await self.lose_connection(before, after)
                for _ in range(2):  # a restart of the director reads the same claims
                    await self.d._settle_cave_claims()
                    await self.d._deliver_owed_items()
                self.assertEqual((self.contract["cave"], await self.emeralds()), (minutes, left))
                self.assertEqual(await self.mem.get_kv("cave_claims"), [])

    async def test_npc_switch_settles_an_open_payment(self) -> None:
        self.contract["funds"] = 0
        await self.lose_connection(before=f"run {START} dorin-p01 20 6 true")
        self.d.rcon.npc_epoch = 0
        await self.d._settle_removed_population()
        self.assertEqual(await self.mem.get_kv("cave_claims"), [])
        self.assertEqual(await self.emeralds(), 64)

    async def test_extension_is_quoted_and_limited(self) -> None:
        await self.go()
        self.assertIn("Another 20 minutes for 6 Emeralds", await self.say("@dorin stay another 20 minutes"))
        self.assertEqual(self.contract["cave"], 20)
        await self.say("@dorin yes")
        self.assertEqual(self.contract["cave"], 40)
        self.assertIn("Three hours at once", await self.go("@dorin another 3 hours"))
        self.assertEqual(self.contract["cave"], 40)

    async def test_end_returns_unused_time_once_and_the_ore(self) -> None:
        await self.go()
        self.server.cave["ore"] = 7
        shown = await self.say("@dorin that's enough caving")
        self.assertIn("6 Emeralds", shown)
        self.assertIn("7 pieces", shown)
        self.assertEqual(self.contract["credit"], 6)
        await self.say("@dorin that's enough caving")
        self.assertEqual(self.contract["credit"], 6)

    async def test_orders_reach_the_mod_as_fixed_words(self) -> None:
        await self.go()
        for text, word in (("take me up", "up"), ("stop", "halt"), ("wait here", "stay"), ("follow me", "follow"), ("dig it", "dig")):
            await self.say(f"@dorin {text}")
            self.assertEqual(self.server.ran(DO)[-1], f"{DO} dorin-p01 {word}")
        self.assertEqual(self.contract["paused"], "false")  # "stop" was about the trip, not the tunnel

    async def test_wait_here_is_no_chest_even_right_after_one_was_chosen(self) -> None:
        await self.go()
        self.d._chest_taken_last["p01"] = ("dorin-p01", "output", time.time())
        await self.say("@dorin wait here")
        self.assertEqual(self.server.ran(DO)[-1], f"{DO} dorin-p01 stay")

    async def test_status_tells_time_torches_ore_and_familiarity(self) -> None:
        await self.go()
        shown = await self.say("@dorin how long left?")
        for part in ("20 minutes left", "128 torches", "50 more minutes"):
            self.assertIn(part, shown)
        self.server.cave["bond"] = 60
        self.assertIn("finest pickaxe for you", await self.say("@dorin status"))

    async def test_a_tunnel_ordered_meanwhile_waits(self) -> None:
        await self.go()
        await self.say("@dorin dig north 100 blocks")
        self.assertIn("after our trip", await self.say("@dorin yes"))
        self.assertTrue(self.contract["plan"])

    async def test_busy_with_another_owner(self) -> None:
        self.server.cave["free"] = "false"
        shown = await self.say("@dorin come caving with me")
        self.assertIn("number 1 in line", shown)
        self.assertEqual(self.server.ran(DO), [f"{DO} dorin-p01 wait"])
        await self.say("@dorin yes")
        self.assertEqual(self.server.ran(START), [])

    async def test_not_in_the_end(self) -> None:
        self.server.replies["data get entity P01 Dimension"] = 'P01 has the following entity data: "minecraft:the_end"'
        self.assertIn("Overworld and the Nether", await self.say("@dorin come caving with me"))

    async def test_portal_he_is_called_to_the_other_side(self) -> None:
        await self.go()
        self.contract.update(dim="minecraft:the_nether", at="5,40,9")
        await self.event("WORKER_IDLE_LOGOUT dorin P01 dorin")
        await self.event("WORKER_WAKE dorin P01 dorin")
        self.d._last_worker_spawn_at = 0.0
        await self.d._wake_next_worker(time.time())
        self.assertIn("in minecraft:the_nether", self.server.ran("player Dorin spawn")[-1])

    async def test_old_server_mod(self) -> None:
        self.server.knows_caving = False
        del self.contract["cave"]
        self.assertIn("cannot go caving with you in this realm yet", await self.go())
        self.assertEqual((self.server.ran(START), await self.emeralds()), ([], 64))
        await self.say("@dorin stop")
        self.assertEqual(self.contract["paused"], "true")

    async def test_next_suggests_it_until_they_went(self) -> None:
        told = "come caving with me"
        self.d._resolve_quest_ledger_entries = self._none  # type: ignore[method-assign]
        self.assertTrue(any(told in s for s in await self.d._next_steps("P01")))
        await self.go()
        self.assertFalse(any(told in s for s in await self.d._next_steps("P01")))

    @staticmethod
    async def _none(_p: str) -> list[dict]:
        return []


class TestCaveClaims(CaveCase):
    async def test_upkeep_that_read_the_list_too_early_refunds_nothing(self) -> None:
        for key, settle in (("cave_claims", self.d._settle_cave_claims), ("kestrel_claims", self.d._settle_kestrel_claims)):
            await self.mem.set_kv(key, [{"player": "P01", "fee": 6, "token": self.mem.new_token(), "trip": "t"}])
            await self.d._worker_lock.acquire()
            upkeep = asyncio.create_task(settle())
            await asyncio.sleep(0.05)  # it holds the old list and waits for the lock
            await self.mem.set_kv(key, [])  # the order itself has settled the claim meanwhile
            self.d._worker_lock.release()
            await upkeep
            self.assertEqual(await self.mem.get_owed(), [], key)


class TestCaveReports(CaveCase):
    async def tell(self, payload: str) -> str:
        before = len(self.server.log)
        await self.event(f"DORIN_CAVE dorin P01 {payload}")
        return "\n".join(c for c in self.server.log[before:] if "tellraw" in c)

    async def test_every_report_has_words(self) -> None:
        for payload, want in {
            "found diamond_ore -12,-54,33 north 7": "diamond at -12, -54, 33, 7 blocks north",
            "heard ancient_debris 1,14,3 below 4": "ancient debris at 1, 14, 3, right below you",
            "ending -": "Two minutes left", "no_torches -": "torches are used up", "full -": "pack is full", "turn -": "free now",
            "gave 130": "130 pieces", "dug -": "in my sack", "up_done -": "Here we are", "up_stairs -": "cut stairs", "crowded -": "Step back",
            "dig_failed liquid 1,2,3": "water or lava lies behind it near 1, 2, 3", "dig_failed far 1,2,3": "walked away",
            "up_failed claimed:P02 1,2,3": "belongs to someone else", "up_failed no_cobble 1,2,3": "no stone to fill it",
            "up_failed bell_zone 1,2,3": "a Bell guards", "dig_failed player_built 1,2,3": "building stands", "up_lost 8,70,-3": "came in at 8, 70, -3",
            "over time refund=0 gave=5 left=0": "Our time is up",
        }.items():
            self.assertIn(want, await self.tell(payload), payload)
        self.assertEqual(await self.tell("found somebodys_thing 1,2,3 north 7"), "")

    async def test_fortune_pickaxe_is_mentioned_once(self) -> None:
        self.assertIn("finest pickaxe", await self.tell("fortune -"))
        self.assertEqual(await self.tell("fortune -"), "")

    async def test_a_trip_that_ended_while_he_was_away_is_told_at_the_next_visit(self) -> None:
        self.d.online_players = {"P02"}
        self.assertEqual(await self.tell("over away refund=2 gave=0 left=5"), "")
        self.d.online_players = {"P01", "P02"}
        for want in (1, 0):
            before = len(self.server.log)
            await self.d._deliver_worker_join_notices("P01")
            told = "\n".join(c for c in self.server.log[before:] if "tellraw" in c)
            self.assertEqual(told.count("waited long enough"), want)


if __name__ == "__main__":
    unittest.main()
