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
from .memory_store import MemoryStore
from .rcon_client import AsyncRconClient

log = logging.getLogger("mc1.harness")

ERA_ORDER = ["iron", "diamond", "end", "ascendant"]
ERA_LABELS = {
    "iron": "Era I: The Iron Frontier",
    "diamond": "Era II: Age of Diamond & Brimstone",
    "end": "Era III: The Void Awakening (Outer Isles)",
    "ascendant": "Era IV: Ascendant Endgame (Mythic Trials)",
}

PROT_RE = re.compile(r'"minecraft:protection"\s*:\s*(\d+)')
SHARP_RE = re.compile(r'"minecraft:sharpness"\s*:\s*(\d+)')
POWER_RE = re.compile(r'"minecraft:power"\s*:\s*(\d+)')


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


def default_policy_for_style(style: str) -> dict[str, Any]:
    s = (style or "swordsman").lower()
    return {
        "gapple_hp": 0.45,
        "crit_chance": 0.42 if s == "voidwalker" else (0.38 if s in {"knight", "reaver"} else (0.18 if s == "archer" else 0.34)),
        "strafe_flip": 18 if s in {"rogue", "voidwalker"} else 24,
        "axe_shield_break": s in {"reaver", "knight"},
        "use_ender_pearl": s == "voidwalker",
        "anti_pillar_bow": s in {"archer", "voidwalker"},
    }


async def inspect_player_gear(rcon: AsyncRconClient, player: str) -> PlayerGearProfile:
    """Inspect player's actual equipped armor & hotbar to scale NPC power fairly."""
    try:
        eq = await rcon.command(f"data get entity {player} equipment")
        inv = await rcon.command(f"data get entity {player} Inventory")
    except Exception:  # noqa: BLE001
        return PlayerGearProfile(1, False, False, False, False, False, False, 0, 0)

    blob = f"{eq}\n{inv}".lower()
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


