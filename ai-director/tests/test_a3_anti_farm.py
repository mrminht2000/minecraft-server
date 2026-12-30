"""A3 tests: anti-farm guards (OP-only spawn, Trial cooldown/conflict/cleanup, GUI <=1446B, quest loop & caps)."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from src.log_watcher import LogEvent
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestA3AntiFarm(unittest.IsolatedAsyncioTestCase):
    async def test_non_op_cannot_use_npc_spawn_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, rcon, _ = await make_director(Path(td), ops_users={"AdminOp"})
            try:
                await director._handle_chat("P01", "!npc spawn_traders")
                await director._handle_chat("P01", "!npc spawn_roaming malrec")
                spawns = [c for c in rcon.log if " spawn " in c or "summon minecraft:villager" in c]
                self.assertEqual(spawns, [])
                self.assertEqual(len(director.active_roaming), 0)
                self.assertEqual(len(director.active_roles), 0)
            finally:
                await mem.close()

    async def test_trial_repeats_pay_nothing_and_foes_are_not_taken_from_another_trial(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, rcon, _ = await make_director(Path(td))
            try:
                # Clear Tier 1 once -> its reward rests -> the 2nd and 3rd win pay nothing
                await director.start_ascension_trial("P01", requested_tier=1)
                self.assertEqual(len(director.active_trials), 1)
                act = director.active_roaming["kaelen"]
                director.active_roaming.pop("kaelen")
                await director._drop_roaming_loot(act, "P01")
                self.assertEqual(len(director.active_trials), 0)

                for _ in range(2):
                    await director.start_ascension_trial("P01", requested_tier=1)
                    self.assertEqual(len(director.active_trials), 1)
                    rcon.log.clear()
                    await director.handle_log_event(LogEvent("npc_killed", "P01", "Kaelen|FULL"))
                    self.assertEqual(len(director.active_trials), 0)
                    self.assertFalse([c for c in rcon.log if c.startswith(("give ", "xp add")) or "summon minecraft:item" in c])

                # Unlock Tier 2 & 3 for P01 & P02 and verify overlapping roster conflict is rejected
                await mem.record_ascension_clear("P01", 2)
                await mem.record_ascension_clear("P02", 2)
                await director.start_ascension_trial("P01", requested_tier=2, message="in waves")
                self.assertEqual(len(director.active_trials), 1)
                p01_tid = next(iter(director.active_trials))
                # P02 tries Tier 3 which shares vanguard & duskshot -> must be rejected without hijacking P01!
                await director.start_ascension_trial("P02", requested_tier=3, message="in waves")
                self.assertEqual(list(director.active_trials.keys()), [p01_tid])
                self.assertEqual(director.active_roaming["vanguard"].trial_id, p01_tid)
            finally:
                await mem.close()

    async def test_stale_trial_auto_closes_after_30s_empty_grace(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, _, _ = await make_director(Path(td))
            try:
                await director.start_ascension_trial("P01", requested_tier=1)
                self.assertEqual(len(director.active_trials), 1)
                # Simulate NPC disappearing unexpectedly
                director.active_roaming.pop("kaelen", None)
                t0 = time.time()
                await director._cleanup_stale_trials(t0)
                self.assertEqual(len(director.active_trials), 1)  # Within 30s grace
                await director._cleanup_stale_trials(t0 + 35.0)
                self.assertEqual(len(director.active_trials), 0)  # Auto-closed cleanly!
            finally:
                await mem.close()

    async def test_merchant_spawn_commands_stay_under_1446_bytes_and_no_quest_buy_loop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, rcon, _ = await make_director(Path(td))
            try:
                # 1. Verify NO merchant GUI spawn command exceeds MC vanilla 1446-byte RCON limit!
                for npc_id, cfg in director.role_cfgs.items():
                    if cfg.get("dimension", "minecraft:overworld") != "minecraft:overworld":
                        continue
                    rcon.log.clear()
                    await director.spawn_single_role_npc_near("P01", npc_id, permanent=False)
                    for cmd in rcon.log:
                        self.assertLessEqual(
                            len(cmd.encode("utf-8")),
                            1446,
                            f"RCON command for {npc_id} exceeded 1446B: {len(cmd.encode('utf-8'))}B",
                        )

                # 2. Verify NO deliver_item quest item is sold by ANY merchant!
                sold_items = {
                    t["sell_item"].split("[", 1)[0]
                    for cfg in director.role_cfgs.values()
                    for t in (cfg.get("trades", []) + cfg.get("vip_trades", []) + cfg.get("mythic_trades", []))
                }
                # Inspect Lyra, Cedric, Freya quest targets by offering across retries
                quest_targets = {
                    "minecraft:cobblestone",
                    "minecraft:clay_ball",
                    "minecraft:raw_copper",
                    "minecraft:wheat",
                    "minecraft:pumpkin",
                    "minecraft:apple",
                    "minecraft:redstone",
                    "minecraft:amethyst_shard",
                }
                self.assertEqual(quest_targets & sold_items, set())
            finally:
                await mem.close()

    async def test_trade_rep_cap_5_per_day_and_quest_3_per_day_and_decree_2_per_day(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 64, "minecraft:redstone": 64, "minecraft:amethyst_shard": 64}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                # Trade 8 times -> reputation capped at +5/day!
                for _ in range(8):
                    ok, _ = await director._execute_natural_trade("P01", "cedric", "scaffolding")
                    self.assertTrue(ok)
                self.assertEqual(await mem.get_reputation("P01"), 5)

                # Complete 3 quests for Lyra -> 4th blocked by daily limit 3!
                for idx in range(4):
                    await mem.create_quest("P01", "lyra", "Lyra", "deliver_item", "minecraft:amethyst_shard", 1, 5, f"q{idx}")
                    ok_q, _ = await director._try_complete_quest("P01", "lyra", "Lyra")
                    if idx < 3:
                        self.assertTrue(ok_q)
                    else:
                        self.assertFalse(ok_q)

                # Celestial Decree max 2/day
                for idx in range(3):
                    res = await director.guardrails.execute_god_tool("P01", "celestial_decree", {})
                    if idx < 2:
                        self.assertTrue(res.executed)
                        qs = await mem.get_active_quests("P01", npc_id="god_aetherion")
                        await mem.complete_quest(int(qs[0]["id"]))
                    else:
                        self.assertFalse(res.executed)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
