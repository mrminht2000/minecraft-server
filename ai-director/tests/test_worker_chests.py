"""The player chooses the chests of his workers: the question after the hire, sharing, putting one down and taking it away."""

from __future__ import annotations

import time
import unittest
from typing import Any
from unittest.mock import patch

from src.worker_chat import (
    adds_chest, chest_question, parse_forget_order, shows_area,
    asks_about_chests, detect_worker_chat_intent, is_pay_for_all, moves_to_chest, names_material_chest, parse_place_chest, parse_same_chest, picks_chest, takes_chest_away,
)
from tests.test_worker_desk import RAW, WorkerCase


class ChestCase(WorkerCase):
    def chests(self, wtype: str, player: str = "p01") -> dict[str, str]:
        return self.server.contracts[f"{wtype}-{player}"]["chests"]

    def look_at(self, at: str = "", player: str = "P01") -> None:
        self.server.chest_in_sight.pop(player, None)
        if at:
            self.server.chest_in_sight[player] = at

    async def restart(self, **extra: Any) -> None:
        await self.mem.close()
        self.d, self.mem = await self.boot(extra)


class TestQuestionAfterTheHire(ChestCase):
    async def test_nothing_is_chosen_for_the_player(self) -> None:
        self.look_at("9,64,-9")
        for wtype in ("mira", "tomas", "dorin", "odette"):
            shown = await self.hire(wtype)
            self.assertIn("Which chest shall hold my pay?", shown)
            self.assertIn("place a chest here", shown)
            self.assertEqual(self.chests(wtype), {}, "the chest in sight is not his yet")
            self.assertIsNone(RAW.search(shown))
        for word in ("placekit", "placedrop", "placechests", "placeoutput", "placechest", "usechest", "setchest"):
            self.assertFalse(any(word in c for c in self.server.log), word)

    async def test_a_bare_answer_takes_the_chest_in_sight_then_the_next_one_is_asked_for(self) -> None:
        for wtype, role, asks in (("mira", "drop", "sort goods from"), ("tomas", "produce", "takes the harvest"),
                                  ("dorin", "output", "takes what I dig"), ("odette", "stock", "goods to sell")):
            for first, second in (("this one", "rương này"), ("yes", "đây"), ("cái này", "here")):
                with self.subTest(worker=wtype, first=first):
                    self.server.contracts.clear()
                    self.server.bots.clear()
                    await self.hire(wtype)
                    self.look_at()
                    self.assertIn("Look straight at the chest", await self.say(f"@{wtype} {first}"))
                    self.look_at("9,64,-9")
                    shown = await self.say(f"@{wtype} {first}")
                    self.assertIn("I take my pay from the chest at 9, 64, -9.", shown)
                    self.assertIn(asks, shown)
                    self.look_at("12,64,-9")
                    self.assertIn("12, 64, -9", await self.say(f"@{wtype} {second}"))
                    self.assertEqual(self.chests(wtype), {"pay": "9,64,-9", role: "12,64,-9"})

    async def test_the_answer_needs_no_name_right_after_the_hire(self) -> None:
        for answer in ("this one", "rương này", "yes", "ngươi dùng rương này đi", "I choose this one", "you can use this chest"):
            with self.subTest(answer=answer):
                self.server.contracts.clear()
                self.server.bots.clear()
                await self.say("@orin hire Dorin")
                self.look_at("9,64,-9")
                self.assertIn("I take my pay from the chest at 9, 64, -9.", await self.say(answer))
        # Long after the last word with any NPC, beside another player: words about a chest still find him, a bare yes does not
        self.server.contracts["dorin-p01"]["chests"] = {}
        self.d._chat_sessions.clear()
        self.d._chest_asked_at = {"dorin-p01:pay": time.time() - 200.0}
        self.assertEqual(await self.say("yes"), "")
        self.assertIn("9, 64, -9", await self.say("this one"))
        self.d._chest_asked_at = {"dorin-p01:output": time.time() - 400.0}
        self.assertEqual(await self.say("this one"), "", "five minutes later it is talk among players again")

    async def test_a_yes_long_after_the_question_or_in_a_cave_is_no_answer_to_it(self) -> None:
        await self.hire("dorin")
        self.look_at("9,64,-9")
        self.d._chest_asked_at["dorin-p01:pay"] = time.time() - 600.0
        await self.say("@dorin yes")
        self.d._chest_asked_at["dorin-p01:pay"] = time.time()
        self.server.contracts["dorin-p01"]["cave"] = 20
        await self.say("@dorin ok")
        self.assertEqual(self.chests("dorin"), {})

    async def test_words_about_goods_and_wages_order_no_tunnel_and_no_new_chest(self) -> None:
        await self.hire("dorin")
        self.look_at("9,64,-9")
        await self.say("@dorin this one")
        for text in ("put everything you dig in this chest", "bỏ đồ đào vào rương này"):
            self.chests("dorin").pop("output", None)
            shown = await self.say(f"@dorin {text}")
            self.assertEqual((self.chests("dorin").get("output"), "Say 'yes' and I dig" in shown), ("9,64,-9", False), text)
        for text in ("để lương ở rương kia", "đặt lương vào rương đó", "để tiền lương vào rương kia"):
            self.assertIsNone(parse_place_chest(text), text)
        for text in ("đặt rương ở đây", "place an output chest here", "đặt rương để đựng đồ đào"):
            self.assertIsNotNone(parse_place_chest(text), text)

    async def test_same_as_before_moves_no_chosen_chest(self) -> None:
        await self.hire("mira")
        self.look_at("9,64,-9")
        await self.say("@mira this one")
        await self.hire("dorin")
        for at in ("20,64,20", "21,64,20"):
            self.look_at(at)
            await self.say("@dorin this one")
        for text in ("same as before", "same", "like Mira", "giống Mira"):
            await self.say(f"@dorin {text}")
            self.assertEqual(self.chests("dorin")["pay"], "20,64,20", text)
        await self.say("@dorin share the chest with Mira")
        self.assertEqual(self.chests("dorin")["pay"], "9,64,-9")

    async def test_a_broken_goods_chest_is_asked_for(self) -> None:
        for wtype, role, asks in (("mira", "drop", "sort goods from"), ("odette", "stock", "goods to sell")):
            await self.hire(wtype)
            self.look_at("9,64,-9" if wtype == "mira" else "30,64,30")
            await self.say(f"@{wtype} this one")
            self.server.log.clear()
            kind = "WORKER_STOP_REASON" if wtype == "mira" else "ODETTE_STOP_REASON"
            self.d._chest_asked_at.clear()
            await self.event(f"{kind} {wtype} P01 {role}_missing")
            self.assertIn(asks, "\n".join(self.server.log))

    async def test_questions_refusals_and_other_talk_choose_nothing_and_keep_the_question_open(self) -> None:
        await self.hire("dorin")
        self.look_at("9,64,-9")
        for line in ("this one?", "not this one", "no", "đừng dùng rương này", "rương này được không", "what a fine chest",
                     "can I use the same chest as Mira?", "don't use this as the pay chest", "nice weather"):
            with self.subTest(line=line):
                await self.say(f"@dorin {line}")
                self.assertEqual(self.chests("dorin"), {})
        await self.restart()
        self.assertIn("Which chest shall hold my pay?", await self.say("@dorin status"))
        await self.say("@dorin yes")
        self.assertEqual(self.chests("dorin"), {"pay": "9,64,-9"})

    async def test_yes_answers_his_other_question_first(self) -> None:
        await self.hire("dorin")
        self.look_at("9,64,-9")
        await self.say("@dorin dig north 20")
        await self.say("@dorin yes")
        self.assertTrue(self.server.contracts["dorin-p01"]["plan"])
        self.assertEqual(self.chests("dorin"), {})
        self.server.contracts["dorin-p01"].update(paused="true", reason="obstacle:bell_zone")
        await self.say("@dorin yes")
        self.assertEqual(self.chests("dorin"), {}, "that yes was for the Bell")

    async def test_mira_still_hears_labels_while_the_question_is_open(self) -> None:
        await self.hire("mira")
        self.look_at("9,64,-9")
        await self.say("@mira this chest is for wood")
        self.assertEqual((self.server.contracts["mira-p01"]["label"], self.chests("mira")), ("wood", {}))
        for line in ("where is the drop chest?", "don't use this as the drop chest", "is this the shared chest?"):
            await self.say(f"@mira {line}")
            self.assertEqual(self.chests("mira"), {}, line)

    async def test_a_refused_chest_is_explained_and_not_taken(self) -> None:
        await self.hire("dorin")
        self.look_at("9,64,-9")
        for code, words in (("loot_table_chest", "still untouched"), ("claimed_by:P02", "someone else"), ("too_far", "too far"),
                            ("same_as_drop", "Mira empties"), ("no_chest_in_sight", "Look straight")):
            self.server.refuse = {"humanai worker usechest": f"ERR {code}"}
            shown = await self.say("@dorin this one")
            self.assertIn(words, shown)
            self.assertEqual("Mira can carry" in shown, code == "too_far", code)
        self.assertEqual(self.chests("dorin"), {})


