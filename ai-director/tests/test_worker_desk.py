"""End-to-end tests for hired workers. Players act only through chat (`_handle_chat`) and the Surveyor's Wand."""

from __future__ import annotations

import pathlib
import re
import tempfile
import asyncio
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch


from src.llm_brain import NpcDecision
from src.log_watcher import parse_line_event
from src.worker_chat import (
    detect_worker_chat_intent,
    is_consent,
    is_hire_order,
    is_refusal,
    is_stop_order,
    parse_chest_label,
    parse_chest_role,
    parse_sell_order,
    parse_tunnel_plan,
)
from src.world_director import ActiveRoleNpc, WorldDirector
from tests.fake_worker_server import WorkerServer
from tests.fakes import FakeBrain, make_director

MERCHANTS = {"mira": "barnaby", "tomas": "freya", "dorin": "orin", "kestrel": "aldric"}
ALL_FLAGS = {f"worker_{w}": True for w in ("mira", "tomas", "odette", "dorin", "kestrel")}
RAW = re.compile(r"\bid=|ERR |STOPPED|phase=|escrow|paused=|minecraft:[a-z]+_?[a-z]* reserve|\bNone\b")
MOD = "[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] "


def decision(tool: str = "none", **args: Any) -> NpcDecision:
    return NpcDecision("Let me think.", "friendly", tool, args, 0, "")


class WorkerCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.brain = FakeBrain()
        self.server = WorkerServer(["P01", "P02"], {"P01": (10.7, 64.0, -10.3), "P02": (200.5, 70.0, 0.5)})
        self.d, self.mem = await self.boot({})

    async def boot(self, extra: dict[str, Any]) -> tuple[WorldDirector, Any]:
        # This fixture models separate employers; SharedCase explicitly overrides True.
        d, mem, _, _ = await make_director(
            Path(self._tmp.name), rcon=self.server, brain=self.brain, settings_overrides={**ALL_FLAGS, "play_together": False, **extra}
        )
        d.online_players = {"P01", "P02"}
        for npc in (*MERCHANTS.values(), "thorne", "cedric"):
            d.active_roles[npc] = ActiveRoleNpc(npc, npc, f"mc1_role_{npc}", "minecraft:overworld", 0, time.time() + 9e3, 0.5, 70, 0.5)
        return d, mem

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    async def say(self, text: str, player: str = "P01", tool: str = "none", **args: Any) -> str:
        """One chat line; returns what players were shown in answer."""
        self.brain.decision = decision(tool, **args)
        before = len(self.server.log)
        # Merchants stand next to whoever talks to them.
        async def near(_npc: str) -> tuple[float, float, float]:
            pos = await self.d.get_player_pos(player)
            return pos[:3]
        with patch.object(self.d, "get_role_pos", new=near):
            await self.d._handle_chat(player, text)
        return "\n".join(c for c in self.server.log[before:] if "tellraw" in c)

    async def event(self, payload: str) -> None:
        ev = parse_line_event(MOD + payload)
        self.assertIsNotNone(ev, payload)
        await self.d.handle_log_event(ev)

    def mark(self, a: str, b: str, player: str = "P01") -> None:
        self.server.selection[player] = (a, b)

    async def hire(self, wtype: str, player: str = "P01") -> str:
        if wtype in {"mira", "tomas"}:
            x, y, z = (int(v) for v in (await self.d.get_player_pos(player))[:3])
            self.mark(f"{x - 10},{y},{z - 10}", f"{x + 10},{y + 6},{z + 10}", player)
        if wtype == "odette":
            await self.event(f"ODETTE_ENCOUNTER {player} fee=30 cap=32 tier=1 x=10 y=64 z=-10")
            return await self.say("@odette yes", player)
        return await self.say(f"@{MERCHANTS[wtype]} hire {wtype.capitalize()}", player, tool=f"hire_{wtype}")

    def equip(self, wtype: str, player: str = "P01") -> dict[str, Any]:
        """The chests of the trade, as if the player had shown them already."""
        c = self.server.contracts[f"{wtype}-{player.lower()}"]
        for i, role in enumerate(("pay", {"mira": "drop", "tomas": "produce", "dorin": "output", "odette": "stock"}[wtype])):
            c["chests"][role] = f"{20 + i},64,{len(wtype)}"
            c["has"].add(role)
        return c


class TestHireConsent(WorkerCase):
    QUESTIONS = ("anyone I can hire?", "can I hire Dorin", "thuê được ai không", "giá bao nhiêu", "tell me about Dorin", "is Dorin any good?")

    async def test_question_never_hires_whatever_tool_the_llm_returns(self) -> None:
        for merchant, tool in (*((m, f"hire_{w}") for w, m in MERCHANTS.items()), ("thorne", "hire_companion"), ("cedric", "hire_builder")):
            for q in self.QUESTIONS:
                with self.subTest(merchant=merchant, q=q), patch.object(self.d, "_hire_companion") as comp, patch.object(self.d, "_hire_builder") as bld:
                    await self.say(f"@{merchant} {q}", tool=tool)
                    comp.assert_not_called()
                    bld.assert_not_called()
                    self.assertEqual(self.server.contracts, {})
                    self.assertEqual(self.server.bots, set())

    async def test_offer_names_price_and_a_clear_yes_hires(self) -> None:
        shown = await self.say("@orin anyone I can hire?", tool="hire_dorin")
        self.assertIn("128", shown)
        self.assertIn("Dorin", shown)
        await self.say("@orin yes")
        self.assertIn("dorin-p01", self.server.contracts)
        self.assertIn("Dorin", " ".join(self.server.bots))

    async def test_offer_works_without_the_llm_tool(self) -> None:
        await self.say("@orin ta muốn thuê thợ, có ai không?")
        self.assertEqual(self.server.contracts, {})
        await self.say("@orin đồng ý")
        self.assertIn("dorin-p01", self.server.contracts)

    async def test_the_price_is_told_after_start_hired_her(self) -> None:
        await self.say("@barnaby hire Mira", tool="hire_mira")
        self.mark("0,64,-20", "20,70,0")
        await self.say("@mira start")
        self.assertIn("mira-p01", self.server.contracts)
        self.equip("mira")
        self.assertIn("54 stacks per Emerald", await self.say("@mira giá bao nhiêu?"))

    async def test_ok_after_a_topic_change_or_too_late_or_to_someone_else_hires_nobody(self) -> None:
        await self.say("@orin anyone I can hire?", tool="hire_dorin")
        await self.say("@orin how are your wares today?")
        await self.say("@orin ok")
        await self.say("@orin anyone I can hire?", tool="hire_dorin")
        self.d._pending_hire_offers["p01"]["expires_at"] = time.time() - 1
        await self.say("@orin ok")
        await self.say("@orin anyone I can hire?", tool="hire_dorin")
        await self.say("@freya ok")
        await self.say("@orin ok")
        await self.say("@orin anyone I can hire?", tool="hire_dorin")
        await self.say("@orin yes", player="P02")
        self.assertEqual(self.server.contracts, {})

    async def test_refusal_and_explicit_order(self) -> None:
        await self.say("@orin anyone I can hire?", tool="hire_dorin")
        await self.say("@orin no")
        await self.say("@orin yes")
        self.assertEqual(self.server.contracts, {})
        await self.say("@orin thuê Dorin")
        self.assertIn("dorin-p01", self.server.contracts)

    async def test_companion_and_builder_need_consent_too(self) -> None:
        async def ok(*_a: Any, **_k: Any) -> tuple[bool, str]:
            return True, "hired"
        with patch.object(self.d, "_hire_companion", side_effect=ok) as comp, patch.object(self.d, "_hire_builder", side_effect=ok) as bld:
            shown = await self.say("@thorne who could guard me?", tool="hire_companion", companion_id="finn")
            self.assertIn("12", shown)
            comp.assert_not_called()
            await self.say("@thorne yes")
            self.assertEqual(comp.call_args.args[1], "finn")
            await self.say("@thorne hire Elara", tool="hire_companion", companion_id="sera")
            self.assertEqual(comp.call_args.args[1], "elara")
            await self.say("@cedric can you build things?", tool="hire_builder")
            bld.assert_not_called()
            await self.say("@cedric hire Bram", tool="hire_builder")
            bld.assert_called_once()

    async def test_worker_without_contract_offers_instead_of_hiring(self) -> None:
        await self.hire("dorin")
        await self.say("@dorin quit")
        await self.say("@dorin yes")
        self.assertEqual(self.server.contracts, {})
        await self.say("@dorin how is life?")
        self.assertEqual(self.server.contracts, {})
        await self.say("@dorin yes")
        self.assertIn("dorin-p01", self.server.contracts)


