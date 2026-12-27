"""A4 tests: atomic take_item payments, partial refund, builder refund on error, recall drop-during-channel, cleanse no-charge."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestA4SafePayments(unittest.IsolatedAsyncioTestCase):
    async def test_take_item_partial_removal_refunds_and_blocks_trade(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 2}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                # Cedric copper_blocks costs 4 Emeralds, P01 only has 2 -> must remove 2, refund 2, NOT give copper!
                ok, _ = await director._execute_natural_trade("P01", "cedric", "copper_blocks")
                self.assertFalse(ok)
                self.assertEqual(inv["P01"]["minecraft:emerald"], 2)
                self.assertEqual(inv["P01"].get("minecraft:copper_block", 0), 0)
            finally:
                await mem.close()

    async def test_builder_start_error_refunds_all_emeralds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 50}}
            replies = default_rcon_replies(inventories=inv)
            replies["humanai builder start "] = "ERR too_many_ops"
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                ok, msg = await director._charge_and_start_builder("P01", 20, "humanai builder start Bram P01 flatten journeyman none north")
                self.assertFalse(ok)
                self.assertIn("refunded", msg)
                self.assertEqual(inv["P01"]["minecraft:emerald"] + 9 * inv["P01"].get("minecraft:emerald_block", 0), 50)

                # The largest blueprint costs more than an inventory of loose Emeralds: blocks count too
                replies["humanai builder start "] = "STARTED x ops=9"
                rcon.replies.update(replies)
                inv["P01"].update({"minecraft:emerald": 10, "minecraft:emerald_block": 440})
                ok, _ = await director._charge_and_start_builder("P01", 3960, "humanai builder start Bram P01 blueprint grandmaster x north")
                self.assertTrue(ok)
                self.assertEqual(inv["P01"]["minecraft:emerald"] + 9 * inv["P01"]["minecraft:emerald_block"], 10)
            finally:
                await mem.close()

    async def test_recall_item_dropped_during_channel_blocks_teleport(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 4, "minecraft:gold_ingot": 0}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                async def _drop_during_sleep(_sec: float) -> None:
                    inv["P01"]["minecraft:emerald"] = 0

                with patch("src.guardrails.asyncio.sleep", side_effect=_drop_during_sleep):
                    res = await director.guardrails.execute_god_tool("P01", "astral_recall", {})
                self.assertFalse(res.executed)
                self.assertFalse(any(c.startswith("humanai recall ") for c in rcon.log))
            finally:
                await mem.close()

    async def test_two_item_payment_refunds_first_when_second_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 12, "minecraft:golden_apple": 0}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                res = await director.guardrails.execute_god_tool("P01", "divine_offering", {"kind": "absolution"})
                self.assertFalse(res.executed)
                self.assertEqual(inv["P01"]["minecraft:emerald"], 12)
            finally:
                await mem.close()

    async def test_cleanse_curse_refunds_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 20}}
            replies = default_rcon_replies(inventories=inv)
            replies["humanai cleanse "] = "ERR no_curse"
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                ok, _ = await director._cleanse_curse("P01")
                self.assertFalse(ok)
                self.assertEqual(inv["P01"]["minecraft:emerald"], 20)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
