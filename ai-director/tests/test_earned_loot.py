"""The finest spoils only go to who fought with a kit that is up to them."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import yaml

from src.loot_and_combat import INSTEAD, ascension_rewards, grant_nemesis_revenge_bonus, holds_back, is_earned, roll_loot_drops
from src.trial_desk import TRIAL_WIN

IRON, IRON_BEST, DIAMOND, NETHERITE = (100.0, 2), (305.0, 2), (322.0, 3), (471.0, 4)
FINEST = ("netherite", "heavy_core", "ancient_debris", "enchanted_golden_apple", "totem")
ROOT = Path(__file__).resolve().parent.parent
CFGS = {c["id"]: c for c in yaml.safe_load((ROOT / "personas" / "roaming_npcs.yaml").read_text(encoding="utf-8"))["npcs"]}


def fine(items: list) -> list[str]:
    return [i[0] for i in items if any(w in i[0].partition("[")[0] for w in FINEST)]


class TestEarned(unittest.IsolatedAsyncioTestCase):
    def test_what_iron_can_win(self) -> None:
        for item in ("minecraft:heavy_core", "minecraft:netherite_scrap", "minecraft:netherite_sword[x=1]", "minecraft:ancient_debris"):
            self.assertEqual([is_earned(item, s) for s in (IRON, IRON_BEST, DIAMOND, NETHERITE)], [False, False, True, True], item)
        self.assertEqual([is_earned("minecraft:diamond_sword", s) for s in ((169.0, 3), (170.0, 2))], [False, True])
        for item in ("minecraft:emerald", "minecraft:iron_sword", "minecraft:diamond", "minecraft:golden_apple"):
            self.assertTrue(is_earned(item, (0.0, 0)), item)

    def test_no_trial_gives_netherite_or_a_heavy_core_to_iron(self) -> None:
        for tier in range(1, 6):
            for together in (False, True):
                full, less = ascension_rewards("P01", tier, NETHERITE, together), ascension_rewards("P01", tier, IRON_BEST, together)
                self.assertEqual(fine(less), [])
                self.assertEqual(INSTEAD in less, bool(fine(full)), "golden apples take the place of what is held back")
                self.assertNotIn(INSTEAD, full)
        self.assertTrue(fine(ascension_rewards("P01", 5, DIAMOND)))

    def test_no_foe_drops_them_to_iron_either(self) -> None:
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            for cfg in CFGS.values():
                drops = roll_loot_drops(cfg, worn={"chest": "minecraft:netherite_chestplate"}, standing=IRON)
                self.assertEqual(fine(drops), [], cfg["id"])
                self.assertFalse([d for d in drops if d[0].startswith("minecraft:diamond_")], cfg["id"])
            self.assertIn("minecraft:heavy_core", [d[0] for d in roll_loot_drops(CFGS["malrec"], standing=DIAMOND)])
        self.assertTrue(holds_back(CFGS["malrec"], IRON_BEST))
        self.assertFalse(holds_back(CFGS["malrec"], DIAMOND) or holds_back(CFGS["riven"], IRON))

    async def test_revenge_on_an_old_nemesis(self) -> None:
        for standing, best in ((IRON, False), (IRON_BEST, False), (DIAMOND, True)):
            rcon = AsyncMock()
            with patch("src.loot_and_combat.random.random", return_value=0.0), patch("src.loot_and_combat.random.choice", new=lambda s: s[0]):
                await grant_nemesis_revenge_bonus(rcon, "P01", 4, "Kaelen", standing)
            given = " ".join(c.args[0] for c in rcon.command.call_args_list)
            self.assertEqual("heavy_core" in given and "netherite" in given, best)
            self.assertEqual("diamond" in given or best, standing != IRON)

    def test_trials_are_harder_with_every_tier(self) -> None:
        self.assertEqual(sorted(TRIAL_WIN.values(), reverse=True), list(TRIAL_WIN.values()))
        self.assertLessEqual(TRIAL_WIN[5], 0.15)
