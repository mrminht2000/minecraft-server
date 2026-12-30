"""Prepared kits for PvP opponents and the choice among them.

Nine steps of armour and nine steps of weapon, combined where they differ by one step at most. Every kit has a known
score on the scale of combat_power, so an NPC gets a kit of the power it needs, a different one each time, and always
with its own kind of weapon.
"""

from __future__ import annotations

import math
import os
import random
import re
from typing import Any

from .combat_harness import counter_items
from .combat_power import FOLLOW_AT, npc_power, piece_points, power_of, weapon_dps

# The strong moves of the second half of a fight (SignatureMoves in the mod) cost the player blows while he steps aside.
# `moves_factor` of an NPC takes as much off his gear, so that he is as hard as he was without them.
STRONG_MOVES = os.environ.get("MC1_SIGNATURE_MOVES", "true").strip().lower() not in {"false", "0", "no", "off"}

# Measured in 3,574 fights: at equal scores an NPC falls behind as the kits get better. `growth` of an NPC replaces it:
# helpers of a fixed strength, like the wraiths of Kaelen, count for less against a better player
GROWTH = {"sword": 0.015, "trident": 0.07, "axe": 0.13, "spear": 0.07}
FINE_TUNE = 0.10  # health, damage and attack speed move by this share at most
_WORN = ("chest", "legs", "feet")  # the helmet stays off so that the face is visible; its armour points count
_PIECE = {"head": "helmet", "chest": "chestplate", "legs": "leggings", "feet": "boots"}
# (head, chest, legs, feet), Protection
_ARMOR_STEPS: tuple[tuple[tuple[str, str, str, str], int], ...] = (
    (("leather", "leather", "", "leather"), 0),
    (("leather", "leather", "leather", "leather"), 0),
    (("chainmail", "chainmail", "leather", "leather"), 0),
    (("chainmail", "iron", "chainmail", "iron"), 0),
    (("iron", "iron", "iron", "iron"), 2),
    (("iron", "diamond", "iron", "iron"), 3),
    (("diamond", "diamond", "diamond", "diamond"), 3),
    (("diamond", "netherite", "diamond", "diamond"), 4),
    (("netherite", "netherite", "netherite", "netherite"), 4),
    # Beyond the nine steps: a whole set of one material with less Protection, see `_LOOKS`
    (("chainmail",) * 4, 0), (("iron",) * 4, 0), (("iron",) * 4, 1), (("diamond",) * 4, 0), (("diamond",) * 4, 1), (("diamond",) * 4, 2),
    (("diamond",) * 4, 4), (("netherite",) * 4, 0), (("netherite",) * 4, 2),
)
# material, Sharpness, Power of a bow. A trident has no materials: only its Sharpness grows.
_WEAPON_STEPS = (
    ("wooden", 0, 0), ("stone", 0, 0), ("iron", 0, 0), ("iron", 1, 0), ("iron", 2, 0), ("diamond", 2, 1), ("diamond", 4, 1),
    ("netherite", 4, 2), ("netherite", 5, 3),
)
# By what the player's armour is made of (combat_power.armor_grade): the armour steps of the same material, the weakest weapon
# that goes with them, and from which one on it is of that material too (taken first where the power allows it). Without it a player in plain diamond meets people in enchanted iron:
# as strong as he, but it does not look like it.
_LOOKS: dict[int, tuple[tuple[int, ...], int, int]] = {
    1: ((9, 2), 1, 1), 2: ((10, 11, 4), 2, 2), 3: ((12, 13, 14, 6, 15), 3, 5), 4: ((16, 17, 8), 5, 7),
}
LOOK_TUNE = 0.35  # a kit that looks better than it may be strong gives up so much health, damage and attack speed at most
_KITS = tuple((a, w) for a in range(9) for w in range(9) if abs(a - w) <= 1)
_TIER = (1, 1, 2, 2, 2, 4, 4, 5, 5)  # what counter_items calls the gear tier
_SCALED = {"sword", "axe", "spear"}
_ONE_APPLE = {"rogue", "swordsman", "archer"}  # CombatStyle.maxGapples: more than these are never eaten
_APPLE_SLOTS = tuple(f"hotbar.{n}" for n in (2, 8, 7, 6, 5, 4, 3, 1))
_ENCHANTS = re.compile(r'"(minecraft:[a-z_]+)":(\d+)')


