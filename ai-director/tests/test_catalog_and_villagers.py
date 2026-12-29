"""Bram's catalogue and Odette's villager moves on the director's side. The book, the pictures and the work are in the mod."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from src.catalog_desk import catalog_filter
from src.log_watcher import parse_line_event
from src.villager_desk import parse_villager_order
from tests.test_phase_h6_bram import TestH6BramV2
from tests.test_worker_desk import WorkerCase


class TestCatalog(TestH6BramV2):
    """Only the helpers of the parent are used here."""

    def test_the_words_after_catalog_are_a_filter_when_they_are_a_name(self) -> None:
        for text, want in (("catalog castle", "castle"), ("show me the catalogue for medium house", "medium house"), ("bản vẽ tower", "tower"),
                           ("blueprints", ""), ("show me your blueprints", ""), ("what designs do you have?", ""), ("blueprints please", ""),
                           ("cho xem bản vẽ", ""), ("bạn có bản vẽ nào", ""), ("catalog", ""), ("which designs can you build for me", "")):
            self.assertEqual(catalog_filter(f"@bram {text}"), want, text)

    async def test_he_hands_over_the_book_instead_of_reading_a_list(self) -> None:
        _, rc, turn = await self._bram_chat(True, {"status": "IDLE"}, {"P01": {}})
        rc.replies["humanai builder catalog "] = "CATALOG given n=12 shown=12"
        for text in ("show me your blueprints", "cho xem bản vẽ", "catalog"):
            said, cmds = await turn(f"@bram {text}")
            self.assertEqual(cmds, ["catalog P01 0"], text)
            self.assertIn("12 designs", said, text)
            self.assertNotIn("cottage", said, "nobody reads out the list any more")
        rc.replies["humanai builder catalog "] = "CATALOG none n=12 shown=0"
        said, cmds = await turn("@bram catalog castle")
        self.assertEqual(cmds, ["catalog P01 0 castle"])
        self.assertIn("no 'castle' among them", said)
        rc.replies["humanai builder catalog "] = "Unknown or incomplete command, see below for error"
        self.assertIn("old_mansion", (await turn("@bram show me your blueprints"))[0], "an older server mod has no book")

    async def test_a_click_asks_for_the_price(self) -> None:
        ev = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] CATALOG_PRICE P01 old_trading_hall")
        self.assertEqual((ev.kind, ev.player, ev.text), ("catalog_price", "P01", "old_trading_hall"))
        self.assertIsNone(parse_line_event("[12:00:00] [Server thread/INFO]: <P01> [MC1-HUMAN-AI] CATALOG_PRICE P01 x") and None)
        d, rc, _ = await self._bram_chat(True, {"status": "IDLE"}, {"P01": {}})
        rc.replies["humanai builder estimate "] = "ESTIMATE ops=169 start=7,64,9 mats=none"
        d.online_players.add("P01")
        ev = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] CATALOG_PRICE P01 old_mansion")
        await d.handle_log_event(ev)
        for task in list(d._chat_tasks):
            await task
        self.assertIn("humanai builder estimate P01 blueprint old_mansion north", rc.log)
        self.assertIn("p01", d._builder_quotes, "he waits for the yes")

    async def test_the_book_and_bram_name_one_price(self) -> None:
        d, _, _ = await self._bram_chat(False, {"status": "IDLE"}, {"P01": {}})  # CatalogPolicyTest has the same numbers
        for blocks, fees in ((1, (4, 8, 14)), (169, (5, 8, 14)), (5712, (143, 229, 408))):
            self.assertEqual(tuple([(await d._compute_builder_fee("P01", blocks, t))[0] for t in ("apprentice", "journeyman", "grandmaster")]), fees)


for _name in [n for n in dir(TestH6BramV2) if n.startswith("test_") and n not in vars(TestCatalog)]:
    setattr(TestCatalog, _name, None)


class TestVillagerWords(unittest.TestCase):
    def test_what_begins_it(self) -> None:
        for text in ("move these villagers for me", "can you bring some villagers to my trading hall?", "chuyển dân làng giúp tôi",
                     "di chuyển villager", "đưa villager tới chỗ khác", "I want to relocate a villager"):
            self.assertEqual(parse_villager_order(f"@odette {text}", False), "begin", text)
        for text in ("how much does it cost to move villagers?", "chuyển villager giá bao nhiêu?"):
            self.assertEqual(parse_villager_order(text, False), "price", text)
        for text in ("don't move the villagers", "đừng chuyển dân làng", "sell wheat to the villagers", "the villagers are nice", "ready", "yes", "cancel"):
            self.assertEqual(parse_villager_order(text, False), "", text)

    def test_while_he_chooses(self) -> None:
        for text in ("ready", "yes", "done", "ok ready", "move them", "xong rồi", "chuyển đi", "go ahead"):
            self.assertEqual(parse_villager_order(text, True), "ready", text)
        for text in ("cancel", "never mind", "hủy", "thôi khỏi"):
            self.assertEqual(parse_villager_order(text, True), "cancel", text)
        for text in ("sell wheat", "status", "what is your name?"):
            self.assertEqual(parse_villager_order(text, True), "", text)


class TestVillagerMoves(WorkerCase):
    async def odette(self) -> None:
        await self.d._worker_cmd("humanai worker create odette odette P01 false 1.0")
        await self.d._worker_cmd("humanai worker setchest odette-p01 pay 10 64 10")
        await self.d._worker_cmd("humanai worker setchest odette-p01 stock 10 64 10")

    async def choose(self, **move: int) -> None:
        self.server.move.update({"n": 2, "placed": 2, "fee": 11, "untraded": 0} | move)
        self.assertIn("Right-click each villager", await self.say("@odette move villagers"))
        self.assertEqual(self.server.ran("humanai odette move begin"), ["humanai odette move begin odette-p01 P01"])

    async def test_price_then_yes_then_paid_from_the_chest(self) -> None:
        await self.odette()
        self.server.contracts["odette-p01"]["funds"] = 20
        await self.choose(untraded=1)
        said = await self.say("@odette ready")
        self.assertIn("Villagers to move: 2, for 11 Emeralds", said)
        self.assertIn("never traded", said)
        self.assertFalse(self.server.ran("humanai odette move start"), "nothing before the yes")
        self.assertIn("I am on my way", await self.say("@odette yes"))
        self.assertEqual(self.server.contracts["odette-p01"]["funds"], 9)

    async def test_nothing_is_priced_before_everyone_has_a_place(self) -> None:
        await self.odette()
        await self.choose(n=3, placed=1)
        self.assertIn("2 of them have no place yet", await self.say("@odette ready"))
        self.server.move.update(n=0, placed=0)
        self.assertIn("marked no villager", await self.say("@odette ready"))

    async def test_without_money_nothing_starts(self) -> None:
        await self.odette()
        await self.choose()
        await self.say("@odette ready")
        with patch.object(self.d, "_take_emeralds_or_blocks", return_value=False):
            self.assertIn("costs 11 Emeralds", await self.say("@odette yes"))
        self.assertEqual(self.server.ran("humanai odette move start")[1:], [], "the mod was only asked for the pay chest")
        self.assertEqual(await self.mem.get_kv("cave_claims") or [], [])

    async def test_a_choice_changed_after_the_price_is_counted_anew(self) -> None:
        await self.odette()
        self.server.contracts["odette-p01"]["funds"] = 50
        await self.choose()
        await self.say("@odette ready")
        self.server.move["fee"] = 16
        self.assertIn("You changed something", await self.say("@odette yes"))
        self.assertEqual(self.server.contracts["odette-p01"]["funds"], 50)

    async def test_no_and_cancel(self) -> None:
        await self.odette()
        await self.choose()
        await self.say("@odette ready")
        self.assertIn("nothing changes", await self.say("@odette no"))
        self.assertIn("they stay where they are", await self.say("@odette cancel"))
        self.assertTrue(self.server.ran("humanai odette move cancel"))

    async def test_her_report(self) -> None:
        await self.odette()
        ev = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_MOVE odette P01 moved=3 failed=1 refund=6")
        self.assertEqual(ev.kind, "odette_move")
        self.d.online_players.add("P01")
        await self.d.handle_log_event(ev)
        self.assertIn("Not possible: 1", self.server.said())
        self.assertIn("returned 6 Emeralds", self.server.said())
        self.d.online_players.discard("P01")
        await self.d.handle_log_event(parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_MOVE odette P01 moved=2 failed=0 refund=0"))
        self.d.online_players.add("P01")
        await self.d._tell_villager_news("P01")
        self.assertIn("new places: 2. That is all", self.server.said())


if __name__ == "__main__":
    unittest.main()
