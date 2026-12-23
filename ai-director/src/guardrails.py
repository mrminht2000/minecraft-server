"""Hard-coded Survival Guardrails for NPC God (Seraph Aetherion) & Special NPC actions.

LLMs NEVER get raw command execution. Every tool call is strictly validated here
against immutable whitelists, max quantities, cooldowns, and daily caps.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from dataclasses import dataclass
from typing import Any

from .memory_store import MemoryStore
from .rcon_client import AsyncRconClient

log = logging.getLogger("mc1.guardrails")

# Only these basic survival convenience items may EVER be blessed by Seraph Aetherion.
GOD_BLESSING_WHITELIST: dict[str, int] = {
    "minecraft:bread": 8,
    "minecraft:cooked_beef": 6,
    "minecraft:torch": 16,
    "minecraft:oak_log": 16,
    "minecraft:compass": 1,
    "minecraft:oak_boat": 1,
    "minecraft:water_bucket": 1,
    "minecraft:spyglass": 1,
    "minecraft:campfire": 1,
}

# Only safe minor buffs (max 120s, amplifier 0 = level I)
GOD_BUFF_WHITELIST: dict[str, int] = {
    "minecraft:night_vision": 120,
    "minecraft:water_breathing": 120,
    "minecraft:fire_resistance": 120,
    "minecraft:speed": 90,
    "minecraft:slow_falling": 90,
}

# Allowed biomes/structures for directional hints & guiding light (no teleport!)
GOD_LOCATE_WHITELIST: set[str] = {
    "biome:minecraft:cherry_grove",
    "biome:minecraft:plains",
    "biome:minecraft:jungle",
    "biome:minecraft:desert",
    "biome:minecraft:swamp",
    "biome:minecraft:taiga",
    "biome:minecraft:badlands",
    "biome:minecraft:pale_garden",
    "biome:minecraft:mushroom_fields",
    "biome:minecraft:deep_dark",
    "structure:minecraft:village_plains",
    "structure:minecraft:village_desert",
    "structure:minecraft:village_taiga",
    "structure:minecraft:village_savanna",
    "structure:minecraft:village_snowy",
    "structure:minecraft:ancient_city",
    "structure:minecraft:trial_chambers",
    "structure:minecraft:stronghold",
    "structure:minecraft:fortress",
    "structure:minecraft:bastion_remnant",
    "structure:minecraft:monument",
    "structure:minecraft:mansion",
    "structure:minecraft:pillager_outpost",
    "structure:minecraft:ruined_portal",
    "structure:minecraft:shipwreck",
}


def compass_direction(dx: float, dz: float) -> str:
    """Convert Minecraft (dx, dz) vector into an 8-way compass bearing (-Z = North, +X = East)."""
    if abs(dx) < 1.0 and abs(dz) < 1.0:
        return "right beside you"
    # Angle clockwise from North (-Z)
    ang = (math.degrees(math.atan2(dx, -dz)) + 360.0) % 360.0
    dirs = ["North", "Northeast", "East", "Southeast", "South", "Southwest", "West", "Northwest"]
    return dirs[int((ang + 22.5) // 45.0) % 8]

# Safe player name pattern to prevent command injection
SAFE_PLAYER_RE = re.compile(r"^[A-Za-z0-9_]{2,20}$")


@dataclass
class GuardedResult:
    executed: bool
    note: str


def sanitize_player(name: str) -> str:
    if not SAFE_PLAYER_RE.match(name):
        raise ValueError(f"Unsafe player identifier: {name!r}")
    return name


class GuardedActionExecutor:
    """Validates and executes strictly whitelisted NPC actions."""

    def __init__(self, rcon: AsyncRconClient, memory: MemoryStore) -> None:
        self.rcon = rcon
        self.memory = memory

    async def cast_guiding_trail(
        self,
        player: str,
        origin: tuple[float, float, float],
        target_xz: tuple[float, float],
        dim: str,
    ) -> None:
        """Spawn a radiant celestial particle path pointing from the player toward a target!"""
        px, py, pz = origin
        tx, tz = target_xz
        dx, dz = tx - px, tz - pz
        dist = math.hypot(dx, dz)
        if dist < 2.0:
            return
        ux, uz = dx / dist, dz / dist
        max_len = min(22.0, dist)
        try:
            await self.rcon.command(
                f"execute in {dim} run playsound minecraft:block.amethyst_block.chime master {player} {px:.1f} {py:.1f} {pz:.1f} 0.9 1.3"
            )
            # Draw 10 shimmering steps of end_rod + glow along the vector
            for step in range(2, int(max_len) + 1, 2):
                sx = px + ux * step
                sz = pz + uz * step
                sy = py + 1.2 + (step * 0.06)
                await self.rcon.command(
                    f"execute in {dim} run particle minecraft:end_rod {sx:.1f} {sy:.1f} {sz:.1f} 0.12 0.12 0.12 0.01 4 force {player}"
                )
            # Beacon flare at the tip of the 22-block ray
            tip_x = px + ux * max_len
            tip_z = pz + uz * max_len
            tip_y = py + 1.8 + (max_len * 0.06)
            await self.rcon.command(
                f"execute in {dim} run particle minecraft:glow {tip_x:.1f} {tip_y:.1f} {tip_z:.1f} 0.35 0.6 0.35 0.02 18 force {player}"
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("cast_guiding_trail note: %s", exc)

    async def execute_god_tool(
        self,
        player: str,
        tool: str,
        args: dict[str, Any],
        *,
        live_world: dict[str, Any] | None = None,
    ) -> GuardedResult:
        """Execute a strictly whitelisted Seraph Aetherion tool."""
        player = sanitize_player(player)
        tool = (tool or "none").strip().lower()
        if tool in {"none", ""}:
            return GuardedResult(False, "")

        # 1. Dismiss self
        if tool == "dismiss":
            return GuardedResult(True, "DISMISS_GOD")

        # 2. Weather clear (global 30m cooldown, max 2/day)
        if tool == "set_weather_clear":
            ok, wait = await self.memory.check_cooldown("god:weather", daily_limit=2)
            if not ok:
                reason = "daily limit of 2 reached" if wait == -1 else f"cooldown: {wait // 60 + 1}m remaining"
                return GuardedResult(False, f"Sky-clearing ritual unavailable ({reason}).")
            await self.rcon.command("weather clear 1200s")
            await self.rcon.command(
                f"execute at {player} run playsound minecraft:entity.player.levelup master @a[distance=..48] ~ ~ ~ 0.6 1.4"
            )
            await self.memory.set_cooldown("god:weather", 1800)
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion cleared the skies at {player}'s plea.", player)
            return GuardedResult(True, "The skies over Valoria have cleared.")

        # 3. Time day (global 30m cooldown, max 2/day)
        if tool == "set_time_day":
            ok, wait = await self.memory.check_cooldown("god:time", daily_limit=2)
            if not ok:
                reason = "daily limit of 2 reached" if wait == -1 else f"cooldown: {wait // 60 + 1}m remaining"
                return GuardedResult(False, f"Dawn ritual unavailable ({reason}).")
            await self.rcon.command("time set day")
            await self.memory.set_cooldown("god:time", 1800)
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion summoned dawn for {player}.", player)
            return GuardedResult(True, "Dawn breaks across Valoria.")

        # 4. Heal & feed player (20m per-player cooldown)
        if tool == "heal_and_feed":
            key = f"god:heal:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Healing grace on cooldown ({wait // 60 + 1}m remaining).")
            await self.rcon.command(f"effect give {player} minecraft:instant_health 1 1 true")
            await self.rcon.command(f"effect give {player} minecraft:saturation 3 1 true")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:heart ~ ~1.5 ~ 0.6 0.6 0.6 0.05 12 force"
            )
            await self.memory.set_cooldown(key, 1200)
            return GuardedResult(True, f"Restored vitality to {player}.")

        # 5. Minor buff (20m per-player cooldown, strict whitelist)
        if tool == "buff_minor":
            effect = str(args.get("effect", "")).strip().lower()
            if not effect.startswith("minecraft:"):
                effect = f"minecraft:{effect}"
            if effect not in GOD_BUFF_WHITELIST:
                log.warning("Blocked disallowed God buff request: %s", effect)
                return GuardedResult(False, "That enchantment exceeds Survival balance.")
            key = f"god:buff:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Minor ward on cooldown ({wait // 60 + 1}m remaining).")
            duration = min(int(args.get("duration", 120)), GOD_BUFF_WHITELIST[effect])
            await self.rcon.command(f"effect give {player} {effect} {duration} 0 true")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:enchant ~ ~1 ~ 0.8 0.8 0.8 0.2 25 force"
            )
            await self.memory.set_cooldown(key, 1200)
            return GuardedResult(True, f"Bestowed {effect.split(':')[1]} ({duration}s) upon {player}.")

        # 6. Basic item blessing (60m per-player cooldown, strict whitelist!)
        if tool == "grant_blessing":
            item = str(args.get("item", "")).strip().lower()
            if not item.startswith("minecraft:"):
                item = f"minecraft:{item}"
            if item not in GOD_BLESSING_WHITELIST:
                log.warning("BLOCKED forbidden God item request by %s: %s", player, item)
                return GuardedResult(False, "Valoria's laws forbid bestowing rare or overpowered items.")
            key = f"god:item:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Supply blessing on cooldown ({wait // 60 + 1}m remaining).")
            max_qty = GOD_BLESSING_WHITELIST[item]
            qty = max(1, min(int(args.get("count", max_qty)), max_qty))
            await self.rcon.command(f"give {player} {item} {qty}")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:end_rod ~ ~1 ~ 0.6 0.6 0.6 0.05 18 force"
            )
            await self.memory.set_cooldown(key, 3600)
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion granted {qty}x {item.split(':')[1]} to {player}.", player)
            return GuardedResult(True, f"Granted {qty}x {item.split(':')[1]} to {player}.")

        # 7. Directional hint + celestial guiding trail (no teleport!)
        if tool == "locate_hint":
            kind = str(args.get("kind", "biome")).strip().lower()
            target = str(args.get("target", "")).strip().lower()
            if not target.startswith("minecraft:"):
                target = f"minecraft:{target}"
            spec = f"{kind}:{target}"
            if spec not in GOD_LOCATE_WHITELIST:
                # Auto-try opposite kind if LLM swapped biome/structure
                alt_kind = "structure" if kind == "biome" else "biome"
                if f"{alt_kind}:{target}" in GOD_LOCATE_WHITELIST:
                    kind = alt_kind
                    spec = f"{kind}:{target}"
                else:
                    return GuardedResult(False, "That destination lies beyond celestial sight.")
            key = f"god:locate:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Celestial sight recharging ({wait // 60 + 1}m remaining).")
            resp = await self.rcon.command(f"execute at {player} run locate {kind} {target}")
            await self.memory.set_cooldown(key, 300)
            m = re.search(r"\((-?\d+),\s*~?(-?\d*),\s*(-?\d+)\)\s*\((\d+)\s*blocks", resp)
            if m:
                tx, tz, dist = int(m.group(1)), int(m.group(3)), m.group(4)
                bearing = ""
                if live_world and live_world.get("player_pos"):
                    px, py, pz, dim = live_world["player_pos"]
                    bearing = f" {compass_direction(tx - px, tz - pz)}"
                    asyncio.create_task(self.cast_guiding_trail(player, (px, py, pz), (float(tx), float(tz)), dim))
                label = target.split(":")[1].replace("_", " ")
                return GuardedResult(True, f"{label} lies ~{dist} blocks{bearing} (X≈{tx}, Z≈{tz}) — follow the golden light!")
            return GuardedResult(False, "No such landmark could be sensed in this dimension.")

        # 7b. Celestial Guiding Trail toward another online player or active NPC (15s cooldown, no teleport!)
        if tool == "guide_trail":
            raw_target = str(args.get("target", "")).strip().lstrip("@").lower()
            if not raw_target or not live_world or not live_world.get("player_pos"):
                return GuardedResult(False, "")
            px, py, pz, pdim = live_world["player_pos"]

            # Search online players first, then active NPCs
            found: dict[str, Any] | None = None
            for op in live_world.get("other_players", []):
                if raw_target == op["name"].lower() or raw_target in op["name"].lower():
                    found = op
                    break
            if not found:
                for npc in live_world.get("active_npcs", []):
                    if (
                        raw_target == npc["id"].lower()
                        or raw_target in npc["name"].lower()
                        or (raw_target in {"merchant", "trader", "shop"} and npc.get("kind") == "merchant")
                    ):
                        found = npc
                        break
            if not found:
                return GuardedResult(False, f"No soul named '{raw_target}' walks the realm right now.")
            if found["dim"] != pdim:
                dim_lbl = found["dim"].split(":")[-1].replace("_", " ").title()
                return GuardedResult(True, f"{found['name']} is currently in {dim_lbl} (X={int(found['x'])}, Y={int(found['y'])}, Z={int(found['z'])}).")
            asyncio.create_task(
                self.cast_guiding_trail(player, (px, py, pz), (float(found["x"]), float(found["z"])), pdim)
            )
            return GuardedResult(
                True,
                f"Guiding light cast {found['bearing']} toward {found['name']} ({found['dist']}m, X={int(found['x'])}, Y={int(found['y'])}, Z={int(found['z'])}).",
            )

        # 8. Clear ordinary nearby monsters (30m cooldown, never touches bosses or NPCs!)
        if tool == "clear_hostile_nearby":
            key = f"god:ward:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Banishing ward on cooldown ({wait // 60 + 1}m remaining).")
            for mob in ("zombie", "skeleton", "creeper", "spider", "phantom"):
                await self.rcon.command(
                    f"execute at {player} run tp @e[type=minecraft:{mob},distance=..14,tag=!mc1_npc,tag=!mc1_minion,tag=!mc1_guard] ~ -200 ~"
                )
            await self.rcon.command(
                f"execute at {player} run particle minecraft:flash ~ ~1 ~ 0 0 0 0 1 force"
            )
            await self.memory.set_cooldown(key, 1800)
            return GuardedResult(True, f"Radiant light banished nearby monsters around {player} (14 blocks).")

        log.warning("Rejected unknown God tool '%s'", tool)
        return GuardedResult(False, "Action not permitted.")