class TestGuildDirectory(WorkerCase):
    """Every Guild merchant knows who hires out whom, and hires out only their own worker."""

    async def test_other_merchants_worker_leads_to_the_right_merchant_and_hires_nobody(self) -> None:
        cases = (
            ("aldric", "who can I hire for mining?", "Orin", "128"), ("aldric", "hire Dorin", "Orin", "128"),
            ("aldric", "ta muốn thuê thợ đào hầm", "Orin", "128"), ("aldric", "thuê Mira", "Barnaby", "54"),
            ("orin", "hire Kestrel", "Aldric", "4"), ("barnaby", "thuê Bram", "Cedric", "project"),
            ("freya", "can I hire Sera?", "Thorne", "12"), ("lyra", "who can build a house for me?", "Cedric", "project"),
            ("thorne", "hire Tomas", "Freya", "128"), ("cedric", "thuê ai chăn nuôi được?", "Freya", "128"),
        )
        with patch.object(self.d, "_hire_companion") as comp, patch.object(self.d, "_hire_builder") as bld:
            for merchant, text, through, price in cases:
                for tool in ("none", "hire_kestrel", "hire_dorin", "hire_builder", "hire_companion"):
                    with self.subTest(merchant=merchant, text=text, tool=tool):
                        shown = await self.say(f"@{merchant} {text}", tool=tool)
                        if "build" not in text or tool != "none":  # without a hire word the model answers, from the facts
                            self.assertIn(through, shown)
                            self.assertIn(price, shown)
                        await self.say(f"@{merchant} yes")
            comp.assert_not_called()
            bld.assert_not_called()
        self.assertEqual((self.server.contracts, self.server.bots), ({}, set()))

    async def test_open_question_names_every_trade_and_keeps_the_own_offer(self) -> None:
        for text, words in (("anyone I can hire?", ("Barnaby for storage", "Thorne for fighters", "Shall I send for her?")),
                            ("ta thuê được ai không?", ("Barnaby for storage", "Orin for tunnels", "Shall I send for her?"))):
            shown = await self.say(f"@aldric {text}")
            for w in words:
                self.assertIn(w, shown)
        await self.say("@aldric đồng ý")
        self.assertIn("Kestrel", self.server.bots)

    async def test_switched_off_worker_and_whereabouts(self) -> None:
        await self.mem.close()
        self.d, self.mem = await self.boot({"worker_dorin": False, "worker_kestrel": False})
        self.assertIn("Dorin takes no work", await self.say("@aldric hire Dorin"))
        shown = await self.say("@aldric anyone I can hire?")
        self.assertNotIn("Orin", shown)
        self.assertNotIn("me for", shown)
        self.d.active_roles["barnaby"].x, self.d.active_roles["barnaby"].z = 10.7, -40.3
        self.assertIn("30 blocks north", await self.say("@aldric hire Mira"))
        del self.d.active_roles["barnaby"]
        self.assertIn("Away on the road", await self.say("@aldric hire Mira"))

    async def test_model_gets_facts_only_when_the_talk_is_about_someone(self) -> None:
        seen: list[str] = []
        real = self.brain.decide

        async def spy(**kw: Any) -> NpcDecision:
            seen.append(kw["user_context"])
            return await real(**kw)

        with patch.object(self.brain, "decide", new=spy):
            await self.say("@aldric do you know Dorin?")
            await self.say("@aldric where is Orin?")
            await self.say("@aldric do you know Odette?")
            await self.say("@aldric what a fine day")
        self.assertIn("Dorin digs tunnels, 128 blocks per Emerald. Hire through Orin.", seen[0])
        self.assertIn("Orin Ironforge", seen[1])
        self.assertIn("near a village", seen[2])
        self.assertNotIn("Guild Directory", seen[3])

    async def test_answers_without_a_model_and_fits_one_chat_line(self) -> None:
        async def offline(**kw: Any) -> NpcDecision:
            return kw["fallback_fn"]()

        with patch.object(self.brain, "decide", new=offline):
            for merchant in (*MERCHANTS.values(), "thorne", "cedric"):
                for text, word in (("who is Odette?", "villagers"), ("Odette là ai?", "villagers"), ("where is Lyra?", "Starweaver"),
                                   ("anyone I can hire?", "Thorne"), ("ta thuê được ai không?", "Cedric")):
                    if (merchant, word) in {("thorne", "Thorne"), ("cedric", "Cedric")}:
                        word = "me" if word == "Thorne" else "ta"
                    with self.subTest(merchant=merchant, text=text), patch.object(self.d.rcon, "npc_say", wraps=self.d.rcon.npc_say) as spoken:
                        self.assertIn(word, await self.say(f"@{merchant} {text}"))
                        self.assertTrue(all(len(c.args[4]) <= 280 for c in spoken.call_args_list))


