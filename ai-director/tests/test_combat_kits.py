"""Kits of PvP opponents: the right power, their own kind of weapon, no cliff, and the slow corrections."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import yaml

from src.combat_harness import PlayerGearProfile
from src.combat_kits import FINE_TUNE, beginner_help, build_loadout, comfort_nudge, npc_goal, veteran_bonus
from src.combat_power import Item, armor_grade, kit_power, with_own_chestplate
from tests.fakes import make_director

CFGS = {n["id"]: n for n in yaml.safe_load((Path(__file__).parents[1] / "personas" / "roaming_npcs.yaml").read_text(encoding="utf-8"))["npcs"]}
FIGHTERS = [c for c in CFGS.values() if c.get("difficulty")]
KIND = {"talon": "axe", "brute": "axe", "bjorn": "axe", "malakor": "axe", "zahir": "spear", "thalassa": "trident"}


def gear(power: float) -> PlayerGearProfile:
    return PlayerGearProfile(3, False, True, False, True, False, False, 0, 0, power=power)


class TestKits(unittest.TestCase):
    def test_every_npc_gets_the_power_it_needs_with_its_own_weapon(self) -> None:
        for cfg in FIGHTERS:
            for player in (120, 154, 191, 309, 420):
                for seed in range(4):
                    eq, _, stats = build_loadout(cfg, player, seed=seed)
                    self.assertAlmostEqual(stats["power"] / npc_goal(cfg, player), 1.0, delta=0.05, msg=(cfg["id"], player))
                    self.assertLessEqual(abs(stats["fine_tune"]), FINE_TUNE)
                    self.assertIn(KIND.get(cfg["id"], "sword"), eq["mainhand"])

    def test_an_outlaw_wears_what_the_player_wears(self) -> None:
        """Diamond with the best enchantments: he used to meet people in iron."""
        for player, look, material in ((327, 3, "diamond"), (360, 3, "diamond"), (358, 4, "netherite"), (394, 4, "netherite"), (206, 2, "iron")):
            for cfg in FIGHTERS:
                for seed in range(3):
                    eq, _, stats = build_loadout(cfg, player, seed=seed, look=look)
                    if cfg["id"] == "pip" and player > 350 and look == 3:
                        continue  # needs more than that grade gives
                    self.assertTrue(all(material in eq[s] for s in ("chest", "legs", "feet")), (cfg["id"], player, eq))
                    self.assertAlmostEqual(stats["power"] / npc_goal(cfg, player), 1.0, delta=0.06, msg=(cfg["id"], player))
                    self.assertGreaterEqual(stats["fine_tune"], -0.35)
        for cfg in FIGHTERS:  # plain diamond, bare otherwise: one grade lower at most for nearly all
            eq = build_loadout(cfg, 148, seed=1, look=3)[0]
            self.assertTrue("leather" not in eq["chest"] or cfg["id"] in {"bjorn", "malakor", "kaelen", "ignis", "thalassa"}, (cfg["id"], eq))

    def test_what_a_player_wears(self) -> None:
        def worn(*ids: str) -> list[Item]:
            return [Item(i, enchants={"protection": 4}) for i in ids]
        diamond = worn("diamond_helmet", "diamond_chestplate", "diamond_leggings", "diamond_boots")
        self.assertEqual(armor_grade(diamond), 3)
        self.assertEqual(armor_grade([*diamond[:3], *worn("netherite_boots")]), 3)
        self.assertEqual(armor_grade(worn("diamond_helmet", "diamond_chestplate")), 0, "half dressed")
        flying = [diamond[0], *worn("elytra"), *diamond[2:]]
        self.assertEqual(armor_grade(flying), 3)
        carried = [*worn("iron_chestplate", "diamond_chestplate"), Item("diamond_sword", slot=0)]
        self.assertEqual(kit_power(with_own_chestplate(flying, carried), carried[-1:]), kit_power(diamond, carried[-1:]), "he puts it on for the fight")
        self.assertLess(kit_power(with_own_chestplate(flying, []), carried[-1:]), kit_power(diamond, carried[-1:]))

    def test_two_meetings_two_kits_of_one_power(self) -> None:
        kits = {tuple(build_loadout(CFGS["riven"], 309, seed=s)[0].values()) for s in range(20)}
        self.assertGreaterEqual(len(kits), 2)

    def test_a_better_sword_never_brings_a_jump(self) -> None:
        """Diamond sword to netherite sword (309 -> 325) used to turn 71% into 0%."""
        for cfg in FIGHTERS:
            before, after = (build_loadout(cfg, p, seed=1)[2]["power"] for p in (309, 325))
            self.assertLess(after / before, (325 / 309) ** 1.3)  # Kaelen grows fastest: `growth`

    def test_someone_without_armour_meets_a_clumsy_one(self) -> None:
        self.assertLess(build_loadout(CFGS["garrett"], 45)[2]["power"], 40)

    def test_form_and_share_move_the_power(self) -> None:
        def power(**kw) -> float:
            return build_loadout(CFGS["riven"], 309, seed=1, **kw)[2]["power"]
        self.assertAlmostEqual(power(form=0.08) / power(), 1.08, delta=0.02)
        self.assertAlmostEqual(power(share=0.6) / power(), 0.6, delta=0.02)

    def test_learned_tricks_bring_items_not_strength(self) -> None:
        plain, tricks = (build_loadout(CFGS["riven"], 309, seed=1, policy=p) for p in ({}, {"use_ender_pearl": True, "use_cobweb_trap": True}))
        self.assertIn("ender_pearl", tricks[1]["hotbar.4"])
        self.assertEqual(plain[2]["power"], tricks[2]["power"])
        self.assertIn("golden_apple", " ".join(tricks[1].values()))


class TestCorrections(unittest.TestCase):
    def test_comfort_band(self) -> None:
        self.assertEqual(comfort_nudge([]), 0)
        self.assertEqual(comfort_nudge([0] * 9), 0)
        self.assertEqual(comfort_nudge([0, 1] * 10), 0)
        self.assertEqual(comfort_nudge([0] * 10), 0.02)
        self.assertEqual(comfort_nudge([0] * 30), 0.08)
        self.assertEqual(comfort_nudge([1] * 30), -0.08)
        self.assertEqual(comfort_nudge([0, 1] * 10 + [1] * 30), 0)

    def test_beginner_help_after_three_losses(self) -> None:
        """Newest first: 1 = the NPC won."""
        for results, share in (([], 0), ([1, 1], 0), ([1, 1, 1], 0.1), ([1] * 4, 0.2), ([1] * 5, 0.3), ([1] * 30, 0.3),
                               ([0] + [1] * 5, 0.2), ([1, 0] + [1] * 5, 0.3), ([0, 0, 0] + [1] * 5, 0), ([1, 0, 1, 1], 0), ([0] * 9, 0)):
            self.assertEqual(beginner_help(results), share, results)

    def test_only_special_npcs_come_back_stronger(self) -> None:
        self.assertEqual([veteran_bonus(CFGS["kaelen"], n) for n in (0, 1, 2, 9)], [0, 0, 0.025, 0.10])
        self.assertEqual(veteran_bonus(CFGS["riven"], 9), 0)


class TestSpawn(unittest.IsolatedAsyncioTestCase):
    async def spawn(self, d, npc: str, **kw):
        with patch.object(d, "_place_on_safe_ground", new=AsyncMock(return_value=(30.0, 64.0, 0.0))), patch("asyncio.sleep", new=AsyncMock()):
            return await d._spawn_adaptive_fake_player(
                player="P01", cfg=d.roaming_cfgs[npc], dim="minecraft:overworld", anchor=(0, 64, 0), min_d=5, max_d=9, gear=gear(309), **kw)

    async def test_undressing_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d, mem, _, _ = await make_director(Path(td))
            try:
                with patch("src.world_director.inspect_player_gear", new=AsyncMock(side_effect=[gear(309), gear(40), gear(0)])):
                    self.assertEqual([await d.player_power("P01") for _ in range(3)], [309, 309, 309])
                d._power_seen["p01"] = [(1.0, 309.0)]
                with patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=gear(40))):
                    self.assertEqual(await d.player_power("P01"), 40)
            finally:
                await mem.close()

    async def test_opponents_use_power_and_the_switch_brings_the_tiers_back(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d, mem, rcon, _ = await make_director(Path(td))
            try:
                with patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=gear(309))):
                    act = await self.spawn(d, "riven")
                    self.assertGreater(act.power, 150)
                    self.assertLessEqual(abs(act.form), 0.08)
                    log = [c for c in rcon.log if "mc1:kit" in c]
                    self.assertTrue(log[0].endswith("modifier remove mc1:kit"), log)
                    spar = await self.spawn(d, "bjorn", spar_player="P01")
                    self.assertEqual((spar.power, spar.form), (0, 0))
                    object.__setattr__(d.settings, "pvp_power", False)
                    self.assertEqual((await self.spawn(d, "corvus")).power, 0)
            finally:
                await mem.close()

    def test_every_fighter_has_words_for_its_day(self) -> None:
        for cfg in FIGHTERS:
            for line in cfg["form_line"].values():
                self.assertLess(len(line), 70)
                self.assertIsNone(re.search(r"\d|%", line))


if __name__ == "__main__":
    unittest.main()
