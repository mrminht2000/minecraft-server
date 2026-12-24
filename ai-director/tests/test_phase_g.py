"""Unit tests for Phase G (G1 clustering, G2 group clocks, G3 elastic caps, G4 MSPT brake & 15p/6g/4h sim)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.log_watcher import LogEvent
from src.world_director import cluster_players
from tests.fakes import make_director


class TestG1Clustering(unittest.TestCase):
    def test_empty_and_single(self) -> None:
        self.assertEqual(cluster_players({}), [])
        self.assertEqual(cluster_players({"A": (0.0, 64.0, 0.0, "minecraft:overworld")}), [["A"]])

    def test_transitive_chain_within_radius(self) -> None:
        positions = {
            "A": (0.0, 64.0, 0.0, "minecraft:overworld"),
            "B": (80.0, 64.0, 0.0, "minecraft:overworld"),
            "C": (160.0, 64.0, 0.0, "minecraft:overworld"),
            "D": (256.0, 64.0, 0.0, "minecraft:overworld"),  # exactly 96 blocks from C -> separate!
        }
        groups = [sorted(g) for g in cluster_players(positions, radius=96.0)]
        self.assertIn(["A", "B", "C"], groups)
        self.assertIn(["D"], groups)
        self.assertEqual(len(groups), 2)

    def test_different_dimensions_never_cluster(self) -> None:
        positions = {
            "OW": (0.0, 64.0, 0.0, "minecraft:overworld"),
            "Nether": (0.0, 64.0, 0.0, "minecraft:the_nether"),
            "End": (0.0, 64.0, 0.0, "minecraft:the_end"),
        }
        groups = [sorted(g) for g in cluster_players(positions, radius=96.0)]
        self.assertEqual(sorted(groups), [["End"], ["Nether"], ["OW"]])


class TestG2GroupClocks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_group_uses_most_recent_member_and_selects_most_overdue(self) -> None:
        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {
                "A": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "B": (20.0, 64.0, 0.0, "minecraft:overworld"),  # same group as A
                "C": (500.0, 64.0, 0.0, "minecraft:overworld"),  # separate group
            }
            director.online_players = {"A", "B", "C"}
            now = 5000.0
            # A is very old, B just joined/got spawned recently -> group {A,B} MUST wait!
            director.roaming_spawn_times = {
                "a": now - 3000.0,
                "b": now - 100.0,
                "c": now - 1500.0,
            }
            director._last_global_roaming_spawn_at = now - 120.0
            picked = await director._select_due_roaming_group(now, ["A", "B", "C"])
            self.assertIsNotNone(picked)
            assert picked is not None
            group, chosen, _ = picked
            self.assertEqual(group, ["C"])
            self.assertEqual(chosen, "C")

            # Mark C spawned -> updates clock & global gap blocks next spawn for 60s
            director._mark_roaming_spawn_clock("C", now)
            director.roaming_spawn_times["a"] = now - 3000.0
            director.roaming_spawn_times["b"] = now - 3000.0
            # 59s later -> MUST be blocked by 60s global spacing!
            self.assertIsNone(await director._select_due_roaming_group(now + 59.0, ["A", "B", "C"]))
            # 60s later -> {A, B} becomes eligible!
            picked2 = await director._select_due_roaming_group(now + 60.0, ["A", "B", "C"])
            self.assertIsNotNone(picked2)
            assert picked2 is not None
            self.assertEqual(sorted(picked2[0]), ["A", "B"])

            # Marking A also marks B (same group)
            director._mark_roaming_spawn_clock("A", now + 60.0)
            self.assertEqual(director.roaming_spawn_times["a"], now + 60.0)
            self.assertEqual(director.roaming_spawn_times["b"], now + 60.0)
        finally:
            await mem.close()

    async def test_reset_sites_update_group_members(self) -> None:
        from src.world_director import ActiveRoamingNpc

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {
                "P01": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "P02": (30.0, 64.0, 0.0, "minecraft:overworld"),
                "Solo": (900.0, 64.0, 0.0, "minecraft:overworld"),
            }
            director.online_players = {"P01", "P02", "Solo"}
            director.roaming_spawn_times = {"p01": 1.0, "p02": 1.0, "solo": 1.0}

            for kind, text in (
                ("npc_disengage", "Garrett"),
                ("npc_killed", "Garrett|NONE"),
                ("npc_victory", "Garrett"),
                ("npc_victory_afk", "Garrett"),
            ):
                with self.subTest(event=kind):
                    director.roaming_spawn_times = {"p01": 1.0, "p02": 1.0, "solo": 1.0}
                    director.active_roaming["garrett"] = ActiveRoamingNpc(
                        npc_id="garrett",
                        mc_name="Garrett",
                        display_name="Garrett",
                        tag="mc1_roaming_garrett",
                        dimension="minecraft:overworld",
                        tier=1,
                        is_bandit=True,
                        stance="hostile",
                        spawned_at=1.0,
                        last_interaction=1.0,
                        x=5.0,
                        y=64.0,
                        z=5.0,
                    )
                    await director.handle_log_event(LogEvent(kind, "P01", text))
                    self.assertGreater(director.roaming_spawn_times["p01"], 1.0)
                    self.assertGreater(director.roaming_spawn_times["p02"], 1.0)
                    self.assertEqual(director.roaming_spawn_times["solo"], 1.0)
        finally:
            await mem.close()

    async def test_kv_persist_restore_and_24h_offline_prune(self) -> None:
        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            now = 200_000.0
            director.online_players = {"OnlineP"}
            director.roaming_spawn_times = {"onlinep": now - 500.0, "recentoff": now - 1000.0, "oldoff": now - 90_000.0}
            director.special_spawn_times = {"onlinep": now - 300.0, "oldoff": now - 90_000.0}
            director.player_last_seen_at = {
                "onlinep": now,
                "recentoff": now - 3600.0,
                "oldoff": now - 86401.0,
            }
            director.player_last_spawn_was_nemesis = {"onlinep": True, "oldoff": True}
            await director._persist_spawn_clocks(now)

            # New director restores clocks and prunes offline > 24h
            director2, mem2, _, _ = await make_director(self.tmp_dir)
            try:
                director2.online_players = set()
                await director2._load_and_prune_spawn_clocks(now)
                self.assertIn("onlinep", director2.roaming_spawn_times)
                self.assertIn("recentoff", director2.roaming_spawn_times)
                self.assertNotIn("oldoff", director2.roaming_spawn_times)
                self.assertNotIn("oldoff", director2.special_spawn_times)
                self.assertNotIn("oldoff", director2.player_last_spawn_was_nemesis)
                self.assertTrue(director2.player_last_spawn_was_nemesis["onlinep"])
            finally:
                await mem2.close()
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
