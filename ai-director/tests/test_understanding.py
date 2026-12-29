"""What players mean: kinds of goods, exceptions, daily work, ores by name, and orders in their own words."""

from __future__ import annotations

import unittest

from src.fallback_engine import FallbackContext, fallback_decide, sells_to_merchant
from src.worker_chat import ALL_GOODS, detect_worker_chat_intent, ore_depth, parse_chest_label, parse_companion_order, parse_sell_order, parse_tunnel_plan
from src.worker_desk import _SAY
from tests.test_worker_desk import WorkerCase

CROPS = {"wheat", "carrot", "potato", "beetroot", "pumpkin", "melon", "sugar_cane", "sweet_berries", "nether_wart"}


def names(items: tuple[str, ...]) -> set[str]:
    return {i.removeprefix("minecraft:") for i in items}


class TestSellOrders(unittest.TestCase):
    def test_a_kind_of_goods_is_all_of_that_kind(self) -> None:
        for text, want in (
            ("sell all crop", CROPS), ("sell my crops", CROPS), ("sell the harvest", CROPS), ("bán hết nông sản đi", CROPS), ("ban het nong san", CROPS),
            ("bán rau củ", {"carrot", "potato", "beetroot", "pumpkin"}), ("sell all meat", {"chicken", "porkchop", "beef", "mutton", "rabbit"}),
            ("bán hết thịt", {"chicken", "porkchop", "beef", "mutton", "rabbit"}), ("bán thịt bò", {"beef"}), ("bán thịt thối", {"rotten_flesh"}),
            ("bán cá", {"cod", "salmon"}), ("bán cà rốt", {"carrot"}), ("sell the wheat and carots", {"wheat", "carrot"}), ("sell potatos", {"potato"}),
        ):
            self.assertEqual(names(parse_sell_order(text).items), want, text)
            self.assertEqual(detect_worker_chat_intent(text), "allow_sell", text)

    def test_what_is_kept_back_is_never_sold(self) -> None:
        for text in ("sell everything except diamonds", "bán hết trừ kim cương", "sell wheat but not diamonds", "sell everything but keep the diamonds",
                     "giữ lại kim cương, bán hết đi", "keep the diamonds and sell the rest", "đừng bán kim cương, bán hết còn lại", "bán hết, giữ lại kim cương",
                     "sell all ores except diamonds", "bán tất cả ngoại trừ kim cương", "don't sell diamonds, sell the others"):
            order = parse_sell_order(text)
            self.assertNotIn("minecraft:diamond", order.items, text)
            self.assertTrue(order.items, text)
            self.assertFalse(order.revoke, text)

    def test_a_number_to_keep_is_no_exception(self) -> None:
        for text, keep in (("sell all crops and keep 64", 64), ("bán hết nông sản, chừa lại 2 stack", 128), ("bán lúa mì, giữ lại 10", 10)):
            order = parse_sell_order(text)
            self.assertEqual(order.reserve, keep, text)
            self.assertIn("minecraft:wheat", order.items, text)

    def test_everything_only_when_nothing_unknown_is_named(self) -> None:
        for text in ("sell everything", "sell all", "bán hết đi", "bán tất cả", "bán đồ trong rương", "sell the stuff in the chest", "bán những gì dân làng mua"):
            self.assertEqual((parse_sell_order(text).every, len(parse_sell_order(text).items)), (True, len(ALL_GOODS)), text)
        for text in ("sell all my swords", "sell less", "sell seeds", "bán đĩa cũ này", "bạn có hàng gì", "ban co hang gi"):
            self.assertEqual(parse_sell_order(text).items, (), text)

    def test_only(self) -> None:
        for text in ("sell only wheat", "chỉ bán lúa mì", "sell nothing except wheat", "don't sell anything except wheat"):
            order = parse_sell_order(text)
            self.assertEqual((order.items, order.only, order.revoke), (("minecraft:wheat",), True, False), text)
        self.assertEqual(names(parse_sell_order("stop selling crops").items), CROPS)
        self.assertTrue(parse_sell_order("đừng bán nông sản nữa").revoke)