class TestChestQuestions(ChestCase):
    async def ready(self, wtype: str = "tomas", **chests: str) -> None:
        await self.hire(wtype)
        for role, at in chests.items():
            await self.d._worker_cmd(f"humanai worker setchest {wtype}-p01 {role} {at.replace(',', ' ')}")
        self.server.feet["P01"] = "0,64,0"

    def asked(self) -> list[str]:
        return [c.split("worker chests ")[1] for c in self.server.log if "worker chests" in c]

    async def test_all_of_them_come_as_a_list_to_click(self) -> None:
        await self.ready(pay="9,64,-9", produce="12,64,-9")
        for text in ("show me your chest", "show me your chests", "which chest do you use?", "cho tôi xem rương của bạn", "quản lý rương"):
            self.server.log.clear()
            self.assertIn("The same numbers glow above them", await self.say(f"@tomas {text}"), text)
            self.assertEqual(self.asked(), ["P01 tomas panel"], text)
        await self.ready("mira")
        self.assertIn("I use no chest yet", await self.say("@mira show me your chests"))

    async def test_one_kind_is_named_and_lit(self) -> None:
        await self.ready(pay="0,64,-30", produce="12,64,-9", seeds="12,70,-9")
        for text, what, line in (("where are your harvest chest", "produce", "2: the harvest chest, 12, 64, -9. 15 blocks southeast".replace("southeast", "northeast")),
                                 ("rương lương ở đâu?", "pay", "1: the pay chest, 0, 64, -30. 30 blocks north."),
                                 ("where do you put the harvest?", "produce", "the harvest chest"), ("show chest 1", "1", "the pay chest"),
                                 ("find the seed chest", "seeds", "the seed chest")):
            self.server.log.clear()
            shown = await self.say(f"@tomas {text}")
            self.assertIn(line, shown, text)
            self.assertIn("beam of light", shown, text)
            self.assertEqual(self.asked(), [f"P01 tomas {what}"], text)
        self.assertIn("I have no such chest", await self.say("@tomas where is the supply chest?"))

    async def test_the_chest_in_sight_is_named(self) -> None:
        await self.ready(pay="9,64,-9", produce="12,64,-9")
        for look, text, want in (("9,64,-9", "is this your pay chest", "Yes, that is the pay chest"), ("12,64,-9", "is this your pay chest?", "No. That is the harvest chest, number 2"),
                                 ("12,64,-9", "rương này là rương gì?", "That is the harvest chest"), ("50,64,-9", "is this your harvest chest?", "No, I do not use that chest"),
                                 ("50,64,-9", "do you use this chest?", "No, I do not use that chest"), ("", "whose chest is this?", "Look straight at the chest")):
            self.server.look.pop("P01", None)
            if look:
                self.server.look["P01"] = look
            before = dict(self.chests("tomas"))
            self.assertIn(want, await self.say(f"@tomas {text}"), text)
            self.assertEqual(self.chests("tomas"), before, text)

    async def test_an_open_question_and_an_old_mod_survive_it(self) -> None:
        await self.ready(pay="9,64,-9")
        await self.say("@tomas quit")
        await self.say("@tomas where is your pay chest?")
        await self.say("@tomas yes")
        self.assertNotIn("tomas-p01", self.server.contracts)
        self.server.knows_chest_list = False
        await self.ready("dorin", pay="9,64,-9")
        self.assertIn("1: the pay chest at 9, 64, -9.", await self.say("@dorin which chest do you use?"))

    def test_words(self) -> None:
        for text, kind, role in (
            ("show me your chest", "all", ""), ("manage chests", "all", ""), ("what chests do you have?", "all", ""), ("hiện các rương", "all", ""),
            ("where are your harvest chest", "role", "produce"), ("where do you take your pay from?", "role", "pay"), ("rương nào là rương lương", "role", "pay"),
            ("is this your pay chest", "this", "pay"), ("đây có phải rương lương không?", "this", "pay"), ("rương này của ai?", "this", ""), ("tìm rương số 3", "number", ""), ("cái hòm này của ai?", "this", ""), ("ruong luong o dau", "role", "pay"),
        ):
            q = chest_question(text, "produce")
            self.assertIsNotNone(q, text)
            self.assertEqual((q.kind, q.role), (kind, role), text)
            self.assertEqual(detect_worker_chat_intent(text), "list_places", text)
        for text in ("this is the pay chest", "use this chest", "rương này", "remove this chest", "what chests are best", "this chest is for wood", "place a chest here",
                     "can you use this chest?", "this chest too", "đổi rương này", "where is the treasure chest?", "put the harvest in this chest", "where should I put the chest?",
                     "sell everything in the chest", "show me your area", "where are you?", "rương này để hạt giống", "take your chest away", "đừng dùng rương vật liệu này", "xem ruộng",
                     "xem ruong", "hôm nay có việc gì không", "hom nay co viec gi khong", "hôm nay bạn làm gì", "is this chest ok for wheat", "this one?", "rương này được không", "the pay chest is empty", "what is in the chest?", "đây là rương lương"):
            self.assertIsNone(chest_question(text, "produce"), text)


