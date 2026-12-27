"""Real paid paths across ON, inventory conservation, uncertainty and recovery."""
import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

from src.rcon_client import RconError
from src.spawn_toggle import npc_generation
from tests.fakes import default_rcon_replies, make_director
from tests.test_spawn_toggle import SpawnServer


class PurchaseServer(SpawnServer):
    def __init__(self):
        super().__init__()
        self.lose_debit = False
        self.lose_refund = False
        self.block_ledger = False

    async def command(self, command):
        if self.block_ledger and ("storage mc1:ledger" in command):
            raise RconError("ledger unavailable")
        reply = await super().command(command)
        if self.lose_debit and "run clear P01" in command:
            self.lose_debit = False
            self.block_ledger = True
            raise RconError("debit reply lost")
        if self.lose_refund and "run give P01" in command:
            self.lose_refund = False
            self.block_ledger = True
            raise RconError("refund reply lost")
        return reply


class PurchaseCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bag = {"P01": {"minecraft:emerald": 40, "minecraft:golden_apple": 1, "minecraft:ender_pearl": 2}}
        self.server = PurchaseServer()
        self.server.replies = default_rcon_replies(inventories=self.bag)
        self.d, self.mem, _, _ = await make_director(Path(self.tmp.name), rcon=self.server)
        self.addAsyncCleanup(self.mem.close)
        await self.d._sync_spawn_mode()
        npc_generation.set(None)

    async def value(self, item="minecraft:emerald"):
        owed = sum(row["count"] for row in await self.mem.get_owed() if row["player"] == "P01" and row["item"] == item)
        if item == "minecraft:emerald":
            owed += 9 * (self.bag["P01"].get("minecraft:emerald_block", 0) + sum(row["count"] for row in await self.mem.get_owed() if row["player"] == "P01" and row["item"] == "minecraft:emerald_block"))
        return self.bag["P01"].get(item, 0) + owed

    async def across_on(self, operation, *, pending=False):
        taken, release = asyncio.Event(), asyncio.Event()
        original = self.d.guardrails.take_item
        first = True
        async def hold(*args):
            nonlocal first
            result = await original(*args)
            if first and result:
                first = False
                taken.set()
                await release.wait()
            return result
        self.d.guardrails.take_item = hold
        work = asyncio.create_task(operation())
        await asyncio.wait_for(taken.wait(), 2)
        toggle = asyncio.create_task(self.d._handle_chat("AdminOp", "!spawntoggle on"))
        try:
            await asyncio.wait_for(self.server.installed.wait(), 2)
            self.assertTrue(self.server.pending)
            self.assertFalse(work.done())
        finally:
            release.set()
        result = await asyncio.wait_for(asyncio.gather(work, toggle, return_exceptions=True), 5)
        self.assertEqual(self.server.pending, pending)
        self.assertFalse(await self.mem.get_purchase_claims())
        return result[0]


