"""Hard-coded Survival Guardrails for NPC God (Seraph Aetherion) & Special NPC actions.

LLMs NEVER get raw command execution. Every tool call is strictly validated here
against immutable whitelists, max quantities, cooldowns, and daily caps.
"""

from __future__ import annotations

import logging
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

# Allowed biomes/structures for directional hints (no teleport!)
GOD_LOCATE_WHITELIST: set[str] = {
    "biome:minecraft:cherry_grove",
    "biome:minecraft:plains",
    "biome:minecraft:jungle",
    "biome:minecraft:desert",
    "biome:minecraft:pale_garden",
    "biome:minecraft:mushroom_fields",
    "biome:minecraft:deep_dark",
    "structure:minecraft:village_plains",
    "structure:minecraft:ancient_city",
    "structure:minecraft:trial_chambers",
    "structure:minecraft:fortress",
    "structure:minecraft:monument",
}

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

    async def execute_god_tool(self, player: str, tool: str, args: dict[str, Any]) -> GuardedResult:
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
                reason = "đã hết 2 lần đổi thời tiết hôm nay" if wait == -1 else f"cần chờ thêm {wait // 60 + 1} phút"
                return GuardedResult(False, f"Phép tạnh mưa chưa thể dùng ({reason}).")
            await self.rcon.command("weather clear 1200s")
            await self.rcon.command(
                f"execute at {player} run playsound minecraft:entity.player.levelup master @a[distance=..48] ~ ~ ~ 0.6 1.4"
            )
            await self.memory.set_cooldown("god:weather", 1800)
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion đã làm quang mây theo lời cầu của {player}.", player)
            return GuardedResult(True, "Bầu trời Valoria đã quang mây.")

        # 3. Time day (global 30m cooldown, max 2/day)
        if tool == "set_time_day":
            ok, wait = await self.memory.check_cooldown("god:time", daily_limit=2)
            if not ok:
                reason = "đã hết 2 lần gọi bình minh hôm nay" if wait == -1 else f"cần chờ thêm {wait // 60 + 1} phút"
                return GuardedResult(False, f"Phép gọi bình minh chưa thể dùng ({reason}).")
            await self.rcon.command("time set day")
            await self.memory.set_cooldown("god:time", 1800)
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion đã triệu hồi bình minh giúp {player}.", player)
            return GuardedResult(True, "Ánh bình minh đã trở lại trên Valoria.")

        # 4. Heal & feed player (20m per-player cooldown)
        if tool == "heal_and_feed":
            key = f"god:heal:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Phép hồi phục cần chờ thêm {wait // 60 + 1} phút.")
            await self.rcon.command(f"effect give {player} minecraft:instant_health 1 1 true")
            await self.rcon.command(f"effect give {player} minecraft:saturation 3 1 true")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:heart ~ ~1.5 ~ 0.6 0.6 0.6 0.05 12 force"
            )
            await self.memory.set_cooldown(key, 1200)
            return GuardedResult(True, f"Đã ban phúc hồi sinh lực cho {player}.")

        # 5. Minor buff (20m per-player cooldown, strict whitelist)
        if tool == "buff_minor":
            effect = str(args.get("effect", "")).strip().lower()
            if not effect.startswith("minecraft:"):
                effect = f"minecraft:{effect}"
            if effect not in GOD_BUFF_WHITELIST:
                log.warning("Blocked disallowed God buff request: %s", effect)
                return GuardedResult(False, "Loại bùa chú này vượt quá giới hạn cân bằng Survival.")
            key = f"god:buff:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Phép ban bùa cần chờ thêm {wait // 60 + 1} phút.")
            duration = min(int(args.get("duration", 120)), GOD_BUFF_WHITELIST[effect])
            await self.rcon.command(f"effect give {player} {effect} {duration} 0 true")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:enchant ~ ~1 ~ 0.8 0.8 0.8 0.2 25 force"
            )
            await self.memory.set_cooldown(key, 1200)
            return GuardedResult(True, f"Đã ban {effect.split(':')[1]} ({duration}s) cho {player}.")

        # 6. Basic item blessing (60m per-player cooldown, strict whitelist!)
        if tool == "grant_blessing":
            item = str(args.get("item", "")).strip().lower()
            if not item.startswith("minecraft:"):
                item = f"minecraft:{item}"
            if item not in GOD_BLESSING_WHITELIST:
                log.warning("BLOCKED forbidden God item request by %s: %s", player, item)
                return GuardedResult(False, "Quy luật Valoria nghiêm cấm ban tặng vật phẩm quý hiếm hoặc phá vỡ cân bằng.")
            key = f"god:item:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Ân điển vật phẩm chỉ được ban mỗi 60 phút (còn {wait // 60 + 1} phút).")
            max_qty = GOD_BLESSING_WHITELIST[item]
            qty = max(1, min(int(args.get("count", max_qty)), max_qty))
            await self.rcon.command(f"give {player} {item} {qty}")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:end_rod ~ ~1 ~ 0.6 0.6 0.6 0.05 18 force"
            )
            await self.memory.set_cooldown(key, 3600)
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion ban {qty}x {item.split(':')[1]} cho {player}.", player)
            return GuardedResult(True, f"Đã ban {qty}x {item.split(':')[1]} cho {player}.")

        # 7. Directional hint only (no teleport!)
        if tool == "locate_hint":
            kind = str(args.get("kind", "biome")).strip().lower()
            target = str(args.get("target", "")).strip().lower()
            if not target.startswith("minecraft:"):
                target = f"minecraft:{target}"
            spec = f"{kind}:{target}"
            if spec not in GOD_LOCATE_WHITELIST:
                return GuardedResult(False, "Địa điểm này nằm ngoài tầm soi chiếu cho phép.")
            key = f"god:locate:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Thiên nhãn cần hồi phục thêm {wait // 60 + 1} phút.")
            resp = await self.rcon.command(f"execute at {player} run locate {kind} {target}")
            await self.memory.set_cooldown(key, 900)
            # Extract distance only / rough direction hint without giving away exact spoiler if preferred
            m = re.search(r"\((-?\d+),\s*~?(-?\d*),\s*(-?\d+)\)\s*\((\d+)\s*blocks", resp)
            if m:
                dist = m.group(4)
                return GuardedResult(True, f"Thiên nhãn cảm nhận {target.split(':')[1]} cách ngươi khoảng {dist} block (tọa độ gần đúng: X≈{int(m.group(1)) // 100 * 100}, Z≈{int(m.group(3)) // 100 * 100}).")
            return GuardedResult(False, "Không tìm thấy địa điểm đó trong tầm cảm ứng gần đây.")

        # 8. Clear ordinary nearby monsters (30m cooldown, never touches bosses or NPCs!)
        if tool == "clear_hostile_nearby":
            key = f"god:ward:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Kết giới xua tà cần chờ thêm {wait // 60 + 1} phút.")
            for mob in ("zombie", "skeleton", "creeper", "spider", "phantom"):
                await self.rcon.command(
                    f"execute at {player} run tp @e[type=minecraft:{mob},distance=..14,tag=!mc1_npc] ~ -200 ~"
                )
            await self.rcon.command(
                f"execute at {player} run particle minecraft:flash ~ ~1 ~ 0 0 0 0 1 force"
            )
            await self.memory.set_cooldown(key, 1800)
            return GuardedResult(True, f"Ánh sáng thần thánh đã xua tan quái vật quanh {player} (14 block).")

        log.warning("Rejected unknown God tool '%s'", tool)
        return GuardedResult(False, "Hành động không được phép.")
