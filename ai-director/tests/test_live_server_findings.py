"""What only a real server showed: decorated names, clicks on the ground, answers without a name, prices of people."""

from __future__ import annotations

import time
import unittest
from unittest.mock import AsyncMock, patch

from src.fallback_engine import FallbackContext, fallback_decide
from src.log_watcher import parse_line_event
from src.rcon_client import listed_names
from src.worker_chat import looks_for_someone, parse_tunnel_plan
from tests.test_worker_desk import WorkerCase

HEAD = "[12:00:00] [Server thread/INFO]: "


class TestNames(unittest.TestCase):
    def test_list_gives_account_names(self) -> None:
        self.assertEqual(
            listed_names("There are 3 of a max of 40 players online: Anna, [AFK] Binh, ⛏ [Miner] Dorin"), {"Anna", "Binh", "Dorin"})
        self.assertEqual(listed_names("There are 0 of a max of 40 players online:"), set())

    def test_an_afk_player_is_still_heard(self) -> None:
        for line, kind in (("[Not Secure] <[AFK] Anna> @kestrel status", "chat"), ("System chat: [AFK] Anna left the game", "leave")):
            ev = parse_line_event(HEAD + line)
            self.assertIsNotNone(ev, line)
            self.assertEqual((ev.kind, ev.player), (kind, "Anna"))
        self.assertEqual(parse_line_event(HEAD + "[Not Secure] <Anna> <[AFK] Binh> hi").player, "Anna")


class TestWords(unittest.TestCase):
    def test_new_tunnel_is_no_stretch_of_its_own(self) -> None:
        for text, n in (("new tunnel, dig north 40 blocks", 40), ("hầm mới, đào hướng bắc 40 block", 40)):
            self.assertEqual([p.length for p in parse_tunnel_plan(text)], [n], text)
        self.assertEqual(len(parse_tunnel_plan("new tunnel north 10, then stairs down 5")), 2)
        self.assertEqual(len(parse_tunnel_plan("new tunnel")), 1)

    def test_the_price_of_a_person(self) -> None:
        for text in ("how much does a miner cost?", "thợ mỏ giá bao nhiêu?", "how much is Dorin?"):
            self.assertTrue(looks_for_someone(text), text)
        for text in ("how much is a pickaxe?", "mua yên bao nhiêu?", "what can Tomas do?"):
            self.assertFalse(looks_for_someone(text), text)


class TestDesk(WorkerCase):
    async def test_a_worker_who_is_here_is_not_spawned_again(self) -> None:
        await self.hire("dorin")
        before = len(self.server.log)
        await self.d._spawn_worker("dorin", "P01", "dorin", (0.0, 64.0, 0.0, "minecraft:overworld"))
        self.assertFalse([c for c in self.server.log[before:] if "player Dorin spawn" in c])

    async def test_yes_and_no_reach_the_worker_who_asked_last(self) -> None:
        await self.hire("dorin")
        await self.hire("mira")
        self.d._chest_asked_at["mira-p01:pay"] = time.time() - 5.0
        self.assertIn("End our contract", await self.say("@dorin you're fired"))
        self.d._chat_sessions.clear()
        self.assertIn("nothing changes", await self.say("no"))
        await self.say("@dorin you're fired")
        self.d._chat_sessions.clear()
        await self.say("yes")
        self.assertNotIn("dorin-p01", self.server.contracts)
        self.assertIn("mira-p01", self.server.contracts)

    async def test_corners_on_the_ground_take_in_what_stands_on_it(self) -> None:
        self.mark("0,63,0", "20,63,20")
        for wtype, top in (("mira", 69), ("tomas", 64), ("pen", 65)):
            zone, _ = await self.d._marked_zone("P01", wtype)
            self.assertEqual((zone[1], zone[4]), (63, top), wtype)
        self.mark("0,66,0", "20,63,20")
        self.assertEqual((await self.d._marked_zone("P01", "tomas"))[0][4], 67, "a field on a slope")

    async def test_the_right_merchant_names_his_worker_and_the_price(self) -> None:
        for text in ("@orin how much does a miner cost?", "@orin who can dig tunnels for me?", "@cedric ai có thể xây nhà giúp tôi?"):
            self.assertIn("Shall I send for him?", await self.say(text), text)
        self.assertEqual(self.server.contracts, {})
        self.assertIn("Tomas tends fields", (await self.d._guild_directory("freya", "P01", "what can Tomas do?"))[1])
        self.assertEqual((await self.d._guild_directory("freya", "P01", "send me Tomas"))[1], "")

    async def test_a_worker_knows_his_trade_and_the_others(self) -> None:
        await self.hire("dorin")
        for text, answer in (("@dorin what can Tomas do?", "Tomas tends fields"), ("@dorin how does caving work?", "6 Emeralds for 20 minutes")):
            self.d._worker_talk_at["p01"] = time.time() + 1000.0  # the plain line, without a language model
            self.assertIn(answer, await self.say(text), text)

    async def test_an_answer_reaches_a_player_far_from_the_npc(self) -> None:
        await self.d.rcon.npc_say("P01", "Bram", "", "gold", "Shall I start?", to_player="P01", origin="Bram", radius=36)
        self.assertIn("unless entity @a[name=Bram,distance=..36] run tellraw @s", self.server.log[-1])

    async def test_one_mixed_up_reply_sends_no_npc_away(self) -> None:
        good = "SPAWNMODE off epoch=0 pending=false healthy=true"
        with patch.object(self.d.rcon, "command", new=AsyncMock(side_effect=["", good])):
            await self.d._sync_spawn_mode()
        self.assertFalse(self.d._spawn_suppressed)

    async def test_bram_shows_his_blueprints(self) -> None:
        for text in ("show me your blueprints", "cho xem bản vẽ"):
            self.assertEqual(fallback_decide(FallbackContext(npc_id="bram", player="P01", message=text), "").tool, "list_blueprints", text)

    async def test_a_dig_question_gets_the_trade_and_its_price(self) -> None:
        await self.hire("dorin")
        self.d._worker_talk_at["p01"] = time.time() + 1000.0
        self.assertIn("I dig 128 blocks per Emerald", await self.say("@dorin how do you dig a tunnel?"))

    async def test_an_empty_pay_chest_is_told_once(self) -> None:
        await self.hire("dorin")
        c = self.equip("dorin")
        c["funds"] = 0
        await self.say("@dorin dig north 20 blocks")
        shown = await self.say("@dorin yes")
        self.assertIn("The way is marked. Put Emeralds in the pay chest", shown)
        before = len(self.server.log)
        await self.event("DORIN_STOP_REASON dorin P01 unpaid")
        self.assertFalse([x for x in self.server.log[before:] if "tellraw" in x])


if __name__ == "__main__":
    unittest.main()