class TestHireFlow(WorkerCase):
    async def test_spawns_on_dry_ground_with_floored_coordinates(self) -> None:
        self.server.dry_cells = [(12, 65, -11), (10, 65, -9)]
        await self.hire("dorin")
        spawn = self.server.ran("player Dorin spawn")[0]
        self.assertIn("spawn at 12.5 65.0 -10.5", spawn)

    async def test_every_npc_wears_its_own_plain_name(self) -> None:
        cfgs = [*self.d.role_cfgs.values(), *self.d.roaming_cfgs.values(), self.d.god_cfg, *self.d.worker_catalog.characters.values()]
        self.assertGreater(len(cfgs), 40)
        for cfg in cfgs:
            self.assertRegex(cfg["mc_name"], r"^[A-Z][a-z]+$")
            self.assertIn(cfg["mc_name"], cfg["display_name"].split())

    async def test_bot_name_may_differ_from_the_id_and_old_mods_get_the_plain_one(self) -> None:
        self.d.worker_catalog.characters["dorin"]["mc_name"] = "Dorin_Smith"
        await self.hire("dorin")
        self.assertEqual(self.server.bots, {"Dorin_Smith"})
        self.assertEqual(self.server.contracts["dorin-p01"]["worker"], "dorin")
        await self.say("@dorin quit")
        await self.say("@dorin yes")
        self.assertEqual(self.server.bots, set())
        self.server.refuse = {"humanai worker register Dorin_Smith": "Incorrect argument for command"}
        self.server.bot_names.clear()
        await self.hire("dorin")
        self.assertEqual(self.server.bots, {"Dorin"})

    async def test_no_dry_ground_hires_nobody_and_says_so(self) -> None:
        self.server.dry_cells = []
        for wtype in ("dorin", "mira", "tomas", "kestrel"):
            shown = await self.hire(wtype)
            self.assertIn("dry", shown)
        self.assertEqual((self.server.contracts, self.server.bots), ({}, set()))

    async def test_mira_from_barnaby_to_a_working_contract(self) -> None:
        shown = await self.say("@barnaby hire Mira")
        self.assertIn("Wand", shown)
        self.assertTrue(self.server.ran("give P01 minecraft:stick"))
        self.assertEqual(self.server.contracts, {})
        self.mark("0,64,-20", "20,70,0")
        await self.say("@mira start")
        c = self.server.contracts["mira-p01"]
        self.assertEqual(c["zone"], (0, 64, -20, 20, 70, 0))
        self.assertEqual(c["has"], set(), "she puts down no chest of her own")
        self.assertIn("Mira", self.server.bots)

    async def test_tomas_gets_a_pen(self) -> None:
        await self.hire("tomas")
        await self.say("@tomas feed the animals")
        self.assertEqual(self.server.contracts["tomas-p01"]["feeding"], "false")
        self.mark("30,64,0", "40,66,10")
        await self.say("@tomas this is the pen")
        await self.say("@tomas feed the animals")
        self.assertEqual(self.server.contracts["tomas-p01"]["feeding"], "false")
        await self.say("@tomas yes")
        self.assertEqual(self.server.contracts["tomas-p01"]["feeding"], "true")

    async def test_pen_cap_is_not_a_permission_to_feed(self) -> None:
        await self.hire("tomas")
        c = self.server.contracts["tomas-p01"]
        await self.say("@tomas giới hạn chuồng 12 con")
        self.assertEqual((c["feeding"], c["cap"]), ("false", 12))
        c["feeding"] = "true"
        await self.say("@tomas cap the pen at 40")
        self.assertEqual((c["feeding"], c["cap"]), ("true", 24))

    async def test_odette_from_offer_to_selling(self) -> None:
        await self.hire("odette")
        c = self.server.contracts["odette-p01"]
        self.server.chest_in_sight["P01"] = "11,64,-9"
        await self.say("@odette this is my stock chest")
        self.assertEqual(c["chests"]["stock"], "11,64,-9")
        await self.say("@odette bán lúa mì, chừa lại 2 stack")
        self.assertEqual(c["allow"], {"minecraft:wheat": 128})
        await self.say("@odette đừng bán lúa mì nữa")
        self.assertEqual(c["allow"], {})

    async def test_dorin_from_hire_to_digging_and_reattach_keeps_the_tunnel(self) -> None:
        await self.hire("dorin")
        self.equip("dorin")
        self.assertIn("tunnel", await self.say("@dorin status"))
        shown = await self.say("@dorin đào cầu thang xuống Y -54, rồi hầm ngang 200 khối về hướng Bắc")
        self.assertIn("118", shown)
        self.assertIn("200", shown)
        c = self.server.contracts["dorin-p01"]
        self.assertFalse(c.get("plan"))
        await self.say("@dorin yes")
        self.assertEqual(c["start"], "10,64,-11")
        self.assertEqual(c["plan"], [("stairs_down", "north", "118", "2x3"), ("horizontal", "north", "200", "2x3")])
        self.assertLessEqual({"pay", "output", "plan"}, c["has"])
        self.server.bots.clear()
        await self.say("@orin hire Dorin", tool="hire_dorin")
        await self.say("@dorin hello")
        self.assertEqual((c["start"], len(c["plan"])), ("10,64,-11", 2))
        await self.say("@dorin dig 50 blocks east")
        await self.say("@dorin yes")
        self.assertEqual((c["start"], len(c["plan"])), ("10,64,-11", 3))
        await self.say("@dorin đào hầm mới ở đây hướng tây 20 khối")
        await self.say("@dorin yes")
        self.assertEqual(c["plan"], [("horizontal", "west", "20", "2x3")])

    async def test_bell_zone_asks_the_owner_and_yes_goes_on(self) -> None:
        await self.hire("dorin")
        await self.say("@dorin dig north 100")
        await self.say("@dorin yes")
        await self.event("DORIN_STOP_REASON dorin P01 obstacle:bell_zone @1,60,-2")
        self.assertIn("Bell", self.server.said())
        self.assertFalse(self.server.ran("humanai dorin approvebell"))
        self.server.contracts["dorin-p01"].update(paused="true", reason="obstacle:bell_zone")
        self.assertIn("@dorin yes", await self.say("@dorin status"))
        await self.mem.close()
        self.d, self.mem = await self.boot({})
        await self.say("@dorin yes")
        self.assertTrue(self.server.ran("humanai dorin approvebell dorin-p01 true"), "asking first or a restart loses nothing")

    async def test_late_yes_to_another_question_does_not_open_the_bell_ground(self) -> None:
        await self.hire("dorin")
        self.server.contracts["dorin-p01"].update(paused="true", reason="obstacle:bell_zone")
        await self.say("@dorin quit")
        self.d._pending_worker_confirms["p01"]["expires_at"] = time.time() - 1
        await self.say("@dorin yes")
        self.assertFalse(self.server.ran("humanai dorin approvebell"))
        self.assertIn("dorin-p01", self.server.contracts)

    async def test_stairs_need_cobblestone_and_a_depth_works_from_the_end_of_a_tunnel(self) -> None:
        await self.hire("dorin")
        await self.say("@dorin dig north 20")
        self.assertNotIn("cobblestone", await self.say("@dorin yes"))
        c = self.server.contracts["dorin-p01"]
        self.assertIn("new tunnel", await self.say("@dorin dig down to y 40"), "an older server mod does not say where it ends")
        c["endy"] = 64
        self.assertIn("24 blocks", await self.say("@dorin dig down to y 40"))
        self.assertIn("cobblestone", await self.say("@dorin yes"))
        self.assertEqual(c["plan"][-1][0::2], ("stairs_down", "24"))

    async def test_second_employer_hears_his_place_in_line(self) -> None:
        await self.hire("mira")
        real = self.server._describe
        self.server._describe = lambda c: real({**c, "turn": "false"} if c["owner"] == "P02" else c)
        for shown in (await self.hire("mira", player="P02"), await self.say("@mira continue", player="P02")):
            self.assertIn("number 1 in line", shown)
            self.assertNotIn("at your service", shown)
        self.assertEqual(self.d._active_workers["mira"]["owner"], "P01")

    async def test_mira_asks_for_labels(self) -> None:
        await self.hire("mira")
        c = self.equip("mira")
        c.update(funds=5, labels=0)
        self.assertIn("this chest is for wood", await self.say("@mira status"))
        c["labels"] = 3
        self.assertIn("whatever you put in the shared chest", await self.say("@mira status"))
        self.server.log.clear()
        await self.event("WORKER_STOP_REASON mira P01 no_labels")
        self.assertIn("I am waiting: no chest here has a label", self.server.said())

    async def test_odette_sells_where_she_asked(self) -> None:
        await self.event("ODETTE_ENCOUNTER P01 fee=30 cap=32 tier=1 x=500 y=64 z=500")
        shown = await self.say("@odette yes")
        self.assertIn("near 500, 500", shown)
        self.assertEqual(self.server.contracts, {})
        with patch.object(self.d, "get_player_pos", new=self._at_village):
            await self.say("@odette yes")
        self.assertEqual(self.server.contracts["odette-p01"]["zone"], (468, 52, 468, 532, 84, 532))

    @staticmethod
    async def _at_village(_name: str) -> tuple[float, float, float, str]:
        return 520.5, 64.0, 505.5, "minecraft:overworld"

    async def test_odette_offer_from_before_the_update_still_works(self) -> None:
        await self.event("ODETTE_ENCOUNTER P01 fee=30 cap=32 tier=1 x=500 y=64 z=500")
        del self.d._odette_pending_offers["p01"]["at"]
        await self.say("@odette yes")
        self.assertIn("odette-p01", self.server.contracts)

    async def test_failed_setup_is_undone(self) -> None:
        for cmd, wtype in (("worker setzone", "mira"), ("tomas addfield", "tomas"), ("mira start", "mira")):
            with self.subTest(cmd=cmd):
                self.server.refuse = {f"humanai {cmd}": "ERR claimed_by:bob"}
                shown = await self.hire(wtype)
                self.assertEqual((self.server.contracts, self.server.bots), ({}, set()))
                self.assertIsNone(RAW.search(shown), shown)

    async def test_chest_tapped_with_the_wand(self) -> None:
        await self.hire("dorin")
        self.mark("7,64,-8", "none")
        await self.say("@dorin dùng rương này làm rương lương")
        self.assertEqual(self.server.contracts["dorin-p01"]["chests"]["pay"], "7,64,-8")

    async def test_seats_full_contract_stands_and_worker_comes_later(self) -> None:
        self.server.max_online = 0
        await self.hire("mira")
        self.assertIn("mira-p01", self.server.contracts)
        self.assertEqual(self.server.bots, set())
        self.server.max_online = 6
        await self.d._tick_workers(time.time() + 30)
        self.assertIn("Mira", self.server.bots)


    async def test_flag_off_low_standing_and_first_meeting(self) -> None:
        self.assertIn("Barnaby", await self.say("@mira hire Mira"))
        await self.mem.adjust_reputation("P01", -30, "valoria_guild")
        self.assertFalse((await self.d._hire_worker("P01", "mira", via_merchant=True))[0])
        await self.mem.close()
        self.d, self.mem = await self.boot({f"worker_{w}": False for w in ("mira", "tomas", "odette", "dorin", "kestrel")})
        for wtype, merchant in MERCHANTS.items():
            await self.say(f"@{merchant} hire {wtype}", tool=f"hire_{wtype}")
            self.assertNotIn(f"hire_{wtype}", self.brain.calls[-1]["system_prompt"])
            await self.say(f"@{wtype} start")
        await self.event("ODETTE_ENCOUNTER P01 fee=30 cap=32 tier=1 x=10 y=64 z=-10")
        self.assertEqual((self.server.contracts, self.server.bots), ({}, set()))
        await self.d._sync_worker_config_to_java()
        self.assertTrue(self.server.ran("humanai tomas releaseall"))
        self.assertTrue(self.server.ran("humanai mira flag false"))

    async def test_area_too_large_is_refused_before_anything_happens(self) -> None:
        self.mark("0,64,0", "64,79,63")
        self.assertIn("64x16x64", await self.say("@freya hire Tomas"))
        self.assertEqual(self.server.contracts, {})