def build_adaptive_loadout(
    cfg: dict[str, Any],
    gear: PlayerGearProfile,
    policy: dict[str, Any],
    adaptation_level: int = 0,
    nemesis_rank: int = 0,
    ascension_tier: int = 0,
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    """Scale NPC armor, weapons, stats & counter-items cleanly for current player Gear Tier + Policy."""
    eq = dict(cfg.get("equipment", {}))
    hotbar = dict(cfg.get("hotbar", {}))
    stats = dict(cfg)

    base_tier = int(cfg.get("tier", 1))
    effective_tier = max(base_tier, gear.gear_tier) + (1 if nemesis_rank >= 2 else 0) + (1 if ascension_tier >= 4 else 0)
    effective_tier = min(6, effective_tier)

    # 1. Scale HP, Armor & subtle attack damage cleanly to match player gear + Nemesis + Ascension
    base_hp = float(cfg.get("max_health", 36))
    gear_bonus_hp = max(0, gear.gear_tier - base_tier) * 14.0
    adapt_bonus_hp = adaptation_level * 4.0 + nemesis_rank * 12.0 + ascension_tier * 10.0
    stats["max_health"] = min(180.0, base_hp + gear_bonus_hp + adapt_bonus_hp)
    stats["bonus_armor"] = min(14.0, float(cfg.get("bonus_armor", 3.0)) + max(0, gear.gear_tier - base_tier) * 1.5 + nemesis_rank * 1.5)
    stats["player_attack_damage"] = min(5.0, float(cfg.get("player_attack_damage", 1.5)) + max(0, gear.gear_tier - base_tier) * 0.4 + nemesis_rank * 0.4)
    # Keep player movement speed strictly within realistic human athletic bounds (0.100..0.114)
    stats["player_move_speed"] = min(0.114, float(cfg.get("player_move_speed", 0.104)) + adaptation_level * 0.001)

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

    # 3. Counter-Loadout items driven directly by the Self-Learning Combat Harness policy!
    # Golden Apples (hotbar.2 — unless Cleric uses hotbar.2 for debuff potions!)
    if cfg.get("combat_style") != "cleric":
        gapple_count = min(3, 1 + (1 if effective_tier >= 3 else 0) + (1 if (adaptation_level >= 3 or nemesis_rank >= 1) else 0))
        hotbar["hotbar.2"] = f"minecraft:golden_apple {gapple_count}"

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

    # Endgame Prestige: Totem of Undying in offhand for Mythic / High-Adaptation Bosses (if no Shield)
    if (
        (gear.gear_tier >= 5 or ascension_tier >= 3)
        and (adaptation_level >= 4 or nemesis_rank >= 2 or ascension_tier >= 4)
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

    fitness = round(
        dmg_dealt * 2.0 + min(duration, 90.0) * 0.45 + (40.0 if bot_won else 0.0) - unused_gapples * 7.5,
        2,
    )

    existing = await memory.get_npc_tactics(npc_id, player)
    if existing:
        adapt = int(existing["adaptation_level"])
        wins = int(existing["wins"])
        losses = int(existing["losses"])
        best_fit = float(existing["best_fitness"])
        cur_policy = copy.deepcopy(existing["policy"])
        prev_policy = copy.deepcopy(existing["prev_policy"]) if existing["prev_policy"] else None
    else:
        adapt = 0
        wins = 0
        losses = 0
        best_fit = 0.0
        cur_policy = default_policy_for_style(style)
        prev_policy = None

    old_policy_snapshot = copy.deepcopy(cur_policy)
    lessons: list[str] = []
    taunt = ""

    if bot_won:
        wins += 1
        # Keep winning policy as champion baseline!
        best_fit = max(best_fit, fitness)
        # Gentle anti-stomp equilibrium: if NPC dominates >= 2 more wins than losses, ease adapt by 1 (never below 1)
        if wins >= losses + 2 and adapt > 1:
            adapt -= 1
            cur_policy["gapple_hp"] = round(max(0.45, float(cur_policy["gapple_hp"]) - 0.04), 2)
        lessons.append(f"Triumphed over {player} in {duration:.0f}s (fitness {fitness:.1f}); locking in winning tactics.")
        taunt = f"Back for another lesson, {player}? You fell to my blade once — and I still remember every flaw in your guard!"
    else:
        losses += 1
        # Harness Keep-or-Revert gate: if latest mutation performed noticeably worse, revert before mutating!
        if prev_policy and best_fit > 0.0 and fitness < (best_fit - 8.0):
            cur_policy = copy.deepcopy(prev_policy)
            lessons.append("Reverted weaker tactic regression before applying targeted counter.")
        else:
            best_fit = max(best_fit, fitness)

        adapt = min(5, adapt + 1)

        # Progressive Counter-Mutations (cap at 2 new major counter unlocks per defeat for an exciting evolution curve)
        major_unlocks = 0
        if (ranged_dmg >= max(6.0, melee_dmg * 0.65) or avg_dist >= 9.5) and not cur_policy.get("use_ender_pearl"):
            cur_policy["use_ender_pearl"] = True
            cur_policy["strafe_flip"] = max(12, int(cur_policy["strafe_flip"]) - 3)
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

        if unused_gapples > 0:
            cur_policy["gapple_hp"] = round(min(0.62, float(cur_policy["gapple_hp"]) + 0.08), 2)
            lessons.append(f"Fell with {unused_gapples} unused Golden Apple(s) -> raised heal threshold to {int(cur_policy['gapple_hp']*100)}%.")

        if duration < 18.0 or not lessons:
            cur_policy["crit_chance"] = round(min(0.58, float(cur_policy["crit_chance"]) + 0.06), 2)
            cur_policy["strafe_flip"] = max(11, int(cur_policy["strafe_flip"]) - 3)
            lessons.append(f"{player} overwhelmed quickly ({duration:.0f}s) -> sharpened jump-crits & faster circle-strafe.")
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
    await memory.add_memory(npc_id, player, f"[Combat Lesson Lv.{adapt}] {lesson_summary}", importance=8)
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
        "fitness": fitness,
        "policy": cur_policy,
        "lesson": lesson_summary,
        "taunt": taunt,
    }


async def drain_one_reflection(memory: MemoryStore, brain: LLMBrain) -> bool:
    """Deferred low-priority LLM reflection worker: enriches 1 queued match when GPU is free."""
    if not brain.is_ready:
        return False
    job = await memory.pop_next_reflection()
    if not job:
        return False

    job_id = int(job["id"])
    npc_id = job["npc_id"]
    npc_name = job["npc_name"]
    player = job["player"]
    data = job["match"]

    system_prompt = (
        f"You are {npc_name}, a Western High Fantasy warrior in Valoria reflecting on your recent duel with {player}.\n"
        "Write ONE fierce, memorable rematch taunt (<= 170 chars, authentic High Fantasy English) referencing how the duel went "
        "and how you adapted your tactics, plus a crisp 1-sentence tactical lesson (<= 140 chars) in `memory_note`.\n"
        'RETURN STRICTLY JSON: {"speech": "...", "emotion": "hostile|warning|amused", '
        '"action": {"tool": "none", "args": {}}, "reputation_delta": 0, "memory_note": "..."}'
    )
    user_ctx = (
        f"Duel telemetry vs {player}: {json.dumps(data.get('report', {}))}\n"
        f"Your new Adaptation Level: Lv.{data.get('adaptation_level', 1)}\n"
        f"Active counter-tactics: {json.dumps(data.get('policy', {}))}\n"
        f"Deterministic note: {data.get('offline_lesson', '')}"
    )

    await memory.mark_reflection_attempt(job_id)
    try:
        decision = await brain.decide(
            system_prompt=system_prompt,
            history=[],
            user_context=user_ctx,
            fallback_speech="",
            fallback_fn=None,
        )
        if decision.speech and len(decision.speech) >= 12:
            lesson = decision.memory_note or data.get("offline_lesson", "")
            await memory.update_tactics_reflection(npc_id, player, lesson, decision.speech)
            await memory.mark_reflection_done(job_id)
            log.info("Deferred LLM reflection enriched %s vs %s: %s", npc_id, player, decision.speech[:90])
            return True
    except Exception as exc:  # noqa: BLE001
        log.debug("Deferred reflection skipped for job %d: %s", job_id, exc)
    return False
