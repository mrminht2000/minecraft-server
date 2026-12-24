"""A9 tests: real Dynamic Elo win rate & clamp, get_kv default & timer reload, 24h Nemesis cap, gear-gated tier, real max_hp."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.combat_harness import PlayerGearProfile, build_adaptive_loadout
from src.memory_store import MemoryStore
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestA9DifficultyAndNemesis(unittest.IsolatedAsyncioTestCase):
    async def test_recent_results_and_elo_multiplier_clamped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, _, _ = await make_director(Path(td))
            try:
                for _ in range(12):
                    await mem.record_match_history("riven", "P01", won=False, fitness=0.2, report={}, policy={})
                wr, cnt = await director._get_player_duel_stats("P01")
                self.assertEqual(cnt, 12)
                self.assertAlmostEqual(wr or 0.0, 1.0)
                _, _, stats = build_adaptive_loadout(
                    director.roaming_cfgs["riven"],
                    PlayerGearProfile(3, False, False, False, False, False, False, 0, 0),
                    {},
                    world_difficulty="hard",
                    player_win_rate=wr,
                )
                self.assertAlmostEqual(stats["elo_mult"], 1.16)
            finally:
                await mem.close()

    async def test_nemesis_rank_capped_once_per_24h(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mem = MemoryStore(Path(td) / "mem.db")
            await mem.init()
            try:
                r1 = await mem.promote_nemesis("riven", "P01")
                r2 = await mem.promote_nemesis("riven", "P01")
                r3 = await mem.promote_nemesis("riven", "P01")
                self.assertEqual(r1["rank"], 1)
                self.assertEqual(r2["rank"], 1)
                self.assertEqual(r3["rank"], 1)
            finally:
                await mem.close()

    async def test_leather_player_in_ascendant_era_capped_at_tier_2_unless_nemesis(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies(players=["P01"])
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                await mem.set_kv("world_era", "ascendant")
                # Leather gear -> gear_tier == 1 -> max_allowed_tier = min(5, 1 + 1) = 2!
                from unittest.mock import AsyncMock, patch
                leather = PlayerGearProfile(1, False, False, False, False, False, False, 0, 0)
                with patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=leather)):
                    for _ in range(6):
                        director.active_roaming.clear()
                        await director.spawn_roaming_near_player("P01")
                        for act in director.active_roaming.values():
                            if act.is_bandit:
                                self.assertLessEqual(act.tier, 2)
                                self.assertIn("max_health", act.combat_state)
            finally:
                await mem.close()

    async def test_get_kv_default_and_spawn_timers_restored_on_soft_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies(players=["P01", "Riven"])
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(Path(td), rcon=rcon)
            try:
                self.assertEqual(await mem.get_kv("missing_key", {"a": 1}), {"a": 1})
                await mem.set_kv("npc_last_spawned_at", {"riven": 12345.0})
                await director.startup_cleanup()
                self.assertEqual(director.npc_last_spawned_at.get("riven"), 12345.0)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