class TestControlAndUpkeep(WorkerCase):
    async def test_layout_proposal_needs_the_owners_yes(self) -> None:
        await self.hire("mira")
        await self.hire("mira", player="P02")
        shown = await self.say("@mira suggest a storage layout")
        self.assertIn("wood", shown)
        await self.say("@mira yes", player="P02")
        self.assertFalse(self.server.ran("humanai mira labelpos"))
        await self.say("@mira yes")
        self.assertEqual(len(self.server.ran("humanai mira labelpos mira-p01")), 2)

    async def test_label_is_the_content_not_the_sentence(self) -> None:
        await self.hire("mira")
        await self.say("@mira rương này để gỗ và đá nhé")
        self.assertEqual(self.server.contracts["mira-p01"]["label"], "gỗ|đá")

    async def test_a_sign_with_the_players_own_words_is_explained(self) -> None:
        await self.hire("mira")
        self.server.refuse = {"humanai mira label": "ERR sign_in_use"}
        shown = await self.say("@mira rương này để gỗ và đá nhé")
        self.assertIn("clear", shown.lower())

    async def test_owner_keeps_control_after_director_restart_and_second_hirer(self) -> None:
        await self.hire("mira")
        await self.mem.close()
        self.d, self.mem = await self.boot({})
        await self.hire("mira", player="P02")
        await self.say("@mira nghỉ việc")
        self.assertIn("mira-p01", self.server.contracts)
        await self.say("@mira thời tiết đẹp nhỉ")
        await self.say("@mira ok")
        self.assertIn("mira-p01", self.server.contracts, "only a direct yes ends the contract")
        await self.say("@mira quit")
        await self.say("@mira yes")
        self.assertEqual(set(self.server.contracts), {"mira-p02"})

    async def test_old_server_mod_leaves_the_refund_to_python_new_one_does_not(self) -> None:
        await self.hire("dorin")
        self.server.contracts["dorin-p01"]["credit"] = 8
        await self.say("@dorin quit")
        await self.say("@dorin yes")
        self.assertFalse(self.server.ran("give P01 minecraft:emerald"))
        await self.hire("dorin")
        self.server.refuse = {"humanai worker stop": "STOPPED id=dorin-p01 refund=8 escrow_left=0"}
        await self.say("@dorin quit")
        await self.say("@dorin yes")
        self.assertEqual(self.server.ran("give P01 minecraft:emerald"), ["give P01 minecraft:emerald 8"])
        self.assertNotIn("Dorin", self.server.bots)

    async def test_wakes_at_the_work_site_never_at_a_made_up_place(self) -> None:
        await self.hire("mira")
        self.server.contracts["mira-p01"]["at"] = "500,70,500"
        self.server.bots.clear()
        self.d.online_players = set()
        await self.event("WORKER_WAKE mira P01 mira")
        await self.d._tick_workers(time.time() + 60)
        self.assertIn("spawn at 500.5 70.0 500.5", self.server.ran("player Mira spawn")[-1])
        self.server.bots.clear()
        self.server.contracts["mira-p01"]["at"] = "none"
        n = len(self.server.ran("player Mira spawn"))
        await self.event("WORKER_WAKE mira P01 mira")
        await self.d._tick_workers(time.time() + 120)
        self.assertEqual(len(self.server.ran("player Mira spawn")), n)

    async def test_settings_are_sent_again_after_a_reconnect(self) -> None:
        await self.d._sync_worker_config_to_java()
        self.server.log.clear()
        now = time.time()
        await self.d._tick_workers(now + 100)
        self.assertFalse(self.server.ran("humanai worker config"))
        self.server.connect_epoch += 1
        await self.d._tick_workers(now + 200)
        for cmd in ("humanai worker config", "humanai worker syncprices", "humanai mira flag true", "humanai tomas flag true", "humanai builder flag"):
            self.assertTrue(self.server.ran(cmd), cmd)

    async def test_director_restart_finds_bots_and_announces_new_rates(self) -> None:
        await self.hire("mira")
        self.server.contracts["mira-p01"]["held"] = "true"
        await self.mem.close()
        self.d, self.mem = await self.boot({})
        await self.d._sync_worker_config_to_java()  # what startup does before anyone is known to be online
        await self.d._tick_workers(time.time())
        self.assertEqual(self.d._active_workers["mira"]["owner"], "P01")
        self.assertTrue(self.server.ran("humanai worker acceptprices mira-p01"))

    async def test_category_sync_fits_rcon_and_failures_are_warnings(self) -> None:
        self.assertTrue(await self.d._sync_worker_config_to_java())
        cats = self.server.ran("humanai mira synccats")
        self.assertEqual(cats[0], "humanai mira synccats {}")
        self.assertGreater(len(cats), 2)
        self.assertLessEqual(max(len(c.encode()) for c in cats), 1446)
        self.server.down_before = "humanai worker syncprices"
        with self.assertLogs("mc1.workers", "WARNING"):
            self.assertFalse(await self.d._sync_worker_config_to_java())

    async def test_flag_off_still_lets_the_bot_leave(self) -> None:
        await self.hire("dorin")
        await self.mem.close()
        self.d, self.mem = await self.boot({"worker_dorin": False})
        await self.event("WORKER_IDLE_LOGOUT dorin P01 dorin")
        self.assertNotIn("Dorin", self.server.bots)

    async def test_summary_and_new_rate_when_the_owner_returns(self) -> None:
        await self.hire("mira")
        c = self.server.contracts["mira-p01"]
        c.update(units=10, wages=1)
        await self.d.handle_log_event(parse_line_event("[12:00:00] [Server thread/INFO]: P01 left the game"))
        c.update(units=64, wages=2, held="true")
        self.server.log.clear()
        await self.d.handle_log_event(parse_line_event("[12:00:00] [Server thread/INFO]: P01 joined the game"))
        self.assertIn("54", self.server.said())
        self.assertTrue(self.server.ran("humanai worker acceptprices mira-p01"))
        self.server.log.clear()
        await self.d._deliver_worker_join_notices("P01")
        self.assertEqual(self.server.said(), "")

    async def test_multiple_mode_offers_choice_with_both_rates(self) -> None:
        await self.mem.close()
        self.d, self.mem = await self.boot({"worker_mode": "multiple"})
        await self.hire("mira")
        shown = await self.hire("mira", player="P02")
        self.assertIn("54", shown)
        self.assertIn("36", shown)
        self.assertNotIn("mira-p02", self.server.contracts)
        await self.say("@mira hire Isolde", player="P02")
        self.assertEqual(self.server.contracts["mira-p02"]["worker"], "isolde")


    async def test_stop_rests_and_only_a_yes_ends_the_contract(self) -> None:
        await self.hire("dorin")
        c = self.server.contracts["dorin-p01"]
        await self.say("@dorin dig north 20")
        await self.say("@dorin yes")
        for line in ("stop", "dừng", "stop digging", "đừng đào nữa", "don't dig here", "stop the tunnel"):
            with self.subTest(line=line):
                await self.say("@dorin continue")
                self.assertEqual(c["paused"], "false")
                await self.say(f"@dorin {line}")
                self.assertEqual((c["paused"], c["reason"], len(c["plan"])), ("true", "owner", 1))
        for line in ("you're fired", "hủy hợp đồng"):
            self.assertIn("End our contract?", await self.say(f"@dorin {line}"))
        await self.say("@dorin no")
        self.assertIn("dorin-p01", self.server.contracts)

    async def test_a_stopped_worker_says_what_ends_the_stop(self) -> None:
        await self.hire("dorin")
        await self.say("@dorin dig north 20")
        await self.say("@dorin yes")
        c = self.equip("dorin")
        for reason, remedy in (("obstacle:player_built", True), ("no_cobble", True), ("output_missing", True), ("output_full", False)):
            with self.subTest(reason=reason):
                self.server.log.clear()
                await self.event(f"DORIN_STOP_REASON dorin P01 {reason} @1,2,3")
                self.assertEqual("'continue'" in self.server.said(), remedy)
                c.update(paused="true", reason=reason)
                self.assertEqual("'continue'" in await self.say("@dorin status"), remedy)
        c.update(reason="output_missing")
        self.server.chest_in_sight["P01"] = "9,64,-9"
        self.assertIn("'continue'", await self.say("@dorin this is the output chest"), "still stopped, so not 'all in place'")

    async def test_owner_learns_on_return_why_the_work_stopped(self) -> None:
        await self.hire("dorin")
        c = self.server.contracts["dorin-p01"]
        c.update(paused="true", reason="output_full")
        await self.d._deliver_worker_join_notices("P01")
        self.assertIn("the output chest is full", self.server.said())
        self.server.log.clear()
        c.update(reason="owner")
        await self.d._deliver_worker_join_notices("P01")
        self.assertEqual(self.server.said(), "", "he knows that he told him to rest")

    async def test_what_the_owner_may_not_touch_himself_is_told_in_short_lines(self) -> None:
        for wtype, line, want, goes_on in (
            ("dorin", "DORIN_STOP_REASON dorin P01 obstacle:no_permit @-12345,64,-12345", "you may not dig there yourself near -12345, 64, -12345", False),
            ("tomas", "WORKER_STOP_REASON tomas P01 no_permit @-12345,64,-12345", "you may not touch that yourself", True),
            ("mira", "WORKER_STOP_REASON mira P01 chest_no_permit @-12345,64,-12345", "you may not open that chest yourself", False),
        ):
            await self.hire(wtype)
            self.server.log.clear()
            await self.event(line)
            said = self.server.said()
            self.assertIn(want, said)
            self.assertEqual("continue" not in said, goes_on, said)
        for key in ("builder_paused_no_permit", "builder_no_permit"):
            self.assertLessEqual(len(self.d.messages.format(key, at="-12345 64 -12345")), 90)
        for key in ("obstacle:no_permit", "no_permit", "chest_no_permit"):
            self.assertLessEqual(len(self.d._why_text(key, "-12345,64,-12345")) + len("I am waiting: ."), 90)

    async def test_mira_labels_goods_and_repeats_only_known_groups(self) -> None:
        await self.hire("mira")
        c = self.server.contracts["mira-p01"]
        shown = await self.say("@mira rương này để nông sản")
        self.assertEqual(c["label"], "nông sản")
        shown = await self.say("@mira this chest is for wood and diamonds")
        self.assertIn("now holds: wood.", shown)
        await self.say("@mira this is the wood chest")
        self.assertEqual(c["label"], "wood")
        self.server.refuse = {"humanai mira label": "ERR no_label"}
        self.assertIn("item frame", await self.say("@mira this chest is for diamonds"))

    async def test_odette_forgets_every_named_good_and_stays_quiet_right_after_the_hire(self) -> None:
        await self.hire("odette")
        await self.say("@odette sell carrots")
        self.assertIn("carrot", await self.say("@odette don't sell wheat and carrots"))
        self.assertEqual(self.server.contracts["odette-p01"]["allow"], {})
        self.server.log.clear()
        await self.event("ODETTE_STOP_REASON odette P01 no_stock_chest")
        self.assertEqual(self.server.said(), "")
        await self.event("ODETTE_STOP_REASON odette P01 no_buyer")
        self.assertIn("no villager around here buys", self.server.said())


