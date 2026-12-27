"""Switching all NPCs off (`!spawntoggle on`) while letters, building jobs, residents and hires are under way."""
from __future__ import annotations

import time
import unittest
from dataclasses import replace
from pathlib import Path

from src.spawn_toggle import npc_generation
from tests.fakes import make_director
from tests.test_contract_ledger import _Case
from tests.test_purchase_ledger import PurchaseCase

OW = "minecraft:overworld"


class SwitchTests(PurchaseCase):
    async def on(self, times: int = 1) -> None:
        for _ in range(times):
            await self.d._handle_chat("AdminOp", "!spawntoggle on")

    async def letter(self) -> str:
        self.d.online_players.add("P01")
        self.d.player_positions["P01"] = (0.5, 70.0, 0.5, OW)
        return await self.d._send_letter("P01", "cedric")

    async def test_letter_on_its_way_is_paid_back_once(self) -> None:
        self.assertIn("flies to", await self.letter())
        self.assertEqual((await self.value(), len(await self.mem.get_kv("guild_letters"))), (37, 1))
        await self.on(2)
        self.assertFalse(self.server.pending)
        self.assertEqual((await self.value(), await self.mem.get_kv("guild_letters"), self.d._letters), (40, {}, {}))

    async def test_letter_paid_in_the_moment_of_the_switch(self) -> None:
        await self.across_on(self.letter)
        self.assertEqual((await self.value(), self.d._letters), (40, {}))

    async def test_residents_do_not_come_back_by_themselves(self) -> None:
        self.d._residents = {"cedric": {"bed": [1, 70, 1], "home": [1.0, 70.0, 1.0], "bedless": 0}}
        await self.mem.set_kv("guild_residents", self.d._residents)
        await self.on()
        await self.d._handle_chat("AdminOp", "!spawntoggle off")
        self.assertEqual((self.d._residents, await self.mem.get_kv("guild_residents")), ({}, {}))

    async def test_fee_of_a_building_job_cut_short_comes_back_once(self) -> None:
        for v2, key in ((False, "active_builders"), (True, "bram_v2_contracts")):
            for restarted in (False, True):
                with self.subTest(v2=v2, restarted=restarted):
                    self.d.settings = replace(self.d.settings, bram_contract_v2=v2)
                    before = await self.value()
                    contracts = {"p01": {"owner": "P01", "mc_name": "Bram", "expires_at": time.time() + 900, "job_fee": 7}}
                    await self.mem.set_kv(key, contracts)
                    if restarted:  # switched off by the server while no director was running
                        self.server.on, self.server.pending = True, True
                        self.server.epoch += 1
                        d2, mem2, _, _ = await make_director(Path(self.tmp.name), rcon=self.server)
                        self.addAsyncCleanup(mem2.close)
                        d2.settings = self.d.settings
                        await d2._sync_spawn_mode()
                        await d2._sync_spawn_mode()
                    else:
                        self.d.active_builders = contracts
                        await self.on(2)
                    self.assertFalse(self.server.pending)
                    self.assertEqual(await self.value() - before, 7)
                    await self.d._handle_chat("AdminOp", "!spawntoggle off")
                    npc_generation.set(None)

    async def test_cancel_whose_answer_got_lost_blocks_the_switch_until_it_is_settled(self) -> None:
        self.d.settings = replace(self.d.settings, bram_contract_v2=False)
        token = self.mem.new_token()
        self.server.storage[f"mc1:ledger {token}"] = 1 + 5000  # half was built
        self.d.active_builders = {"p01": {"owner": "P01", "mc_name": "Bram", "expires_at": 9e12, "job_fee": 8, "cancel": token}}
        await self.d._persist_active_builders()
        self.server.block_ledger = True
        await self.on()
        self.assertTrue(self.server.pending)
        self.server.block_ledger = False
        await self.on(2)
        self.assertFalse(self.server.pending)
        self.assertEqual(await self.value(), 44, "the unbuilt half, not the whole fee")

    async def test_new_hire_pays_and_the_rest_of_the_old_contract_returns(self) -> None:
        self.d.settings = replace(self.d.settings, companion_v2=True)
        self.d.online_players.add("P01")
        self.d.paused_companions = {"p01": {
            "npc_id": "finn", "owner": "P01", "remaining_sec": 0.0, "unit_cost": 16, "prepaid_emeralds": 5, "tier": "veteran",
        }}

        async def comes(**_kw: object):
            return _Case.companion(self.d, "sera", "P01", 0)

        self.d._spawn_adaptive_fake_player = comes  # type: ignore[method-assign]
        ok, line = await self.d._hire_companion("P01", "sera", tier="recruit")
        self.assertTrue(ok, line)
        self.assertEqual(await self.value(), 40 - self.d.active_roaming["sera"].companion_unit_cost + 5)
        self.assertEqual(self.d.paused_companions, {})

    async def test_paid_time_of_a_sleeping_contract_survives_and_returns(self) -> None:
        self.d.paused_companions = {"p01": {
            "npc_id": "sera", "owner": "P01", "remaining_sec": 0.0, "unit_cost": 8, "prepaid_emeralds": 0, "tier": "recruit",
        }}
        ok, _ = await self.d._prepay_companion_turns("P01", None, 2)
        self.assertTrue(ok)
        self.assertEqual((await self.mem.get_kv("paused_companions"))["p01"]["prepaid_emeralds"], 16)
        await self.on(2)
        self.assertEqual(await self.value(), 40)


if __name__ == "__main__":
    unittest.main()