class TestOtherWords(unittest.TestCase):
    def test_daily_work_is_go_on(self) -> None:
        for text in ("sort everything", "sort all my stuff", "dọn kho đi", "sắp xếp lại đồ", "tidy up", "harvest everything", "thu hoạch hết đi", "harvest all crops"):
            self.assertEqual(detect_worker_chat_intent(text), "resume", text)
        for text in ("stop harvesting", "don't harvest the wheat", "sắp xếp lại kho", "how do you sort everything?"):
            self.assertNotEqual((detect_worker_chat_intent(text), "?" in text), ("resume", False), text)

    def test_labels(self) -> None:
        for text, want in (("this chest is for all crops", ["crops"]), ("put all crops in this chest", ["crops"]), ("put tools here", ["tools"]),
                           ("rương này để tất cả nông sản", ["nông sản"])):
            self.assertEqual(parse_chest_label(text), want, text)

    def test_ores_by_name(self) -> None:
        for text, y in (("dig for diamonds", -58), ("đào kim cương", -58), ("tìm sắt đi", 16), ("find gold", -16), ("tìm thấy kim cương rồi", None),
                        ("don't dig for diamonds", None), ("nice diamonds", None)):
            self.assertEqual(ore_depth(text), y, text)

    def test_every_line_the_model_may_say_is_understood(self) -> None:
        for wtype, lines in _SAY.items():
            for say in lines:
                known = detect_worker_chat_intent(say) != "chat" or say in {"move villagers", "which chests do you use", "come caving with me"}
                self.assertTrue(known or (wtype == "dorin" and parse_tunnel_plan(say)), f"{wtype}: {say}")

    def test_merchants_are_offered_goods(self) -> None:
        for text in ("buy my crops", "buy iron from me", "mua hết nông sản của tôi", "I want to sell wheat", "tôi muốn bán sắt"):
            self.assertTrue(sells_to_merchant(text), text)
        for text in ("I want to buy iron", "sell me iron", "bán cho tôi sắt", "tôi muốn mua sắt", "mua sắt cho tôi", "buy a saddle for my horse"):
            self.assertFalse(sells_to_merchant(text), text)
        said = fallback_decide(FallbackContext(npc_id="orin", player="P01", message="buy iron from me"), "x")
        self.assertEqual(said.tool, "none")
        self.assertIn("Odette", said.speech)

    def test_bram_and_companions(self) -> None:
        def bram(text: str) -> str:
            return fallback_decide(FallbackContext(npc_id="bram", player="P01", message=text, live_world={}), "x").tool

        self.assertEqual([bram(t) for t in ("xây cái nhà to nhất", "build the biggest one", "phá nhà này", "lấp cái hố này")],
                         ["list_blueprints", "list_blueprints", "start_flatten", "start_flatten"])
        self.assertEqual(parse_companion_order("bảo vệ tôi"), "follow")


class TestAtWork(WorkerCase):
    async def test_all_crops_are_sold_at_once_and_all_goods_after_a_yes(self) -> None:
        await self.hire("odette")
        self.equip("odette")
        self.assertIn("sugar cane", await self.say("@odette sell all crop"))
        self.assertEqual(len(self.server.ran("humanai odette allow")), len(CROPS))
        self.server.log.clear()
        said = await self.say("@odette bán hết trừ kim cương")
        self.assertIn("everything villagers buy except diamond", said)
        self.assertEqual(self.server.ran("humanai odette allow"), [])
        await self.say("@odette yes")
        sold = self.server.ran("humanai odette allow")
        self.assertEqual(len(sold), len(ALL_GOODS) - 1)
        self.assertFalse([c for c in sold if "minecraft:diamond" in c])

    async def test_ores_name_the_diamonds_first(self) -> None:
        await self.hire("odette")
        self.equip("odette")
        self.assertIn("diamond", await self.say("@odette sell all ores"))
        self.assertEqual(self.server.ran("humanai odette allow"), [])

    async def test_an_order_in_other_words_is_done_and_a_sale_only_after_a_yes(self) -> None:
        await self.hire("odette")
        self.equip("odette")
        said = await self.say("@odette turn my crops into emeralds", tool="order", say="sell all crops")
        self.assertIn("Shall I sell all of this: wheat", said)
        self.assertEqual(self.server.ran("humanai odette allow"), [])
        await self.say("@odette yes")
        self.assertEqual(len(self.server.ran("humanai odette allow")), len(CROPS))

    async def test_the_model_can_not_end_a_contract_nor_answer_for_the_player(self) -> None:
        await self.hire("dorin")
        self.equip("dorin")
        for say in ("you're fired", "yes", "remove all chests", "blah"):
            said = await self.say("@dorin the sky looks odd", tool="order", say=say)
            self.assertNotIn("End our contract", said, say)
            self.assertNotIn("Let me think", said, "it must not sound as if something was done")
        self.assertIn("dorin-p01", self.server.contracts)
        self.server.log.clear()
        await self.say("@dorin what if you paused?", tool="order", say="pause")
        self.assertEqual(self.server.contracts["dorin-p01"]["paused"], "false")

    async def test_dorin_goes_down_to_the_diamonds(self) -> None:
        await self.hire("dorin")
        self.equip("dorin")
        said = await self.say("@dorin đào kim cương cho tôi")
        self.assertIn("122", said)  # from 64 down to -58
        self.assertEqual(self.server.ran("humanai dorin addsegment"), [])
        for text in ("@dorin where do I find diamonds?", "@dorin tìm kim cương ở đâu"):
            self.assertNotIn("122", await self.say(text), text)


if __name__ == "__main__":
    unittest.main()