class TestOdetteTasks(WorkerCase):
    async def test_offer_yes_no_silence_and_one_at_a_time(self) -> None:
        offer = "ODETTE_ENCOUNTER {} fee=30 cap=32 tier=1 x=10 y=64 z=-10"
        await self.event(offer.format("P01"))
        self.assertIn("30%", self.server.said())
        await self.event(offer.format("P02"))
        self.assertEqual(set(self.d._odette_pending_offers), {"p01"})
        self.assertIn("30%", await self.say("@odette tell me more"))
        self.assertGreater(self.d._odette_pending_offers["p01"]["expires_at"], time.time() + 1190)
        self.server.log.clear()
        await self.event(offer.format("P01"))
        self.assertEqual(self.server.said(), "", "she is still here, so she does not ask twice")
        self.d._odette_pending_offers = {}
        self.d._active_workers.clear()
        await self.d._reconcile_workers()
        self.assertEqual(set(self.d._odette_pending_offers), {"p01"}, "the offer survives a restart of the director")
        self.assertIn("odette", self.d._active_workers)
        await self.say("@odette no")
        self.assertTrue(self.server.ran("humanai odette cooldown P01 decline"))
        self.assertNotIn("Odette", self.server.bots)
        await self.event(offer.format("P01"))
        self.d._odette_pending_offers["p01"]["expires_at"] = time.time() - 1
        await self.d._tick_odette_offers(time.time())
        self.assertTrue(self.server.ran("humanai odette cooldown P01 ignore"))
        self.assertNotIn("Odette", self.server.bots)
        self.assertEqual(self.server.contracts, {})

    async def test_delivery_takes_the_goods_and_pays_no_emeralds(self) -> None:
        await self.hire("odette")
        await self.d._save_odette_quest("P01", {
            "qid": "q9", "day_key": "x", "status": "active", "quest_type": "deliver_item", "target": "minecraft:paper",
            "required_count": 32, "progress": 0, "expires_at": time.time() + 999,
        })
        self.assertIn("32 paper", await self.say("@odette turn in quest"))
        self.assertEqual(self.server.quests_done, [])
        await self.d.rcon.command("give P01 minecraft:paper 32")
        await self.say("@odette turn in quest")
        self.assertEqual(self.server.quests_done, ["q9"])
        self.assertFalse(self.server.ran("give P01 minecraft:emerald"))

    async def test_task_shows_in_the_ledger_and_bandit_kill_completes_it(self) -> None:
        await self.hire("odette")
        await self.d._save_odette_quest("P01", {
            "qid": "q7", "day_key": "x", "status": "active", "quest_type": "slay_bandit", "target": "any",
            "required_count": 1, "progress": 0, "expires_at": time.time() + 999,
        })
        self.assertTrue(any(e["npc_id"] == "odette" for e in await self.d._resolve_quest_ledger_entries("P01")))
        await self.d._advance_odette_bandit_quest("P01")
        self.assertEqual(self.server.quests_done, ["q7"])
        self.assertEqual(self.d._odette_daily_candidates("VILLAGERS none", gear_tier=1)[-1][0], "market_guard")

    async def test_credit_is_retried_until_the_server_confirms_and_paid_once(self) -> None:
        await self.hire("odette")
        q = await self.d._issue_odette_daily_quest("P01")
        self.server.refuse = {"humanai odette completequest": "ERR save_failed"}
        await self.event(f"ODETTE_QUEST_PROGRESS P01 {q['qid']} 5/5")
        self.assertEqual(self.server.quests_done, [])
        await self.mem.close()
        self.d, self.mem = await self.boot({})
        self.server.refuse = {}
        await self.d._worker_minute(time.time())
        await self.d._worker_minute(time.time())
        self.assertEqual(self.server.quests_done, [q["qid"]])

    async def test_progress_counts_after_a_director_restart(self) -> None:
        await self.hire("odette")
        q = await self.d._issue_odette_daily_quest("P01")
        await self.mem.close()
        self.d, self.mem = await self.boot({})
        await self.event(f"ODETTE_QUEST_PROGRESS P01 {q['qid']} 5/5")
        self.assertEqual(self.server.quests_done, [q["qid"]])

    async def test_no_second_reward_by_reroll(self) -> None:
        await self.hire("odette")
        q = await self.d._issue_odette_daily_quest("P01")
        await self.d._complete_odette_daily_quest("P01", q["qid"])
        await self.say("@odette reroll task")
        self.assertEqual((await self.d._odette_quest_state("P01"))["qid"], q["qid"])

    async def test_all_four_task_types_are_given_out(self) -> None:
        await self.hire("odette")
        with patch("src.worker_desk.inspect_player_gear") as gear:
            gear.return_value.gear_tier = 2
            seen = {(await self.d._issue_odette_daily_quest("P01", day_key=f"day-{i}"))["quest_type"] for i in range(80)}
        self.assertEqual(seen, {"deliver_item", "market_guard", "villager_trade", "slay_bandit"})

    async def test_raven_letters_are_per_player(self) -> None:
        for p in ("P01", "P02"):
            await self.d._save_odette_quest(p, {
                "qid": f"odq-{p}", "status": "active", "quest_type": "market_guard", "target": "hostile", "progress": 8,
                "required_count": 8, "expires_at": time.time() + 999,
            })
        await self.d._tick_quest_ravens(time.time(), force_item_check=True)
        ravens = [c for c in self.server.log if "raven" in c.lower()]
        self.assertEqual({c.split()[1] for c in ravens}, {"P01", "P02"})


