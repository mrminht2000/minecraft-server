"""Hired workers: a status with three answers, undo by words, Odette's report, and a new wand for a lost one."""

from __future__ import annotations

import time
import unittest

from src.worker_chat import detect_worker_chat_intent, parse_forget_order, parse_list_places, wants_wand
from tests.test_worker_desk import RAW, WorkerCase

WORKERS = ("mira", "tomas", "odette", "dorin", "kestrel")


class TestStatus(WorkerCase):
    async def test_every_worker_in_every_state_says_where_how_much_and_what_next(self) -> None:
        for wtype in WORKERS:
            await self.hire(wtype)
        for wtype in WORKERS[:-1]:
            self.equip(wtype)
        states = (
            ({}, "I am at "),
            ({"online": "false"}, "I am resting"),
            ({"paused": "true", "reason": "owner"}, "Say 'continue'"),
            ({"unpaid": "true"}, "My pay chest is empty"),
            ({"turn": "false"}, "number 1 in line"),
        )
        real = self.server._describe
        for change, words in states:
            self.server._describe = lambda c, x=change: " ".join([real(c), *(f"{k}={v}" for k, v in x.items())])
            for wtype in WORKERS[:-1]:
                for line in ("status", "how far are you?", "where are you?", "tới đâu rồi", "đang ở đâu"):
                    with self.subTest(worker=wtype, change=change, line=line):
                        shown = await self.say(f"@{wtype} {line}")
                        self.assertIn(words, shown)
                        self.assertIn("Emeralds", shown)
                        self.assertLessEqual(shown.count("tellraw"), 3)
                        self.assertIsNone(RAW.search(shown), shown)

    async def test_numbers_of_each_trade(self) -> None:
        for wtype in ("tomas", "dorin", "odette"):
            await self.hire(wtype)
            self.equip(wtype)
        self.server.contracts["tomas-p01"].update(units=512, funds=7, ripe=" planted=200 mature=40")
        shown = await self.say("@tomas status")
        for words in ("512 crops harvested; 7 Emeralds left", "40 of 200 plants are ripe", "as soon as enough crops are ripe"):
            self.assertIn(words, shown)
        self.server.contracts["tomas-p01"]["need"] = "no_seed"
        self.assertIn("Which chest holds seeds", await self.say("@tomas status"), "he has no supply chest yet")
        self.server.contracts["tomas-p01"]["has"].add("supply")
        self.assertIn("I am waiting: the field is bare", await self.say("@tomas status"))
        self.assertIn("tell me the way", await self.say("@dorin status"), "no task yet")
        await self.say("@dorin dig north 20")
        await self.say("@dorin yes")
        c = self.server.contracts["dorin-p01"]
        c.update(funds=3, units=60, step="12/20")
        self.assertIn("Step 12 of 20 is dug, 60 blocks", await self.say("@dorin status"))
        c.update(funds=0, step="20/20")
        shown = await self.say("@dorin status")
        self.assertIn("The tunnel is finished", shown)
        self.assertNotIn("Put Emeralds", shown)
        self.server.contracts["odette-p01"].update(sales=" done=none net=3 sold=minecraft:wheat*60,minecraft:sugar_cane*20 left=64")
        shown = await self.say("@odette status")
        for words in ("60 wheat, 20 sugar cane", "64 goods are still to sell", "22 more allowed today"):
            self.assertIn(words, shown)

    async def test_kestrel_names_the_way_left_and_an_old_mod_just_counts(self) -> None:
        await self.hire("kestrel")
        self.assertIn("No trip is under way", await self.say("@kestrel where are you?"))
        await self.say("@kestrel scout a village")
        await self.say("@kestrel yes")
        self.assertIn("1 of your trips", await self.say("@kestrel status"))
        trip = self.server.trips["kt-1"]
        base = " target=minecraft:village_plains dim=minecraft:overworld tx=300 tz=400 cursor=9"
        for more, words in (
            (f" service=SCOUT_HINT readyAt={int((time.time() + 170) * 1000)}", "Word of the village comes in about 3 minutes"),
            (" service=EXPLORER_MAP readyAt=1", "ready"),
            (" service=MAP_FILL", "9 of 256 parts"),
            (" service=GUIDE leading=false", "as soon as I am with you"),
            (" service=GUIDE leading=true", "blocks to go"),
        ):
            with self.subTest(more=more):
                trip["more"] = base + more
                self.assertIn(words, await self.say("@kestrel how far are you?"))

    async def test_an_old_mod_leaves_parts_out(self) -> None:
        await self.hire("dorin")
        self.server.refuse = {"humanai dorin status": "Unknown or incomplete command"}
        shown = await self.say("@dorin status")
        self.assertIn("0 blocks dug", shown)
        self.assertIsNone(RAW.search(shown))


