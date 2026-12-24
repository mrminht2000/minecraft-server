"""Unit tests for Phase G (G1 clustering, G2 group clocks, G3 elastic caps, G4 MSPT brake & 15p/6g/4h sim)."""

from __future__ import annotations

import unittest

from src.world_director import cluster_players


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


if __name__ == "__main__":
    unittest.main()