class TestWorkAreaGlows(ChestCase):
    async def test_every_trade_shows_where_it_works(self) -> None:
        await self.hire("tomas")
        self.server.contracts["tomas-p01"]["boxes"] = [("field", (0, 63, 0, 63, 70, 63))]
        await self.hire("dorin")
        self.assertIn("I use no such place", await self.say("@dorin show me your area"))
        self.server.contracts["dorin-p01"]["tunnel"] = "0,60,0,2,63,40"
        await self.hire("odette")
        self.server.contracts["odette-p01"]["zone"] = (0, 60, 0, 40, 70, 40)
        for wtype, what in (("tomas", "a field"), ("dorin", "the tunnel"), ("odette", "the work area")):
            for text in ("show me your area", "where do you work?", "cho tôi xem khu vực làm việc của bạn"):
                self.server.log.clear()
                shown = await self.say(f"@{wtype} {text}")
                self.assertIn(what, shown, text)
                self.assertIn("edges glow for you", shown, text)
                self.assertTrue(any(f"worker glow P01 {wtype}-p01" in c for c in self.server.log), text)
        self.assertNotIn("remove", await self.say("@dorin show me the tunnel"))
        self.assertIn("My work area is the tunnel", await self.say("@dorin remove 1"))
        self.assertNotIn("edges glow", await self.say("@tomas list my chests"))

    async def test_her_area_is_changed_in_plain_words(self) -> None:
        for text in ("đổi khu vực làm việc", "đổi nơi làm việc", "chuyển khu vực làm việc", "change your area", "new area"):
            self.assertEqual(detect_worker_chat_intent(text), "expand_zone", text)
        await self.hire("odette")
        self.server.selection["P01"] = ("100,64,100", "130,64,130")
        self.assertIn("Move my work to the area you marked", await self.say("@odette đổi nơi làm việc"))
        self.assertIn("new area now", await self.say("@odette yes"))
        self.assertEqual(self.server.contracts["odette-p01"]["zone"][:3], (100, 64, 100))
        self.assertIn("say 'new area'", await self.say("@odette how do I change your area?"))

    def test_words_for_it(self) -> None:
        for text in ("show me your area", "highlight your work area", "show the field", "can you show me where you work?", "where is your field?",
                     "which area do you work in?", "cho tôi xem ruộng", "hiện vùng làm việc", "highlight khu vực làm việc", "chỉ cho tôi khu bạn đang làm",
                     "khu vực làm việc của bạn ở đâu?", "bạn làm việc ở khu nào?", "khoanh vùng ruộng cho tôi xem", "xem khu dân làng"):
            self.assertTrue(shows_area(text), text)
        for text in ("add this field", "remove this field", "show me your chests", "cho tôi xem rương", "xem ruong", "where are you?", "dig a tunnel north",
                     "show me the tunnel plan costs", "new area", "this is the pen", "đào hầm", "where do you sell wheat", "chỉ bán lúa"):
            self.assertFalse(shows_area(text), text)