def _split(spec: str) -> tuple[str, dict[str, int]]:
    """'minecraft:iron_sword[...]' -> ('iron_sword', {'sharpness': 2})"""
    name = spec.partition("[")[0].removeprefix("minecraft:")
    return name, {k.removeprefix("minecraft:"): int(v) for k, v in _ENCHANTS.findall(spec)}


def _join(name: str, enchants: dict[str, int]) -> str:
    inner = ",".join(f'"minecraft:{k}":{v}' for k, v in enchants.items() if v)
    return f"minecraft:{name}[minecraft:enchantments={{{inner}}}]" if inner else f"minecraft:{name}"


def weapon_at(spec: str, step: int) -> str:
    """The same kind of weapon in the material of this step. Its special enchantments (Lunge, Loyalty, Knockback) stay."""
    name, enchants = _split(spec)
    material, sharp, power = _WEAPON_STEPS[step]
    kind = name.rpartition("_")[2]
    if kind in _SCALED:
        return _join(f"{material}_{kind}", {**enchants, "sharpness": sharp})
    if name == "trident":
        return _join(name, {**enchants, "sharpness": sharp})
    if name == "bow":
        return _join(name, {**enchants, "power": power})
    return spec


def _armor_at(spec: str, slot: str, step: int) -> str | None:
    materials, protection = _ARMOR_STEPS[step]
    material = materials[tuple(_PIECE).index(slot)]
    if not material:
        return None
    special = {k: v for k, v in _split(spec)[1].items() if not k.endswith("protection")}
    return _join(f"{material}_{_PIECE[slot]}", {"protection": protection, **special})


def _score(cfg: dict[str, Any], step: tuple[int, int], tune: float = 0.0) -> float:
    armor_step, weapon_step = step
    materials, protection = _ARMOR_STEPS[armor_step]
    armor = toughness = prot = 0.0
    for slot, material in zip(_PIECE, materials):
        points, tough = piece_points(material, _PIECE[slot])
        armor += points
        if slot in _WORN and material:
            toughness += tough
            prot += protection
    dps = weapon_dps(*_split(weapon_at(cfg["equipment"]["mainhand"], weapon_step)), pvp_damage(cfg, weapon_step) - 1.0)
    health = pvp_health(cfg) * (1 + tune) + 8.0 * _apples(cfg, weapon_step)
    # Weaker blows also leave a player time to heal: at -30 % people won 80 % instead of 67 %, as if a tenth more was missing
    return power_of(dps * (1 + tune) ** 2, health, armor, toughness, prot) * (1 + tune / 3)


def pvp_health(cfg: dict[str, Any]) -> float:
    return float(cfg.get("pvp_health", 24))


def pvp_damage(cfg: dict[str, Any], weapon_step: int) -> float:
    """Base damage under the weapon (a player has 1). `pvp_damage` is what it reaches with the best weapon: more only where
    the weapon itself is too light for the best armour, like the spear."""
    return round(1.0 + (float(cfg.get("pvp_damage", 1)) - 1.0) * weapon_step / 8, 1)


def _apples(cfg: dict[str, Any], weapon_step: int) -> int:
    if weapon_step == 0 or cfg.get("combat_style") == "squire":
        return 0
    return 1 if weapon_step < 4 or cfg.get("combat_style") in _ONE_APPLE else 2


def npc_goal(cfg: dict[str, Any], player_power: float, *, group: str | None = None, form: float = 0.0, nudge: float = 0.0, share: float = 1.0) -> float:
    """The power this NPC needs. `power_factor` is its own measured correction: skill, reach and tricks are not in the score."""
    goal = npc_power(player_power, group or cfg["difficulty"], form=form, nudge=nudge, share=share)
    if STRONG_MOVES:
        goal *= float(cfg.get("moves_factor", 1.0))
    kind = _split(cfg["equipment"]["mainhand"])[0].rpartition("_")[2]
    return goal * float(cfg.get("power_factor", 1.0)) * (player_power / FOLLOW_AT) ** float(cfg.get("growth", GROWTH[kind]))


def _kits_alike(cfg: dict[str, Any], goal: float, look: int) -> list[tuple[int, int]]:
    """The kits in armour of this grade that can be brought to `goal`, best fit first. When even the plainest of them is too
    strong, those one grade lower; none when `goal` is beyond the grade."""
    for grade in range(look, 0, -1):
        steps, weakest, same = _LOOKS[grade]
        kits = [(a, w) for a in steps for w in range(weakest, 9)]
        can = [k for k in kits if _score(cfg, k, -LOOK_TUNE) <= goal <= _score(cfg, k, FINE_TUNE)]
        if can or goal > max(_score(cfg, k, FINE_TUNE) for k in kits):
            return sorted(can, key=lambda k: abs(math.log(_score(cfg, k) / goal)) + (0.1 if k[1] < same else 0.0))
    return []


