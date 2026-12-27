"""Real asyncio cancellation at SQLite ownership-transfer boundaries (R2)."""
import asyncio
import unittest
from dataclasses import replace

from tests import test_purchase_ledger as purchases


class HandoffTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = purchases.PurchaseTests.asyncSetUp
    value = purchases.PurchaseTests.value

    def cancel_at_commit(self, accepts, *, after=True):
        original_finish = self.mem.finish_purchase
        original_execute = self.mem._db._execute
        state = {"inject": False, "fired": False}

        async def execute(fn, *args, **kwargs):
            if state["inject"] and not state["fired"] and getattr(fn, "__name__", "") == "commit":
                state["fired"] = True
                loop, task = asyncio.get_running_loop(), asyncio.current_task()
                if not after:
                    # Real cancellation before COMMIT is queued: SQL changes must roll back.
                    task.cancel()
                    await asyncio.sleep(0)
                def committed_then_cancel():
                    result = fn(*args, **kwargs)  # actual SQLite worker-thread COMMIT
                    loop.call_soon_threadsafe(task.cancel)
                    return result
                return await original_execute(committed_then_cancel)
            return await original_execute(fn, *args, **kwargs)

        async def finish(*args, **kwargs):
            state["inject"] = accepts(kwargs.get("kv") or {})
            try:
                return await original_finish(*args, **kwargs)
            finally:
                state["inject"] = False

        self.mem._db._execute, self.mem.finish_purchase = execute, finish
        self.addCleanup(setattr, self.mem._db, "_execute", original_execute)
        self.addCleanup(setattr, self.mem, "finish_purchase", original_finish)
        return state

    def companion(self):
        from tests.test_contract_ledger import _Case
        self.d.settings = replace(self.d.settings, companion_v2=True)
        return _Case.companion(self.d, "sera", "P01", 0)

    async def prepay_cancel(self, *, after):
        act = self.companion()
        state = self.cancel_at_commit(lambda kv: bool(kv.get("active_companions")), after=after)
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.create_task(self.d._prepay_companion_turns("P01", act, 1))
        self.assertTrue(state["fired"])
        saved = await self.mem.get_kv("active_companions") or {}
        self.assertEqual(act.companion_prepaid_emeralds, 16 if after else 0)
        self.assertEqual(saved.get("sera", {}).get("prepaid_emeralds", 0), 16 if after else 0)
        self.assertFalse(await self.mem.get_purchase_claims())
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertFalse(self.server.pending)
        self.assertEqual(await self.value(), 40)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        await self.d._deliver_owed_items("P01")
        self.assertEqual(await self.value(), 40)
        self.assertFalse(await self.mem.get_kv("active_companions"))

    async def test_actual_post_commit_cancellation_preserves_companion_credit(self):
        await self.prepay_cancel(after=True)

    async def test_actual_pre_commit_cancellation_rolls_back_and_compensates(self):
        await self.prepay_cancel(after=False)

    async def test_repeated_parent_cancellation_cannot_detach_write_from_on_drain(self):
        act = self.companion()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.mem.finish_purchase
        async def held(*args, **kwargs):
            if (kwargs.get("kv") or {}).get("active_companions"):
                entered.set()
                await release.wait()
            return await original(*args, **kwargs)
        self.mem.finish_purchase = held
        work = asyncio.create_task(self.d._prepay_companion_turns("P01", act, 1))
        await asyncio.wait_for(entered.wait(), 2)
        work.cancel()
        toggle = asyncio.create_task(self.d._handle_chat("AdminOp", "!spawntoggle on"))
        await asyncio.wait_for(self.server.installed.wait(), 2)
        work.cancel()
        await asyncio.sleep(0)
        self.assertFalse(work.done())
        self.assertFalse(toggle.done())
        self.assertTrue(self.server.pending)
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await work
        await asyncio.wait_for(toggle, 3)
        self.assertFalse(self.server.pending)
        self.assertEqual(await self.value(), 40)
        self.assertFalse(self.d._purchase_keys)
        self.assertFalse(await self.mem.get_purchase_claims())

    async def test_actual_post_commit_bram_inventory_handoff_preserves_owner(self):
        self.d.settings = replace(self.d.settings, bram_contract_v2=True)
        self.server.replies["humanai worker charge "] = "ERR no_paybox"
        state = self.cancel_at_commit(lambda kv: any(not e["paybox"] for e in kv.get("bram_charges", {}).values()))
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.create_task(self.d._charge_and_start_builder("P01", 16, "humanai builder start Bram P01 flatten journeyman none north"))
        self.assertTrue(state["fired"])
        self.assertTrue(all(not e["paybox"] for e in self.d._builder_charges.values()))
        self.assertTrue(all(not e["paybox"] for e in (await self.mem.get_kv("bram_charges")).values()))
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertFalse(self.server.pending)
        self.assertEqual(await self.value(), 40)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertEqual(await self.value(), 40)
        self.assertFalse(await self.mem.get_kv("bram_charges"))

    async def test_actual_post_commit_odette_handoff_preserves_crediting_state(self):
        self.bag["P01"]["minecraft:wheat"] = 20
        await self.d._save_odette_quest("P01", dict(qid="handoff-1", status="active", quest_type="deliver_item", target="minecraft:wheat", required_count=16))
        self.server.replies["humanai odette completequest "] = "QUEST_CREDITED qid=handoff-1"
        state = self.cancel_at_commit(lambda kv: "odette_daily:p01" in kv)
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.create_task(self.d._deliver_odette_goods("P01", "en"))
        self.assertTrue(state["fired"])
        self.assertEqual(self.d._odette_daily_state["p01"]["status"], "crediting")
        self.assertEqual((await self.mem.get_kv("odette_daily:p01"))["status"], "crediting")
        self.assertEqual(self.bag["P01"]["minecraft:wheat"], 4)
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertFalse(self.server.pending)
        self.assertEqual((await self.mem.get_kv("odette_daily:p01"))["status"], "completed")
        await self.d._handle_chat("AdminOp", "!spawntoggle on")
        self.assertEqual(self.bag["P01"]["minecraft:wheat"], 4)
        self.assertFalse(await self.mem.get_purchase_claims())


if __name__ == "__main__":
    unittest.main()