class TestSharing(ChestCase):
    async def test_the_question_names_a_worker_whose_chest_can_be_shared(self) -> None:
        await self.hire("mira")
        self.chests("mira")["pay"] = "15,64,-9"
        self.server.contracts["mira-p01"]["has"].add("pay")
        self.assertIn("'the same as Mira' for 15, 64, -9", await self.hire("dorin"))
        shown = await self.say("@dorin dùng chung với Mira")
        self.assertIn("I take my pay from the chest at 15, 64, -9. I share it with Mira.", shown)
        self.assertEqual(self.chests("dorin"), {"pay": "15,64,-9"})
        self.assertIn("takes what I dig", shown)
        self.assertIn("I share it with Mira", await self.say("@dorin the same chest"), "his own pay chest takes the ore too")
        self.assertEqual(self.chests("dorin"), {"pay": "15,64,-9", "output": "15,64,-9"})

    async def test_a_broken_or_foreign_pay_chest_is_not_offered(self) -> None:
        await self.hire("mira", player="P02")
        self.equip("mira", "P02")
        self.assertNotIn("the same as", await self.hire("dorin"))
        await self.hire("tomas")
        self.equip("tomas")
        self.server.gone.add(self.chests("tomas")["pay"])
        self.assertNotIn("the same as", await self.say("@dorin status"))
        self.assertIn("no such chest to share", await self.say("@dorin the same as Tomas"))
        self.server.gone.clear()
        self.assertIn("the same as Tomas", await self.say("@dorin status"))
        self.server.contracts["dorin-p01"]["at"] = "900,64,900"
        self.assertIn("the same as Tomas", await self.say("@dorin status"), "a pay chest may stand anywhere")

    async def test_without_a_name_it_is_the_one_most_of_them_use(self) -> None:
        for wtype, at in (("odette", "1,64,1"), ("mira", "5,64,5"), ("tomas", "5,64,5")):
            await self.hire(wtype)
            self.equip(wtype)["chests"]["pay"] = at
        self.assertIn("the same as Mira", await self.hire("dorin"))
        self.assertIn("I share it with Mira and Tomas.", await self.say("@dorin chung rương"))
        self.assertEqual(self.chests("dorin")["pay"], "5,64,5")

    async def test_the_second_one_of_a_trade_goes_by_his_own_name(self) -> None:
        await self.d.rcon.command("humanai worker create mira isolde P01")
        self.equip("mira")
        self.assertIn("'the same as Isolde'", await self.hire("dorin"))
        self.assertIn("I share it with Isolde", await self.say("@dorin the same as Isolde"))

    async def test_goods_go_where_the_other_ones_goods_are(self) -> None:
        for wtype in ("tomas", "mira"):
            await self.hire(wtype)
            self.equip(wtype)
        await self.hire("dorin")
        self.look_at("9,64,-9")
        await self.say("@dorin this one")
        await self.say("@dorin the same as Mira")
        self.assertEqual(self.chests("dorin"), {"pay": "9,64,-9", "output": self.chests("mira")["drop"]}, "Mira sorts what Dorin digs")

    async def test_mira_never_empties_a_pay_chest(self) -> None:
        await self.hire("mira")
        self.look_at("9,64,-9")
        await self.say("@mira this one")
        self.assertIn("Emeralds would be sorted away", await self.say("@mira the same chest"))
        self.assertIn("Emeralds would be sorted away", await self.say("@mira this is the shared chest"))
        self.look_at("12,64,-9")
        await self.say("@mira this one")
        await self.hire("dorin")
        self.assertIn("Mira empties that chest", await self.say("@dorin this one"))
        self.assertEqual((self.chests("mira"), self.chests("dorin")), ({"pay": "9,64,-9", "drop": "12,64,-9"}, {}))

    async def test_naming_a_chest_to_one_changes_only_him_and_the_way_for_all_is_told_once(self) -> None:
        for wtype in ("mira", "tomas", "dorin"):
            await self.hire(wtype)
            self.equip(wtype)
        before = self.chests("mira")["pay"], self.chests("tomas")["pay"]
        self.look_at("9,64,-9")
        shown = await self.say("@dorin this is the pay chest")
        self.assertIn("Another one pays Mira and Tomas. Say 'this is the pay chest for everyone'", shown)
        self.assertEqual((self.chests("mira")["pay"], self.chests("tomas")["pay"]), before)
        await self.restart()
        self.look_at("10,64,-9")
        self.assertNotIn("for everyone", await self.say("@dorin this is the pay chest"))

    async def test_one_order_sets_it_for_all_his_contracts_and_nobody_elses(self) -> None:
        await self.hire("mira", player="P02")
        theirs = dict(self.equip("mira", "P02")["chests"])
        for wtype in ("mira", "tomas", "dorin", "odette"):
            await self.hire(wtype)
            self.equip(wtype)
        await self.d.rcon.command("humanai worker create bram bram P01")
        for i, line in enumerate(("this is the pay chest for everyone", "all of you take your pay here", "rương này trả lương cho tất cả")):
            at = f"{40 + i},64,-9"
            self.look_at(at)
            shown = await self.say(f"@dorin {line}")
            for name in ("Dorin", "Mira", "Tomas", "Odette", "Bram"):
                self.assertIn(name, shown)
            self.assertEqual({self.chests(w)["pay"] for w in ("mira", "tomas", "dorin", "odette", "bram")}, {at})
        self.assertEqual(self.chests("mira", "p02"), theirs)
        self.look_at("50,64,-9")
        await self.say("@dorin is this the pay chest for everyone?")
        self.server.refuse = {"humanai worker setchest tomas-p01": "ERR too_far"}
        self.assertIn("no use to Tomas", await self.say("@dorin this is the pay chest for everyone"))
        self.assertEqual((self.chests("tomas")["pay"], self.chests("mira")["pay"]), ("42,64,-9", "50,64,-9"))


