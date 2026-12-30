"""Hybrid Offline-First Self-Learning Combat Harness, Dynamic Gear/Era Scaling & Deferred LLM Reflection.

Architecture:
1. Dynamic Gear Inspector & World Era Detector:
   Reads live player equipment/inventory NBT via RCON to compute real Gear Tier (1..5)
   and advance World Era (Iron -> Diamond/Nether -> Void/End -> Ascendant Endgame).
2. Offline-First Harness Optimizer (0ms, works 100% WITHOUT LLM!):
   - Evaluates numerical match fitness from mc1-human-ai's 20 TPS MATCH_REPORT telemetry.
   - Hill-Climbing Keep-or-Revert gate: commits winning policies, reverts regressions.
   - Targeted counter-mutations: Anti-Bow (Ender Pearl + tighter strafe), Anti-Shield (Axe Shield-Break),
     Anti-Pillar (Backup Bow + Ender Pearl), Early Golden Apple heal, Higher Crit pressure.
   - Immediately synthesizes an authentic Western High Fantasy lesson & custom rematch taunt.
3. Async Deferred LLM Reflection Queue:
   - Enqueues every match into SQLite `reflection_queue`.
   - When `mllm-gateway` (`qwen4-35b-npc`) is online & idle, enriches the lesson & taunt
     with bespoke character-authentic dialogue without ever slowing combat or chat!
"""

from __future__ import annotations

import copy
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from .llm_brain import LLMBrain
from .combat_power import armor_grade, kit_power, parse_items, with_own_chestplate
from .memory_store import MemoryStore
from .personality import compute_grudge_shift
from .rcon_client import AsyncRconClient

log = logging.getLogger("mc1.harness")

ERA_ORDER = ["iron", "diamond", "end", "ascendant"]
ERA_LABELS = {
    "iron": "Era I: The Iron Frontier",
    "diamond": "Era II: Age of Diamond & Brimstone",
    "end": "Era III: The Void Awakening (Outer Isles)",
    "ascendant": "Era IV: Ascendant Endgame (Mythic Trials)",
}

# World Difficulty -> Target Player Win Rate & Combat Scaling Curves
# Easy: ~70% player win | Normal: ~58% | Hard: ~45% | Hardcore: ~35% (30-40%)
DIFFICULTY_PROFILES: dict[str, dict[str, float]] = {
    "peaceful": {"target_win_rate": 0.80, "hp_mult": 0.72, "dmg_mult": 0.70, "armor_delta": -2.0, "gapple_cap": 1.0},
    "easy":     {"target_win_rate": 0.70, "hp_mult": 0.82, "dmg_mult": 0.80, "armor_delta": -1.5, "gapple_cap": 1.0},
    "normal":   {"target_win_rate": 0.58, "hp_mult": 0.92, "dmg_mult": 0.90, "armor_delta": -0.5, "gapple_cap": 2.0},
    "hard":     {"target_win_rate": 0.45, "hp_mult": 1.06, "dmg_mult": 1.06, "armor_delta": +0.6, "gapple_cap": 3.0},
    "hardcore": {"target_win_rate": 0.35, "hp_mult": 1.18, "dmg_mult": 1.16, "armor_delta": +1.4, "gapple_cap": 3.0},
}

