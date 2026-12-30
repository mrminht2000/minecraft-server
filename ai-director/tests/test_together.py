"""One switch: hired NPCs serve everybody who plays here, or each player has his own."""

from __future__ import annotations

import tempfile
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from src.llm_brain import NpcDecision
from src.pvp_ranks import kill_verdicts
from tests.fakes import FakeRcon, default_rcon_replies, make_director
from tests.test_companion_growth import _Case
from tests.test_worker_desk import WorkerCase

MSG_HIRER = "Only P01, who hired me"


class TestSharingDefault(unittest.TestCase):
    def test_unset_environment_keeps_production_shared_default(self) -> None:
        # Settings reads environment at import time: use a clean child, never alter suite globals.
        env = dict(os.environ)
        env.pop("MC1_PLAY_TOGETHER", None)
        result = subprocess.run(
            [sys.executable, "-c",
             "from src.config import Settings; "
             "assert Settings().play_together is True; "
             "assert Settings(play_together=False).play_together is False; "
             "assert Settings(play_together=True).play_together is True"],
            env=env, capture_output=True, text=True, check=False, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class SharedCase(WorkerCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.mem.close()
        self.d, self.mem = await self.boot({"play_together": True, "bram_contract_v2": True})
        await self.d._sync_worker_config_to_java()


class TestSwitch(WorkerCase):
    async def test_apart_a_friend_is_told_to_hire_his_own(self) -> None:
        await self.d._sync_worker_config_to_java()
        self.assertFalse(self.server.together)
        await self.hire("dorin")
        await self.say("@dorin pause", player="P02")
        self.assertEqual(self.server.contracts["dorin-p01"]["paused"], "false")

    async def test_only_an_operator_turns_it_and_it_outlasts_a_restart(self) -> None:
        self.assertIn("is OFF", await self.say("!npc together"))
        self.assertIn("Only an operator", await self.say("!npc together on"))
        self.assertFalse(self.d.together)
        self.assertIn("is ON", await self.say("!npc together on", player="AdminOp"))
        self.assertTrue(self.d.together and self.server.together)
        await self.mem.close()
        self.d, self.mem = await self.boot({"play_together": False})
        await self.d._load_together()
        self.assertTrue(self.d.together)

    async def test_nothing_changes_when_the_server_does_not_confirm(self) -> None:
        self.server.refuse["humanai together"] = "Unknown or incomplete command, see below for error"
        self.assertIn("Nothing changed", await self.say("!npc together on", player="AdminOp"))
        self.assertFalse(self.d.together)
        self.assertIsNone(await self.mem.get_kv("play_together"))


class TestSharedWorkers(SharedCase):
    async def test_a_friend_gives_orders_and_shows_chests(self) -> None:
        await self.hire("dorin")
        self.equip("dorin")
        await self.say("@dorin pause", player="P02")
        self.assertEqual(self.server.contracts["dorin-p01"]["paused"], "true")
        self.server.chest_in_sight["P02"] = "30,64,3"
        await self.say("@dorin this is the pay chest", player="P02")
        self.assertEqual(self.server.contracts["dorin-p01"]["chests"]["pay"], "30,64,3")
        self.assertEqual(list(self.server.contracts), ["dorin-p01"])

    async def test_his_question_is_answered_by_the_one_he_asked(self) -> None:
        await self.hire("dorin")
        await self.say("@dorin status", player="P02")  # asks him for the pay chest
        self.assertEqual(self.d._asker("P02", "this one", alone=False), "dorin")
        self.assertEqual(self.d._asker("P01", "this one", alone=False), "")

    async def test_hiring_what_is_there_already_makes_no_second_contract(self) -> None:
        await self.hire("dorin")
        await self.hire("dorin", player="P02")
        self.assertEqual(list(self.server.contracts), ["dorin-p01"])

    async def test_his_own_contract_goes_first(self) -> None:
        await self.hire("dorin")
        self.server._worker(["create", "dorin", "brokk", "P02"], "")
        await self.say("@dorin pause", player="P02")
        self.assertEqual([c["paused"] for c in self.server.contracts.values()], ["false", "true"])

    async def test_only_the_hirer_or_an_operator_ends_it(self) -> None:
        await self.hire("dorin")
        self.assertIn(MSG_HIRER, await self.say("@dorin you're fired", player="P02"))
        await self.say("@dorin yes", player="P02")
        self.assertIn("dorin-p01", self.server.contracts)
        self.server.players.append("AdminOp")
        await self.say("@dorin you're fired", player="AdminOp")
        await self.say("@dorin yes", player="AdminOp")
        self.assertEqual(self.server.contracts, {})

    async def test_dorin_goes_caving_with_the_friend_who_asked(self) -> None:
        await self.hire("dorin")
        self.server.contracts["dorin-p01"]["funds"] = 20
        await self.say("@dorin come caving with me", player="P02")
        await self.say("@dorin yes", player="P02")
        self.assertEqual(self.server.contracts["dorin-p01"]["cavewith"], "P02")
        self.assertIn("caving with P02", await self.say("@dorin follow me"))

    async def test_news_for_the_employer_else_for_those_who_are_there(self) -> None:
        await self.hire("tomas")
        self.equip("tomas")
        self.server.log.clear()
        await self.event("WORKER_STOP_REASON tomas P01 produce_full")
        self.assertIn("tellraw P01", self.server.said())
        self.assertNotIn("tellraw P02", self.server.said())
        self.d.online_players = {"P02"}
        self.server.log.clear()
        await self.event("WORKER_STOP_REASON tomas P01 produce_full")
        self.assertIn("tellraw P02", self.server.said())

    async def test_the_summary_waits_for_the_employer(self) -> None:
        await self.hire("dorin")
        self.server.contracts["dorin-p01"]["units"] = 50
        await self.d._deliver_worker_join_notices("P02")
        self.assertIsNone(await self.mem.get_kv("worker_seen:dorin-p01"))


class TestSharedBram(SharedCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.d._hire_builder("P01", "journeyman")
        self.job = ""
        self.server.replies["humanai builder status Bram"] = lambda _c: "WORKING Blueprint:cottage 1/9 (11%)" if self.job else "IDLE"
        self.server.replies["humanai builder audit Bram"] = lambda _c: f"AUDIT owner={self.job}"
        self.server.replies["humanai worker charge "] = "PAID"
        self.server.replies["humanai builder start "] = "STARTED x"
        self.server.refuse["humanai worker charge"] = "PAID fee=20 credit=0"

    async def start(self, player: str, fee: int = 20) -> tuple[bool, str]:
        self.job = player
        return await self.d._charge_and_start_builder(player, fee, f"humanai builder start Bram {player} flatten journeyman none north")

    async def test_a_friend_is_served_and_the_one_pay_chest_pays(self) -> None:
        self.assertEqual(self.d._bram_boss("P02"), "p01")
        self.assertTrue((await self.start("P02"))[0])
        self.assertTrue([c for c in self.server.log if "worker charge bram-p01 20" in c])
        info = self.d.active_builders["p01"]
        self.assertEqual((info["job_fee"], info["job_by"], info.get("job_payer")), (20, "p02", None))
        await self.event("BUILDER_DONE Bram owner=P02 mode=BLUEPRINT ops=9")
        self.assertNotIn("job_by", self.d.active_builders["p01"])

    async def test_the_fee_of_a_job_goes_back_to_who_paid(self) -> None:
        self.server.refuse["humanai worker charge"] = "ERR insufficient_funds"
        await self.start("P02")
        self.assertEqual(self.d.active_builders["p01"]["job_payer"], "P02")
        self.server.replies["humanai builder cancel Bram"] = "CANCELLED"
        refunds = AsyncMock()
        self.d._refund_emeralds_with_blocks = refunds  # type: ignore[method-assign]
        self.d._run_once = AsyncMock(return_value=(1 + 5000, ""))  # type: ignore[method-assign]
        await self.say("@bram cancel the job", player="P01", tool="cancel_job")
        await self.say("@bram yes", player="P01")
        self.assertEqual(refunds.await_args.args[:2], ("P02", 10))
        self.assertNotIn("job_fee", self.d.active_builders["p01"])

    async def test_one_job_at_a_time_also_when_it_rests(self) -> None:
        await self.start("P02")
        self.d.online_players.discard("P02")
        self.server.replies["humanai builder status Bram"] = "WORKING Blueprint:cottage 1/9 (11%) PAUSED:material"
        self.server.log.clear()
        await self.say("@bram build cottage here", tool="start_blueprint", blueprint="cottage")
        self.assertFalse(self.server.ran("humanai builder start"))
        self.assertEqual(self.d.active_builders["p01"]["job_by"], "p02")

    async def test_only_the_hirer_dismisses_him(self) -> None:
        self.assertIn(MSG_HIRER, await self.say("@bram you are dismissed", player="P02", tool="dismiss_builder"))
        self.assertIn("p01", self.d.active_builders)

    async def test_apart_a_friend_has_no_bram(self) -> None:
        self.d.together = False
        self.assertEqual(self.d._bram_boss("P02"), "")
        self.assertIn("p01", self.d.active_builders)


class TestSharedCompanion(_Case):
    async def test_a_friend_asks_and_orders_but_does_not_dismiss(self) -> None:
        rc = self.rcon(["P01", "P02"])
        d = self.director(rc, ("P01", "P02"), companion_v2=True, play_together=True)
        act = self.companion(d, "sera", "P01", 48, left=600.0)
        d.brain.decide = AsyncMock(return_value=NpcDecision("Aye.", "friendly", "companion_guard", {}, 0, ""))  # type: ignore[method-assign]
        await d._handle_chat("P02", "@sera status")
        self.assertTrue(any(c.startswith("tellraw P02") and "Emeralds paid ahead" in c for c in rc.log))
        await d._talk_to_roaming_npc("P02", act, "guard this place")
        self.assertIn("humanai companion Sera P01 guard", rc.log, "she stays with him who pays her")
        for text in ("@sera dismiss", "@sera end the contract"):
            rc.log.clear()
            self.assertTrue(await d._order_distant_companion("P02", act, text))
            self.assertTrue(any("Only P01" in c for c in rc.log), text)
        self.assertIn("sera", d.active_roaming)


    async def test_his_own_waiting_contract_goes_before_a_friends(self) -> None:
        for waiting in ("sera", "finn"):
            with self.subTest(waiting=waiting):
                rc = self.rcon(["P01", "P02"])
                d = self.director(rc, ("P01", "P02"), companion_v2=True, play_together=True)
                act = self.companion(d, "sera", "P01", 48, left=600.0)
                d.paused_companions["p02"] = {
                    "npc_id": waiting, "owner": "P02", "remaining_sec": 900.0, "tier": "veteran", "gear_tier": 2, "unit_cost": 16, "prepaid_emeralds": 32, "stance": "follow",
                }
                await d._handle_chat("P02", f"@{waiting} về nhà đi")
                said = " ".join(c for c in rc.log if c.startswith("tellraw P02"))
                self.assertIn("leave for good", said)
                self.assertNotIn("Only P01", said)
                self.inv["P02"] = {"minecraft:emerald": 64}
                await d._handle_chat("P02", f"@{waiting} extend 1 turn")
                self.assertEqual(act.companion_prepaid_emeralds, 48, "nothing is paid into the friend's contract")
                await d._handle_chat("P02", f"@{waiting} dismiss")
                await d._handle_chat("P02", f"@{waiting} yes")
                self.assertNotIn("p02", d.paused_companions)
                self.assertIn("sera", d.active_roaming)


class TestSharedSpoilsAndSight(unittest.IsolatedAsyncioTestCase):
    def test_a_real_part_in_the_kill_gives_full_spoils_and_rank_stays_fair(self) -> None:
        shares = {"total": 100.0, "last": "Ann", "own": {"Ann": 78.0, "Bob": 15.0, "Cat": 7.0}, "ally": {}}
        apart, shared = kill_verdicts(shares, "Ann", "FULL"), kill_verdicts(shares, "Ann", "FULL", together=True)
        self.assertEqual([v[1] for v in apart], ["full", "half", "little"])
        self.assertEqual([v[1] for v in shared], ["full", "full", "little"])
        self.assertEqual([v[2] for v in apart], [v[2] for v in shared])

    async def test_the_seraph_shows_where_a_friend_is(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pos = {"P01": (10.0, 70.0, 10.0), "P02": (347.0, 64.0, -219.0)}
            rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"], positions=pos))
            d, mem, _, _ = await make_director(Path(td), rcon=rcon, settings_overrides={"play_together": True})
            text, snap = await d._build_live_world_snapshot("P01", include_god_cds=True)
            self.assertIn("X=347", text)
            res = await d.guardrails.execute_god_tool("P01", "guide_trail", {"target": "P02"}, live_world=snap)
            self.assertIn("X=347", res.note)
            await mem.close()


if __name__ == "__main__":
    unittest.main()