class TestForget(WorkerCase):
    def forgotten(self) -> list[str]:
        return self.server.ran("humanai worker forget")

    async def test_field_is_dropped_by_standing_in_it_and_the_last_one_only_after_a_yes(self) -> None:
        await self.hire("tomas")
        self.equip("tomas")
        self.mark("30,64,0", "40,66,10")
        await self.say("@tomas add this field")
        await self.say("@tomas remove this field")
        self.assertEqual(self.forgotten(), [], "he stands in no field")
        for line in ("can you remove this field?", "don't remove this field", "should I remove this field?", "đừng bỏ ruộng này"):
            self.server.feet["P01"] = "35,65,5"
            await self.say(f"@tomas {line}")
            self.assertEqual(self.forgotten(), [], line)
        self.assertIn("no longer work in a field", await self.say("@tomas bỏ ruộng này"))
        self.assertEqual(self.forgotten(), ["humanai worker forget tomas-p01 field 30 64 0"])
        self.server.feet["P01"] = "10,64,-10"
        self.assertIn("nothing to tend", await self.say("@tomas remove this field"))
        self.assertEqual(len(self.forgotten()), 1)
        await self.say("@tomas no")
        await self.say("@tomas remove this field")
        self.assertIn("say 'new area'", await self.say("@tomas yes"))
        self.assertIn("say 'new area'", await self.say("@tomas status"))
        await self.say("@tomas new area")
        self.assertEqual([k for k, _ in self.server.contracts["tomas-p01"]["boxes"]], ["field"])

    async def test_chest_in_sight_by_role_and_by_number(self) -> None:
        await self.hire("tomas")
        c = self.server.contracts["tomas-p01"]
        c["chests"] = {"pay": "1,64,1", "produce": "3,64,1", "supply": "5,64,1"}
        c["has"] |= set(c["chests"])
        self.server.look["P01"] = "5,64,1/6,64,1"
        self.assertIn("stays there", await self.say("@tomas stop using that chest"))
        self.assertNotIn("supply", c["chests"])
        self.assertIn("goes into the pay chest", await self.say("@tomas forget the produce chest"))
        await self.say("@tomas how is the work going?")
        await self.say("@tomas yes")
        self.assertIn("produce", c["chests"], "another question dropped the offer")
        self.server.knows_chest_list = False
        shown = await self.say("@tomas list my chests")
        self.assertIn("1: the pay chest at 1, 64, 1.", shown)
        self.assertIn("2: the produce chest at 3, 64, 1.", shown)
        self.assertIn("I stop until you show me another", await self.say("@tomas remove 1"))
        self.assertIn("pay", c["chests"])
        self.assertIn("Which chest shall hold my pay?", await self.say("@tomas yes"))
        self.assertEqual(list(c["chests"]), ["produce"])
        self.assertIn("give me its number", await self.say("@tomas remove 9"))

    async def test_mira_label_shared_chest_and_area(self) -> None:
        await self.hire("mira")
        c = self.server.contracts["mira-p01"]
        c["chests"] = {"pay": "1,64,1", "drop": "3,64,1"}
        c["has"] |= set(c["chests"])
        c["label"] = "wood"
        self.assertIn("The label is gone", await self.say("@mira remove the label"))
        self.assertIn("no label of mine", await self.say("@mira bỏ rương này"))
        self.server.look["P01"] = "3,64,1"
        self.assertIn("no shared chest then", await self.say("@mira remove the label from this chest"))
        await self.say("@mira no")
        self.assertIn("I stop then", await self.say("@mira forget the work area"))
        await self.say("@mira yes")
        self.assertEqual((c["zone"], c["reason"]), (None, "no_zone"))
        for line in ("status", "continue"):
            self.assertIn("say 'new area'", await self.say(f"@mira {line}"))
        self.assertEqual(c["reason"], "no_zone")
        await self.say("@mira new area")
        await self.say("@mira yes")
        self.assertIsNotNone(c["zone"])

    async def test_dorin_keeps_his_tunnel_and_an_old_mod_changes_nothing(self) -> None:
        await self.hire("dorin")
        self.assertIn("new tunnel", await self.say("@dorin forget the work area"))
        self.server.refuse = {"humanai worker places": "Unknown or incomplete command"}
        self.server.knows_chest_list = False
        self.assertIn("Show me another chest", await self.say("@dorin forget this chest"))
        self.assertIn("Show me another chest", await self.say("@dorin list my chests"))
        self.assertEqual(self.forgotten(), [])