class TestTalkIsNotAnOrder(WorkerCase):
    """Review of the worker desk: questions and remarks must not change contracts, signs or sales."""

    SETTERS = ("odette allow", "odette revoke", "mineores", "discardcobble", "mira label", "feeding", "bonemeal", "worker stop")

    async def silent(self, wtype: str, lines: tuple[str, ...]) -> None:
        await self.hire(wtype)
        for line in lines:
            with self.subTest(line=line):
                self.server.log.clear()
                await self.say(f"@{wtype} {line}")
                sent = [c for c in self.server.log if any(s in c for s in self.SETTERS)]
                self.assertEqual(sent, [])

    async def test_questions_to_odette_allow_nothing(self) -> None:
        await self.silent("odette", ("did you sell the diamonds?", "bạn đã bán kim cương chưa?", "bạn đã bán kim cương chưa",
                                     "where can I sell wheat?", "you sell diamonds too cheap", "can you sell wheat?"))

    async def test_questions_and_remarks_to_other_workers(self) -> None:
        await self.silent("dorin", ("how do you mine ore?", "did you mine ores yesterday?", "do you drop cobble in the lava?"))

    async def test_plain_orders_still_work(self) -> None:
        await self.hire("odette")
        for line, item, reserve in (
            ("sell wheat keep 64", "wheat", 64), ("I want you to sell wheat", "wheat", 0), ("sell wheat to the villagers", "wheat", 0),
            ("hãy bán lúa mì, chừa lại 2 stack", "wheat", 128), ("cho phép bán thanh sắt", "iron_ingot", 0), ("bán than đi", "coal", 0),
        ):
            with self.subTest(line=line):
                self.server.log.clear()
                await self.say(f"@odette {line}")
                self.assertEqual(
                    [c for c in self.server.log if "odette allow" in c],
                    [f'humanai odette allow odette-p01 "minecraft:{item}" {reserve}'],
                )

    async def test_unclear_wish_to_sell_needs_a_yes(self) -> None:
        await self.hire("odette")
        self.server.log.clear()
        await self.say("@odette the villagers may buy, sell wheat")
        self.assertFalse(any("odette allow" in c for c in self.server.log))
        await self.say("@odette yes")
        self.assertIn('humanai odette allow odette-p01 "minecraft:wheat" 0', self.server.log)

    async def test_storehouse_far_from_the_player_is_refused_until_he_is_there(self) -> None:
        self.mark("1000,64,1000", "1040,70,1040")
        shown = await self.say("@barnaby hire Mira", tool="hire_mira")
        self.assertIn("far", shown)
        self.assertEqual((self.server.contracts, self.server.bots), ({}, set()))

    async def test_language_model_is_limited_like_for_other_npcs(self) -> None:
        await self.hire("dorin")
        object.__setattr__(self.d.settings, "chat_cooldown_sec", 0.5)
        self.brain.calls.clear()
        t0 = time.monotonic()
        await self.say("@dorin nice weather today")
        await self.say("@dorin and the sea?")  # a quick follow-up is answered, only later
        self.assertEqual(len(self.brain.calls), 2)
        self.assertGreaterEqual(time.monotonic() - t0, 0.45)
        await asyncio.gather(*(self.say("@dorin nice weather today") for _ in range(6)))
        self.assertLessEqual(len(self.brain.calls), 4, "a flood of messages is no flood of model calls")

    async def test_finn_instead_of_sera(self) -> None:
        async def ok(*_a: Any, **_k: Any) -> tuple[bool, str]:
            return True, "hired"
        with patch.object(self.d, "_hire_companion", side_effect=ok) as comp:
            await self.say("@thorne hire Finn instead of Sera", tool="hire_companion", companion_id="finn")
            self.assertEqual(comp.call_args.args[1], "finn")