class TestPutDownAndTakenAway(ChestCase):
    async def test_a_chest_is_put_down_where_the_player_looks_for_what_is_missing(self) -> None:
        await self.hire("dorin")
        self.assertIn("No chest can stand there", await self.say("@dorin place a chest here"))
        self.server.floor_in_sight["P01"] = "11,64,-9"
        for line in ("where should I place a chest?", "don't place a chest here", "đừng đặt rương ở đây", "can you place a chest here?"):
            await self.say(f"@dorin {line}")
            self.assertEqual(self.server.kits, set(), line)
        self.assertIn("takes what I dig", await self.say("@dorin đặt rương ở đây"))
        self.server.floor_in_sight["P01"] = "13,64,-9"
        await self.say("@dorin place a chest here")
        self.assertEqual(self.chests("dorin"), {"pay": "11,64,-9", "output": "13,64,-9"})
        self.server.floor_in_sight["P01"] = "15,64,-9"
        self.assertIn("Name the one to replace", await self.say("@dorin place a chest here"))
        await self.say("@dorin place an output chest here")
        self.assertEqual((self.chests("dorin")["output"], self.server.kits), ("15,64,-9", {"11,64,-9", "15,64,-9"}))
        self.server.refuse = {"humanai worker placechest": "ERR kit_limit_3_per_day"}
        self.assertIn("enough new chests for you today", await self.say("@dorin place a pay chest here"))

    async def test_an_older_mod_uses_the_chest_in_sight_and_never_puts_one_down(self) -> None:
        self.server.knows_chest_orders = False
        await self.hire("dorin")
        self.assertIn("Look straight at the chest", await self.say("@dorin place a chest here"))
        self.look_at("9,64,-9")
        await self.say("@dorin place a chest here")
        self.assertEqual(self.chests("dorin"), {"pay": "9,64,-9"})
        shown = await self.say("@dorin take your chest away")
        self.assertIsNone(RAW.search(shown), shown)
        self.assertEqual(self.chests("dorin"), {"pay": "9,64,-9"})
        self.assertFalse(any(w in c for c in self.server.log for w in ("placekit", "placeoutput")))

    async def test_a_shared_chest_stays_until_the_last_one_leaves(self) -> None:
        await self.hire("tomas")
        await self.hire("dorin")
        self.server.floor_in_sight["P01"] = "11,64,-9"
        await self.say("@tomas place a chest here")
        await self.say("@dorin the same as Tomas")
        self.look_at("11,64,-9")
        self.assertIn("Others still work with that chest", await self.say("@tomas take your chest away"))
        await self.say("@tomas quit")
        await self.say("@tomas yes")
        self.assertEqual(self.server.kits, {"11,64,-9"}, "Dorin is still paid from it")
        await self.restart()
        self.assertEqual(self.chests("dorin")["pay"], "11,64,-9")
        await self.say("@dorin quit")
        await self.say("@dorin yes")
        self.assertEqual(self.server.kits, set())

    async def test_only_an_empty_chest_of_his_own_is_taken_away(self) -> None:
        await self.hire("dorin")
        self.server.floor_in_sight["P01"] = "11,64,-9"
        await self.say("@dorin place a chest here")
        self.look_at("9,64,-9")
        self.assertIn("a chest that I put down", await self.say("@dorin take this chest away"))
        self.look_at("11,64,-9")
        self.server.goods.add("11,64,-9")
        self.assertIn("still something in it", await self.say("@dorin dọn rương đi"))
        self.assertEqual(self.chests("dorin"), {"pay": "11,64,-9"})
        self.server.goods.clear()
        shown = await self.say("@dorin dọn rương đi")
        self.assertIn("The chest is gone again", shown)
        self.assertIn("Which chest shall hold my pay?", shown)
        self.assertEqual((self.chests("dorin"), self.server.kits), ({}, set()))


class TestMissingChest(ChestCase):
    async def test_a_stop_for_want_of_a_chest_asks_for_exactly_that_one(self) -> None:
        for wtype in ("dorin", "tomas", "odette"):
            await self.hire(wtype)
            self.equip(wtype)
        for wtype, role, event, words in (
            ("dorin", "pay", "DORIN_STOP_REASON dorin P01 unpaid @1,2,3", "Which chest shall hold my pay?"),
            ("dorin", "output", "DORIN_STOP_REASON dorin P01 output_missing @1,2,3", "takes what I dig"),
            ("tomas", "produce", "WORKER_STOP_REASON tomas P01 produce_missing @1,2,3", "takes the harvest"),
            ("odette", "pay", "ODETTE_STOP_REASON odette P01 no_paybox", "Which chest shall hold my pay?"),
        ):
            with self.subTest(event=event):
                c = self.server.contracts[f"{wtype}-p01"]
                self.server.gone = {c["chests"][role]}
                c.update(paused="true", reason=event.split()[3])
                self.server.log.clear()
                self.d._chest_asked_at.clear()
                await self.event(event)
                await self.event(event)
                self.assertEqual(self.server.said().count(words), 1, "asked a moment ago, so not again")
                self.assertNotIn("is empty", self.server.said())
                self.assertIn(words, await self.say(f"@{wtype} status"))
                self.look_at("60,64,0")
                await self.say(f"@{wtype} this one")
                self.assertEqual(c["chests"][role], "60,64,0")
                c.update(paused="false", reason="none")

    async def test_an_empty_shared_chest_is_told_by_each_of_them_once(self) -> None:
        for wtype in ("dorin", "tomas"):
            await self.hire(wtype)
            self.equip(wtype)["chests"]["pay"] = "5,64,5"
        self.server.log.clear()
        await self.event("DORIN_STOP_REASON dorin P01 unpaid @1,2,3")
        await self.event("WORKER_STOP_REASON tomas P01 unpaid")
        await self.d._worker_minute(time.time())
        self.assertEqual(self.server.said().count("the pay chest is empty"), 2)


