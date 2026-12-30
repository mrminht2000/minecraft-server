"""Hired workers grow closer to a loyal employer: what he pays, what he hears, and what the server is told."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from src.worker_chat import asks_bond, detect_worker_chat_intent
from tests.fakes import FakeRcon, default_rcon_replies
from tests.test_phase_h6_bram import _make_h6_director
from tests.test_worker_desk import WorkerCase


class TestBondWords(unittest.TestCase):
    def test_asks_how_close(self) -> None:
        for text in ("@mira how close are we?", "How close are you and I", "do you trust me?", "what is our bond?", "@bram how well do you know me",
                     "@dorin chúng ta thân thiết tới đâu rồi?", "mức độ thân thiết", "ta với ngươi thân tới đâu", "thân nhau đến mức nào", "than thiet toi dau"):
            self.assertTrue(asks_bond(text), text)

    def test_other_questions_stay_what_they_are(self) -> None:
        for text in ("how close are we to the end?", "đào than tới đâu rồi", "lấy than đến đâu rồi", "@dorin tới đâu rồi", "status", "how close is the chest?",
                     "bản thân thế nào", "dig coal", "how much do you cost?", "I trust you, dig north"):
            self.assertFalse(asks_bond(text), text)
        self.assertEqual(detect_worker_chat_intent("@dorin tới đâu rồi"), "status")


class TestWorkerBonds(WorkerCase):
    async def test_every_quote_is_what_this_owner_pays(self) -> None:
        for wtype, points, rate in (("mira", 384, "63 stacks"), ("tomas", 1024, "160 crops"), ("dorin", 32, "134 blocks")):
            merchant = {"mira": "barnaby", "tomas": "freya", "dorin": "orin"}[wtype]
            self.server.bonds[f"{wtype}:p01"] = points
            offer = await self.say(f"@{merchant} I need a {wtype}", tool=f"hire_{wtype}")
            self.assertIn(rate, offer)
            self.assertIn(rate.split()[0], await self.say(f"@lyra hire {wtype.capitalize()}"))
            await self.say(f"@{merchant} no")
            await self.hire(wtype)
            self.assertIn(rate, await self.say(f"@{wtype} how much do you cost?"))
            self.assertIn({"mira": "54", "tomas": "128", "dorin": "128"}[wtype], await self.say(f"@{merchant} I need a {wtype}", "P02", tool=f"hire_{wtype}"))

    async def test_plan_and_feeding_cost_what_the_mod_charges(self) -> None:
        await self.hire("dorin")
        self.assertIn("192 blocks, 2 Emeralds", await self.say("@dorin dig north 32 blocks"))
        self.server.bonds["dorin:p01"] = 1024
        self.assertIn("960 blocks, 6 Emeralds", await self.say("@dorin dig north 160 blocks"))  # 160 each instead of 128
        self.server.contracts["dorin-p01"]["mult"] = "1.50"
        self.assertIn("106 blocks per Emerald", await self.say("@dorin how much do you cost?"))
        self.assertIn("960 blocks, 10 Emeralds", await self.say("@dorin dig north 160 blocks"))
        await self.hire("tomas")
        self.server.bonds["tomas:p01"] = 1024
        self.server.contracts["tomas-p01"]["has"].add("pen")
        self.assertIn("per 20 animals", await self.say("@tomas feed the animals"))

    async def test_status_and_question_tell_the_level_and_the_next(self) -> None:
        await self.hire("mira")
        self.assertIn("paid me 0 Emeralds so far: we are strangers still. 32 more and we are acquainted.", await self.say("@mira how close are we?"))
        self.server.bonds["mira:p01"] = 200
        for text in ("@mira status", "@mira thân thiết tới đâu rồi?"):
            said = await self.say(text)
            self.assertIn("paid me 200 Emeralds so far: we are partners.", said)
            self.assertIn("costs you 10% less and goes 20% faster", said)
            self.assertIn("184 more and we are trusted friends", said)
        self.server.bonds["mira:p01"] = 5000
        said = await self.say("@mira how close are we?")
        self.assertIn("sworn friends", said)
        self.assertNotIn("more and we are", said)
        self.assertIn("strangers", await self.say("@mira how close are we?", "P02"))  # his own count, not P01's

    async def test_the_field_grows_with_the_bond(self) -> None:
        self.mark("0,64,0", "95,64,95")
        said = await self.say("@freya hire Tomas")
        self.assertIn("64x16x64 blocks at most for now", said)
        self.assertEqual(self.server.contracts, {})
        await self.hire("tomas")
        self.server.bonds["tomas:p01"] = 32
        self.mark("0,64,0", "95,64,95")
        await self.say("@tomas add this field")
        self.assertIn(("field", (0, 64, 0, 95, 65, 95)), self.server.contracts["tomas-p01"]["boxes"])
        self.assertIn("up to 96x96 blocks", await self.say("@tomas how close are we?"))
        self.mark("0,64,0", "256,64,10")
        self.assertIn("96x16x96 blocks at most for now", await self.say("@tomas add this field"))
        self.server.bonds["tomas:p01"] = 1024
        said = await self.say("@tomas add this field")
        self.assertIn("256x16x256 blocks at most.", said)
        self.assertNotIn("for now", said)
        self.assertIn("64x16x64", await self.say("@tomas this is the pen"))
        self.server.knows_bonds = False
        self.assertIn("64x16x64 blocks at most.", await self.say("@tomas add this field"))

    async def test_a_new_level_is_told_once(self) -> None:
        await self.hire("dorin")
        self.server.bonds["dorin:p01"] = 128
        before = len(self.server.log)
        await self.event("WORKER_BOND dorin P01 dorin 2")
        said = "\n".join(self.server.log[before:])
        self.assertIn("we are partners now", said)
        self.assertIn("My digging costs you 10% less and goes 20% faster", said)
        self.assertIn("diamond with Efficiency III", said)
        for points in (120, 128):  # a refund and the same money again
            self.server.bonds["dorin:p01"] = points
            before = len(self.server.log)
            await self.event("WORKER_BOND dorin P01 dorin 2")
            self.assertNotIn("now", "\n".join(c for c in self.server.log[before:] if "tellraw" in c))

    async def test_a_level_reached_while_away_is_told_on_the_next_visit(self) -> None:
        await self.hire("tomas")
        self.d.online_players = {"P02"}
        self.server.bonds["tomas:p01"] = 40
        await self.event("WORKER_BOND tomas P01 tomas 1")
        self.assertNotIn("acquainted", self.server.said())
        self.d.online_players = {"P01", "P02"}
        for times in (1, 1):
            await self.d._deliver_worker_join_notices("P01")
            self.assertEqual(self.server.said().count("we are acquainted now"), times)

    async def test_an_older_mod_knows_no_bonds(self) -> None:
        self.server.knows_bonds = False
        await self.hire("dorin")
        self.assertIn("128 blocks per Emerald", await self.say("@dorin how much do you cost?"))
        self.assertIn("192 blocks, 2 Emeralds", await self.say("@dorin dig north 32 blocks"))
        for text in ("@dorin status", "@dorin how close are we?"):
            said = await self.say(text)
            self.assertNotIn("strangers", said)
            self.assertIn("P01", said)
        self.server.contracts["dorin-p01"]["mult"] = "1.50"
        self.assertIn("85 blocks per Emerald", await self.say("@dorin how much do you cost?"))

    async def test_odette_and_kestrel_keep_their_own_ways(self) -> None:
        await self.hire("odette")
        await self.say("@odette status")
        await self.say("@odette how close are we?")
        self.assertEqual(self.server.ran("humanai worker bond odette"), [])


class TestBramBond(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        self.d, self.mem, _ = await _make_h6_director(Path(self._tmp.name), rcon=self.rc)
        self.addAsyncCleanup(self.mem.close)
        self.d.active_builders["p01"] = {"owner": "P01", "tier": "journeyman", "mc_name": "Bram", "v2": True, "contract_id": "bram-p01"}

    def bond(self, points: int, level: int) -> None:
        self.rc.replies["humanai worker bond bram P01"] = (
            f"BOND type=bram owner=P01 points={points} level={level} off={5 * level} fast={10 * level} next={0 if level > 3 else 1024} mult=100")

    async def test_discounts_together_stop_at_forty(self) -> None:
        self.assertEqual(await self.d._compute_builder_fee("P01", 2500, "journeyman"), (100, 0))
        self.bond(128, 2)
        self.assertEqual(await self.d._compute_builder_fee("P01", 2500, "journeyman"), (90, 10))
        self.assertEqual(await self.d._compute_builder_fee("P01", 1, "journeyman"), (8, 10))  # 7.2 is 8, never above the plain price
        self.bond(2000, 4)
        self.assertEqual(await self.d._compute_builder_fee("P01", 2500, "journeyman"), (80, 20))
        await self.mem.touch_relationship("cedric", "P01", trust_delta=45)
        self.assertEqual(await self.d._compute_builder_fee("P01", 2500, "journeyman"), (60, 40))
        self.assertIn("costs you 10% less", await self.d._bond_line("P01", "bram"))  # what is left of it beside Cedric's 30

    async def test_time_follows_pace_and_the_better_tool(self) -> None:
        self.rc.replies["humanai builder estimate "] = "ESTIMATE ops=9000 walk=0 place=6000 dig=60000/48000/36000/24000/12000 start=1,64,1 mats=none"

        async def minutes(tier: str) -> str:
            quote, _, _ = await self.d._builder_turn("P01", tier, "start_flatten", {}, "flatten", None, "", ask=True)
            return quote.split("about ")[1].split(".\n")[0]

        self.assertEqual(await minutes("journeyman"), "1.7 hours" if (6000 * 12 + 48000) / 72000 >= 1.5 else "")
        self.bond(1024, 4)  # 72000 / 1.4 to place, netherite to dig; the mod has the pace in its own numbers already
        self.assertEqual(await minutes("journeyman"), f"{round((72000 / 1.4 + 12000) / 1200)} min")
        self.bond(40, 1)  # hired as a grandmaster his own diamond tools stay the better ones
        self.assertEqual(await minutes("grandmaster"), f"{round((30000 / 1.1 + 24000) / 1200)} min")

    async def test_the_mod_hears_the_fee_and_where_it_came_from(self) -> None:
        start = "humanai builder start Bram P01 flatten journeyman none north"
        self.bond(0, 0)
        for paid, want in (("PAID fee=20 credit=0", f"{start} 20 false"), ("ERR no_paychest", f"{start} 20 true")):
            self.rc.replies["humanai worker charge "] = paid
            self.rc.log.clear()
            ok, _ = await self.d._charge_and_start_builder("P01", 20, start)
            self.assertTrue(ok)
            self.assertTrue(any(c.endswith(want) for c in self.rc.log), [c for c in self.rc.log if "start" in c])
        del self.rc.replies["humanai worker bond bram P01"]  # an older mod would not understand the longer order
        self.rc.log.clear()
        await self.d._charge_and_start_builder("P01", 20, start)
        self.assertTrue(any(c.endswith(start) for c in self.rc.log))

    async def test_agreed_price_never_goes_up(self) -> None:
        self.bond(128, 2)
        self.rc.replies["humanai builder estimate "] = "ESTIMATE ops=2500 walk=0 place=2500 start=1,64,1 mats=none"
        await self.d._builder_turn("P01", "journeyman", "start_flatten", {}, "flatten", None, "", ask=True)
        agreed = self.d._builder_quotes.pop("p01")
        self.assertEqual(agreed["fee"], 90)
        self.bond(20, 0)
        self.rc.replies["humanai worker charge "] = "PAID fee=90 credit=0"
        self.rc.log.clear()
        _, note, _ = await self.d._builder_turn("P01", "journeyman", "start_flatten", agreed["args"], "yes", agreed, "ok", ask=True)
        self.assertTrue(note.startswith("-90E"), note)
        self.assertTrue(any(c.endswith("humanai worker charge bram-p01 90") for c in self.rc.log))
        # More work than agreed on is a new price and needs a new yes
        self.rc.replies["humanai builder estimate "] = "ESTIMATE ops=5000 walk=0 place=5000 start=1,64,1 mats=none"
        self.rc.log.clear()
        speech, _, _ = await self.d._builder_turn("P01", "journeyman", "start_flatten", agreed["args"], "yes", agreed, "ok", ask=True)
        self.assertIn("200 Emeralds", speech)
        self.assertFalse(any("worker charge" in c for c in self.rc.log))

    async def test_bram_says_how_close_and_which_tools(self) -> None:
        self.bond(400, 3)
        await self.d._handle_builder_chat("P01", "@bram thân thiết tới đâu rồi?", received_at=time.time())
        said = "\n".join(c for c in self.rc.log if "tellraw" in c)
        self.assertIn("paid me 400 Emeralds so far: we are trusted friends", said)
        self.rc.log.clear()
        await self.d._tell_bond("P01", "bram", "bram")
        self.assertIn("diamond with Efficiency V", "\n".join(self.rc.log))


if __name__ == "__main__":
    unittest.main()