def build_loadout(
    cfg: dict[str, Any],
    player_power: float,
    *,
    group: str | None = None,
    form: float = 0.0,
    nudge: float = 0.0,
    share: float = 1.0,
    seed: int | None = None,
    policy: dict[str, Any] | None = None,
    look: int = 0,
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    """(equipment, hotbar, stats) of a PvP opponent for a player of this power. `stats["power"]` is what it really has,
    `stats["fine_tune"]` the share by which health, damage and attack speed were moved to get there. `look`: the grade of the
    player's armour; his opponent wears the same material, unless he has to be stronger than that allows."""
    goal = npc_goal(cfg, player_power, group=group, form=form, nudge=nudge, share=share)
    alike = _kits_alike(cfg, goal, look)
    ranked = alike or sorted(_KITS, key=lambda k: abs(_score(cfg, k) / goal - 1.0))
    equal = [k for k in ranked[:3] if _score(cfg, k, -FINE_TUNE) <= goal <= _score(cfg, k, FINE_TUNE)] or ranked[:1]
    kit = random.Random(seed).choice(equal)
    # Someone without armour meets a clumsy opponent: below the weakest kit there is only this left to move
    low, high = -LOOK_TUNE if alike else -FINE_TUNE if goal >= _score(cfg, (0, 0), -FINE_TUNE) else -0.4, FINE_TUNE
    for _ in range(12):
        tune = (low + high) / 2
        if _score(cfg, kit, tune) < goal:
            low = tune
        else:
            high = tune
    tune = round((low + high) / 2, 3)
    armor_step, weapon_step = kit

    eq: dict[str, str] = {}
    for slot, spec in cfg["equipment"].items():
        new = _armor_at(spec, slot, armor_step) if slot in _PIECE else (weapon_at(spec, weapon_step) if slot == "mainhand" else spec)
        if new:
            eq[slot] = new
    hotbar = {slot: weapon_at(spec, weapon_step) for slot, spec in cfg.get("hotbar", {}).items() if "golden_apple" not in spec}
    apples = _apples(cfg, weapon_step)
    counter_items(cfg, eq, hotbar, policy or {}, _TIER[weapon_step])
    free = [s for s in _APPLE_SLOTS if s not in hotbar]
    if apples and free:
        hotbar[free[0]] = f"minecraft:golden_apple {apples}"
    stats = {
        **cfg,
        "max_health": round(pvp_health(cfg) * (1 + tune), 1),
        "bonus_armor": piece_points(_ARMOR_STEPS[armor_step][0][0], "helmet")[0],
        "player_attack_damage": pvp_damage(cfg, weapon_step),
        "fine_tune": tune,
        "power": round(_score(cfg, kit, tune), 1),
    }
    return eq, hotbar, stats


def comfort_nudge(results: list[int]) -> float:
    """Slow correction from a player's fights, newest first (1 = the NPC won): 2% per fight, 8% at most, while the
    last ten were won to less than 45% or more than 65%; inside that band it fades again. It is computed from the history alone, so a restart changes nothing."""
    nudge = 0.0
    for end in range(len(results) - 10, -1, -1):
        wins = results[end:end + 10].count(0) / 10
        if wins > 0.65:
            nudge = min(0.08, nudge + 0.02)
        elif wins < 0.45:
            nudge = max(-0.08, nudge - 0.02)
        else:
            nudge -= math.copysign(min(0.02, abs(nudge)), nudge)
    return round(nudge, 2)


def beginner_help(results: list[int]) -> float:
    """How much weaker easy and medium foes come to a player on a losing run (newest first, 1 = the NPC won): 10% from
    the third loss in a row on, 10% more with each further one, 30% at most. Every win takes one step back."""
    steps = losses = 0
    for lost in reversed(results):
        losses = losses + 1 if lost else 0
        steps = min(3, steps + (steps > 0 or losses >= 3)) if lost else max(0, steps - 1)
    return steps / 10


def veteran_bonus(cfg: dict[str, Any], defeats: int) -> float:
    """Kaelen, Ignis, Valkyr and Malrec come back stronger for a player who has beaten them more than once."""
    return min(0.10, 0.025 * max(0, defeats - 1)) if cfg.get("comes_back_stronger") else 0.0