class TestKestrel(WorkerCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.hire("kestrel")
        self.server.replies["execute if entity @a[name="] = "Test passed"
        await self.d.rcon.command("give P01 minecraft:map 3")

    async def order(self, wish: str) -> str:
        """Every paid trip is quoted first and starts only with a yes."""
        before = self.emeralds()
        await self.say(wish)
        self.assertEqual(self.emeralds(), before, "a quote costs nothing")
        return await self.say("@kestrel yes")

    def emeralds(self) -> int:
        def count(item: str) -> int:
            return int(re.search(r"Found (\d+)|$", self.server.replies["clear "](f"clear P01 {item} 0"))[1] or 0)
        return count("minecraft:emerald") + 9 * count("minecraft:emerald_block")

    async def test_prices_come_from_the_yaml(self) -> None:
        self.d.worker_catalog.worker_types["kestrel"]["prices"]["scout_hint_emeralds"] = 6
        self.assertIn("6", await self.say("@kestrel how much do you cost?"))
        await self.order("@kestrel scout a village")
        self.assertEqual(self.emeralds(), 58)

    async def test_locked_place_costs_nothing_until_affinity_or_advancement(self) -> None:
        self.server.replies["execute if entity @a[name="] = "Test failed"
        self.assertIn("Dragon", await self.say("@kestrel scout end city"))
        self.assertEqual((self.emeralds(), self.server.trips), (64, {}))
        self.server.refuse = {"humanai kestrel affinity": "KESTREL_AFFINITY player=P01 value=80"}
        await self.order("@kestrel scout end city")
        self.assertEqual(self.emeralds(), 60)

    async def test_busy_scout_returns_payment_and_map(self) -> None:
        for code in ("locate_cooldown sec=45", "locate_slow", "owner_offline"):
            self.server.refuse = {"humanai kestrel dispatch": f"ERR {code}"}
            shown = await self.order("@kestrel treasure map")
            self.assertIn("payment back", shown)
            self.assertEqual(self.emeralds(), 64)
        self.assertIn("Found 3", self.maps())

    async def test_unknown_place_asks_again_and_costs_nothing(self) -> None:
        await self.say("@kestrel scout the golden palace")
        self.assertEqual((self.emeralds(), self.server.trips), (64, {}))

    async def test_talking_about_maps_never_buys_one(self) -> None:
        for line in ("thanks for the treasure map!", "I lost my treasure map", "tấm bản đồ kho báu hôm qua đẹp quá",
                     "scout report was great, that village is lovely"):
            with self.subTest(line=line):
                await self.say(f"@kestrel {line}")
                self.assertEqual((self.emeralds(), self.server.trips), (64, {}))
        self.assertIn("Found 3", self.maps())

    async def test_everyday_wishes_are_quoted_by_name(self) -> None:
        for wish, target, said in (
            ("find a village", "minecraft:village_plains", "nearest village"),
            ("tìm làng gần nhất", "minecraft:village_plains", "nearest village"),
            ("scout a desert temple", "minecraft:desert_pyramid", "nearest desert pyramid"),
            ("where is the nearest jungle?", "biome:minecraft:jungle", "nearest jungle"),
            ("make me a map to a shipwreck", "minecraft:shipwreck", "empty map"),
            ("dẫn tôi đến làng", "minecraft:village_plains", "nearest village is 1200 blocks away"),
        ):
            with self.subTest(wish=wish):
                self.assertIn(said, await self.say(f"@kestrel {wish}"))
                self.assertEqual(self.d._pending_worker_confirms["p01"]["target"], target)
                self.assertEqual(self.emeralds(), 64)
                await self.say("@kestrel no")

    async def test_stop_calls_the_trip_off_but_waiting_does_not(self) -> None:
        await self.order("@kestrel scout a village")
        await self.say("@kestrel wait here")
        self.assertFalse(self.server.trips["kt-1"]["done"])
        await self.say("@kestrel stop")
        self.assertTrue(self.server.trips["kt-1"]["done"])

    async def test_question_gets_a_price_first(self) -> None:
        await self.say("@kestrel can you scout a village?")
        self.assertEqual(self.emeralds(), 64)
        await self.say("@kestrel yes")
        self.assertEqual(self.emeralds(), 60)

    async def test_guide_costs_by_distance_and_is_paid_before_leaving(self) -> None:
        shown = await self.say("@kestrel guide me to a village")
        self.assertIn("1200", shown)
        self.assertEqual(self.emeralds(), 64)
        self.assertEqual([t for t in self.server.trips.values() if not t["done"]], [])
        await self.say("@kestrel yes")
        self.assertEqual(self.emeralds(), 61)
        self.assertEqual([t["paid"] for t in self.server.trips.values() if not t["done"]], [3])

    async def _crash(self, *, before: str = "", after: str = "") -> None:
        """Order a map, lose the server at that moment, restart the director, bring the server back."""
        await self.say("@kestrel treasure map")
        self.server.down_before, self.server.down_after = before, after
        try:
            await self.say("@kestrel yes")
        except RuntimeError:
            pass  # even the answer could not be delivered
        self.server.down = False
        self.server.down_before = self.server.down_after = ""
        await self.mem.close()
        self.d, self.mem = await self.boot({})
        for _ in range(2):
            await self.d._worker_minute(time.time())
            await self.d._tick_owed_items()

    def maps(self) -> str:
        return self.server.replies["clear "]("clear P01 minecraft:map 0")

    async def test_lost_reply_neither_refunds_nor_delivers_for_free(self) -> None:
        await self._crash(after="kestrel dispatch")
        self.assertEqual(len(self.server.trips), 1)
        self.assertEqual(self.emeralds(), 52, "the trip had begun, so the payment stays")

    async def test_order_that_never_arrived_is_refunded_once(self) -> None:
        for step in ({"before": "kestrel dispatch"}, {"after": "minecraft:emerald 12"}, {"after": "clear P01 minecraft:map 1"}, {"before": "minecraft:map 1"}):
            with self.subTest(step=step):
                await self._crash(**step)
                self.assertEqual(self.server.trips, {})
                self.assertEqual(self.emeralds(), 64)
                self.assertIn("Found 3", self.maps())

    async def test_cancel_and_going_home(self) -> None:
        await self.order("@kestrel scout a village")
        self.d._last_worker_minute_at = 0
        await self.d._worker_minute(time.time() + 1300)
        self.assertIn("Kestrel", self.server.bots)
        await self.say("@kestrel cancel the trip")
        self.assertTrue(all(t["done"] for t in self.server.trips.values()))
        self.assertEqual(self.emeralds(), 60, "the server pays the rest back, not Python")
        await self.d._worker_minute(time.time() + 500)
        self.assertIn("Kestrel", self.server.bots, "he waits a game day for the next trip")
        await self.d._worker_minute(time.time() + 1300)
        self.assertNotIn("Kestrel", self.server.bots)


class TestNothingRawReachesPlayers(WorkerCase):
    LINES = (
        "hello there", "how is the work going?", "status", "how much do you cost?", "queue", "pause", "continue", "expand the area",
        "this is the pay chest", "this is the shared chest", "this is my stock chest", "use this chest for output", "use this as supply chest",
        "this chest is for wood", "suggest a storage layout", "yes", "no", "use bone meal", "no bone meal", "feed the animals",
        "stop feeding", "cap the pen at 9", "add this field", "this is the pen", "mine ores", "don't mine ores", "discard cobble",
        "keep cobble", "dig north 40 blocks", "dig tunnel", "approve bell", "sell wheat keep 2 stacks", "stop selling wheat", "sell",
        "any task today?", "reroll task", "turn in quest", "how much sold today", "scout a village", "treasure map", "fill map",
        "guide me to a village", "cancel trip", "switch to something else", "tình hình sao rồi", "nghỉ việc",
    )

    async def test_every_intent_for_every_worker(self) -> None:
        for wtype in ("mira", "tomas", "odette", "dorin", "kestrel"):
            await self.hire(wtype)
        self.server.chest_in_sight["P01"] = "9,64,-9"
        broken = {f"humanai {t} ": "ERR some_internal_code id=7" for t in ("mira", "tomas", "odette", "dorin", "kestrel")}
        outages = ({"humanai worker ": "ERR odd_code"}, {"humanai ": "Unknown or incomplete command"})
        for refuse in ({}, broken, *outages):
            self.server.refuse = refuse
            for wtype in ("mira", "tomas", "odette", "dorin", "kestrel"):
                for line in self.LINES:
                    with self.subTest(worker=wtype, line=line, refuse=list(refuse)):
                        shown = await self.say(f"@{wtype} {line}")
                        self.assertTrue(shown, "every line gets an answer")
                        self.assertIsNone(RAW.search(shown), shown)

    async def test_events_and_stop_reasons_are_sentences(self) -> None:
        for reason in ("output_full", "no_cobble", "done", "obstacle:claimed:Bob", "obstacle:player_built", "chest_unloaded", "brand_new_code"):
            await self.event(f"DORIN_STOP_REASON dorin P01 {reason} @1,2,3")
        for reason in ("daily_cap", "no_stock", "villagers_out_of_stock", "no_paybox"):
            await self.event(f"ODETTE_STOP_REASON odette P01 {reason}")
        for ev in ("WORKER_LOW_PAY mira P01 remaining=2", "WORKER_PRODUCE_FULL tomas P01", "ODETTE_PAYBOX_FULL odette P01",
                   "ODETTE_TIER_UP P01 tier=5 fee=15 cap=0", "DORIN_TORCH_MISSING dorin P01", "DORIN_PICKAXE_RETURNED dorin P01",
                   "DORIN_ORE_EXPOSED dorin P01 minecraft:diamond_ore step=12", "WORKER_EXPIRED tomas-p01"):
            await self.event(ev)
        shown = self.server.said()
        self.assertEqual(shown.count("tellraw"), 19)
        for raw in ("_full", "obstacle", "claimed", "no_", "_code", "minecraft:diamond"):
            self.assertNotIn(raw, shown)

    async def test_missing_chest_and_error_are_told(self) -> None:
        before = len(self.server.log)
        await self.event("WORKER_STOP_REASON tomas P01 produce_missing @1,2,3")
        await self.event("WORKER_STOP_REASON mira P01 error")
        told = [c for c in self.server.log[before:] if "tellraw" in c]
        self.assertEqual(len(told), 2)
        self.assertIn("the harvest chest near 1, 2, 3", told[0])
        self.assertIn("Say 'continue'", told[1])
        self.assertNotIn("_missing", told[0])

    async def test_raw_text_from_the_language_model_is_replaced(self) -> None:
        await self.hire("dorin")
        before = len(self.server.log)
        with patch.object(self.brain, "decide", return_value=NpcDecision("DORIN id=dorin-p01 phase=IDLE", "neutral", "none", {}, 0, "")):
            await self.d._handle_chat("P01", "@dorin nice day")
        shown = "\n".join(c for c in self.server.log[before:] if "tellraw" in c)
        self.assertNotIn("id=", shown)
        self.assertIn("Dorin", shown)

    async def test_small_talk_reaches_the_language_model_with_facts(self) -> None:
        await self.hire("dorin")
        self.server.contracts["dorin-p01"].update(units=77)
        await self.say("@dorin what do you think of this mountain")
        call = self.brain.calls[-1]
        self.assertIn("77", call["user_context"])
        self.assertIn("Dorin", call["system_prompt"])


class TestCalledWorkers(WorkerCase):
    async def test_a_worker_the_owner_sends_for_is_told_to_stay(self) -> None:
        for wtype in ("odette", "mira", "tomas", "dorin"):
            await self.d._bring_worker("P01", {"id": f"{wtype}-p01", "type": wtype, "worker": wtype, "online": "false"})
            log = self.server.log
            called = log.index(f"humanai worker called {wtype}-p01")
            self.assertTrue(any(c.startswith("player ") and " spawn at " in c for c in log[called:]), wtype)
            log.clear()

    async def test_every_stop_reason_of_the_mod_has_words_of_its_own(self) -> None:
        src = pathlib.Path(__file__).resolve().parents[2] / "mods-src/mc1-human-ai/src/main/java"
        java = "\n".join(p.read_text(encoding="utf-8") for p in src.rglob("*.java") if "Builder" not in p.name)
        reasons = set(re.findall(r'(?:stopWithReason|reportReason|setPaused|pause|emitStopOnce)\([^;]*?"([a-z_0-9]+)"', java))
        body = java[java.index("String classifyNoTradeReason"):]
        reasons |= set(re.findall(r'return "([a-z_]+)"', body[:body.index("private double heroDiscount")]))
        self.assertGreater(len(reasons), 12)
        without = sorted(r for r in reasons if f"worker_why_{r}" not in self.d.messages.messages)
        self.assertEqual(without, [], "the owner would only hear 'something is in my way'")


class TestParsing(unittest.TestCase):
    def test_consent_and_orders(self) -> None:
        for yes in ("yes", "ok", "ừ", "vâng ạ", "yes please", "đồng ý thuê luôn", "đúng", "đúng rồi"):
            self.assertTrue(is_consent(yes), yes)
            self.assertFalse(is_refusal(yes), yes)
        for no in ("dừng", "dung", "không"):
            self.assertTrue(is_refusal(no), no)
        for no in ("ok?", "ok but how much", "được không", "not yet", "yes or no", "maybe"):
            self.assertFalse(is_consent(no), no)
        for order in ("hire Dorin", "thuê Dorin", "ta cần thuê Dorin", "please hire Dorin now"):
            self.assertTrue(is_hire_order(order, ("Dorin",)), order)
        for other in ("can I hire Dorin", "đừng thuê Dorin", "don't hire Dorin", "how do I hire Dorin", "thuê Dorin bao nhiêu", "hire Mira"):
            self.assertFalse(is_hire_order(other, ("Dorin",)), other)

    def test_sell_orders(self) -> None:
        for text, items, revoke, keep in (
            ("đừng bán lúa mì nữa", ("minecraft:wheat",), True, 0),
            ("bán lúa mì, chừa lại 2 stack", ("minecraft:wheat",), False, 128),
            ("bán thanh sắt", ("minecraft:iron_ingot",), False, 0),
            ("bán than", ("minecraft:coal",), False, 0),
            ("don't sell paper", ("minecraft:paper",), True, 0),
            ("sell carrots, keep 10", ("minecraft:carrot",), False, 10),
            ("bán đưa cái này", (), False, 0),
        ):
            o = parse_sell_order(text)
            self.assertEqual((o.items, o.revoke, o.reserve), (items, revoke, keep), text)

    def test_labels_and_chest_roles(self) -> None:
        self.assertEqual(parse_chest_label("rương này để gỗ và đá"), ["gỗ", "đá"])
        self.assertEqual(parse_chest_label("put redstone and ores in this chest"), ["redstone", "ores"])
        self.assertEqual(parse_chest_role("dùng rương này làm rương lương"), "pay")
        self.assertEqual(parse_chest_role("where is the pay chest?"), "")

    def test_everyday_sentences(self) -> None:
        for intent, lines in {
            "pause": ("stop digging", "please stop", "dừng đào", "đừng đào nữa", "dung dao nua", "stop working", "ngừng bán", "go home"),
            "stop": ("you're fired", "fire Dorin", "cancel the contract", "sa thải", "kết thúc hợp đồng"),
            "resume": ("keep digging", "đào tiếp", "get back to work", "làm việc lại đi", "đừng dừng lại"),
            "status": ("how much is left?", "còn bao nhiêu tiền", "how much did you earn?", "kiếm được bao nhiêu rồi"),
            "ask_price": ("how much do you cost?", "giá bao nhiêu", "how much for a map"),
            "mine_ores_on": ("take the ores", "mine all the ores", "lấy quặng đi"),
            "mine_ores_off": ("leave the ores alone", "don't take the ores", "đừng lấy quặng"),
            "feeding_on": ("feed the cows", "cho bò ăn", "cho gà ăn"),
            "feeding_off": ("don't feed the cows", "đừng cho gà ăn", "leave the animals alone"),
            "bonemeal_on": ("use bonemeal", "dùng bột xương"),
            "bonemeal_off": ("don't use bonemeal", "đừng dùng bột xương"),
            "daily_quest": ("give me a task", "có nhiệm vụ gì không"),
        }.items():
            for line in lines:
                self.assertEqual(detect_worker_chat_intent(line), intent, line)
        for line in ("đúng rồi", "dung roi", "don't stop", "why did you stop", "sao lại dừng", "stop at y 11", "leave 2 stacks of wheat"):
            self.assertFalse(is_stop_order(line), line)
            self.assertNotIn(detect_worker_chat_intent(line), {"pause", "stop"}, line)

    def test_tunnel_plans(self) -> None:
        parts = parse_tunnel_plan("đào cầu thang từ đây xuống Y -54, rồi hầm ngang 200 khối về hướng Bắc")
        self.assertEqual([(p.kind, p.length, p.target_y, p.direction) for p in parts],
                         [("stairs_down", 0, -54, ""), ("horizontal", 200, None, "north")])
        self.assertEqual(parse_tunnel_plan("đào hầm năm mươi khối")[0].direction, "")


if __name__ == "__main__":
    unittest.main()
