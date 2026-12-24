"""Phase K balance tests: K1 (D7 Mythic advancements)."""

from __future__ import annotations

import pathlib
import tempfile
import unittest

import yaml

from src.rcon_client import RconError
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestK1MythicAdvancements(unittest.IsolatedAsyncioTestCase):
    def test_yaml_sets_exact_advancements_on_only_three_mythic_trades(self) -> None:
        roles_path = pathlib.Path(__file__).resolve().parents[1] / "personas" / "special_roles.yaml"
        data = yaml.safe_load(roles_path.read_text(encoding="utf-8"))
        found: dict[str, str] = {}
        total_mythics = 0
        for role in data["npcs"]:
            for m in role.get("mythic_trades") or []:
                total_mythics += 1
                if "requires_advancement" in m:
                    found[m["id"]] = m["requires_advancement"]
        self.assertEqual(total_mythics, 10)
        self.assertEqual(
            found,
            {
                "mythic_nether_star": "minecraft:nether/summon_wither",
                "mythic_elytra": "minecraft:end/elytra",
                "mythic_heavy_core": "minecraft:adventure/minecraft_trials_edition",
            },
        )

    async def test_unqualified_player_blocked_on_normal_and_special_deal_stock_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {
                "P01": {"minecraft:emerald": 64},
                "P02": {"minecraft:emerald": 64},
            }
            replies = default_rcon_replies(inventories=inv)

            def _adv(cmd: str) -> str:
                if "name=P02," in cmd and "minecraft:nether/summon_wither=true" in cmd:
                    return "Test passed"
                return "Test failed"

            replies["execute if entity "] = _adv
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                await mem.adjust_reputation("P01", 45)
                await mem.adjust_reputation("P02", 45)
                today = director._today_key()
                await mem.set_kv(
                    f"daily_mythic:cedric:{today}",
                    {"trade_id": "mythic_nether_star", "available": True, "sold": False, "sold_to": ""},
                )
                # Pre-seed an active Special Deal on mythic_nether_star for P01
                deal_key = f"special_deal:cedric:p01:{today}"
                await mem.set_kv(
                    deal_key,
                    {
                        "active": True,
                        "used": False,
                        "trade_id": "mythic_nether_star",
                        "discount_pct": 15,
                        "orig_cost": 64,
                        "deal_cost": 54,
                        "buy_item": "minecraft:emerald",
                        "sell_item": "minecraft:nether_star",
                        "sell_count": 1,
                        "label": "[SPECIAL DEAL -15%] Nether Star (54 Emeralds)",
                    },
                )

                # Prompt/offer check for P01 must withhold offer and give in-character hint without leaking IDs
                offer_p1, note_p1 = await director._get_daily_mythic_offer("cedric", "P01", 45, 0)
                self.assertIsNone(offer_p1)
                self.assertIn("Wither", note_p1)
                self.assertNotIn("advancement", note_p1.lower())
                self.assertNotIn("minecraft:", note_p1.lower())

                # Purchase attempt by P01 (even with Special Deal active!) refused, 0 Emeralds lost, deal unused
                ok_p1, msg_p1 = await director._execute_natural_trade("P01", "cedric", "mythic_nether_star")
                self.assertFalse(ok_p1)
                self.assertIn("Wither", msg_p1)
                self.assertNotIn("advancement", msg_p1.lower())
                self.assertNotIn("minecraft:", msg_p1.lower())
                self.assertEqual(inv["P01"]["minecraft:emerald"], 64)
                deal_after = await mem.get_kv(deal_key)
                self.assertFalse(deal_after["used"])
                stock_after_p1 = await mem.get_kv(f"daily_mythic:cedric:{today}")
                self.assertFalse(stock_after_p1["sold"])

                # P02 WITH the advancement can still claim today's stock!
                ok_p2, msg_p2 = await director._execute_natural_trade("P02", "cedric", "mythic_nether_star")
                self.assertTrue(ok_p2, msg_p2)
                self.assertEqual(inv["P02"]["minecraft:emerald"], 0)
                self.assertEqual(inv["P02"]["minecraft:nether_star"], 1)
                stock_after_p2 = await mem.get_kv(f"daily_mythic:cedric:{today}")
                self.assertTrue(stock_after_p2["sold"])
                self.assertEqual(stock_after_p2["sold_to"], "P02")
            finally:
                await mem.close()

    async def test_weird_or_error_rcon_reply_denies_mythic_purchase(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 64}}
            replies = default_rcon_replies(inventories=inv)
            mode = {"val": "weird"}

            def _adv(_cmd: str) -> str:
                if mode["val"] == "weird":
                    return "Unknown or incomplete command"
                if mode["val"] == "empty":
                    return ""
                raise RconError("timeout")

            replies["execute if entity "] = _adv
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                await mem.adjust_reputation("P01", 50)
                today = director._today_key()
                await mem.set_kv(
                    f"daily_mythic:xylar:{today}",
                    {"trade_id": "mythic_elytra", "available": True, "sold": False, "sold_to": ""},
                )
                for m in ("weird", "empty", "error"):
                    mode["val"] = m
                    ok, _ = await director._execute_natural_trade("P01", "xylar", "mythic_elytra")
                    self.assertFalse(ok, f"Expected denial for RCON mode={m}")
                    self.assertEqual(inv["P01"]["minecraft:emerald"], 64)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