class PurchaseTests(PurchaseCase):
    async def test_real_cleanse_full_charge_across_on(self):
        result = await self.across_on(lambda: self.d._cleanse_curse("P01"))
        self.assertIsInstance(result, RconError)
        self.assertEqual(await self.value(), 40)
        self.assertFalse(any(c == "humanai cleanse P01" for c in self.server.log))

    async def test_real_trade_full_charge_across_on(self):
        await self.across_on(lambda: self.d._execute_natural_trade("P01", "cedric", "copper_blocks"))
        self.assertEqual(await self.value(), 40)
        self.assertEqual(self.bag["P01"].get("minecraft:copper_block", 0), 0)

    async def test_multi_item_absolution_refunds_first_debit(self):
        await self.across_on(lambda: self.d.guardrails.execute_god_tool("P01", "divine_offering", {"kind": "absolution"}))
        self.assertEqual(await self.value(), 40)
        self.assertEqual(await self.value("minecraft:golden_apple"), 1)
        self.assertEqual(await self.mem.get_reputation("P01", "valoria_guild"), 0)

    async def test_tether_refunds_pearls_when_second_payment_is_stale(self):
        import time
        self.d.guardrails.pending_tethers["p02"] = ("P01", time.time() + 30, "minecraft:overworld")
        await self.across_on(lambda: self.d.guardrails.complete_pending_tether("P02"))
        self.assertEqual(await self.value("minecraft:ender_pearl"), 2)
        self.assertEqual(await self.value(), 40)
        self.assertFalse(any(c == "tp P01 P02" for c in self.server.log))

    async def test_odette_credit_handoff_blocks_off_and_recovers_after_restart(self):
        self.bag["P01"]["minecraft:wheat"] = 20
        state = dict(qid="delivery-1", status="active", quest_type="deliver_item", target="minecraft:wheat", required_count=16)
        await self.d._save_odette_quest("P01", state)
        self.server.replies["humanai odette completequest "] = "ERR save_failed"
        await self.across_on(lambda: self.d._deliver_odette_goods("P01"), pending=True)
        self.assertEqual(self.bag["P01"]["minecraft:wheat"], 4)
        self.assertEqual((await self.mem.get_kv("odette_daily:p01"))["status"], "crediting")
        await self.d._handle_chat("AdminOp", "!spawntoggle off")
        self.assertTrue(self.server.on)
        self.assertTrue(self.server.pending)
        self.server.replies["humanai odette completequest "] = "QUEST_CREDITED qid=delivery-1"
        d2, mem2, _, _ = await make_director(Path(self.tmp.name), rcon=self.server)
        self.addAsyncCleanup(mem2.close)
        await d2._sync_spawn_mode()
        self.assertFalse(self.server.pending)
        self.assertEqual((await mem2.get_kv("odette_daily:p01"))["status"], "completed")
        self.assertEqual(self.bag["P01"]["minecraft:wheat"], 4)
        await d2._sync_spawn_mode()
        self.assertEqual(self.bag["P01"]["minecraft:wheat"], 4)
        self.assertFalse(any(" spawn at " in c for c in self.server.log))

    async def test_existing_quest_debit_ledger_blocks_ack_until_resolved(self):
        wheat = "minecraft:wheat"
        self.bag["P01"][wheat] = 20
        qid = await self.mem.create_quest("P01", "freya", "Freya", "deliver_item", wheat, 16, 6, "Bring wheat")
        self.server.lose_debit = True
        result = await self.d._try_complete_quest_detailed("P01", "freya", "Freya")
        self.assertFalse(result[0])
        self.assertEqual(self.bag["P01"][wheat], 4)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertTrue(self.server.pending)
        self.server.block_ledger = False
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertFalse(self.server.pending)
        self.assertEqual((await self.mem.get_quest(qid))["status"], "completed")
        self.assertEqual(await self.value(), 46)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertEqual(await self.value(), 46)

    async def test_unknown_debit_blocks_ack_and_off_then_recovers_once(self):
        self.server.lose_debit = True
        with self.assertRaises(RconError):
            await self.d._cleanse_curse("P01")
        self.assertEqual(self.bag["P01"]["minecraft:emerald"], 32)
        self.assertTrue(await self.mem.get_purchase_claims())
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertTrue(self.server.on)
        self.assertTrue(self.server.pending)
        await self.d._handle_chat("AdminOp", "!spawntoggle off")
        self.assertTrue(self.server.on)
        self.assertTrue(self.server.pending)
        self.server.block_ledger = False
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertFalse(self.server.pending)
        self.assertEqual(await self.value(), 40)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertEqual(await self.value(), 40)

    async def test_restart_recovers_claim_while_mode_off(self):
        self.server.lose_debit = True
        with self.assertRaises(RconError):
            await self.d._cleanse_curse("P01")
        # A fresh director/connection reads the same persisted SQLite journal.
        self.server.block_ledger = False
        d2, mem2, _, _ = await make_director(Path(self.tmp.name), rcon=self.server)
        self.addAsyncCleanup(mem2.close)
        await d2._sync_spawn_mode()
        self.assertFalse(await mem2.get_purchase_claims())
        self.assertEqual(await self.value(), 40)
        await d2._sync_spawn_mode()
        self.assertEqual(await self.value(), 40)

    async def test_refund_lost_reply_is_not_delivered_twice(self):
        await self.across_on(lambda: self.d._cleanse_curse("P01"))
        self.server.lose_refund = True
        await self.d._deliver_owed_items("P01")
        self.assertEqual(self.bag["P01"]["minecraft:emerald"], 40)
        self.assertTrue(await self.mem.get_owed())
        self.server.block_ledger = False
        await self.d._deliver_owed_items("P01")
        await self.d._deliver_owed_items("P01")
        self.assertFalse(await self.mem.get_owed())
        self.assertEqual(self.bag["P01"]["minecraft:emerald"], 40)

    async def test_companion_prepay_handoff_refunds_once_after_on(self):
        from tests.test_contract_ledger import _Case
        self.d.settings = replace(self.d.settings, companion_v2=True)
        act = _Case.companion(self.d, "sera", "P01", 0)
        await self.across_on(lambda: self.d._prepay_companion_turns("P01", act, 1))
        self.assertEqual(await self.value(), 40)
        self.assertFalse(await self.mem.get_kv("active_companions"))
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertEqual(await self.value(), 40)

    async def test_builder_inventory_handoff_refunds_once_after_on(self):
        self.d.settings = replace(self.d.settings, bram_contract_v2=True)
        self.server.replies["humanai worker charge "] = "ERR no_paybox"
        await self.across_on(lambda: self.d._charge_and_start_builder("P01", 16, "humanai builder start Bram P01 flatten journeyman none north"))
        owed = await self.mem.get_owed()
        wealth = self.bag["P01"].get("minecraft:emerald", 0) + 9 * self.bag["P01"].get("minecraft:emerald_block", 0)
        wealth += sum(row["count"] * (9 if row["item"] == "minecraft:emerald_block" else 1) for row in owed)
        self.assertEqual(wealth, 40)
        self.assertFalse(await self.mem.get_kv("bram_charges"))
        self.assertFalse(any(c.startswith("humanai builder start ") for c in self.server.log))

    async def test_normal_purchase_still_delivers_and_closes_journal(self):
        ok, _ = await self.d._execute_natural_trade("P01", "cedric", "copper_blocks")
        self.assertTrue(ok)
        self.assertEqual(self.bag["P01"]["minecraft:emerald"], 36)
        self.assertGreater(self.bag["P01"]["minecraft:copper_block"], 0)
        self.assertFalse(await self.mem.get_purchase_claims())
        self.assertFalse(await self.mem.get_owed())

    async def test_storage_failure_blocks_ack_until_atomic_transfer_recovers(self):
        original = self.mem.finish_purchase
        self.mem.finish_purchase = AsyncMock(side_effect=OSError("disk unavailable"))
        with self.assertRaises(OSError):
            await self.d._cleanse_curse("P01")
        self.assertTrue(await self.mem.get_purchase_claims())
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertTrue(self.server.pending)
        self.mem.finish_purchase = original
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertFalse(self.server.pending)
        self.assertEqual(await self.value(), 40)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertEqual(await self.value(), 40)

    async def test_cancel_after_debit_retains_compensation(self):
        taken = asyncio.Event()
        original = self.d.guardrails.take_item
        async def hold(*args):
            result = await original(*args)
            taken.set()
            await asyncio.Event().wait()
            return result
        self.d.guardrails.take_item = hold
        work = asyncio.create_task(self.d._cleanse_curse("P01"))
        await asyncio.wait_for(taken.wait(), 2)
        work.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await work
        self.assertEqual(await self.value(), 40)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertFalse(self.server.pending)
        self.assertEqual(await self.value(), 40)

    async def test_service_transport_exception_retains_refund(self):
        self.server.replies["humanai cleanse "] = lambda _: (_ for _ in ()).throw(RconError("service disconnected"))
        with self.assertRaises(RconError):
            await self.d._cleanse_curse("P01")
        self.assertEqual(await self.value(), 40)
        self.assertFalse(await self.mem.get_purchase_claims())

    async def test_companion_block_change_refund_is_exact(self):
        self.d.settings = replace(self.d.settings, companion_v2=True)
        self.bag["P01"] = {"minecraft:emerald": 0, "minecraft:emerald_block": 3}
        self.d._spawn_adaptive_fake_player = AsyncMock(side_effect=RconError("fenced"))
        ok, _ = await self.d._hire_companion("P01", "sera")
        self.assertFalse(ok)
        self.d._spawn_adaptive_fake_player.assert_awaited_once()
        owed = await self.mem.get_owed()
        total = self.bag["P01"].get("minecraft:emerald", 0) + 9 * self.bag["P01"].get("minecraft:emerald_block", 0)
        total += sum(row["count"] * (9 if row["item"] == "minecraft:emerald_block" else 1) for row in owed)
        self.assertEqual(total, 27)
        self.assertFalse(await self.mem.get_purchase_claims())


if __name__ == "__main__":
    unittest.main()
