"""Randomized battle-worn loot generator & Tactical Combat AI for Valoria NPCs.

Features:
- Low drop-chance gear with randomized durability (15%-55% remaining) &
  randomized tier-appropriate enchantments to prevent NPC farming exploits.
- Anti-farm diminishing returns (recent kills reduce gear drop odds).
- Distinct multi-ability tactical combat loop per Roaming NPC (smoke bomb,
  shadow dash, archer blink, Sir Kaelen Phase 2 Enrage + Wraiths).
- Friendly & Merchant retaliation when struck by a player (Guild Guards,
  Blacksmith counter-strike, Alchemist hexes, Ranger bow defense).
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from typing import Any

from .rcon_client import AsyncRconClient, snbt_text

log = logging.getLogger("mc1.combat")

# Max durability values for vanilla gear (used to calculate worn `minecraft:damage` component)
ITEM_MAX_DURABILITY: dict[str, int] = {
    "minecraft:stone_sword": 131,
    "minecraft:iron_sword": 250,
    "minecraft:iron_axe": 250,
    "minecraft:diamond_sword": 1561,
    "minecraft:diamond_axe": 1561,
    "minecraft:netherite_sword": 2031,
    "minecraft:golden_axe": 32,
    "minecraft:bow": 384,
    "minecraft:crossbow": 465,
    "minecraft:leather_helmet": 55,
    "minecraft:leather_chestplate": 80,
    "minecraft:leather_leggings": 75,
    "minecraft:leather_boots": 65,
    "minecraft:chainmail_helmet": 165,
    "minecraft:chainmail_chestplate": 240,
    "minecraft:chainmail_leggings": 225,
    "minecraft:chainmail_boots": 195,
    "minecraft:golden_helmet": 77,
    "minecraft:golden_chestplate": 112,
    "minecraft:golden_leggings": 105,
    "minecraft:golden_boots": 91,
    "minecraft:iron_helmet": 165,
    "minecraft:iron_chestplate": 240,
    "minecraft:iron_leggings": 225,
    "minecraft:iron_boots": 195,
    "minecraft:diamond_helmet": 363,
    "minecraft:diamond_chestplate": 528,
    "minecraft:diamond_leggings": 495,
    "minecraft:diamond_boots": 429,
    "minecraft:shield": 336,
    "minecraft:turtle_helmet": 275,
    "minecraft:netherite_helmet": 407,
    "minecraft:netherite_chestplate": 592,
    "minecraft:netherite_leggings": 555,
    "minecraft:netherite_boots": 481,
    "minecraft:iron_spear": 250,
    "minecraft:diamond_spear": 1561,
}

# Weapons that take real progression to obtain: NPCs use them but never drop the worn copy.
HARD_TO_UNLOCK_GEAR = ("mace", "trident", "netherite_sword", "netherite_axe", "netherite_spear", "totem")

# Drop chance per worn piece, decided by its material (first match wins): the finer, the rarer.
WORN_DROP_CHANCES: tuple[tuple[str, float], ...] = (
    ("netherite", 0.03),
    ("diamond", 0.08),
    ("turtle", 0.08),
    ("iron", 0.18),
    ("golden", 0.22),
    ("chainmail", 0.22),
    ("", 0.30),
)

# The treasures a player only gets when he fought with a kit of his own that is up to them:
# (words in the item id, combat power, grade of his armour, grade of the foe's armour, both as in combat_power.armor_grade).
# First match wins. Netherite and Heavy Cores only come from foes in netherite; those dress like the player.
Standing = tuple[float, int, int]
BEST_NEEDS: Standing = (280.0, 3, 0)
NETHERITE_NEEDS: Standing = (280.0, 3, 4)
NOTHING: Standing = (0.0, 0, 0)
EARNED_WITH: tuple[tuple[tuple[str, ...], Standing], ...] = (
    (("netherite", "heavy_core", "ancient_debris"), NETHERITE_NEEDS),
    (("enchanted_golden_apple", "totem_of_undying"), BEST_NEEDS),
    (("diamond_", "trident", "mace", "shulker_shell", "heart_of_the_sea"), (170.0, 0, 0)),
)
BONUS_RARER = 0.5  # what a foe's own table says about an item of EARNED_WITH counts half


def _needs(item_id: str) -> Standing:
    name = item_id.partition("[")[0]
    return next((needs for words, needs in EARNED_WITH if any(w in name for w in words)), NOTHING)


def is_earned(item_id: str, standing: Standing) -> bool:
    """`standing`: combat power and armour grade the fight was won with, and the armour grade of the foe."""
    return all(has >= need for has, need in zip(standing, _needs(item_id), strict=True))


def holds_back(cfg: dict[str, Any], standing: Standing) -> bool:
    """This foe has netherite or a Heavy Core to give, and it was not a fight for that."""
    return any(_needs(str(d.get("item", ""))) == NETHERITE_NEEDS and not is_earned(str(d["item"]), standing)
               for d in (*cfg.get("gear_drops", []), *cfg.get("misc_drops", [])))


def _own_chance(entry: dict[str, Any], default: float) -> float:
    return float(entry.get("chance", default)) * (BONUS_RARER if _needs(str(entry.get("item", ""))) != NOTHING else 1.0)

XP_BY_TIER = {1: 15, 2: 30, 3: 60, 4: 110, 5: 200}


def pvp_defeat_xp(tier: int, *, nemesis_rank: int = 0, multiplier: float = 1.0) -> int:
    """Experience points for beating a PvP NPC: harder NPCs and higher Nemesis ranks give more."""
    base = XP_BY_TIER[max(1, min(5, int(tier)))]
    return max(1, int(base * (1.0 + 0.2 * max(0, min(5, nemesis_rank))) * multiplier))


FORM_SHOWS = 0.03  # a day this good or bad is announced and can be seen
GROUP_REWARD = {"easy": 0.8, "medium": 1.0, "hard": 1.2, "boss": 1.5}


def form_reward(form: float) -> float:
    """A strong day of the NPC pays up to a quarter more, a weak one as much less."""
    return 1.0 + 3.0 * form


def roll_worn_gear(equipment: dict[str, str], multiplier: float = 1.0) -> list[tuple[str, int, str]]:
    """Roll every piece the NPC is wearing on its own, so a full set is possible. Drops are battle-worn."""
    drops: list[tuple[str, int, str]] = []
    for spec in equipment.values():
        base, _, comps = str(spec).strip().partition("[")
        name = base.removeprefix("minecraft:")
        if not name or _is_hard_to_unlock(name):
            continue
        levels = sum(int(n) for n in re.findall(r'"minecraft:\w+":\s*(\d+)', comps))
        chance = next(c for key, c in WORN_DROP_CHANCES if key in name) / (1.0 + 0.1 * levels) * multiplier
        if random.random() > chance:
            continue
        label = name.replace("_", " ")
        max_dur = ITEM_MAX_DURABILITY.get(f"minecraft:{name}")
        parts = [comps.rstrip("]")] if comps else []
        if max_dur:
            left = random.uniform(0.15, 0.55)
            parts.insert(0, f"minecraft:damage={max(1, int(max_dur * (1.0 - left)))}")
            label += f" ({int(left * 100)}% dur)"
        drops.append((f"minecraft:{name}[{','.join(parts)}]" if parts else f"minecraft:{name}", 1, label))
    return drops

HEALTH_RE = re.compile(r"entity data:\s*(-?\d+(?:\.\d+)?)f?")


def roll_randomized_gear(spec: dict[str, Any]) -> tuple[str, str]:
    """Build a Minecraft 26.4.1 item component string with random wear & random enchants.

    Returns (mc_item_spec, human_readable_label).
    """
    base_item = spec["item"]
    components: list[str] = []
    tags: list[str] = []

    # 1. Randomized battle-worn durability (15% - 55% remaining health)
    max_dur = ITEM_MAX_DURABILITY.get(base_item)
    if max_dur and spec.get("random_durability", True):
        min_rem = float(spec.get("min_durability_pct", 0.15))
        max_rem = float(spec.get("max_durability_pct", 0.55))
        rem_pct = random.uniform(min_rem, max_rem)
        damage = max(1, min(max_dur - 1, int(max_dur * (1.0 - rem_pct))))
        components.append(f"minecraft:damage={damage}")
        tags.append(f"{int(rem_pct * 100)}% dur")

    # 2. Randomized enchantments from pool
    ench_pool = spec.get("enchant_pool", [])
    if ench_pool:
        max_enchants = int(spec.get("max_enchants", 2))
        chosen: dict[str, int] = {}
        shuffled = list(ench_pool)
        random.shuffle(shuffled)
        for e in shuffled:
            if len(chosen) >= max_enchants:
                break
            if random.random() <= float(e.get("chance", 0.5)):
                lvl = random.randint(int(e.get("min_level", 1)), int(e.get("max_level", 1)))
                chosen[e["id"]] = lvl
        if chosen:
            ench_str = ",".join(f'"{k}":{v}' for k, v in chosen.items())
            components.append(f"minecraft:enchantments={{{ench_str}}}")
            pretty_ench = ", ".join(f"{k.split(':')[-1]} {v}" for k, v in chosen.items())
            tags.append(pretty_ench)

    item_str = f"{base_item}[{','.join(components)}]" if components else base_item
    base_label = base_item.split(":")[-1].replace("_", " ")
    label = f"{base_label} ({'; '.join(tags)})" if tags else base_label
    return item_str, label


RARE_MISC_ITEMS: set[str] = {
    "minecraft:ancient_debris",
    "minecraft:netherite_scrap",
    "minecraft:heavy_core",
    "minecraft:netherite_upgrade_smithing_template",
    "minecraft:enchanted_golden_apple",
    "minecraft:golden_apple",
    "minecraft:shulker_shell",
    "minecraft:dragon_breath",
    "minecraft:blaze_rod",
    "minecraft:wither_skeleton_skull",
    "minecraft:end_crystal",
    "minecraft:totem_of_undying",
    "minecraft:ominous_trial_key",
}


def _is_hard_to_unlock(item_id: str) -> bool:
    return any(h in item_id for h in HARD_TO_UNLOCK_GEAR)


def _is_rare_misc(item_id: str) -> bool:
    return (item_id in RARE_MISC_ITEMS) or item_id.endswith("_armor_trim_smithing_template")


def roll_loot_drops(
    cfg: dict[str, Any],
    anti_farm_multiplier: float = 1.0,
    *,
    standing: Standing,
    basic_only: bool = False,
    worn: dict[str, str] | None = None,
) -> list[tuple[str, int, str]]:
    """Roll worn equipment, rare gear & modest currency drops for a defeated NPC.

    When `basic_only=True` (player dealt majority damage, but killing blow was fall/mob/lava/env),
    ALL rare equipment (`gear_drops`) and high-tier rare items (`RARE_MISC_ITEMS`) are suppressed!
    `standing`: what the winner fought with; treasures above it stay with the NPC.
    """
    drops: list[tuple[str, int, str]] = []

    if not basic_only:
        worn = {slot: spec for slot, spec in (worn or {}).items() if is_earned(str(spec), standing)}
        drops.extend(roll_worn_gear(worn, anti_farm_multiplier))
        # Bonus gear the NPC is not wearing (at most 1 piece per kill to prevent gear farming!)
        worn_ids = {str(spec).partition("[")[0] for spec in worn.values()}
        gear_pool = [g for g in cfg.get("gear_drops", [])
                     if is_earned(g["item"], standing) and (g["item"] not in worn_ids or _is_hard_to_unlock(g["item"]))]
        random.shuffle(gear_pool)
        for g in gear_pool:
            chance = _own_chance(g, 0.12) * anti_farm_multiplier
            if random.random() <= chance:
                item_str, label = roll_randomized_gear(g)
                drops.append((item_str, 1, label))
                break

    # Modest consumables / coin rolls (filtered in basic_only mode)
    for c in cfg.get("misc_drops", []):
        item = str(c.get("item", ""))
        if basic_only and _is_rare_misc(item) or not is_earned(item, standing):
            continue
        chance = _own_chance(c, 0.5) * anti_farm_multiplier
        if random.random() <= chance:
            cnt = random.randint(int(c.get("min_count", 1)), int(c.get("max_count", 2)))
            if basic_only:
                cnt = max(1, cnt // 2)
            if cnt > 0:
                drops.append((item, cnt, f"{cnt}x {item.split(':')[-1].replace('_', ' ')}"))

    return drops


async def get_entity_health(rcon: AsyncRconClient, selector: str) -> float | None:
    try:
        target = selector if (selector.startswith("@") or " " not in selector) else selector
        if not selector.startswith("@") and selector.startswith("mc1_"):
            target = f"@e[tag={selector},limit=1]"
        resp = await rcon.command(f"data get entity {target} Health")
        m = HEALTH_RE.search(resp)
        return float(m.group(1)) if m else None
    except Exception:  # noqa: BLE001
        return None


async def apply_combat_stats(
    rcon: AsyncRconClient,
    selector: str,
    cfg: dict[str, Any],
    *,
    is_fake_player: bool = False,
) -> None:
    """Apply challenging tier-scaled combat attributes so fights feel intense & tactical."""
    target = selector if (is_fake_player or selector.startswith("@")) else f"@e[tag={selector},limit=1]"
    tier = int(cfg.get("tier", 1))
    max_hp = float(cfg.get("max_health", 28 + tier * 10))
    kb_res = float(cfg.get("knockback_resistance", min(0.7, 0.15 * tier)))
    armor = float(cfg.get("bonus_armor", tier * 2.0))

    if is_fake_player:
        # Real player base movement_speed is 0.100 (NOT 0.30 like mobs!)
        speed = float(cfg.get("player_move_speed", 0.100 + tier * 0.0025))
        atk_dmg = float(cfg.get("player_attack_damage", 1.0 + (tier - 1) * 0.5))
    else:
        speed = float(cfg.get("move_speed", 0.27 + tier * 0.02))
        atk_dmg = float(cfg.get("attack_damage", 4.0 + tier * 1.8))

    await rcon.command(f"attribute {target} minecraft:max_health base set {max_hp:.1f}")
    await rcon.command(f"attribute {target} minecraft:movement_speed base set {speed:.4f}")
    await rcon.command(f"attribute {target} minecraft:knockback_resistance base set {kb_res:.2f}")
    await rcon.command(f"attribute {target} minecraft:armor base set {armor:.1f}")
    await rcon.command(f"attribute {target} minecraft:attack_damage base set {atk_dmg:.1f}")
    await rcon.command(f"effect give {target} minecraft:instant_health 1 6 true")
    if cfg.get("fire_immune"):
        await rcon.command(f"effect give {target} minecraft:fire_resistance infinite 0 true")


DODGE_RADIUS = 5.5  # who is further away when a strong move lands is not hit by it
_AURA_REACH = 5.0
_WARN_TICKS = 20
_WARN_TEXT = {
    "spell_snare": "weaves a shadow snare: step away!",
    "spell_wraith": "calls a wraith!",
    "spell_cinder": "heats his blade: step away!",
    "spell_sentinels": "calls the fire!",
    "spell_ash": "breathes ash: step away!",
    "spell_collapse": "bends the ground beneath you: step away!",
    "spell_dark": "gathers the dark: step away!",
}


async def announce_big_move(
    rcon: AsyncRconClient, npc_id: str, target: str, cfg: dict[str, Any], npc_pos: tuple[float, float, float],
    player: str, state: dict[str, Any], kind: str,
) -> bool:
    """Start the wind-up of about a second. The mod reports its end and only then `land_big_move` strikes."""
    now = time.time()
    pending = state.get("big_move")
    if pending and now < pending["until"]:
        return False
    state["big_move"] = {"kind": kind, "player": player, "until": now + 6.0}
    try:
        reply = (await rcon.command(f"humanai warn {target} {_WARN_TICKS} {kind}") or "").strip()
    except Exception as exc:  # noqa: BLE001
        log.debug("Wind-up of %s: %s", kind, exc)
        reply = "ERR"
    if reply.startswith("ERR"):
        state.pop("big_move", None)
        return False
    if aimed := re.search(r" AT (\w+)$", reply):  # whom the mod fights; the nearest player may only be passing by
        player = state["big_move"]["player"] = aimed[1]
    await rcon.action_bar(player, f"✦ {cfg.get('mc_name', cfg['display_name'])} {_WARN_TEXT[kind]}", "gold")
    if not reply.startswith("WARN_OK"):  # a mod without the wind-up: show it from here
        await rcon.command(f"execute at {target} run particle minecraft:witch ~ ~1 ~ 0.6 0.8 0.6 0.05 40 force")
        await rcon.command(f"execute at {target} run playsound minecraft:entity.evoker.prepare_attack master @a[distance=..28] ~ ~ ~ 1 1")
        await asyncio.sleep(_WARN_TICKS / 20)
        state.pop("big_move", None)
        await land_big_move(rcon, npc_id, target, cfg, npc_pos, player, state, kind)
    return True


async def run_tactical_combat_tick(
    rcon: AsyncRconClient,
    npc_id: str,
    selector: str,
    cfg: dict[str, Any],
    npc_pos: tuple[float, float, float],
    nearest_player: str,
    nearest_dist: float,
    state: dict[str, Any],
    *,
    pvp_blink_cooldown_percent: int = 100,
) -> None:
    """Execute complex character-specific tactical combat abilities during live fights.
    Works seamlessly on both Carpet Fake Players (`Garrett`, `Kaelen`, ...) and entity selectors.
    """
    target = selector if (selector.startswith("@") or not selector.startswith("mc1_")) else f"@e[tag={selector},limit=1]"
    now = time.time()
    hp = await get_entity_health(rcon, target)
    if hp is None:
        return
    max_hp = float(state.get("max_health") or cfg.get("max_health", 30))
    hp_pct = hp / max(1.0, max_hp)
    last_ability = float(state.get("last_ability_at", 0.0))

    # --- 1. Garrett the Cutpurse: Smoke Bomb vanish + flank speed when hurt ---
    if npc_id == "garrett":
        if hp_pct < 0.55 and not state.get("used_smoke"):
            state["used_smoke"] = True
            state["last_ability_at"] = now
            await rcon.command(f"execute at {target} run particle minecraft:large_smoke ~ ~1 ~ 1.2 1.0 1.2 0.05 45 force")
            await rcon.command(f"execute at {target} run playsound minecraft:entity.firework_rocket.blast master @a[distance=..28] ~ ~ ~ 0.7 1.5")
            await rcon.command(f"effect give {target} minecraft:invisibility 4 0 true")
            await rcon.command(f"effect give {target} minecraft:speed 6 1 true")
            await rcon.command(f"effect give {nearest_player} minecraft:blindness 3 0 false")
            await rcon.npc_say(
                nearest_player,
                cfg["display_name"],
                cfg["title"],
                cfg["chat_color"],
                "Smoke bomb! Try hitting what you can't see!",
                cfg["icon"],
                to_player=nearest_player,
                origin=target,
                radius=28,
                bubble_host=target,
                ambient=True,
            )

    # --- 2. Riven Nightstalker: Shadow Dash & Battle Surge ---
    elif npc_id == "riven":
        if hp_pct < 0.45 and not state.get("used_surge"):
            state["used_surge"] = True
            state["last_ability_at"] = now
            await rcon.command(f"effect give {target} minecraft:strength 12 0 true")
            await rcon.command(f"effect give {target} minecraft:speed 10 0 true")
            await rcon.command(f"execute at {target} run particle minecraft:sweep_attack ~ ~1.2 ~ 0.8 0.5 0.8 0.1 6 force")
            await rcon.npc_say(
                nearest_player,
                cfg["display_name"],
                cfg["title"],
                cfg["chat_color"],
                "Enough warm-up! Feel the true edge of dusk!",
                cfg["icon"],
                to_player=nearest_player,
                origin=target,
                radius=28,
                bubble_host=target,
                ambient=True,
            )
        elif 6.0 <= nearest_dist <= 15.0 and (now - last_ability) >= 12.0:
            state["last_ability_at"] = now
            await rcon.command(f"effect give {target} minecraft:speed 4 1 true")
            await rcon.command(f"execute at {target} run particle minecraft:squid_ink ~ ~1 ~ 0.5 0.8 0.5 0.05 20 force")

    # --- 3. Vexia Duskbow: Cave-safe Shadow Blink via mc1-human-ai (HP.3: NO spreadplayers!) ---
    elif npc_id == "vexia":
        pct = max(50, min(300, int(pvp_blink_cooldown_percent)))
        vexia_cd = 20.0 * (pct / 100.0)
        if nearest_dist <= 4.5 and (now - last_ability) >= vexia_cd:
            if await announce_big_move(rcon, npc_id, target, cfg, npc_pos, nearest_player, state, "spell_snare"):
                state["last_ability_at"] = now

    # --- 4. Sir Kaelen the Fallen (Tier 4 Mini-Boss): Phase 2 Enrage + Oathbound Wraiths ---
    elif npc_id == "kaelen":
        if hp_pct <= 0.55 and not state.get("phase2"):
            if await announce_big_move(rcon, npc_id, target, cfg, npc_pos, nearest_player, state, "spell_wraith"):
                state["last_ability_at"] = now
        elif (now - last_ability) >= 14.0 and nearest_dist <= 10.0:
            state["last_ability_at"] = now
            await rcon.command(f"execute at {target} run particle minecraft:flame ~ ~0.5 ~ 1.8 0.3 1.8 0.05 30 force")
            await rcon.command(f"effect give {target} minecraft:speed 4 0 true")

    # --- 5. Malakor the Ashblade (Nether Tier 3): Cinder Slam & Frenzy ---
    elif npc_id == "malakor":
        if hp_pct <= 0.50 and not state.get("used_frenzy"):
            state["used_frenzy"] = True
            state["last_ability_at"] = now
            await rcon.command(f"execute at {target} run particle minecraft:lava ~ ~1 ~ 1.4 0.8 1.4 0.1 35 force")
            await rcon.command(f"execute at {target} run playsound minecraft:entity.piglin_brute.angry master @a[distance=..32] ~ ~ ~ 0.9 0.8")
            await rcon.command(f"effect give {target} minecraft:strength 16 0 true")
            await rcon.command(f"effect give {target} minecraft:speed 12 0 true")
            await rcon.npc_say(
                nearest_player,
                cfg["display_name"],
                cfg["title"],
                cfg["chat_color"],
                "Blood and brimstone! Malakor's ashblade thirsts!",
                cfg["icon"],
                to_player=nearest_player,
                origin=target,
                radius=28,
                bubble_host=target,
                ambient=True,
            )
        elif nearest_dist <= _AURA_REACH and (now - last_ability) >= 13.0:
            if await announce_big_move(rcon, npc_id, target, cfg, npc_pos, nearest_player, state, "spell_cinder"):
                state["last_ability_at"] = now

    # --- 6. Ignis the Cinder Lord (Nether Tier 4 Mini-Boss): Phase 2 Sovereign of Embers ---
    elif npc_id == "ignis":
        if hp_pct <= 0.55 and not state.get("phase2"):
            if await announce_big_move(rcon, npc_id, target, cfg, npc_pos, nearest_player, state, "spell_sentinels"):
                state["last_ability_at"] = now
        elif (now - last_ability) >= 12.0 and nearest_dist <= _AURA_REACH:
            if await announce_big_move(rcon, npc_id, target, cfg, npc_pos, nearest_player, state, "spell_ash"):
                state["last_ability_at"] = now

    # --- 7. Valkyr the Voidwalker (The End Tier 4): Void Blink & Levitation Snare ---
    elif npc_id == "valkyr":
        if hp_pct <= 0.50 and not state.get("used_void_surge"):
            state["used_void_surge"] = True
            state["last_ability_at"] = now
            await rcon.command(f"execute at {target} run particle minecraft:reverse_portal ~ ~1 ~ 1.4 1.2 1.4 0.15 55 force")
            await rcon.command(f"execute at {target} run playsound minecraft:entity.enderman.teleport master @a[distance=..36] ~ ~ ~ 0.9 0.7")
            await rcon.command(f"effect give {target} minecraft:speed 12 1 true")
            await rcon.command(f"effect give {target} minecraft:invisibility 3 0 true")
            await rcon.npc_say(
                nearest_player,
                cfg["display_name"],
                cfg["title"],
                cfg["chat_color"],
                "The Void bends around my blade! Watch your back, traveler!",
                cfg["icon"],
                to_player=nearest_player,
                origin=target,
                radius=32,
                bubble_host=target,
                ambient=True,
            )

    # --- 8. Lord Malrec of the Outer Isles (The End Tier 5 Endgame Boss): Phase 2 Void Collapse ---
    elif npc_id == "malrec":
        if hp_pct <= 0.55 and not state.get("phase2"):
            if await announce_big_move(rcon, npc_id, target, cfg, npc_pos, nearest_player, state, "spell_collapse"):
                state["last_ability_at"] = now
        elif (now - last_ability) >= 14.0 and nearest_dist <= _AURA_REACH:
            if await announce_big_move(rcon, npc_id, target, cfg, npc_pos, nearest_player, state, "spell_dark"):
                state["last_ability_at"] = now


async def land_big_move(
    rcon: AsyncRconClient, npc_id: str, target: str, cfg: dict[str, Any], npc_pos: tuple[float, float, float],
    player: str, state: dict[str, Any], kind: str,
) -> None:
    """The announced move happens now; whoever stepped out of its reach is not hit."""
    dim = cfg.get("dimension", "minecraft:overworld")

    async def strike(effect: str) -> None:
        await rcon.command(f"execute at {target} run effect give @a[name={player},distance=..{DODGE_RADIUS}] {effect} false")

    if kind == "spell_snare":
        await strike("minecraft:slowness 4 1")
        try:
            await rcon.command(f"humanai shadowblink {target} {player}")
        except Exception as exc:  # noqa: BLE001
            log.debug("Vexia shadowblink note: %s", exc)
        await rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            "Too slow, darling! Shadows don't stand still for your sword!",
            cfg["icon"],
            to_player=player,
            origin=target,
            radius=28,
            bubble_host=target,
            ambient=True,
        )
    elif kind == "spell_wraith":
        state["phase2"] = True
        x, y, z = npc_pos
        await rcon.command(f"execute at {target} run particle minecraft:soul_fire_flame ~ ~1 ~ 1.5 1.5 1.5 0.08 65 force")
        await rcon.command(f"execute at {target} run playsound minecraft:entity.wither.spawn master @a[distance=..48] ~ ~ ~ 0.6 1.3")
        await rcon.command(f"effect give {target} minecraft:strength 25 0 true")
        await rcon.command(f"effect give {target} minecraft:resistance 20 0 true")
        await rcon.command(f"effect give {target} minecraft:speed 20 0 true")
        wraith_name = snbt_text("Oathbound Wraith", "dark_gray", bold=False)
        await rcon.command(
            f'execute in {dim} run summon minecraft:skeleton {x + 3:.1f} {y + 0.5:.1f} {z:.1f} '
            f'{{CustomName:{wraith_name},CustomNameVisible:1b,Tags:["mc1_minion","mc1_kaelen_minion"]}}'
        )
        await rcon.command('item replace entity @e[tag=mc1_kaelen_minion] armor.head with minecraft:chainmail_helmet')
        await rcon.command('item replace entity @e[tag=mc1_kaelen_minion] weapon.mainhand with minecraft:iron_sword')
        await rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            "Thou hast earned the full fury of my broken oath! Rise, Oathbound Wraith — test this warrior's mettle!",
            cfg["icon"],
            to_player=player,
            origin=target,
            radius=34,
            bubble_host=target,
            ambient=True,
        )
    elif kind == "spell_cinder":
        await rcon.command(f"execute at {target} run particle minecraft:flame ~ ~0.8 ~ 1.5 0.4 1.5 0.08 28 force")
        await strike("minecraft:weakness 5 0")
    elif kind == "spell_sentinels":
        state["phase2"] = True
        x, y, z = npc_pos
        await rcon.command(f"execute in {dim} run particle minecraft:soul_fire_flame {x:.1f} {y + 1:.1f} {z:.1f} 1.8 1.5 1.8 0.1 80 force")
        await rcon.command(f"execute in {dim} run playsound minecraft:entity.wither.spawn master @a[distance=..48] {x:.1f} {y:.1f} {z:.1f} 0.7 1.1")
        await rcon.command(f"effect give {target} minecraft:strength 30 0 true")
        await rcon.command(f"effect give {target} minecraft:resistance 25 0 true")
        await rcon.command(f"effect give {target} minecraft:speed 25 0 true")
        cname = snbt_text("Cinder Sentinel", "gold", bold=False)
        for dx in (-3, 3):
            await rcon.command(
                f'execute in {dim} run summon minecraft:blaze {x + dx:.1f} {y + 1.5:.1f} {z:.1f} '
                f'{{CustomName:{cname},CustomNameVisible:1b,Tags:["mc1_minion","mc1_ignis_minion"]}}'
            )
        await rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            "The Throne of Embers awakens! Rise, Cinder Sentinels — reduce this intruder to ash!",
            cfg["icon"],
            to_player=player,
            origin=target,
            radius=34,
            bubble_host=target,
            ambient=True,
        )
    elif kind == "spell_ash":
        await rcon.command(f"execute at {target} run particle minecraft:lava ~ ~1 ~ 1.6 0.6 1.6 0.1 35 force")
        await strike("minecraft:mining_fatigue 6 0")
    elif kind == "spell_collapse":
        state["phase2"] = True
        x, y, z = npc_pos
        await rcon.command(f"execute in {dim} run particle minecraft:dragon_breath {x:.1f} {y + 1:.1f} {z:.1f} 2.0 1.5 2.0 0.08 90 force")
        await rcon.command(f"execute in {dim} run playsound minecraft:entity.ender_dragon.growl master @a[distance=..48] {x:.1f} {y:.1f} {z:.1f} 0.7 1.1")
        await rcon.command(f"effect give {target} minecraft:strength 30 0 true")
        await rcon.command(f"effect give {target} minecraft:resistance 25 0 true")
        await strike("minecraft:levitation 2 1")
        mname = snbt_text("Void Spawn", "dark_purple", bold=False)
        for dx in (-2, 2):
            await rcon.command(
                f'execute in {dim} run summon minecraft:endermite {x + dx:.1f} {y + 0.5:.1f} {z:.1f} '
                f'{{CustomName:{mname},CustomNameVisible:1b,Tags:["mc1_minion","mc1_malrec_minion"]}}'
            )
        await rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            "Witness the Collapse of the Outer Isles! Gravity itself obeys Lord Malrec!",
            cfg["icon"],
            to_player=player,
            origin=target,
            radius=36,
            bubble_host=target,
            ambient=True,
        )
    elif kind == "spell_dark":
        await rcon.command(f"execute at {target} run particle minecraft:portal ~ ~1 ~ 1.6 1.0 1.6 0.2 45 force")
        await strike("minecraft:darkness 4 0")


async def trigger_merchant_retaliation(
    rcon: AsyncRconClient,
    npc_id: str,
    cfg: dict[str, Any],
    npc_pos: tuple[float, float, float],
    attacker: str,
) -> None:
    """When a player strikes a friendly Guild NPC, they fight back with guards or magic!"""
    x, y, z = npc_pos

    role_tag = f"mc1_role_{npc_id}"
    role_sel = f"@e[tag={role_tag},limit=1]"

    npc_dim = str(cfg.get("dimension", "minecraft:overworld"))

    if npc_id == "orin":
        # Orin Ironforge unleashes forged fury + 2 Forge Champions
        await rcon.npc_say(
            attacker,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"You dare strike a Master Smith in his own forge, {attacker}?! Steel answers steel — Forge Guards, seize this traitor!",
            cfg["icon"],
            to_player=attacker,
            origin=role_sel,
            radius=32,
            bubble_host=role_tag,
        )
        g_name = snbt_text("Ironforge Enforcer", "gray", bold=True)
        for dx in (-2, 2):
            await rcon.command(
                f'execute in {npc_dim} run summon minecraft:vindicator {x + dx:.1f} {y + 0.5:.1f} {z:.1f} '
                f'{{CustomName:{g_name},CustomNameVisible:1b,Tags:["mc1_guard"]}}'
            )
        await rcon.command('item replace entity @e[tag=mc1_guard] armor.chest with minecraft:iron_chestplate')
        await rcon.command('item replace entity @e[tag=mc1_guard] armor.head with minecraft:iron_helmet')
        await rcon.command('effect give @e[tag=mc1_guard] minecraft:strength 45 0 true')

    elif npc_id == "lyra":
        # Lyra Starweaver casts arcane curses & summons an Arcane Sentinel
        await rcon.npc_say(
            attacker,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"Foolish mortal {attacker}! Feel the sting of starfire and withered stars!",
            cfg["icon"],
            to_player=attacker,
            origin=role_sel,
            radius=32,
            bubble_host=role_tag,
        )
        await rcon.command(f"execute at {attacker} run particle minecraft:witch ~ ~1 ~ 1.0 1.2 1.0 0.2 40 force")
        await rcon.command(f"execute at {attacker} run playsound minecraft:entity.witch.throw master @a[distance=..32] ~ ~ ~ 0.9 0.9")
        await rcon.command(f"effect give {attacker} minecraft:blindness 5 0 false")
        await rcon.command(f"effect give {attacker} minecraft:weakness 12 1 false")
        await rcon.command(f"effect give {attacker} minecraft:poison 6 0 false")
        g_name = snbt_text("Starweaver Sentinel", "light_purple", bold=True)
        await rcon.command(
            f'execute in {npc_dim} run summon minecraft:evoker {x + 2:.1f} {y + 0.5:.1f} {z:.1f} '
            f'{{CustomName:{g_name},CustomNameVisible:1b,Tags:["mc1_guard"]}}'
        )

    elif npc_id == "vesper":
        # Vesper the Ember Broker unleashes 2 Nether Brute Enforcers + Wither curse!
        await rcon.npc_say(
            attacker,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"Foolish mortal {attacker}! Nobody spills blood in Vesper's market — Ember Brutes, drag them to the lava!",
            cfg["icon"],
            to_player=attacker,
            origin=role_sel,
            radius=32,
            bubble_host=role_tag,
        )
        await rcon.command(f"effect give {attacker} minecraft:wither 5 0 false")
        g_name = snbt_text("Ember Syndicate Brute", "dark_purple", bold=True)
        for dx in (-2, 2):
            await rcon.command(
                f'execute in {npc_dim} run summon minecraft:piglin_brute {x + dx:.1f} {y + 0.5:.1f} {z:.1f} '
                f'{{CustomName:{g_name},CustomNameVisible:1b,IsImmuneToZombification:1b,Tags:["mc1_guard"]}}'
            )
        await rcon.command('effect give @e[tag=mc1_guard] minecraft:fire_resistance infinite 0 true')

    elif npc_id == "xylar":
        # Xylar the Void Cartographer summons End Void Sentinels in Xylar's actual dimension (minecraft:the_end)!
        await rcon.npc_say(
            attacker,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"You shatter the silence of the Void, {attacker}! Rift Sentinels, cast this trespasser back!",
            cfg["icon"],
            to_player=attacker,
            origin=role_sel,
            radius=32,
            bubble_host=role_tag,
        )
        await rcon.command(f"effect give {attacker} minecraft:levitation 2 0 false")
        g_name = snbt_text("Void Rift Sentinel", "dark_purple", bold=True)
        for dx in (-2, 2):
            await rcon.command(
                f'execute in {npc_dim} run summon minecraft:vindicator {x + dx:.1f} {y + 0.5:.1f} {z:.1f} '
                f'{{CustomName:{g_name},CustomNameVisible:1b,Tags:["mc1_guard"]}}'
            )
        await rcon.command('item replace entity @e[tag=mc1_guard] armor.chest with minecraft:iron_chestplate')

    else:
        retaliation_lines = {
            "barnaby": f"Guards! Cutthroat! {attacker} dares rob Barnaby?! Teach this brigand a lesson!",
            "aldric": f"Barbarian {attacker}! To strike a Royal Chronicler is treason — Valoria Wardens, defend the archives!",
            "cedric": f"My blueprints! {attacker} dares vandalize the Guild Hall — Masons' Guard, arrest this ruffian!",
            "eldrin": f"Insolent fool {attacker}! Arcane Wardens, purge this oathbreaker from my sanctum!",
            "thorne": f"Bad mistake drawing steel on the Mercenary Commander, {attacker} — Guild Enforcers, move in!",
            "freya": f"How cruel, {attacker}! Hearth Wardens, chase this bully away from my orchard!",
            "valen": f"Dishonorable coward {attacker}! You strike an unarmed Trial Herald — Arena Wardens, answer this stain!",
        }
        line = retaliation_lines.get(
            npc_id,
            f"Guards! {attacker} struck a Guild envoy of Valoria — defend the peace!",
        )
        await rcon.npc_say(
            attacker,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            line,
            cfg["icon"],
            to_player=attacker,
            origin=role_sel,
            radius=32,
            bubble_host=role_tag,
        )
        g_name = snbt_text("Valoria Guild Guard", "gold", bold=True)
        for dx in (-2, 2):
            await rcon.command(
                f'execute in {npc_dim} run summon minecraft:vindicator {x + dx:.1f} {y + 0.5:.1f} {z:.1f} '
                f'{{CustomName:{g_name},CustomNameVisible:1b,Tags:["mc1_guard"]}}'
            )
        await rcon.command('item replace entity @e[tag=mc1_guard] armor.head with minecraft:iron_helmet')
        await rcon.command('item replace entity @e[tag=mc1_guard] armor.chest with minecraft:chainmail_chestplate')

    # Heal the assaulted Guild NPC (both human-skinned Fake Player and hidden Villager)
    mc_name = str(cfg.get("mc_name", npc_id.capitalize()))
    await rcon.command(f"effect give {mc_name} minecraft:instant_health 1 6 true")
    await rcon.command(f"effect give {mc_name} minecraft:resistance 15 3 true")
    await rcon.command(f"effect give @e[tag=mc1_role_{npc_id},limit=1] minecraft:instant_health 1 6 true")


INSTEAD = ("minecraft:golden_apple", 3, "3x Golden Apple")


def ascension_rewards(player: str, tier: int, standing: Standing, together: bool = False) -> list[tuple[str, int, str]]:
    """(item, count, label) for clearing an Ascension Trial; more when all its foes were fought at once. What he did not
    fight well enough equipped for is left out, a few golden apples take its place."""
    reward_bundles: dict[int, list[tuple[str, int, str]]] = {
        1: [
            ("minecraft:spire_armor_trim_smithing_template", 1, "Spire Armor Trim"),
            ("minecraft:golden_apple", 1, "Golden Apple"),
            ("minecraft:emerald", 6, "6x Emerald"),
        ],
        2: [
            ("minecraft:tide_armor_trim_smithing_template", 1, "Tide Armor Trim"),
            ("minecraft:shulker_shell", 1, "Shulker Shell"),
            ("minecraft:emerald", 8, "8x Emerald"),
        ],
        3: [
            ("minecraft:ward_armor_trim_smithing_template", 1, "Ward Armor Trim"),
            ("minecraft:ominous_trial_key", 1, "Ominous Trial Key"),
            ("minecraft:diamond", 2, "2x Diamond"),
        ],
        4: [
            ("minecraft:silence_armor_trim_smithing_template", 1, "Silence Armor Trim"),
            ("minecraft:netherite_upgrade_smithing_template", 1, "Netherite Upgrade Template"),
            ("minecraft:shulker_shell", 1, "Shulker Shell"),
            ("minecraft:golden_apple", 2, "2x Golden Apple"),
        ],
        5: [
            ("minecraft:heavy_core", 1, "Heavy Core"),
            ("minecraft:silence_armor_trim_smithing_template", 1, "Silence Armor Trim"),
            ("minecraft:enchanted_golden_apple", 1, "Enchanted Golden Apple"),
            ("minecraft:netherite_scrap", 2, "2x Netherite Scrap"),
        ],
    }
    extra: dict[int, list[tuple[str, int, str]]] = {
        2: [("minecraft:diamond", 3, "3x Diamond"), ("minecraft:golden_apple", 1, "Golden Apple")],
        3: [("minecraft:diamond", 4, "4x Diamond"), ("minecraft:golden_apple", 2, "2x Golden Apple")],
        4: [("minecraft:netherite_scrap", 2, "2x Netherite Scrap")],
        5: [("minecraft:netherite_ingot", 1, "Netherite Ingot"), ("minecraft:diamond_block", 1, "Block of Diamond")],
    }
    prize = list(reward_bundles[tier]) + (extra.get(tier, []) if together else [])
    if tier >= 5:  # a commemorative vanilla weapon with a signed name
        relic_name = snbt_text(f"Crownbreaker of {player}", "gold", bold=True)
        relic_lore = snbt_text("Forged for conquering Valoria Ascension Trial V", "aqua", bold=False)
        prize.append((
            f"minecraft:netherite_sword[minecraft:custom_name={relic_name},minecraft:lore=[{relic_lore}],"
            'minecraft:enchantments={"minecraft:sharpness":4,"minecraft:unbreaking":3}]', 1, f"Crownbreaker of {player}",
        ))
    earned = [p for p in prize if is_earned(p[0], standing)]
    return earned if len(earned) == len(prize) else [*earned, INSTEAD]


async def grant_nemesis_revenge_bonus(
    rcon: AsyncRconClient,
    player: str,
    rank: int,
    npc_name: str,
    standing: Standing,
) -> str:
    """Balanced, exciting Vanilla trophies & signature Nemesis Relics for slaying a promoted Nemesis (Rank 1..4+)."""
    labels: list[str] = []

    def _named_gear(item_id: str, title: str, color: str, enchants: dict[str, int], dur_pct: float) -> str:
        max_d = ITEM_MAX_DURABILITY.get(item_id, 400)
        dmg = max(1, min(max_d - 1, int(max_d * (1.0 - dur_pct))))
        cname = snbt_text(title, color, bold=True)
        lore = snbt_text(f"Claimed from {npc_name} (Nemesis Rank {rank})", "gray", bold=False)
        ench_s = ",".join(f'"{k}":{v}' for k, v in enchants.items())
        return (
            f'{item_id}[minecraft:custom_name={cname},minecraft:lore=[{lore}],'
            f'minecraft:damage={dmg},minecraft:enchantments={{{ench_s}}}]'
        )

    prize = rank  # the relics of a high rank are for those who won with a kit that is up to them
    if prize >= 4 and not is_earned("minecraft:heavy_core", standing):
        prize = 3
    if prize >= 2 and not is_earned("minecraft:diamond_sword", standing):
        prize = 1

    if prize >= 4:
        trim = random.choice(["minecraft:silence_armor_trim_smithing_template", "minecraft:vex_armor_trim_smithing_template"])
        await rcon.command(f"give {player} minecraft:enchanted_golden_apple 1")
        await rcon.command(f"give {player} minecraft:netherite_upgrade_smithing_template 1")
        await rcon.command(f"give {player} {trim} 1")
        labels.extend(["Enchanted Golden Apple", "Netherite Upgrade Template", trim.split(":")[1].replace("_smithing_template", "").replace("_", " ").title()])
        if random.random() <= 0.12:
            await rcon.command(f"give {player} minecraft:heavy_core 1")
            labels.append("Heavy Core")
        elif random.random() <= 0.75:
            relic_roll = random.choice([
                (_named_gear("minecraft:diamond_sword", "Oathbreaker's Edge", "gold", {"minecraft:sharpness": 4, "minecraft:unbreaking": 3, "minecraft:looting": 2}, random.uniform(0.45, 0.70)), "Oathbreaker's Edge (Diamond Sword)"),
                (_named_gear("minecraft:bow", "Starfire Longbow", "gold", {"minecraft:power": 4, "minecraft:flame": 1, "minecraft:unbreaking": 3}, random.uniform(0.45, 0.70)), "Starfire Longbow"),
                (_named_gear("minecraft:diamond_chestplate", "Immortal Bulwark", "aqua", {"minecraft:protection": 4, "minecraft:unbreaking": 3}, random.uniform(0.45, 0.70)), "Immortal Bulwark (Diamond Chestplate)"),
                ("minecraft:totem_of_undying", "Totem of Undying"),
            ])
            await rcon.command(f"give {player} {relic_roll[0]} 1")
            labels.append(relic_roll[1])
        return " + ".join(labels)

    if prize == 3:
        trim = random.choice(["minecraft:ward_armor_trim_smithing_template", "minecraft:spire_armor_trim_smithing_template"])
        await rcon.command(f"give {player} minecraft:golden_apple 2")
        await rcon.command(f"give {player} minecraft:ominous_trial_key 1")
        await rcon.command(f"give {player} {trim} 1")
        labels.extend(["2x Golden Apple", "Ominous Trial Key", trim.split(":")[1].replace("_smithing_template", "").replace("_", " ").title()])
        if random.random() <= 0.55:
            choice = random.choice(["axe", "xbow", "chest", "breeze"])
            if choice == "axe":
                spec = _named_gear("minecraft:diamond_axe", "Shieldbreaker", "red", {"minecraft:sharpness": 3, "minecraft:efficiency": 3, "minecraft:unbreaking": 2}, random.uniform(0.40, 0.65))
                await rcon.command(f"give {player} {spec} 1")
                labels.append("Shieldbreaker (Diamond Axe)")
            elif choice == "xbow":
                spec = _named_gear("minecraft:crossbow", "Duskrepeater", "light_purple", {"minecraft:quick_charge": 2, "minecraft:piercing": 3, "minecraft:unbreaking": 2}, random.uniform(0.40, 0.65))
                await rcon.command(f"give {player} {spec} 1")
                labels.append("Duskrepeater (Crossbow)")
            elif choice == "chest":
                spec = _named_gear("minecraft:diamond_chestplate", "Warlord's Aegis", "aqua", {"minecraft:protection": 3, "minecraft:thorns": 1, "minecraft:unbreaking": 2}, random.uniform(0.40, 0.65))
                await rcon.command(f"give {player} {spec} 1")
                labels.append("Warlord's Aegis (Diamond Chestplate)")
            else:
                await rcon.command(f"give {player} minecraft:wind_charge 12")
                await rcon.command(f"give {player} minecraft:breeze_rod 2")
                labels.append("12x Wind Charge + 2x Breeze Rod")
        return " + ".join(labels)

    if prize == 2:
        trim = random.choice(["minecraft:sentry_armor_trim_smithing_template", "minecraft:dune_armor_trim_smithing_template", "minecraft:wild_armor_trim_smithing_template"])
        await rcon.command(f"give {player} minecraft:golden_apple 1")
        await rcon.command(f"give {player} minecraft:emerald 6")
        await rcon.command(f"give {player} {trim} 1")
        labels.extend(["Golden Apple", "6x Emerald", trim.split(":")[1].replace("_smithing_template", "").replace("_", " ").title()])
        if random.random() <= 0.40:
            relic = random.choice([
                (_named_gear("minecraft:diamond_sword", "Vengeance Blade", "yellow", {"minecraft:sharpness": 3, "minecraft:unbreaking": 2}, random.uniform(0.35, 0.60)), "Vengeance Blade (Diamond Sword)"),
                (_named_gear("minecraft:bow", "Grudgehunter Bow", "yellow", {"minecraft:power": 3, "minecraft:unbreaking": 2}, random.uniform(0.35, 0.60)), "Grudgehunter Bow"),
                (_named_gear("minecraft:diamond_boots", "Rival's Striders", "aqua", {"minecraft:protection": 3, "minecraft:feather_falling": 3}, random.uniform(0.35, 0.60)), "Rival's Striders (Diamond Boots)"),
            ])
            await rcon.command(f"give {player} {relic[0]} 1")
            labels.append(relic[1])
        return " + ".join(labels)

    await rcon.command(f"give {player} minecraft:golden_apple 1")
    await rcon.command(f"give {player} minecraft:emerald 4")
    labels.extend(["Golden Apple", "4x Emerald"])
    if random.random() <= 0.25:
        relic = random.choice([
            (_named_gear("minecraft:iron_sword", "Rival's Fang", "white", {"minecraft:sharpness": 2, "minecraft:unbreaking": 2}, random.uniform(0.35, 0.60)), "Rival's Fang (Iron Sword)"),
            (_named_gear("minecraft:bow", "Bloodied Recurve", "white", {"minecraft:power": 2, "minecraft:unbreaking": 2}, random.uniform(0.35, 0.60)), "Bloodied Recurve (Bow)"),
        ])
        await rcon.command(f"give {player} {relic[0]} 1")
        labels.append(relic[1])
    return " + ".join(labels)