class TestOdetteReport(WorkerCase):
    SOLD = " done=no_stock net=9 sold=minecraft:wheat*120,minecraft:paper*48"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.hire("odette")
        self.c = self.server.contracts["odette-p01"]
        self.server.log.clear()

    async def test_told_once_with_goods_and_emeralds(self) -> None:
        self.c["sales"] = self.SOLD
        await self.event("ODETTE_STOP_REASON odette P01 no_stock")
        self.assertIn("120 wheat, 48 paper", self.server.said())
        self.assertIn("earned you 9 Emeralds", self.server.said())
        self.assertNotIn("nothing left to sell", self.server.said())
        self.server.log.clear()
        self.c["sales"] = self.SOLD
        await self.event("ODETTE_STOP_REASON odette P01 no_stock")
        await self.d._worker_minute(time.time())
        self.assertEqual(self.server.said(), "", "a farm that refills the chest is no reason to repeat it every minute")
        await self.d._worker_minute(time.time() + 1300)
        self.assertEqual(self.server.said().count("120 wheat"), 1, "but it is not lost either")

    async def test_owner_who_was_away_hears_it_at_login_also_after_a_restart(self) -> None:
        self.d.online_players = {"P02"}
        self.c["sales"] = self.SOLD.replace("no_stock", "daily_cap")
        await self.event("ODETTE_STOP_REASON odette P01 daily_cap")
        self.assertEqual(self.server.said(), "")
        await self.mem.close()
        self.d, self.mem = await self.boot({})
        for _ in range(2):
            await self.d._deliver_worker_join_notices("P01")
        self.assertEqual(self.server.said().count("limit is reached"), 1)

    async def test_an_old_mod_or_no_sale_keeps_the_plain_line(self) -> None:
        for sales in ("", " done=none net=0 sold=none"):
            self.server.log.clear()
            self.c["sales"] = sales
            await self.event("ODETTE_STOP_REASON odette P01 no_stock")
            self.assertIn("nothing left to sell", self.server.said())


class TestWand(WorkerCase):
    async def test_a_lost_wand_is_replaced_but_never_farmed(self) -> None:
        self.assertIn("Take this Surveyor's Wand", await self.say("@mira I lost my wand"))
        self.assertIn("still in your pack", await self.say("@dorin mất gậy rồi"))
        self.server.wands.clear()
        self.assertIn("ask again in 5 minutes", await self.say("@kestrel cho xin gậy"))
        self.assertEqual(len(self.server.ran("give P01 ")), 1)
        await self.mem.set_cooldown("worker:wand:p01", 0)
        self.assertIn("Take this", await self.say("@tomas can I have a wand?"))

    async def test_asking_for_a_wand_keeps_the_open_question(self) -> None:
        await self.hire("mira")
        await self.say("@mira quit")
        await self.say("@mira give me a wand")
        await self.say("@mira yes")
        self.assertNotIn("mira-p01", self.server.contracts)


class TestWords(unittest.TestCase):
    def test_a_wand_in_passing_is_no_wish_for_one(self) -> None:
        for text in ("I lost my wand", "mất gậy rồi", "cho xin gay", "can I have a wand?"):
            self.assertTrue(wants_wand(text), text)
        for text in ("new area, marked with my wand", "expand, I have used the wand", "cây cầu này muốn gãy rồi, xây cầu mới đi",
                     "vùng mới, đánh dấu bằng gậy rồi"):
            self.assertFalse(wants_wand(text), text)

    def test_forget_orders(self) -> None:
        for text, kind, number, role in (
            ("remove this field", "field", 0, ""), ("forget this chest", "chest", 0, ""), ("stop using that chest", "chest", 0, ""),
            ("bỏ ruộng này", "field", 0, ""), ("bỏ rương này", "chest", 0, ""), ("bo ruong nay", "", 0, ""), ("bỏ rương số 2 đi", "chest", 2, ""),
            ("remove the label", "label", 0, ""), ("forget the work area", "area", 0, ""), ("bỏ chuồng này", "pen", 0, ""),
            ("remove 2", "", 2, ""), ("quên rương lương đi", "chest", 0, "pay"), ("đừng dùng rương này nữa", "chest", 0, ""),
        ):
            o = parse_forget_order(text)
            self.assertEqual((o.kind, o.number, o.role), (kind, number, role), text)
            self.assertEqual(detect_worker_chat_intent(text), "forget_place", text)
        for text in ("don't forget this chest", "đừng bỏ rương này", "bỏ gỗ vào rương này", "dùng rương này làm rương lương", "clear this chest",
                     "đúng, dùng rương này", "if you remove this chest", "remove the goods from this chest", "I will remove this chest",
                     "stop digging", "don't use bone meal", "bỏ đá vụn", "dùng rương này", "this chest is for wood"):
            self.assertIsNone(parse_forget_order(text), text)

    def test_lists_and_wands(self) -> None:
        for text, which in (("list my fields", "field"), ("liệt kê rương", "chest"), ("liet ke ruong", ""), ("show my places", ""),
                            ("which chests do you use?", "chest"), ("what chests are best", None), ("list", None)):
            self.assertEqual(parse_list_places(text), which, text)
        for text in ("I lost my wand", "give me a wand", "mất gậy rồi", "cho xin gậy", "mat gay roi", "I don't have a wand", "where is my wand"):
            self.assertTrue(wants_wand(text), text)
        for text in ("I have a wand", "I don't need a wand", "bán gậy", "đừng bán gậy", "what is the wand for?", "không cần gậy", "give me a hand"):
            self.assertFalse(wants_wand(text), text)


if __name__ == "__main__":
    unittest.main()