class TestBram(ChestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.restart(bram_contract_v2=True)
        await self.d._hire_builder("P01", "journeyman")

    async def test_he_asks_takes_the_answer_and_keeps_his_prices_apart(self) -> None:
        self.assertIn("Which chest shall hold my pay?", self.server.said())
        self.look_at("9,64,-9")
        self.d._builder_quotes["p01"] = {"tool": "start_blueprint", "args": {}, "expires_at": time.time() + 60}
        await self.say("@bram here")
        self.assertEqual(self.chests("bram"), {}, "with a price open that is no answer about the chest")
        self.d._builder_quotes.clear()
        await self.say("@bram nice house")
        self.assertIn("9, 64, -9", await self.say("@bram this one"))
        self.assertEqual(self.chests("bram"), {"pay": "9,64,-9"})
        self.look_at("10,64,-9")
        await self.say("@bram yes")
        self.assertEqual(self.chests("bram"), {"pay": "9,64,-9"}, "nothing is open any more")
        await self.hire("dorin")
        self.assertIn("I share it with Bram", await self.say("@dorin the same as Bram"))

    async def three_chests(self) -> None:
        for role, at in (("pay", "9 64 -9"), ("supply", "20 64 1"), ("supply+", "22 64 1")):
            await self.d._worker_cmd(f"humanai worker setchest bram-p01 {role} {at}")

    async def test_he_lets_all_his_chests_go_and_no_design(self) -> None:
        for text in ("remove all chests", "bỏ hết rương đi", "xóa tất cả rương", "delete all chest", "remove all"):
            await self.three_chests()
            before = len(self.server.log)
            said = await self.say(f"@bram {text}")
            for part in ("9, 64, -9", "20, 64, 1", "22, 64, 1", "let go of all 3"):
                self.assertIn(part, said, text)
            self.assertEqual(len(self.chests("bram")), 3, "not before the yes")
            self.assertIn("I let go of 3", await self.say("@bram yes"), text)
            self.assertEqual(self.chests("bram"), {}, text)
            self.assertFalse([c for c in self.server.log[before:] if "builder delete" in c], text)

    async def test_he_lets_one_chest_go(self) -> None:
        await self.three_chests()
        self.server.look["P01"] = "20,64,1"
        self.assertIn("I no longer use the supply chest", await self.say("@bram bỏ rương này đi"))
        self.assertNotIn("20,64,1", self.chests("bram").values())
        said = await self.say("@bram remove the pay chest")
        self.assertIn("take my pay from your pack", said)
        self.assertIn("nothing changes", await self.say("@bram no"))
        self.assertIn("9,64,-9", self.chests("bram").values())
        self.server.look["P01"] = "90,64,1"
        said = await self.say("@bram bỏ rương cũ đi")  # which one? he lists them
        self.assertIn("22, 64, 1", said)
        self.assertIn("Say 'remove 2'", said)
        await self.say("@bram remove 2")
        self.assertIn("I no longer use", await self.say("@bram yes"))
        self.assertEqual(list(self.chests("bram").values()), ["9,64,-9"])

    async def test_a_design_is_thrown_away_only_by_its_name_and_after_a_yes(self) -> None:
        self.server.replies["humanai builder list"] = "BLUEPRINTS builtin=cottage custom=brick_shed"
        self.server.replies["humanai builder delete"] = "DELETED brick_shed"
        for tool_name in ("all", "chests", "tower"):  # whatever a language model makes of the words
            said = await self.say("@bram throw that away", tool="delete_blueprint", name=tool_name)
            self.assertIn("threw nothing away", said, tool_name)
        self.assertIn("for good? Say 'yes'", await self.say("@bram delete brick_shed", tool="delete_blueprint", name="brick_shed"))
        self.assertEqual(self.server.ran("humanai builder delete"), [])
        await self.say("@bram yes")
        self.assertEqual(self.server.ran("humanai builder delete"), ["humanai builder delete brick_shed P01"])

    async def test_talk_without_a_chest_in_sight_goes_on_as_before(self) -> None:
        calls = len(self.brain.calls)
        await self.say("@bram yes")
        self.assertEqual(len(self.brain.calls), calls + 1)


class TestWords(unittest.TestCase):
    def check(self, fn: Any, want: Any, *lines: str) -> None:
        for line in lines:
            self.assertEqual(fn(line), want, f"{fn.__name__}: {line}")

    def test_this_one(self) -> None:
        self.check(picks_chest, True, "this one", "This one!", "this chest", "here", "right here", "use this one", "use this chest",
                   "that one please", "rương này", "ruong nay", "cái này", "cai nay", "đây", "đây nè", "dùng rương này",
                   "dung ruong nay", "lấy cái này đi", "ok this one", "ở đây", "this is the one", "cái rương này nhé",
                   "đúng, rương này", "rương kia", "thùng này")
        self.check(picks_chest, False, "this one?", "not this one", "don't use this one", "đừng dùng rương này", "không phải rương này",
                   "rương này?", "this chest is for wood", "this one is ugly", "wait here", "come here", "rương này đẹp quá",
                   "rương này được không", "take this chest away", "here we go", "how about this one", "what is this",
                   "dừng", "is this one ok", "rương này để gỗ", "remove this chest", "bỏ rương này", "no", "đừng", "today")

    def test_the_same(self) -> None:
        self.check(parse_same_chest, "mira", "the same as Mira", "same as mira", "same chest as Mira", "share with Mira", "use Mira's chest",
                   "Mira's chest", "dùng chung với Mira", "chung với Mira", "dung chung voi mira", "chung rương với Mira",
                   "rương của Mira", "giống Mira", "như Mira", "dùng rương của Mira đi", "the same as Isolde",
                   "cùng rương với Mira", "dùng rương chung với Mira", "share a chest with Mira",
                   "take the same chest as Mira")
        self.check(parse_same_chest, "", "the same chest", "same chest", "the same", "same one", "the same as the others", "chung rương",
                   "dùng chung", "dùng chung rương", "dùng chung một rương", "cùng rương", "use the same pay chest", "same",
                   "use the same chest please", "chung rương luôn")
        self.check(parse_same_chest, "bram", "same as Bram", "dùng chung với Bram")
        self.check(parse_same_chest, None, "the same as yesterday", "is it the same chest as Mira?", "not the same chest",
                   "đừng dùng chung với Mira", "can I use the same chest as Mira", "do you like Mira", "Mira", "same to you",
                   "dùng chung được không", "rương chung", "đây là rương chung", "I like Mira", "chúng ta đi",
                   "why the same chest")

    def test_put_down(self) -> None:
        self.check(parse_place_chest, "", "place a chest here", "place a chest", "put a chest here please", "put down a chest here",
                   "đặt rương ở đây", "dat ruong o day", "đặt một cái rương ở đây đi", "đặt giúp tôi cái rương ở đây",
                   "can you place a chest here?", "set a chest there", "để một rương ở đây",
                   "đặt cho tôi một rương ở đây nhé", "give me a chest here", "please place a new chest here",
                   "đặt rương mới ở chỗ này")
        for role, lines in {
            "output": ("place an output chest here", "đặt rương chứa đồ đào ở đây"), "drop": ("place a shared chest here",),
            "pay": ("place the pay chest here", "đặt rương lương ở đây", "đặt rương trả lương ở đây"),
            "stock": ("place a stock chest here",), "produce": ("đặt rương nông sản ở đây",), "supply": ("đặt rương vật tư ở đây",),
        }.items():
            self.check(parse_place_chest, role, *lines)
        self.check(parse_place_chest, None, "don't place a chest here", "đừng đặt rương ở đây", "can I place a chest here?",
                   "where should I place a chest?", "I placed a chest here", "put wood in this chest",
                   "put a label on this chest", "đặt rương này làm rương lương", "set this chest as pay chest",
                   "should I put a chest here", "đặt ruộng ở đây", "đặt rương ở đây được không",
                   "place the wood in the chest", "đặt rương ở đâu", "đất ruộng ở đây", "bỏ gỗ vào rương này",
                   "put the goods in the chest here", "tôi đặt rương ở đây rồi")

    def test_everyone_and_away(self) -> None:
        self.check(is_pay_for_all, True, "this is the pay chest for everyone", "all of you take your pay here", "rương này trả lương cho tất cả",
                   "đây là rương lương cho mọi người", "everyone take your wages here", "ruong nay tra luong cho tat ca",
                   "tất cả nhận lương ở đây", "mọi người lấy lương ở rương này", "this is the pay chest for all of you",
                   "use this as the pay chest for all my workers")
        self.check(is_pay_for_all, False, "is this the pay chest for everyone?", "this is the pay chest", "don't use this pay chest for everyone",
                   "everyone is here", "where does everyone get their pay here", "đừng lấy lương cho tất cả ở đây",
                   "this chest is for everyone", "all of you work well", "rương này trả lương cho tất cả được không",
                   "tell everyone where the pay chest is")
        self.check(takes_chest_away, True, "take your chest away", "dọn rương đi", "don ruong di", "take this chest away", "take away your chest",
                   "get rid of your chest", "cất rương đi", "take your pay chest back", "dọn rương của ngươi đi",
                   "can you take your chest away?", "dọn cái rương này đi", "take that chest down", "pick up your chest",
                   "mang rương đi", "thu dọn rương đi")
        self.check(takes_chest_away, False, "don't take your chest away", "đừng dọn rương", "take the wood away from this chest", "take this chest",
                   "clear this chest", "dọn ruộng đi", "did you take the chest away?", "take your pay", "remove this chest",
                   "why did you take my chest away", "dọn kho đi", "take goods from this chest")

    def test_a_refusal_gives_a_chest_no_role(self) -> None:
        for line in ("don't use this as the pay chest", "đừng dùng rương này làm rương lương", "this is not the pay chest", "đây không phải rương lương"):
            self.assertEqual(detect_worker_chat_intent(line), "chat", line)
        self.assertEqual(detect_worker_chat_intent("dùng rương này làm rương lương"), "use_chest")


class TestAskingAndChanging(WorkerCase):
    """How players really ask about a worker's chests and give him another one."""

    async def acts(self, text: str) -> list[str]:
        before = len(self.server.log)
        self.said = await self.say(text)
        return [c.split("worker ", 1)[1] for c in self.server.log[before:] if "worker usechest" in c]

    async def test_he_names_his_chests_and_how_to_change_them(self) -> None:
        await self.hire("tomas")
        await self.d._worker_cmd("humanai worker setchest tomas-p01 pay 10 64 10")
        self.server.knows_chest_list = False
        for q in ("rương làm việc của bạn ở đâu?", "bạn đang dùng rương nào", "rương lương ở đâu", "which chest do you use?", "what is the work chest?"):
            self.assertEqual(await self.acts(f"@tomas {q}"), [], q)
            self.assertIn("10, 64, 10", self.said, q)
            self.assertIn("this is the harvest chest", self.said, q)

    async def test_the_chest_in_sight_takes_over(self) -> None:
        await self.hire("tomas")
        await self.d._worker_cmd("humanai worker setchest tomas-p01 pay 10 64 10")
        for q in ("rương này là rương làm việc", "đổi rương làm việc sang rương này", "this is the harvest chest"):
            self.assertEqual(await self.acts(f"@tomas {q}"), ["usechest tomas-p01 produce P01"], q)
        self.assertEqual(await self.acts("@tomas đổi rương lương sang rương này"), ["usechest tomas-p01 pay P01"])

    async def test_one_more_chest_is_added_not_exchanged(self) -> None:
        await self.hire("tomas")
        for role in ("pay", "produce"):
            await self.d._worker_cmd(f"humanai worker setchest tomas-p01 {role} 10 64 10")
        for q in ("this chest too", "use this chest as well", "dùng thêm rương này", "rương này nữa", "rương này cũng là rương nông sản",
                  "put the harvest in this chest too", "add another chest here"):
            self.assertEqual((await self.acts(f"@tomas {q}"))[:1], ["usechest tomas-p01 produce+ P01"], q)
            self.assertIn("I use the chest at", self.said, q)
        self.assertEqual(await self.acts("@tomas rương vật tư này nữa"), ["usechest tomas-p01 supply P01"], "the first of its kind")
        self.assertEqual(await self.acts("@tomas this is a supply chest too"), ["usechest tomas-p01 supply+ P01"])

    async def test_a_full_chest_asks_for_another(self) -> None:
        await self.hire("tomas")
        for role in ("pay", "produce"):
            await self.d._worker_cmd(f"humanai worker setchest tomas-p01 {role} 10 64 10")
        self.server.contracts["tomas-p01"].update(paused="true", reason="produce_full")
        self.assertIn("say 'this chest too'", await self.say("@tomas status"))
        self.assertEqual(await self.acts("@tomas this one"), ["usechest tomas-p01 produce+ P01"])

    async def test_seeds_get_a_chest_of_their_own_when_the_player_wants_it(self) -> None:
        await self.hire("tomas")
        for role in ("pay", "produce"):
            await self.d._worker_cmd(f"humanai worker setchest tomas-p01 {role} 10 64 10")
        for q in ("this is the seed chest", "this chest is for seeds and poisonous potatoes", "bỏ hạt giống vào rương này",
                  "rương này để hạt giống và khoai tây độc", "put the seeds in this chest too"):
            self.assertEqual(await self.acts(f"@tomas {q}"), ["usechest tomas-p01 seeds P01"], q)
            self.assertIn("Seeds and poisonous potatoes go into", self.said, q)
        self.server.knows_chest_list = False
        self.assertIn("this is the seed chest", await self.say("@tomas which chest do you use?"))
        self.assertIn("the seed chest at", self.said + self.server.said())

    async def test_all_chests_of_a_worker_go_at_once(self) -> None:
        for wtype, text in (("tomas", "remove all chests"), ("dorin", "bỏ tất cả rương"), ("mira", "bỏ hết rương đi")):
            await self.hire(wtype)
            role = {"tomas": "produce", "dorin": "output", "mira": "drop"}[wtype]
            await self.d._worker_cmd(f"humanai worker setchest {wtype}-p01 pay 10 64 10")
            await self.d._worker_cmd(f"humanai worker setchest {wtype}-p01 {role} 12 64 10")
            self.assertIn("let go of all 2", await self.say(f"@{wtype} {text}"))
            self.assertIn("I let go of 2", await self.say(f"@{wtype} yes"), wtype)
            self.assertEqual(self.server.contracts[f"{wtype}-p01"]["chests"], {}, wtype)

    async def test_all_of_one_kind(self) -> None:
        await self.hire("tomas")
        for role, x in (("pay", 10), ("produce", 12), ("produce+", 14), ("supply", 16)):
            await self.d._worker_cmd(f"humanai worker setchest tomas-p01 {role} {x} 64 10")
        self.assertIn("let go of all 2", await self.say("@tomas remove all produce chests"))
        await self.say("@tomas yes")
        self.assertEqual(sorted(self.server.contracts["tomas-p01"]["chests"].values()), ["10,64,10", "16,64,10"])

    def test_what_is_no_order_to_let_chests_go(self) -> None:
        for text in ("don't remove all chests", "should I remove the old chest?", "remove all the wheat from this chest", "bỏ hết đồ vào rương",
                     "I removed all chests", "đừng bỏ rương", "clear all chests", "remove all blueprints"):
            self.assertIsNone(parse_forget_order(text), text)

    async def test_other_trades_take_more_chests_too(self) -> None:
        for wtype, role, want in (("dorin", "output", "output+"), ("odette", "stock", "stock"), ("odette", "pay", "pay+")):
            if f"{wtype}-p01" not in self.server.contracts:
                await self.hire(wtype)
            for r in ("pay", role):
                await self.d._worker_cmd(f"humanai worker setchest {wtype}-p01 {r} 10 64 10")
            words = "this is a pay chest too" if role == "pay" else "this chest too"
            self.assertEqual(await self.acts(f"@{wtype} {words}"), [f"usechest {wtype}-p01 {want} P01"], wtype)

    def test_news_about_goods_adds_no_chest(self) -> None:
        for text in ("I also put wood in this chest", "tôi cũng bỏ gỗ vào rương này", "is this chest yours too?", "don't use this chest too",
                     "đổi rương này nữa", "use this chest instead", "add this field", "dùng rương này", "use another chest"):
            self.assertFalse(adds_chest(text), text)

    async def test_the_chest_he_looks_at_glows_while_a_worker_asks(self) -> None:
        await self.hire("tomas")
        self.assertIn("humanai worker glow P01", self.server.log)
        await self.d._worker_cmd("humanai worker setchest tomas-p01 pay 10 64 10")
        self.server.knows_chest_list = False
        await self.say("@tomas which chest do you use?")
        self.assertIn("humanai worker glow P01 tomas-p01", self.server.log)
        self.server.refuse = {"humanai worker glow": "Unknown or incomplete command, see below for error"}
        self.assertIn("10, 64, 10", await self.say("@tomas which chest do you use?"), "an older server mod shows no light")

    async def test_bram_takes_more_material_chests(self) -> None:
        self.server.replies["humanai builder supply"] = "SUPPLY pos=40,64,9 count=2"
        for text, want in (("this chest too", " also"), ("dùng thêm rương vật liệu này", " also"), ("this is the material chest", "")):
            before = len(self.server.log)
            self.assertTrue(await self.d._bram_materials_turn("P01", f"@bram {text}"), text)
            self.assertIn(f"humanai builder supply P01{want}", self.server.log[before:], text)
        self.assertFalse(await self.d._bram_materials_turn("P01", "@bram this is the pay chest too"))

    async def test_without_a_role_he_asks_which_one(self) -> None:
        await self.hire("tomas")
        for role in ("pay", "produce"):
            await self.d._worker_cmd(f"humanai worker setchest tomas-p01 {role} 10 64 10")
        for q in ("đổi rương này", "dùng rương mới này", "use this chest instead", "change chest"):
            self.assertEqual(await self.acts(f"@tomas {q}"), [], q)
            self.assertIn("'this is the pay chest' or", self.said, q)
        self.assertEqual(await self.acts("@tomas rương lương"), ["usechest tomas-p01 pay P01"], "the answer needs no more words")

    async def test_bram_takes_the_material_chest_he_is_shown_and_says_where_he_looked(self) -> None:
        for text in ("this is the material chest", "rương này là rương vật liệu", "đổi rương làm việc sang rương này", "use this chest for materials"):
            self.assertTrue(names_material_chest(text), text)
        for text in ("which chest is for materials?", "this is the pay chest", "I put the materials in the chest", "đừng dùng rương vật liệu này"):
            self.assertFalse(names_material_chest(text), text)
        sent: list[str] = []

        async def server(cmd: str, **_: Any) -> str:
            sent.append(cmd)
            return "SUPPLY pos=40,64,9" if cmd == "humanai builder supply P01" else ""
        with patch.object(self.d.rcon, "command", new=server):
            self.assertTrue(await self.d._bram_materials_turn("P01", "@bram rương này là rương vật liệu"))
            self.assertFalse(await self.d._bram_materials_turn("P01", "@bram this is the pay chest"))
        self.assertTrue(any("40, 64, 9" in c for c in sent))
        self.d.player_positions["P01"] = (40.0, 64.0, 0.0, "minecraft:overworld")
        lines = self.d._missing_lines({"missing": "oak_planks:80", "missing_kinds": "1", "chests": "0", "near": "0,64,0"}, "P01")
        self.assertEqual(lines[0], "Still missing: 80 oak planks.")
        self.assertIn("no chest within 12 blocks of 0 64 0, 40 blocks west", lines[1])
        self.assertIn("into 2 chests", self.d._missing_lines({"missing": "torch:3", "chests": "2", "near": "0,64,0"}, "P01")[1])
        self.assertEqual(len(self.d._missing_lines({"missing": "torch:3"}, "P01")), 1, "an older server mod does not say")

    def test_other_chests_are_none_of_his_business(self) -> None:
        for text in ("rương kho báu ở đâu?", "where is the buried treasure chest?", "what should I put in this chest?", "bỏ gì vào rương này?"):
            self.assertFalse(asks_about_chests(text), text)
            self.assertFalse(moves_to_chest(text), text)
        for text in ("đừng đổi rương", "don't change the chest", "should I change the chest?"):
            self.assertFalse(moves_to_chest(text), text)


if __name__ == "__main__":
    unittest.main()