PROT_RE = re.compile(r'"minecraft:protection"\s*:\s*(\d+)')
SHARP_RE = re.compile(r'"minecraft:sharpness"\s*:\s*(\d+)')
POWER_RE = re.compile(r'"minecraft:power"\s*:\s*(\d+)')
_NBT_TOKEN = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{}]''')
_HOTBAR_SLOT = re.compile(r"\bSlot:\s*[0-8]b")


@dataclass
class PlayerGearProfile:
    gear_tier: int  # 1 (Leather/Iron) -> 5 (Netherite Endgame)
    has_netherite: bool
    has_diamond: bool
    has_elytra: bool
    has_shield: bool
    has_bow: bool
    has_totem: bool
    max_prot: int
    max_weapon_ench: int
    power: float = 100.0  # combat_power.kit_power: what decides how strong a PvP opponent is
    armor_grade: int = 0  # combat_power.armor_grade: what decides what a PvP opponent's armour is made of


NPC_FACTION_MAP: dict[str, str] = {
    "garrett": "shadow_syndicate",
    "riven": "shadow_syndicate",
    "vexia": "shadow_syndicate",
    "morrigan": "shadow_syndicate",
    "duskshot": "shadow_syndicate",
    "brute": "shadow_syndicate",
    "doc": "shadow_syndicate",
    "kaelen": "oathbreakers",
    "vanguard": "oathbreakers",
    "acolyte": "oathbreakers",
    "malakor": "cinder_legion",
    "ignis": "cinder_legion",
    "valkyr": "void_court",
    "malrec": "void_court",
}

FACTION_DISPLAY: dict[str, str] = {
    "shadow_syndicate": "Shadow Syndicate",
    "oathbreakers": "Oathbreaker Order",
    "cinder_legion": "Cinder Legion",
    "void_court": "Void Court",
}


def get_npc_faction(npc_id: str) -> str:
    return NPC_FACTION_MAP.get(npc_id.lower(), "")


def default_policy_for_style(style: str) -> dict[str, Any]:
    s = (style or "swordsman").lower()
    return {
        "gapple_hp": 0.45,
        "crit_chance": 0.42 if s == "voidwalker" else (0.38 if s in {"knight", "reaver"} else (0.18 if s == "archer" else 0.34)),
        "strafe_flip": 18 if s in {"rogue", "voidwalker"} else 24,
        "axe_shield_break": s in {"reaver", "knight", "bruiser"},
        "use_ender_pearl": s == "voidwalker",
        "anti_pillar_bow": s in {"archer", "voidwalker"},
        "use_cobweb_trap": s == "hexblade",
        "use_water_mlg": s in {"knight", "voidwalker"},
        "use_wind_charge": False,
        "use_crossbow_burst": s == "archer",
        "bait_and_retreat": s in {"rogue", "hexblade", "voidwalker"},
        "flank_aggression": 0.70 if s in {"rogue", "archer", "hexblade"} else (0.45 if s == "voidwalker" else 0.25),
    }


def blend_with_faction_intel(
    own_policy: dict[str, Any],
    faction_intel: dict[str, Any] | None,
    own_adapt: int,
) -> tuple[dict[str, Any], int, str]:
    """Blend 50% of the faction's collective intel into an NPC spawning against a known player."""
    merged = copy.deepcopy(own_policy)
    if not faction_intel:
        return merged, own_adapt, ""
    fp = faction_intel.get("shared_policy") or {}
    defeats = int(faction_intel.get("defeats_count") or 0)
    src = str(faction_intel.get("last_source_npc") or "an ally")

    # Inherit half the faction's battle experience (capped at Lv.5 baseline boost)
    effective_adapt = max(own_adapt, min(5, max(1, defeats)))
    # Blend numeric params 50/50 toward faction intel
    if "gapple_hp" in fp:
        merged["gapple_hp"] = round(0.5 * float(merged.get("gapple_hp", 0.45)) + 0.5 * float(fp["gapple_hp"]), 2)
    if "crit_chance" in fp:
        merged["crit_chance"] = round(0.5 * float(merged.get("crit_chance", 0.34)) + 0.5 * float(fp["crit_chance"]), 2)
    if "strafe_flip" in fp:
        merged["strafe_flip"] = int(round(0.5 * int(merged.get("strafe_flip", 22)) + 0.5 * int(fp["strafe_flip"])))
    if "flank_aggression" in fp:
        merged["flank_aggression"] = round(0.5 * float(merged.get("flank_aggression", 0.35)) + 0.5 * float(fp["flank_aggression"]), 2)

    # Inherit up to 2 key tactical counter booleans from faction intel immediately!
    inherited_tags: list[str] = []
    for bkey, label in (
        ("axe_shield_break", "shield-breaker"),
        ("use_ender_pearl", "ender pearls"),
        ("anti_pillar_bow", "anti-pillar bow"),
        ("use_cobweb_trap", "cobweb snare"),
        ("use_water_mlg", "water bucket"),
        ("use_wind_charge", "wind charges"),
        ("bait_and_retreat", "bait-and-retreat"),
    ):
        if fp.get(bkey) and not merged.get(bkey) and len(inherited_tags) < 2:
            merged[bkey] = True
            inherited_tags.append(label)

    intel_hint = ""
    if inherited_tags or defeats >= 1:
        intel_hint = f"{src} warned our order of your tricks ({', '.join(inherited_tags) or 'studied your stance'})!"
    return merged, effective_adapt, intel_hint


def _hotbar_items(inventory: str) -> str:
    """The items in slots 0-8 of an `Inventory` NBT list. The backpack, and what lies inside a box or bundle, is not in use."""
    items: list[str] = []
    depth = start = 0
    for tok in _NBT_TOKEN.finditer(inventory):
        if tok.group() == "{":
            if depth == 0:
                start = tok.start()
            depth += 1
        elif tok.group() == "}":
            depth -= 1
            if depth == 0:
                items.append(inventory[start:tok.end()])
    return "\n".join(
        i for i in items
        if _HOTBAR_SLOT.search(i) and "minecraft:container" not in i and "minecraft:bundle_contents" not in i
    )


async def inspect_player_gear(rcon: AsyncRconClient, player: str) -> PlayerGearProfile:
    """Inspect player's actual equipped armor & hotbar to scale NPC power fairly."""
    try:
        eq = await rcon.command(f"data get entity {player} equipment")
        inv = await rcon.command(f"data get entity {player} Inventory")
    except Exception:  # noqa: BLE001
        return PlayerGearProfile(1, False, False, False, False, False, False, 0, 0, power=0.0)  # 0 = not seen

    blob = f"{eq}\n{_hotbar_items(inv)}".lower()
    netherite_armor = sum(blob.count(f"minecraft:netherite_{p}") for p in ("helmet", "chestplate", "leggings", "boots"))
    diamond_armor = sum(blob.count(f"minecraft:diamond_{p}") for p in ("helmet", "chestplate", "leggings", "boots"))
    iron_armor = sum(blob.count(f"minecraft:iron_{p}") for p in ("helmet", "chestplate", "leggings", "boots"))

    has_netherite = netherite_armor > 0 or "minecraft:netherite_sword" in blob or "minecraft:netherite_axe" in blob
    has_diamond = diamond_armor > 0 or "minecraft:diamond_sword" in blob or "minecraft:diamond_axe" in blob
    has_elytra = "minecraft:elytra" in blob
    has_shield = "minecraft:shield" in blob
    has_bow = "minecraft:bow" in blob or "minecraft:crossbow" in blob
    has_totem = "minecraft:totem_of_undying" in blob

    prots = [int(m.group(1)) for m in PROT_RE.finditer(blob)]
    sharps = [int(m.group(1)) for m in SHARP_RE.finditer(blob)]
    powers = [int(m.group(1)) for m in POWER_RE.finditer(blob)]
    max_prot = max(prots, default=0)
    max_ench = max(sharps + powers, default=0)

    # Compute balanced Gear Tier 1..5
    score = 0
    score += min(4, netherite_armor) * 4 + min(4, diamond_armor) * 2 + min(4, iron_armor) * 1
    if "minecraft:netherite_sword" in blob or "minecraft:mace" in blob:
        score += 5
    elif "minecraft:diamond_sword" in blob:
        score += 3
    elif "minecraft:iron_sword" in blob:
        score += 1
    score += max_prot + max_ench

    if score >= 20 or (netherite_armor >= 2 and max_prot >= 3):
        tier = 5
    elif score >= 13 or (diamond_armor >= 3 and max_prot >= 2):
        tier = 4
    elif score >= 8 or diamond_armor >= 2:
        tier = 3
    elif score >= 4 or iron_armor >= 2:
        tier = 2
    else:
        tier = 1

    carried = parse_items(inv, 1)
    worn = with_own_chestplate(parse_items(eq, 2), carried)
    return PlayerGearProfile(
        gear_tier=tier,
        has_netherite=has_netherite,
        has_diamond=has_diamond,
        has_elytra=has_elytra,
        has_shield=has_shield,
        has_bow=has_bow,
        has_totem=has_totem,
        max_prot=max_prot,
        max_weapon_ench=max_ench,
        power=kit_power(worn, [i for i in carried if i.slot is not None and 0 <= i.slot <= 8]),
        armor_grade=armor_grade(worn),
    )


async def advance_world_era(
    memory: MemoryStore,
    gear: PlayerGearProfile,
    dim: str,
    ascension_clears: int = 0,
) -> tuple[str, bool]:
    """Advance global World Era monotonically based on genuine player progression."""
    current = (await memory.get_kv("world_era")) or "iron"
    target = current
    if gear.gear_tier >= 3 or dim == "minecraft:the_nether":
        target = _higher_era(target, "diamond")
    if dim == "minecraft:the_end" or gear.has_elytra:
        target = _higher_era(target, "end")
    if gear.gear_tier >= 5 or ascension_clears >= 1:
        target = _higher_era(target, "ascendant")

    if target != current:
        await memory.set_kv("world_era", target)
        return target, True
    return current, False


def _higher_era(a: str, b: str) -> str:
    ia = ERA_ORDER.index(a) if a in ERA_ORDER else 0
    ib = ERA_ORDER.index(b) if b in ERA_ORDER else 0
    return ERA_ORDER[max(ia, ib)]


def counter_items(cfg: dict[str, Any], eq: dict[str, str], hotbar: dict[str, str], policy: dict[str, Any], effective_tier: int) -> None:
    """What the NPC has learned to bring against this player: tricks, not strength. Fills free slots of `hotbar`."""
    # Counter-Shield: Equip Shield-Breaking Axe in hotbar.3
    if policy.get("axe_shield_break"):
        axe = "minecraft:netherite_axe" if effective_tier >= 5 else ("minecraft:diamond_axe" if effective_tier >= 3 else "minecraft:iron_axe")
        hotbar["hotbar.3"] = f'{axe}[minecraft:enchantments={{"minecraft:sharpness":2}}]'

    # Counter-Bow / Anti-Pillar: Equip Ender Pearls in hotbar.4
    if policy.get("use_ender_pearl"):
        pearl_cnt = 3 if (cfg.get("combat_style") == "voidwalker" or effective_tier >= 5) else 2
        hotbar["hotbar.4"] = f"minecraft:ender_pearl {pearl_cnt}"

    # Counter-Pillar: Equip backup Bow + Arrows in hotbar.1 & inventory.0 for melee NPCs
    if policy.get("anti_pillar_bow") and "hotbar.1" not in hotbar and cfg.get("combat_style") != "cleric":
        pwr = 3 if effective_tier >= 4 else 2
        hotbar["hotbar.1"] = f'minecraft:bow[minecraft:enchantments={{"minecraft:power":{pwr},"minecraft:punch":1}}]'
        hotbar["inventory.0"] = "minecraft:arrow 48"

    # v3/v4.5 Counter-Loadout items (Multishot Crossbow, Mace Smash + Wind Charge, Kinetic Spear, Cobweb, Water MLG)
    if policy.get("use_crossbow_burst") and "hotbar.5" not in hotbar and cfg.get("combat_style") != "cleric":
        hotbar["hotbar.5"] = 'minecraft:crossbow[minecraft:enchantments={"minecraft:multishot":1,"minecraft:quick_charge":2}]'
        if "inventory.0" not in hotbar:
            hotbar["inventory.0"] = "minecraft:arrow 32"
    if policy.get("use_mace_smash") and "hotbar.5" not in hotbar and cfg.get("combat_style") not in {"cleric", "archer"}:
        hotbar["hotbar.5"] = 'minecraft:mace[minecraft:enchantments={"minecraft:breach":2,"minecraft:density":1}]'
        hotbar.setdefault("hotbar.8", "minecraft:wind_charge 4")
    if policy.get("use_spear_charge") and "hotbar.6" not in hotbar and cfg.get("combat_style") not in {"cleric", "archer"}:
        spear_mat = "minecraft:diamond_spear" if effective_tier >= 4 else "minecraft:iron_spear"
        hotbar["hotbar.6"] = f'{spear_mat}[minecraft:enchantments={{"minecraft:lunge":1,"minecraft:sharpness":2}}]'
    if policy.get("use_cobweb_trap") and "hotbar.6" not in hotbar:
        hotbar["hotbar.6"] = "minecraft:cobweb 2"
    if policy.get("use_water_mlg") and "hotbar.7" not in hotbar and cfg.get("dimension", "minecraft:overworld") != "minecraft:the_nether":
        hotbar["hotbar.7"] = "minecraft:water_bucket 1"
    if policy.get("use_milk_cleanse") and "hotbar.7" not in hotbar:
        hotbar["hotbar.7"] = "minecraft:milk_bucket 1"
    if policy.get("anti_swarm_kit") and "mainhand" in eq and "sword" in eq["mainhand"] and "sweeping_edge" not in eq["mainhand"]:
        if "minecraft:enchantments={" in eq["mainhand"]:
            eq["mainhand"] = eq["mainhand"].replace('minecraft:enchantments={', 'minecraft:enchantments={"minecraft:sweeping_edge":2,', 1)
    if policy.get("use_wind_charge") and "hotbar.8" not in hotbar:
        hotbar["hotbar.8"] = "minecraft:wind_charge 4"

    # HP.2: Tier 2+ melee bandits carry an unenchanted backup Bow + 16 arrows so they can always answer kiting/pillars
    if (
        cfg.get("is_bandit", True)
        and int(cfg.get("tier", 1)) >= 2
        and cfg.get("combat_style") not in {"archer", "cleric"}
        and not any(w in str(v) for v in hotbar.values() for w in ("bow", "crossbow", "trident"))
    ):
        bow_slot = next(
            (s for s in ("hotbar.1", "hotbar.8", "hotbar.7", "hotbar.6", "hotbar.5", "hotbar.4", "hotbar.3") if s not in hotbar),
            None,
        )
        if bow_slot:
            hotbar[bow_slot] = "minecraft:bow"
            if "inventory.0" not in hotbar:
                hotbar["inventory.0"] = "minecraft:arrow 16"
            elif "inventory.1" not in hotbar:
                hotbar["inventory.1"] = "minecraft:arrow 16"


def build_adaptive_loadout(
    cfg: dict[str, Any],
    gear: PlayerGearProfile,
    policy: dict[str, Any],
    adaptation_level: int = 0,
    nemesis_rank: int = 0,
    ascension_tier: int = 0,
    world_difficulty: str = "normal",
    player_win_rate: float | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    """Scale NPC armor, weapons, stats & counter-items cleanly for current World Difficulty,
    Player Gear Tier (supports BOTH up-scaling and down-scaling!), Dynamic Win-Rate Elo, & Policy.
    """
    eq = dict(cfg.get("equipment", {}))
    hotbar = dict(cfg.get("hotbar", {}))
    stats = dict(cfg)

    diff_key = str(world_difficulty or "normal").strip().lower()
    dprof = DIFFICULTY_PROFILES.get(diff_key, DIFFICULTY_PROFILES["normal"])

    # Dynamic Elo adjustment: nudge NPC power gently (+/- 14%) toward the difficulty's target win rate!
    elo_mult = 1.0
    if player_win_rate is not None:
        delta_wr = player_win_rate - dprof["target_win_rate"]
        # Positive delta_wr = player winning too easily -> bump NPC slightly; negative = soften slightly
        elo_mult = max(0.84, min(1.16, 1.0 + delta_wr * 0.45))
    stats["elo_mult"] = round(elo_mult, 4)

    base_tier = int(cfg.get("tier", 1))
    tier_diff = gear.gear_tier - base_tier  # Can be NEGATIVE (allows fair downscaling for early players!)
    effective_tier = max(1, min(6, gear.gear_tier + (1 if nemesis_rank >= 2 else 0) + (1 if ascension_tier >= 4 else 0)))

    # 1. Scale HP, Armor & attack damage cleanly (supports downscaling + world difficulty + Elo)
    base_hp = float(cfg.get("max_health", 26))
    gear_delta_hp = tier_diff * 5.0 if tier_diff >= 0 else max(-12.0, tier_diff * 4.5)
    adapt_bonus_hp = min(10, adaptation_level) * 1.4 + nemesis_rank * 4.0 + ascension_tier * 6.0
    raw_hp = (base_hp + gear_delta_hp + adapt_bonus_hp) * dprof["hp_mult"] * elo_mult
    stats["max_health"] = round(max(16.0, min(105.0, raw_hp)), 1)

    raw_armor = (float(cfg.get("bonus_armor", 1.5)) + tier_diff * 0.7 + nemesis_rank * 0.8 + dprof["armor_delta"]) * elo_mult
    stats["bonus_armor"] = round(max(0.0, min(9.0, raw_armor)), 2)

    raw_dmg = (float(cfg.get("player_attack_damage", 1.2)) + tier_diff * 0.25 + nemesis_rank * 0.3) * dprof["dmg_mult"] * elo_mult
    stats["player_attack_damage"] = round(max(0.6, min(4.5, raw_dmg)), 2)

    # Keep player movement speed strictly within realistic human athletic bounds (0.100..0.114)
    stats["player_move_speed"] = min(0.114, float(cfg.get("player_move_speed", 0.104)) + min(10, adaptation_level) * 0.0008)

    # Downscale overpowered gear if player is still in Leather/Iron (Tier 1-2) and not in Ascension Trial
    if gear.gear_tier <= 2 and ascension_tier == 0 and nemesis_rank == 0 and diff_key in {"easy", "normal"}:
        if "diamond" in str(eq.get("mainhand", "")) or "netherite" in str(eq.get("mainhand", "")):
            eq["mainhand"] = "minecraft:iron_sword"
        for slot_k in ("chest", "legs", "feet"):
            if "diamond" in str(eq.get(slot_k, "")) or "netherite" in str(eq.get(slot_k, "")):
                eq[slot_k] = f"minecraft:iron_{'chestplate' if slot_k == 'chest' else ('leggings' if slot_k == 'legs' else 'boots')}"

    # 2. Upgrade gear tier when facing Diamond / Netherite Endgame players so fights stay thrilling
    if gear.gear_tier >= 5 or ascension_tier >= 3:
        prot = 4 if (gear.gear_tier >= 5 and (adaptation_level >= 3 or ascension_tier >= 4)) else 3
        sharp = 4 if (gear.gear_tier >= 5 or ascension_tier >= 3) else 3
        eq["head"] = f'minecraft:netherite_helmet[minecraft:enchantments={{"minecraft:protection":{prot}}}]' if effective_tier >= 5 else f'minecraft:diamond_helmet[minecraft:enchantments={{"minecraft:protection":{prot}}}]'
        eq["chest"] = f'minecraft:netherite_chestplate[minecraft:enchantments={{"minecraft:protection":{prot}}}]' if effective_tier >= 5 else f'minecraft:diamond_chestplate[minecraft:enchantments={{"minecraft:protection":{prot}}}]'
        eq["legs"] = f'minecraft:diamond_leggings[minecraft:enchantments={{"minecraft:protection":{prot}}}]'
        eq["feet"] = f'minecraft:diamond_boots[minecraft:enchantments={{"minecraft:protection":{prot},"minecraft:feather_falling":3}}]'
        if cfg.get("combat_style") != "archer":
            weapon = "minecraft:netherite_sword" if effective_tier >= 5 else "minecraft:diamond_sword"
            eq["mainhand"] = f'{weapon}[minecraft:enchantments={{"minecraft:sharpness":{sharp},"minecraft:fire_aspect":1}}]'
        else:
            hotbar["hotbar.1"] = f'minecraft:bow[minecraft:enchantments={{"minecraft:power":{min(5, sharp + 1)},"minecraft:punch":1,"minecraft:flame":1}}]'
    elif gear.gear_tier == 4 and base_tier <= 2:
        eq["chest"] = 'minecraft:diamond_chestplate[minecraft:enchantments={"minecraft:protection":2}]'
        eq["head"] = 'minecraft:diamond_helmet[minecraft:enchantments={"minecraft:protection":2}]'
        if cfg.get("combat_style") != "archer":
            eq["mainhand"] = 'minecraft:diamond_sword[minecraft:enchantments={"minecraft:sharpness":2}]'

    counter_items(cfg, eq, hotbar, policy, effective_tier)

    # Golden Apples — placed AFTER all counter-loadout slots (water/milk/wind charges) so nothing overwrites them or potions!
    if cfg.get("combat_style") != "cleric":
        gapple_cap = int(dprof["gapple_cap"])
        gapple_count = min(gapple_cap, 1 + (1 if effective_tier >= 3 else 0) + (1 if (adaptation_level >= 3 or nemesis_rank >= 1) else 0))
        gapple_slot = next(
            (s for s in ("hotbar.2", "hotbar.8", "hotbar.7", "hotbar.6", "hotbar.5", "hotbar.4", "hotbar.3", "hotbar.1") if s not in hotbar),
            None,
        )
        if gapple_slot:
            hotbar[gapple_slot] = f"minecraft:golden_apple {gapple_count}"

    # Endgame Prestige: Totem of Undying in offhand for Mythic / High-Adaptation Bosses (if no Shield)
    if (
        (gear.gear_tier >= 5 or ascension_tier >= 3)
        and (adaptation_level >= 5 or nemesis_rank >= 2 or ascension_tier >= 4)
        and "offhand" not in eq
    ):
        eq["offhand"] = "minecraft:totem_of_undying"

    return eq, hotbar, stats


# =============================================================================
# Offline-First Self-Learning Policy Optimizer (Harness Keep-or-Mutate Loop)
# =============================================================================
async def process_match_report(
    memory: MemoryStore,
    npc_id: str,
    npc_name: str,
    style: str,
    report: dict[str, Any],
) -> dict[str, Any]:
    """Immediately evaluate match fitness and evolve counter-tactics (100% offline-capable!).

    Also enqueues an async LLM Strategic Reflection job into SQLite `reflection_queue`
    so `qwen4-35b-npc` can enrich the NPC's memory & taunt when online & idle.
    """
    player = str(report.get("player", "unknown"))
    bot_won = bool(report.get("won", False))
    duration = float(report.get("duration", 10.0))
    dmg_dealt = float(report.get("dmgDealt", 0.0))
    melee_dmg = float(report.get("meleeDmg", 0.0))
    ranged_dmg = float(report.get("rangedDmg", 0.0))
    blocks = int(report.get("blocks", 0))
    avg_dist = float(report.get("avgDist", 4.0))
    height_diff = float(report.get("heightDiff", 0.0))
    unused_gapples = int(report.get("unusedGapples", 0))
    used_fire = bool(report.get("usedFire", False))
    sprinted_away = bool(report.get("sprintedAway", False))
    burst_dps = float(report.get("burstDps", 0.0))

    # Time in a cage or behind a door is no achievement: only seconds in which it fought or gave chase count
    states = report.get("states") or {}
    fought = float(states.get("CAN_HIT", 0.0)) + float(states.get("CHASING", 0.0)) if states else duration
    fitness = round(
        dmg_dealt * 2.0 + min(fought, 90.0) * 0.45 + (40.0 if bot_won else 0.0) - unused_gapples * 7.5,
        2,
    )

    existing = await memory.get_npc_tactics(npc_id, player)
    base_defaults = default_policy_for_style(style)
    if existing:
        adapt = int(existing["adaptation_level"])
        wins = int(existing["wins"])
        losses = int(existing["losses"])
        best_fit = float(existing["best_fitness"])
        cur_policy = {**base_defaults, **copy.deepcopy(existing["policy"])}
        prev_policy = copy.deepcopy(existing["prev_policy"]) if existing["prev_policy"] else None
    else:
        adapt = 0
        wins = 0
        losses = 0
        best_fit = 0.0
        cur_policy = copy.deepcopy(base_defaults)
        prev_policy = None

    prev_adapt = adapt
    old_policy_snapshot = copy.deepcopy(cur_policy)
    lessons: list[str] = []
    taunt = ""

    if bot_won:
        wins += 1
        best_fit = max(best_fit, fitness)
        if wins >= losses + 3 and adapt > 1:
            adapt -= 1
            cur_policy["gapple_hp"] = round(max(0.42, float(cur_policy["gapple_hp"]) - 0.04), 2)
        if player and player != "unknown":
            # Winning avenges part of the NPC's wounded pride (scaled by personality & current state)
            rel_w = await memory.get_relationship(npc_id, player)
            eff_g, _ = compute_grudge_shift(
                npc_id, "bot_won", -10, int(rel_w.get("grudge_score", 0)), int(rel_w.get("trust_score", 0))
            )
            await memory.adjust_grudge(npc_id, player, eff_g)
        lessons.append(f"Triumphed over {player} in {duration:.0f}s (fitness {fitness:.1f}); locking in winning tactics.")
        taunt = f"Back for another lesson, {player}? You fell to my blade once — and I still remember every flaw in your guard!"
    else:
        losses += 1
        if prev_policy and best_fit > 0.0 and fitness < (best_fit - 8.0):
            cur_policy = {**base_defaults, **copy.deepcopy(prev_policy)}
            lessons.append("Reverted weaker tactic regression before applying targeted counter.")
        else:
            best_fit = max(best_fit, fitness)

        # Raised Adaptation Cap: Lv.0 -> Lv.10!
        adapt = min(10, adapt + 1)

        # Progressive Counter-Mutations (cap at 2 major unlocks per defeat across 12-param Tactical Genome!)
        major_unlocks = 0
        if (ranged_dmg >= max(6.0, melee_dmg * 0.65) or avg_dist >= 9.5) and not cur_policy.get("use_ender_pearl"):
            cur_policy["use_ender_pearl"] = True
            cur_policy["strafe_flip"] = max(10, int(cur_policy["strafe_flip"]) - 3)
            major_unlocks += 1
            lessons.append(f"{player} leaned on ranged archery (avg dist {avg_dist:.1f}m) -> equipped Ender Pearls & tighter weave.")
            taunt = f"Your arrows won't keep me at bay twice, {player}! Watch the shadows close in!"

        if blocks >= 3 and not cur_policy.get("axe_shield_break") and major_unlocks < 2:
            cur_policy["axe_shield_break"] = True
            major_unlocks += 1
            lessons.append(f"{player} blocked heavily ({blocks}x) -> armed with Shield-Breaking Axe swap.")
            if not taunt:
                taunt = f"Hide behind your wooden shield again, {player} — I brought an axe just to splinter it!"

        if height_diff >= 1.6 and not cur_policy.get("anti_pillar_bow") and major_unlocks < 2:
            cur_policy["anti_pillar_bow"] = True
            cur_policy["use_ender_pearl"] = True
            major_unlocks += 1
            lessons.append(f"{player} fought from high pillar (+{height_diff:.1f}m) -> carrying Anti-Pillar Bow & Ender Pearls.")
            if not taunt:
                taunt = f"No high tower will save you this time, {player} — my bow and pearls reach the sky!"

        # Lv.4+ Advanced Counters: Wind Charge anti-pillar, Cobweb snare, Water extinguish/MLG, Crossbow burst, Bait & Retreat!
        if adapt >= 4 and height_diff >= 1.8 and not cur_policy.get("use_wind_charge") and major_unlocks < 2:
            cur_policy["use_wind_charge"] = True
            major_unlocks += 1
            lessons.append(f"{player} abused elevation (+{height_diff:.1f}m) -> unlocked Wind Charge leaps & knockback!")
            if not taunt:
                taunt = f"Build thy towers high, {player} — the gale itself shall hurl me to thy perch!"

        if adapt >= 3 and (sprinted_away or avg_dist >= 7.5) and not cur_policy.get("use_cobweb_trap") and major_unlocks < 2:
            cur_policy["use_cobweb_trap"] = True
            major_unlocks += 1
            lessons.append(f"{player} kited & disengaged -> unlocked Cobweb snare trap!")
            if not taunt:
                taunt = f"Run as fast as thy boots allow, {player} — cobwebs await thy next retreat!"

        if used_fire and not cur_policy.get("use_water_mlg") and major_unlocks < 2:
            cur_policy["use_water_mlg"] = True
            major_unlocks += 1
            lessons.append(f"{player} inflicted fire damage -> carrying Water Bucket to extinguish flames & MLG!")

        if adapt >= 5 and burst_dps >= 6.0 and not cur_policy.get("bait_and_retreat") and major_unlocks < 2:
            cur_policy["bait_and_retreat"] = True
            cur_policy["flank_aggression"] = round(min(0.95, float(cur_policy.get("flank_aggression", 0.35)) + 0.15), 2)
            major_unlocks += 1
            lessons.append(f"{player} dealt heavy burst DPS ({burst_dps:.1f}) -> enabled Bait-and-Retreat & sharper flanking.")

        if adapt >= 6 and not cur_policy.get("use_crossbow_burst") and major_unlocks < 2:
            cur_policy["use_crossbow_burst"] = True
            major_unlocks += 1
            lessons.append("Master adaptation -> added Multishot Quick-Charge Crossbow volley.")

        # v4.5 MC 26.4.1 Weapon Unlocks: Kinetic Spear Charge against kiters & Wind-Charge Mace Smash against armored tanks!
        if adapt >= 2 and (sprinted_away or avg_dist >= 8.0) and not cur_policy.get("use_spear_charge") and major_unlocks < 2:
            cur_policy["use_spear_charge"] = True
            major_unlocks += 1
            lessons.append(f"{player} kited at range ({avg_dist:.1f}m) -> unlocked Kinetic Spear Charge & Lunge!")
        if adapt >= 4 and burst_dps <= 5.5 and melee_dmg >= 10.0 and not cur_policy.get("use_mace_smash") and major_unlocks < 2:
            cur_policy["use_mace_smash"] = True
            cur_policy["use_wind_charge"] = True
            major_unlocks += 1
            lessons.append(f"{player} traded heavy armored melee -> unlocked Wind-Charge + Breach Mace Smash!")

        if unused_gapples > 0:
            cur_policy["gapple_hp"] = round(min(0.66, float(cur_policy["gapple_hp"]) + 0.07), 2)
            lessons.append(f"Fell with {unused_gapples} unused Golden Apple(s) -> raised heal threshold to {int(cur_policy['gapple_hp']*100)}%.")

        # Harness v4 (HP.2 P-7): Granular Anti-Cheese — kiting, ranged bow, drowning, fall, or neutral leave are FAIR DUEL!
        dmg_by_type = report.get("dmgByType") or {}
        vehicle_traps = int(report.get("vehicleTraps", 0))
        lava_pushed_dmg = float(report.get("lavaPushedDmg", 0.0))
        combat_box_breaks = int(report.get("combatBoxBreaks", 0))
        explosion_dmg = sum(
            float(v) for k, v in dmg_by_type.items() if any(x in str(k).lower() for x in ("explosion", "badrespawnpoint"))  # beds, anchors
        )
        box_trap_dmg = sum(float(v) for k, v in dmg_by_type.items() if str(k).lower() in {"inwall", "cramming"})  # cold is no box
        magic_dmg = sum(float(v) for k, v in dmg_by_type.items() if any(m in str(k).lower() for m in ("magic", "wither", "poison", "dragon")))
        wolf_dmg = float(dmg_by_type.get("wolf_owner", 0.0))

        grudge_event = "fair_duel"
        grudge_delta = 8
        grudge_reason = "bested me in a fierce duel"
        if vehicle_traps > 0:
            lessons.append(f"{player} attempted vehicle/boat trap ({vehicle_traps}x) -> staying agile & breaking vehicles.")
            grudge_event, grudge_delta, grudge_reason = "cheese", 28, "trapped me in a boat like a coward"
        if combat_box_breaks > 0 or box_trap_dmg >= 6.0 or lava_pushed_dmg >= 6.0:
            cur_policy["use_ender_pearl"] = True
            lessons.append(
                f"{player} used real box/lava trap cheese (boxBreaks={combat_box_breaks}, boxDmg={box_trap_dmg:.1f}, lavaPush={lava_pushed_dmg:.1f}) -> unlocking Pearl escape."
            )
            grudge_event, grudge_delta, grudge_reason = "cheese", max(grudge_delta, 32), "trapped me in a box or shoved me into lava"
            if not taunt:
                taunt = f"Traps and lava pits won't hold me next time, {player} — fight in the open!"
        if explosion_dmg >= 8.0:
            cur_policy["use_crossbow_burst"] = True
            lessons.append(f"{player} used explosive burst ({explosion_dmg:.1f} dmg: Bed/Crystal/TNT) -> keeping mid-range pressure.")
            if grudge_event != "cheese" or grudge_delta < 22:
                grudge_event, grudge_delta, grudge_reason = "cheese", 22, "ambushed me with cheap explosives"
        if magic_dmg >= 6.0 and not cur_policy.get("use_milk_cleanse"):
            cur_policy["use_milk_cleanse"] = True
            lessons.append(f"{player} inflicted potion/magic debuffs ({magic_dmg:.1f} dmg) -> carrying Milk Bucket to cleanse poison & wither!")
        if wolf_dmg >= 6.0:
            cur_policy["use_cobweb_trap"] = True
            cur_policy["anti_swarm_kit"] = True
            lessons.append(f"{player} relied on tamed Wolf pack ({wolf_dmg:.1f} dmg) -> unlocked Sweeping Edge anti-swarm blade & snare trap!")
            if grudge_event != "cheese" or grudge_delta < 22:
                grudge_event, grudge_delta, grudge_reason = "cheese", 22, "sicced a pack of hounds on me instead of fighting fair"

        if player and player != "unknown":
            rel_d = await memory.get_relationship(npc_id, player)
            eff_g, honor_trust = compute_grudge_shift(
                npc_id,
                grudge_event,
                grudge_delta,
                int(rel_d.get("grudge_score", 0)),
                int(rel_d.get("trust_score", 0)),
            )
            await memory.adjust_grudge(npc_id, player, eff_g, grudge_reason if eff_g > 0 else "")
            if honor_trust > 0:
                await memory.touch_relationship(npc_id, player, trust_delta=honor_trust)
                await memory.add_memory(
                    npc_id,
                    player,
                    f"{player} defeated me cleanly in an honorable duel — earned my respect as a warrior.",
                    importance=7,
                    category="episodic",
                    tags=["honor", "duel", "respect"],
                )

        if duration < 18.0 or not lessons:
            cur_policy["crit_chance"] = round(min(0.66, float(cur_policy["crit_chance"]) + 0.05), 2)
            cur_policy["strafe_flip"] = max(9, int(cur_policy["strafe_flip"]) - 2)
            lessons.append(f"{player} overwhelmed quickly ({duration:.0f}s) -> sharpened jump-crits & erratic circle-strafe.")
            if not taunt:
                taunt = f"You beat me before, {player}, yet I studied every swing. Let us see if your steel holds now!"

    lesson_summary = " ".join(lessons)[:280]
    await memory.upsert_npc_tactics(
        npc_id,
        player,
        adaptation_level=adapt,
        wins=wins,
        losses=losses,
        best_fitness=best_fit,
        last_fitness=fitness,
        policy=cur_policy,
        prev_policy=old_policy_snapshot,
        lesson_note=lesson_summary,
        custom_taunt=taunt,
    )
    await memory.record_match_history(npc_id, player, bot_won, fitness, report, old_policy_snapshot)
    await memory.add_memory(
        npc_id,
        player,
        f"[Combat Lesson Lv.{adapt}] {lesson_summary}",
        importance=8,
        category="combat",
        tags=["combat", "pvp", npc_id, player.lower()],
        pinned=(adapt >= 4),
    )

    # Faction Hive-Mind Sharing: propagate learned counter-tactics across the entire faction!
    faction = get_npc_faction(npc_id)
    if faction:
        await memory.upsert_faction_intel(
            faction,
            player,
            shared_policy=cur_policy,
            lesson=lesson_summary,
            source_npc=npc_name,
            increment_defeat=(not bot_won),
        )

    await memory.enqueue_reflection(
        npc_id,
        npc_name,
        player,
        {
            "report": report,
            "fitness": fitness,
            "adaptation_level": adapt,
            "policy": cur_policy,
            "offline_lesson": lesson_summary,
            "faction": faction,
        },
    )

    log.info(
        "Combat Harness updated %s vs %s: won=%s fitness=%.1f adapt=Lv.%d policy=%s",
        npc_id,
        player,
        bot_won,
        fitness,
        adapt,
        cur_policy,
    )
    return {
        "adaptation_level": adapt,
        "adapted_up": adapt > prev_adapt,
        "fitness": fitness,
        "policy": cur_policy,
        "lesson": lesson_summary,
        "taunt": taunt,
    }


HARNESS_STRATEGIC_SCHEMA: dict[str, Any] = {
    "name": "combat_harness_strategy",
    "strict": False,
    "schema": {
        "type": "object",
        "properties": {
            "analysis": {"type": "string"},
            "policy_patch": {
                "type": "object",
                "properties": {
                    "gapple_hp": {"type": "number"},
                    "crit_chance": {"type": "number"},
                    "strafe_flip": {"type": "integer"},
                    "axe_shield_break": {"type": "boolean"},
                    "use_ender_pearl": {"type": "boolean"},
                    "anti_pillar_bow": {"type": "boolean"},
                    "use_cobweb_trap": {"type": "boolean"},
                    "use_water_mlg": {"type": "boolean"},
                    "use_wind_charge": {"type": "boolean"},
                    "use_crossbow_burst": {"type": "boolean"},
                    "bait_and_retreat": {"type": "boolean"},
                    "flank_aggression": {"type": "number"},
                },
            },
            "lesson": {"type": "string"},
            "taunt": {"type": "string"},
            "dossier_summary": {"type": "string"},
            "playstyle_tags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["analysis", "policy_patch", "lesson", "taunt"],
    },
}


def sanitize_policy_patch(base_policy: dict[str, Any], patch: dict[str, Any] | None) -> dict[str, Any]:
    """Clamp LLM-proposed 12-param policy mutations strictly inside fair human PvP bounds."""
    merged = copy.deepcopy(base_policy)
    if not isinstance(patch, dict):
        return merged
    if "gapple_hp" in patch:
        try:
            merged["gapple_hp"] = round(max(0.30, min(0.68, float(patch["gapple_hp"]))), 2)
        except (TypeError, ValueError):
            pass
    if "crit_chance" in patch:
        try:
            merged["crit_chance"] = round(max(0.15, min(0.68, float(patch["crit_chance"]))), 2)
        except (TypeError, ValueError):
            pass
    if "strafe_flip" in patch:
        try:
            merged["strafe_flip"] = max(9, min(40, int(patch["strafe_flip"])))
        except (TypeError, ValueError):
            pass
    if "flank_aggression" in patch:
        try:
            merged["flank_aggression"] = round(max(0.0, min(1.0, float(patch["flank_aggression"]))), 2)
        except (TypeError, ValueError):
            pass
    for bkey in (
        "axe_shield_break",
        "use_ender_pearl",
        "anti_pillar_bow",
        "use_cobweb_trap",
        "use_water_mlg",
        "use_wind_charge",
        "use_crossbow_burst",
        "bait_and_retreat",
    ):
        if bkey in patch and isinstance(patch[bkey], bool):
            merged[bkey] = patch[bkey]
    return merged


async def drain_one_reflection(memory: MemoryStore, brain: LLMBrain) -> bool:
    """Core LLM Multi-Match Strategic Reasoning Worker (12-match history + Faction Hive-Mind + Dossier)."""
    if not brain.is_ready:
        return False
    job = await memory.pop_next_reflection()
    if not job:
        return False

    job_id = int(job["id"])
    job_type = str(job.get("job_type", "combat"))
    npc_id = job["npc_id"]
    npc_name = job["npc_name"]
    player = job["player"]
    data = job["match"]

    if job_type == "memory":
        return await _run_memory_consolidation(memory, brain, job_id, npc_id, npc_name, player)

    history = await memory.get_recent_match_history(npc_id, player, limit=12)
    all_player_hist = await memory.get_player_all_match_history(player, limit=12)
    dossier = await memory.get_player_dossier(player)
    tactics = await memory.get_npc_tactics(npc_id, player)
    nem = await memory.get_nemesis(npc_id, player)
    faction = data.get("faction") or get_npc_faction(npc_id)
    f_intel = await memory.get_faction_intel(faction, player) if faction else None

    system_prompt = (
        f"You are the Grand Tactical PvP Strategist for {npc_name} (Western High Fantasy warrior in Valoria) "
        f"analyzing up to 12 matches of Minecraft PvP telemetry against {player}.\n"
        "TASK:\n"
        "1. Diagnose root-cause patterns across duels (bow kiting, shield turtling, pillar cheesing, fire aspect, "
        "sprint escapes, melee burst, late Golden Apple timing) in `analysis` (<= 180 chars).\n"
        "2. Propose an improved 12-param `policy_patch` bounded strictly to fair human PvP limits:\n"
        "   - gapple_hp: float 0.30..0.68 | crit_chance: float 0.15..0.68 | strafe_flip: int 9..40 | flank_aggression: float 0.0..1.0\n"
        "   - booleans: axe_shield_break, use_ender_pearl, anti_pillar_bow, use_cobweb_trap, use_water_mlg, use_wind_charge, use_crossbow_burst, bait_and_retreat\n"
        "3. Write a concise tactical memory in `lesson` (<= 160 chars) & a fierce Western High Fantasy rematch taunt in `taunt` (<= 185 chars).\n"
        "4. Update `dossier_summary` (1-2 sentences describing this player's overall fighting style) & `playstyle_tags` (2-5 short tags).\n"
        "RETURN STRICTLY ONE VALID JSON OBJECT."
    )
    user_ctx = (
        f"Latest Match Telemetry vs {player}: {json.dumps(data.get('report', {}))}\n"
        f"NPC Multi-Match History (up to 12 duels): {json.dumps(history[-10:])}\n"
        f"Cross-Faction Matches vs {player}: {len(all_player_hist)} recorded | Existing Dossier: {dossier['summary'] or 'None'}\n"
        f"Faction ({faction or 'independent'}) Shared Intel: {json.dumps((f_intel or {}).get('shared_lessons', [])[-3:])}\n"
        f"Current Adaptation: Lv.{data.get('adaptation_level', 1)}/10 | Nemesis Rank: {nem['rank'] if nem else 0}\n"
        f"Current Active Policy: {json.dumps(tactics['policy'] if tactics else data.get('policy', {}))}\n"
        f"Offline Heuristic Baseline Note: {data.get('offline_lesson', '')}"
    )

    await memory.mark_reflection_attempt(job_id)
    try:
        parsed, provider = await brain.reason_json(
            system_prompt=system_prompt,
            user_context=user_ctx,
            max_tokens=480,
            temperature=0.40,
            json_schema=HARNESS_STRATEGIC_SCHEMA,
        )
        if not parsed:
            return False

        analysis = str(parsed.get("analysis", "")).strip()
        lesson = str(parsed.get("lesson", "")).strip() or analysis or data.get("offline_lesson", "")
        taunt = str(parsed.get("taunt", "")).strip()
        dossier_sum = str(parsed.get("dossier_summary", "")).strip()
        tags = parsed.get("playstyle_tags") if isinstance(parsed.get("playstyle_tags"), list) else []
        raw_patch = parsed.get("policy_patch")

        if tactics:
            new_policy = sanitize_policy_patch(tactics["policy"], raw_patch)
            await memory.upsert_npc_tactics(
                npc_id,
                player,
                adaptation_level=int(tactics["adaptation_level"]),
                wins=int(tactics["wins"]),
                losses=int(tactics["losses"]),
                best_fitness=float(tactics["best_fitness"]),
                last_fitness=float(tactics["last_fitness"]),
                policy=new_policy,
                prev_policy=tactics["policy"],
                lesson_note=f"[{provider}] {lesson}"[:280],
                custom_taunt=(taunt or tactics.get("custom_taunt", ""))[:220],
            )
            await memory.add_memory(
                npc_id,
                player,
                f"[LLM:{provider} Strategy] {lesson}",
                importance=9,
                category="combat",
                tags=["strategy", "combat", npc_id, faction or "solo"] + [str(t) for t in tags[:3]],
                pinned=True,
            )
            if faction:
                await memory.upsert_faction_intel(
                    faction,
                    player,
                    shared_policy=new_policy,
                    lesson=lesson,
                    source_npc=npc_name,
                    increment_defeat=False,
                )
            if dossier_sum:
                await memory.upsert_player_dossier(player, dossier_sum, tags)
            await memory.mark_reflection_done(job_id)
            log.info(
                "Core LLM Strategic Analysis [%s] upgraded %s (faction=%s) vs %s | adapt=Lv.%d",
                provider,
                npc_id,
                faction or "none",
                player,
                int(tactics["adaptation_level"]),
            )
            return True
    except Exception as exc:  # noqa: BLE001
        log.debug("Strategic LLM analysis skipped for job %d: %s", job_id, exc)
    return False


MEMORY_CONSOLIDATION_SCHEMA: dict[str, Any] = {
    "name": "npc_memory_consolidation",
    "strict": False,
    "schema": {
        "type": "object",
        "properties": {
            "mood": {"type": "string", "enum": ["warm", "respectful", "amused", "neutral", "wary", "hostile", "grateful"]},
            "trust_delta": {"type": "integer"},
            "impression": {"type": "string"},
            "facts": {"type": "array", "items": {"type": "string"}},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["mood", "impression", "facts"],
    },
}


async def _run_memory_consolidation(
    memory: MemoryStore,
    brain: LLMBrain,
    job_id: int,
    npc_id: str,
    npc_name: str,
    player: str,
) -> bool:
    """Distill recent raw conversations into a rich personal impression + biographical known_facts + bilingual FTS5 tags."""
    turns = await memory.get_recent_turns(npc_id, player, limit=14)
    rel = await memory.get_relationship(npc_id, player)
    old_mems = await memory.recall_memories(npc_id, player, limit=8)
    if not turns:
        await memory.mark_reflection_done(job_id)
        return False

    system_prompt = (
        f"You are consolidating human-like long-term biographical memory for {npc_name} (Western High Fantasy NPC in Valoria) "
        f"about the player {player}.\n"
        "From their recent dialogue and prior impression, return STRICT JSON:\n"
        '  {"mood": "warm|respectful|amused|neutral|wary|hostile|grateful",\n'
        '   "trust_delta": -5..5,\n'
        '   "impression": "2-3 vivid sentences describing how this NPC personally views this player (<= 420 chars)",\n'
        '   "facts": ["1-3 crisp durable biographical facts (base landmarks, promises, favorite weapon, allies, playstyle)"],\n'
        '   "tags": ["2-5 bilingual/English search keywords for FTS5 associative recall"]}'
    )
    user_ctx = (
        f"Prior impression ({rel['familiarity']}, mood={rel['mood']}, trust={rel.get('trust_score', 0)}): {rel['impression_summary'] or 'None yet'}\n"
        f"Known biographical facts: {rel.get('known_facts', [])}\n"
        f"Prior memories: {old_mems}\n"
        f"Recent dialogue: {json.dumps(turns, ensure_ascii=False)}"
    )

    await memory.mark_reflection_attempt(job_id)
    try:
        parsed, provider = await brain.reason_json(
            system_prompt=system_prompt,
            user_context=user_ctx,
            max_tokens=420,
            temperature=0.35,
            json_schema=MEMORY_CONSOLIDATION_SCHEMA,
        )
        if not parsed:
            return False
        mood = str(parsed.get("mood", rel["mood"])).strip().lower() or "neutral"
        impression = str(parsed.get("impression", "")).strip()
        facts = parsed.get("facts") if isinstance(parsed.get("facts"), list) else []
        tags = parsed.get("tags") if isinstance(parsed.get("tags"), list) else []
        try:
            trust_delta = max(-5, min(5, int(parsed.get("trust_delta", 0))))
        except (TypeError, ValueError):
            trust_delta = 0

        if impression or facts:
            await memory.update_relationship_impression(
                npc_id,
                player,
                mood,
                impression or rel["impression_summary"],
                known_facts=[str(f) for f in facts[:3]],
                trust_delta=trust_delta,
            )
        for f in facts[:3]:
            fact_str = str(f).strip()
            if len(fact_str) >= 6:
                is_promise = any(w in fact_str.lower() for w in ("promise", "owed", "quest", "vow", "betray"))
                await memory.add_memory(
                    npc_id,
                    player,
                    fact_str,
                    importance=8 if is_promise else 7,
                    category="promise" if is_promise else "social",
                    tags=tags,
                    pinned=is_promise,
                )
        await memory.mark_reflection_done(job_id)
        log.info(
            "Memory consolidated [%s] for %s <-> %s (mood=%s, trust_delta=%+d): %s",
            provider,
            npc_id,
            player,
            mood,
            trust_delta,
            impression[:80],
        )
        return True
    except Exception as exc:  # noqa: BLE001
        log.debug("Memory consolidation skipped for job %d: %s", job_id, exc)
    return False
