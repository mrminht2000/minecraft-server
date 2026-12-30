"""The combat power score: known kits, no upgrade ever hurts, targets of the difficulty groups."""

from __future__ import annotations

import unittest

from src.combat_power import FOLLOW_AT, Item, kit_power, npc_power, parse_items, win_chance

PIECES = ("helmet", "chestplate", "leggings", "boots")


def kit(armor: str, prot: int, sword: str, sharp: int, apples: int, shield: bool = True, **more: int) -> tuple[list[Item], list[Item]]:
    worn = [Item(f"{armor}_{p}", enchants={"protection": prot}) for p in PIECES]
    if shield:
        worn.append(Item("shield"))
    return worn, [Item(sword, enchants={"sharpness": sharp, **more}), Item("golden_apple", apples)]


IRON = kit("iron", 0, "iron_sword", 0, 1)
DIAMOND = kit("diamond", 3, "diamond_sword", 4, 3)


class TestPower(unittest.TestCase):
    def test_known_kits(self) -> None:
        for name, k, want in (
            ("iron", IRON, 100), ("iron+", kit("iron", 2, "iron_sword", 2, 2), 136), ("diamond", DIAMOND, 246),
            ("bare diamond", kit("diamond", 0, "diamond_sword", 0, 3), 152), ("netherite", kit("netherite", 4, "netherite_sword", 5, 5), 329),
        ):
            self.assertAlmostEqual(kit_power(*k), want, delta=2, msg=name)

    def test_no_upgrade_lowers_the_chance(self) -> None:
        base = kit_power(*DIAMOND)
        for better in (
            kit("diamond", 3, "netherite_sword", 4, 3), kit("diamond", 4, "diamond_sword", 4, 3), kit("diamond", 3, "diamond_sword", 5, 3),
            kit("netherite", 3, "diamond_sword", 4, 3), kit("diamond", 3, "diamond_sword", 4, 3, fire_aspect=2),
        ):
            power = kit_power(*better)
            self.assertGreater(power, base)
            for group in ("easy", "medium", "hard", "boss"):
                self.assertGreater(win_chance(power, npc_power(power, group)), win_chance(base, npc_power(base, group)))

    def test_targets(self) -> None:
        for power, medium in ((100, 0.52), (246, 0.58), (329, 0.60)):
            self.assertAlmostEqual(win_chance(power, npc_power(power, "medium")), medium, delta=0.01)
        for group, win in (("easy", 0.70), ("hard", 0.45), ("boss", 0.35)):
            self.assertAlmostEqual(win_chance(FOLLOW_AT, npc_power(FOLLOW_AT, group)), win, delta=0.001)

    def test_what_does_not_count(self) -> None:
        worn, hotbar = kit("diamond", 3, "diamond_sword", 4, 3)
        full = kit_power(worn, hotbar)
        worn[1].damage = 500  # of 528
        self.assertLess(kit_power(worn, hotbar), full)
        worn[1].damage = 300
        self.assertEqual(kit_power(worn, hotbar), full)
        self.assertEqual(kit_power(worn, [*hotbar, Item("bow")]), full, "no arrows")
        self.assertGreater(kit_power(worn, [*hotbar, Item("bow"), Item("spectral_arrow", 8)]), full)
        self.assertLess(kit_power([], []), 50)
        for extra in (Item("golden_apple", 64), Item("enchanted_golden_apple", 9), Item("totem_of_undying"), Item("splash_potion")):
            self.assertEqual(kit_power(worn, [hotbar[0], extra]), full, "gear alone counts")

    def test_reads_the_server_reply(self) -> None:
        worn = parse_items(
            'Anna has the following entity data: {head: {id: "minecraft:diamond_helmet", count: 1, components: {"minecraft:enchantments": '
            '{"minecraft:protection": 3, "minecraft:unbreaking": 3}, "minecraft:damage": 12, "minecraft:custom_name": "a } { b"}}, '
            'offhand: {id: "minecraft:shield", count: 1}}', 2)
        self.assertEqual([(i.id, i.damage, i.enchants.get("protection")) for i in worn], [("diamond_helmet", 12, 3), ("shield", 0, None)])
        bag = parse_items(
            'Anna has the following entity data: [{Slot: 0b, id: "minecraft:iron_sword", count: 1}, {Slot: 9b, id: "minecraft:golden_apple", count: 4}, '
            '{Slot: 1b, id: "minecraft:shulker_box", count: 1, components: {"minecraft:container": [{slot: 0, item: {id: "minecraft:mace", count: 1}}]}}]', 1)
        self.assertEqual([(i.id, i.slot, i.count) for i in bag], [("iron_sword", 0, 1), ("golden_apple", 9, 4)])


if __name__ == "__main__":
    unittest.main()
