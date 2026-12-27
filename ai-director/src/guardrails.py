"""Hard-coded Survival Guardrails for NPC God (Seraph Aetherion) & Special NPC actions.

LLMs NEVER get raw command execution. Every tool call is strictly validated here
against immutable whitelists, max quantities, cooldowns, and daily caps.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from dataclasses import dataclass
from typing import Any

from .fallback_engine import _is_vietnamese
from .memory_store import MemoryStore
from .rcon_client import AsyncRconClient
from .spawn_toggle import npc_accounting
from .purchase_ledger import npc_purchase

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
    speech_override: str = ""


@dataclass
class SkyVoteState:
    tool: str
    requester: str
    voters: set[str]
    objectors: set[str]
    needed: int
    expires_at: float
    cancel_event: asyncio.Event
    wait_sec: float = 20.0
    task: asyncio.Task[Any] | None = None


def sanitize_player(name: str) -> str:
    if not SAFE_PLAYER_RE.match(name):
        raise ValueError(f"Unsafe player identifier: {name!r}")
    return name


def safe_int(value: Any, default: int = 0) -> int:
    """Safely coerce an untrusted LLM/JSON numeric argument without raising ValueError/TypeError."""
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        m = re.search(r"-?\d+", str(value))
        return int(m.group(0)) if m else default


def compute_offering_favor(kind: str, daily_index: int) -> int:
    """Daily diminishing Divine Favor schedule (D9) shared across tribute, mend, haste & explore."""
    idx = min(max(1, daily_index) - 1, 3)
    if kind == "tribute":
        return (8, 4, 2, 1)[idx]
    return (4, 2, 1, 1)[idx]


class GuardedActionExecutor:
    """Validates and executes strictly whitelisted NPC actions."""

    def __init__(
        self,
        rcon: AsyncRconClient,
        memory: MemoryStore,
        messages: Any | None = None,
        *,
        kestrel_enabled: bool = False,
    ) -> None:
        self.rcon = rcon
        self.memory = memory
        self.messages = messages
        self.kestrel_enabled = bool(kestrel_enabled)
        # Pending Astral Tether consent requests: target_lower -> (requester, expires_at, dim)
        self.pending_tethers: dict[str, tuple[str, float, str]] = {}
        # Active global sky-ritual objection vote (D8: dawn / clear weather)
        self.active_sky_vote: SkyVoteState | None = None
        self._sky_vote_lock = asyncio.Lock()
        self.sky_vote_duration_sec: float = 20.0

    def register_sky_objection(self, player: str) -> bool:
        """Record a deduplicated objection from an eligible Overworld ACTIVE voter."""
        vote = self.active_sky_vote
        if vote is None:
            return False
        p_low = player.lower()
        if p_low not in vote.voters:
            return False
        vote.objectors.add(p_low)
        if len(vote.objectors) >= vote.needed:
            vote.cancel_event.set()
        return True

    async def cancel_pending_sky_vote(self) -> None:
        """Cancel any active sky vote cleanly without applying the spell or consuming quotas."""
        vote = self.active_sky_vote
        if vote is None:
            return
        self.active_sky_vote = None
        if vote.task and not vote.task.done():
            vote.task.cancel()
            try:
                await vote.task
            except asyncio.CancelledError:
                pass

    async def _collect_overworld_active_voters(
        self, requester: str, live_world: dict[str, Any] | None
    ) -> list[str]:
        req_low = requester.lower()
        if live_world and "overworld_active_voters" in live_world:
            return [v for v in live_world["overworld_active_voters"] if v.lower() != req_low]
        voters: list[str] = []
        for op in (live_world or {}).get("other_players") or []:
            name = str(op.get("name", ""))
            if not name or name.lower() == req_low:
                continue
            if op.get("dim") != "minecraft:overworld":
                continue
            if "activity_state" in op:
                if op["activity_state"] == "ACTIVE":
                    voters.append(name)
                continue
            try:
                resp = await self.rcon.command(f"humanai activity {sanitize_player(name)}")
                if not resp or not resp.startswith("ACTIVITY "):
                    voters.append(name)
                    continue
                m_st = re.search(r"state=([A-Z_]+)", resp)
                if not m_st or m_st.group(1) == "ACTIVE":
                    voters.append(name)
            except Exception as exc:  # noqa: BLE001
                log.debug("_collect_overworld_active_voters(%s) error — assuming ACTIVE: %s", name, exc)
                voters.append(name)
        return voters

    async def _apply_sky_ritual(self, tool: str, player: str) -> str:
        if tool == "set_weather_clear":
            await self.rcon.command("weather clear 1200s")
            try:
                await self.rcon.command(
                    f"execute at {player} run playsound minecraft:entity.player.levelup master @a[distance=..48] ~ ~ ~ 0.6 1.4"
                )
            except Exception as exc:  # noqa: BLE001
                log.debug("_apply_sky_ritual playsound error: %s", exc)
            await self.memory.set_cooldown("god:weather", 1800)
            await self.memory.set_cooldown(f"god:sky_player:{player.lower()}", 0)
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion cleared the skies at {player}'s plea.", player)
            return "The skies over Valoria have cleared."
        await self.rcon.command("time set day")
        await self.memory.set_cooldown("god:time", 1800)
        await self.memory.set_cooldown(f"god:sky_player:{player.lower()}", 0)
        await self.memory.log_world_event("god_blessing", f"Seraph Aetherion summoned dawn for {player}.", player)
        return "Dawn breaks across Valoria."

    async def _resolve_sky_vote(self, vote: SkyVoteState) -> None:
        notice_msg = ""
        notice_color = "aqua"
        ritual_lbl = "clear skies" if vote.tool == "set_weather_clear" else "dawn"
        try:
            try:
                await asyncio.wait_for(vote.cancel_event.wait(), timeout=vote.wait_sec)
            except asyncio.TimeoutError:
                pass
            async with self._sky_vote_lock:
                if self.active_sky_vote is not vote:
                    return
                try:
                    vetoed = len(vote.objectors) >= vote.needed
                    if vetoed:
                        await self.memory.set_cooldown(f"god:sky_retry:{vote.requester.lower()}", 600)
                        notice_msg = (
                            self.messages.format("sky_vote_vetoed", ritual=ritual_lbl)
                            if self.messages
                            else f"✦ The {ritual_lbl} plea was halted by objection. Try again in 10m."
                        )
                        notice_color = "yellow"
                    else:
                        done_msg = await self._apply_sky_ritual(vote.tool, vote.requester)
                        msg_key = "sky_cleared" if vote.tool == "set_weather_clear" else "sky_dawn"
                        notice_msg = self.messages.format(msg_key) if self.messages else f"✦ {done_msg}"
                        notice_color = "aqua"
                except Exception as exc:  # noqa: BLE001
                    log.warning("Sky ritual resolution failed for %s (%s): %s", vote.requester, vote.tool, exc)
                    notice_msg = (
                        self.messages.format("sky_vote_error", ritual=ritual_lbl)
                        if self.messages
                        else f"✦ The {ritual_lbl} ritual faltered. No charge spent — try again."
                    )
                    notice_color = "red"
                finally:
                    if self.active_sky_vote is vote:
                        self.active_sky_vote = None
            if notice_msg:
                try:
                    await self.rcon.system_notice("@a", notice_msg, notice_color)
                except Exception as exc:  # noqa: BLE001
                    log.debug("_resolve_sky_vote system_notice failed: %s", exc)
        except asyncio.CancelledError:
            # Restart / shutdown mid-vote: spell does NOT happen and NO daily use or cooldown is spent!
            if self.active_sky_vote is vote:
                self.active_sky_vote = None
            raise

    async def _count_item(self, player: str, item_id: str) -> int:
        resp = await self.rcon.command(f"clear {player} {item_id} 0")
        m = re.search(r"Found (\d+) matching", resp or "")
        return int(m.group(1)) if m else 0

    @npc_accounting()
    async def take_item(self, player: str, item: str, n: int) -> bool:
        """Remove exactly n items, or nothing. The reply of `clear` is the source of truth."""
        if n <= 0:
            return True
        p = sanitize_player(player)
        resp = await self.rcon.command(f"clear {p} {item} {n}")
        m = re.search(r"Removed (\d+)", resp or "")
        got = int(m.group(1)) if m else 0
        if got >= n:
            return True
        if got > 0:
            await self.rcon.command(f"give {p} {item} {got}")
        return False

    async def _check_not_in_combat(self, player: str, window_sec: int = 15) -> tuple[bool, int]:
        resp = await self.rcon.command(f"humanai combatcheck {player} {window_sec}")
        m = re.search(r"COMBAT\s+(true|false)\s+(\d+)", resp or "")
        if m and m.group(1) == "true":
            rem = max(1, window_sec - int(m.group(2)))
            return False, rem
        return True, 0

    async def cast_guiding_trail(
        self,
        player: str,
        origin: tuple[float, float, float],
        target_xz: tuple[float, float],
        dim: str,
        label: str = "Destination",
    ) -> None:
        """Launch native 20 TPS animated 14-second Golden Guidance of Grace + Action Bar compass!"""
        px, py, pz = origin
        tx, tz = target_xz
        if math.hypot(tx - px, tz - pz) < 2.0:
            return
        safe_lbl = re.sub(r"[^A-Za-z0-9_]", "_", label.strip())[:24] or "Destination"
        try:
            await self.rcon.command(
                f"execute in {dim} run playsound minecraft:block.amethyst_block.chime master {player} {px:.1f} {py:.1f} {pz:.1f} 1.0 1.25"
            )
            await self.rcon.command(f"humanai godtrail {player} {tx:.1f} {tz:.1f} {safe_lbl}")
        except Exception as exc:  # noqa: BLE001
            log.debug("cast_guiding_trail note: %s", exc)

    @npc_purchase
    async def complete_pending_tether(self, target_player: str) -> tuple[bool, str]:
        """Execute a consented Astral Tether teleport when the target player types 'accept'."""
        t_key = target_player.lower()
        req_entry = self.pending_tethers.get(t_key)
        if not req_entry:
            return False, ""
        requester, expires_at, _ = req_entry
        if time.time() > expires_at:
            self.pending_tethers.pop(t_key, None)
            return False, "The Astral Tether invitation has faded."

        self.pending_tethers.pop(t_key, None)
        req_p = sanitize_player(requester)
        tgt_p = sanitize_player(target_player)

        # Re-verify combat guard on BOTH players!
        ok_r, rem_r = await self._check_not_in_combat(req_p, 15)
        ok_t, rem_t = await self._check_not_in_combat(tgt_p, 15)
        if not ok_r:
            return False, f"{req_p} entered combat ({rem_r}s remaining) — Astral Tether cancelled."
        if not ok_t:
            return False, f"You are in combat ({rem_t}s remaining) — Astral Tether cancelled."

        # Re-verify dimensions right at accept time so nobody sneaks across the End barrier!
        req_dim_raw = await self.rcon.command(f"data get entity {req_p} Dimension")
        tgt_dim_raw = await self.rcon.command(f"data get entity {tgt_p} Dimension")
        m_rd = re.search(r'"([a-z0-9_:-]+)"', req_dim_raw or "")
        m_td = re.search(r'"([a-z0-9_:-]+)"', tgt_dim_raw or "")
        req_dim = m_rd.group(1) if m_rd else "minecraft:overworld"
        tgt_dim = m_td.group(1) if m_td else "minecraft:overworld"
        if tgt_dim == "minecraft:the_end" and req_dim != "minecraft:the_end":
            return False, "Valoria's laws forbid tethering across the End barrier — enter the End Portal thyself!"

        # Deduct cost atomically: 2 Ender Pearls + (8 Emeralds OR 12 Gold Ingots)
        if not await self.take_item(req_p, "minecraft:ender_pearl", 2):
            return False, f"{req_p} lacks the offering (requires 2 Ender Pearls + 8 Emeralds or 12 Gold Ingots)."
        if await self.take_item(req_p, "minecraft:emerald", 8):
            cost_lbl = "8 Emeralds + 2 Ender Pearls"
        elif await self.take_item(req_p, "minecraft:gold_ingot", 12):
            cost_lbl = "12 Gold Ingots + 2 Ender Pearls"
        else:
            await self.rcon.command(f"give {req_p} minecraft:ender_pearl 2")
            return False, f"{req_p} lacks the offering (requires 2 Ender Pearls + 8 Emeralds or 12 Gold Ingots)."

        await self.rcon.command(f"execute at {req_p} run particle minecraft:portal ~ ~1 ~ 0.6 0.9 0.6 0.15 40 force")
        await self.rcon.command(f"tp {req_p} {tgt_p}")
        await self.rcon.command(f"execute at {req_p} run particle minecraft:totem_of_undying ~ ~1 ~ 0.6 0.9 0.6 0.12 35 force")
        await self.rcon.command(f"execute at {req_p} run playsound minecraft:entity.enderman.teleport master @a[distance=..24] ~ ~ ~ 0.9 0.85")
        # Balanced Astral Exhaustion penalty (cannot be used to ambush or cheese combat!)
        await self.rcon.command(f"effect give {req_p} minecraft:slowness 20 0 true")
        await self.rcon.command(f"effect give {req_p} minecraft:weakness 30 0 true")
        await self.rcon.command(f"effect give {req_p} minecraft:hunger 30 1 true")
        await self.rcon.command(f"effect give {req_p} minecraft:nausea 6 0 true")
        # Non-lethal 3-heart void toll if healthy (> 8 HP)
        hp_raw = await self.rcon.command(f"data get entity {req_p} Health")
        m_hp = re.search(r"([0-9]+(?:\.[0-9]+)?)f", hp_raw or "")
        if m_hp and float(m_hp.group(1)) > 10.0:
            await self.rcon.command(f"damage {req_p} 6 minecraft:magic")
        await self.memory.set_cooldown(f"god:tether:{req_p.lower()}", 3600)
        await self.memory.log_world_event("god_tether", f"Seraph Aetherion tethered {req_p} across Valoria to {tgt_p}.", req_p)
        return True, f"Astral Tether complete! {req_p} arrived beside {tgt_p} (-{cost_lbl}, Astral Exhaustion applied)."

    @npc_purchase
    async def execute_god_tool(
        self,
        player: str,
        tool: str,
        args: dict[str, Any],
        *,
        live_world: dict[str, Any] | None = None,
        message: str = "",
    ) -> GuardedResult:
        """Execute a strictly whitelisted Seraph Aetherion tool."""
        player = sanitize_player(player)
        tool = (tool or "none").strip().lower()
        is_vi = _is_vietnamese(message)
        if tool in {"none", ""}:
            return GuardedResult(False, "")

        # 1. Dismiss self
        if tool == "dismiss":
            return GuardedResult(True, "DISMISS_GOD")

        # 1B (HP.5). Free hover/follow controls (summoner-only, bypass Forsaken favor block!)
        if tool in {"follow_player", "stay_here"}:
            lw = live_world or {}
            summoner = str(lw.get("god_summoner") or "")
            if not lw.get("god_physical", True):
                return GuardedResult(
                    False,
                    "Ta đang ở xa, hãy gọi lại để ta hiện diện cạnh ngươi trước."
                    if is_vi
                    else "I speak only from afar just now; summon me near before bidding me move.",
                )
            if summoner and summoner.lower() != player.lower():
                return GuardedResult(
                    False,
                    f"Ta đang hiện diện theo lời gọi của {summoner}, {player}."
                    if is_vi
                    else f"I currently attend {summoner}'s call, {player}.",
                )
            target_mode = "follow" if tool == "follow_player" else "hover"
            try:
                resp = await self.rcon.command(f"humanai godmode Aetherion {target_mode} {player}")
                if resp and "unknown or incomplete command" in resp.lower():
                    log.debug("Old jar does not support humanai godmode — skipping gracefully.")
            except Exception as exc:  # noqa: BLE001
                log.debug("godmode note: %s", exc)
            if tool == "follow_player":
                speech = (
                    f"Ta sẽ lơ lửng theo sau ngươi, {player}. Nói 'ở lại đây' khi muốn ta dừng."
                    if is_vi
                    else f"I shall drift at thy back, {player}. Bid me 'stay here' when thou wish me to linger."
                )
                return GuardedResult(True, f"GOD_MODE_FOLLOW {player}", speech_override=speech)
            speech = (
                f"Ta sẽ tĩnh tại nơi này, {player}."
                if is_vi
                else f"I shall linger peacefully here, {player}."
            )
            return GuardedResult(True, f"GOD_MODE_HOVER {player}", speech_override=speech)

        # Divine Favor & Moral Judgment check!
        favor = await self.memory.get_divine_favor(player)
        cd_mult = 0.75 if favor >= 40 else 1.0  # Chosen (-25% regular blessing cooldowns!)
        if favor <= -20 and tool not in {"divine_offering", "locate_hint", "guide_trail", "celestial_decree"}:
            await self.rcon.command(f"execute at {player} run playsound minecraft:entity.lightning_bolt.thunder master {player} ~ ~ ~ 0.5 0.9")
            return GuardedResult(
                False,
                f"Thou art Forsaken (Divine Favor {favor}) — atone with an Absolution or Tribute offering before seeking blessings!",
            )

        # 2 & 3. Weather clear / Time day (D8: 1/player/day shared, global 30m CD & max 4/day each, 20s Overworld objection vote)
        if tool in {"set_weather_clear", "set_time_day"}:
            g_key = "god:weather" if tool == "set_weather_clear" else "god:time"
            ritual_lbl = "sky-clearing" if tool == "set_weather_clear" else "dawn"
            async with self._sky_vote_lock:
                if self.active_sky_vote is not None:
                    return GuardedResult(False, "Another sky ritual is already awaiting Valoria's consent — wait for it to conclude.")
                ok_g, wait_g = await self.memory.check_cooldown(g_key, daily_limit=4)
                if not ok_g:
                    reason = "daily limit of 4 reached" if wait_g == -1 else f"cooldown: {wait_g // 60 + 1}m remaining"
                    return GuardedResult(False, f"{ritual_lbl.capitalize()} ritual unavailable ({reason}).")
                ok_retry, wait_retry = await self.memory.check_cooldown(f"god:sky_retry:{player.lower()}")
                if not ok_retry:
                    return GuardedResult(False, f"{ritual_lbl.capitalize()} ritual paused after objection ({wait_retry // 60 + 1}m remaining).")
                ok_p, _ = await self.memory.check_cooldown(f"god:sky_player:{player.lower()}", daily_limit=1)
                if not ok_p:
                    return GuardedResult(False, "Thy daily dawn/weather plea (1/day) is already spent — return at tomorrow's dawn.")
                voters = await self._collect_overworld_active_voters(player, live_world)
                if not voters:
                    done_msg = await self._apply_sky_ritual(tool, player)
                    return GuardedResult(True, done_msg)
                needed = math.ceil(len(voters) / 3)
                wait_sec = float(self.sky_vote_duration_sec)
                vote = SkyVoteState(
                    tool=tool,
                    requester=player,
                    voters={v.lower() for v in voters},
                    objectors=set(),
                    needed=needed,
                    expires_at=time.time() + wait_sec,
                    cancel_event=asyncio.Event(),
                    wait_sec=wait_sec,
                )
                self.active_sky_vote = vote
                vote.task = asyncio.create_task(self._resolve_sky_vote(vote))
            disp_sec = max(1, int(round(wait_sec)))
            prompt_msg = (
                self.messages.format(
                    "sky_vote_prompt",
                    player=player,
                    ritual=ritual_lbl,
                    time=f"{disp_sec}s",
                    needed=needed,
                )
                if self.messages
                else f"✦ {player} asks for {ritual_lbl}. Say 'no' within {disp_sec}s to object ({needed} needed)."
            )
            await self.rcon.system_notice("@a", prompt_msg, "aqua")
            vote_speech = (
                f"Ta đang hỏi ý mọi người ở Overworld trong {disp_sec} giây, {player} — nếu không đủ phiếu phản đối, phép sẽ ứng nghiệm."
                if is_vi
                else f"I am asking the other travelers in the Overworld for {disp_sec} seconds, {player} — unless enough object, the ritual shall come to pass."
            )
            return GuardedResult(
                True,
                f"Asking {len(voters)} active Overworld traveler(s) ({needed} objection(s) cancel, {disp_sec}s).",
                speech_override=vote_speech,
            )

        # 4. Heal & feed player (20m per-player cooldown, blocked in combat!)
        if tool == "heal_and_feed":
            ok_c, rem_c = await self._check_not_in_combat(player, 15)
            if not ok_c:
                return GuardedResult(False, f"Celestial healing cannot intervene mid-battle ({rem_c}s out of combat required).")
            key = f"god:heal:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Healing grace on cooldown ({wait // 60 + 1}m remaining).")
            await self.rcon.command(f"effect give {player} minecraft:instant_health 1 1 true")
            await self.rcon.command(f"effect give {player} minecraft:saturation 3 1 true")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:heart ~ ~1.5 ~ 0.6 0.6 0.6 0.05 12 force"
            )
            await self.memory.set_cooldown(key, int(1200 * cd_mult))
            return GuardedResult(True, f"Restored vitality to {player}.")

        # 5. Minor buff (20m per-player cooldown, strict whitelist, blocked in combat!)
        if tool == "buff_minor":
            ok_c, rem_c = await self._check_not_in_combat(player, 15)
            if not ok_c:
                return GuardedResult(False, f"Minor wards cannot be invoked mid-battle ({rem_c}s out of combat required).")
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
            duration = max(1, min(safe_int(args.get("duration", 120), 120), GOD_BUFF_WHITELIST[effect]))
            await self.rcon.command(f"effect give {player} {effect} {duration} 0 true")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:enchant ~ ~1 ~ 0.8 0.8 0.8 0.2 25 force"
            )
            await self.memory.set_cooldown(key, int(1200 * cd_mult))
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
            qty = max(1, min(safe_int(args.get("count", max_qty), max_qty), max_qty))
            await self.rcon.command(f"give {player} {item} {qty}")
            await self.rcon.command(
                f"execute at {player} run particle minecraft:end_rod ~ ~1 ~ 0.6 0.6 0.6 0.05 18 force"
            )
            await self.memory.set_cooldown(key, int(3600 * cd_mult))
            await self.memory.log_world_event("god_blessing", f"Seraph Aetherion granted {qty}x {item.split(':')[1]} to {player}.", player)
            return GuardedResult(True, f"Granted {qty}x {item.split(':')[1]} to {player}.")

        # 7. Directional hint + native 20 TPS Guidance of Grace (fixed MC 26.4.1 [x, y, z] brackets!)
        if tool == "locate_hint":
            kind = str(args.get("kind", "biome")).strip().lower()
            target = str(args.get("target", "")).strip().lower()
            if not target.startswith("minecraft:"):
                target = f"minecraft:{target}"
            spec = f"{kind}:{target}"
            if spec not in GOD_LOCATE_WHITELIST:
                alt_kind = "structure" if kind == "biome" else "biome"
                if f"{alt_kind}:{target}" in GOD_LOCATE_WHITELIST:
                    kind = alt_kind
                    spec = f"{kind}:{target}"
                else:
                    return GuardedResult(False, "That destination lies beyond celestial sight.")
            if self.kestrel_enabled and not (kind == "biome" or "village" in target):
                return GuardedResult(
                    False,
                    "Celestial sight now yields landmark scouting to Kestrel the Scout — seek Kestrel (via Aldric) for dungeons and ruins.",
                )
            key = f"god:locate:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Celestial sight recharging ({wait // 60 + 1}m remaining).")
            resp = await self.rcon.command(f"execute at {player} run locate {kind} {target}")
            await self.memory.set_cooldown(key, int(300 * cd_mult))
            m = re.search(r"[\[(](-?\d+),\s*~?(-?\d*),\s*(-?\d+)[\])]\s*\((\d+)\s*blocks", resp or "")
            if m:
                tx, tz, dist = int(m.group(1)), int(m.group(3)), m.group(4)
                label = target.split(":")[1].replace("_", " ")
                bearing = ""
                if live_world and live_world.get("player_pos"):
                    px, py, pz, dim = live_world["player_pos"]
                    bearing = f" {compass_direction(tx - px, tz - pz)}"
                    await self.cast_guiding_trail(player, (px, py, pz), (float(tx), float(tz)), dim, label=label)
                return GuardedResult(True, f"{label.title()} lies ~{dist} blocks{bearing} (X≈{tx}, Z≈{tz}) — follow the Golden Guidance of Grace!")
            return GuardedResult(False, "No such landmark could be sensed in this dimension.")

        # 7b. Celestial Guiding Trail: NPCs get 20 TPS golden beam; OTHER PLAYERS get direction + ~100m rounded distance ONLY (P5 privacy!)
        if tool == "guide_trail":
            raw_target = str(args.get("target", "")).strip().lstrip("@").lower()
            if not raw_target or not live_world or not live_world.get("player_pos"):
                return GuardedResult(False, "")
            px, py, pz, pdim = live_world["player_pos"]

            found: dict[str, Any] | None = None
            is_other_player = False
            for op in live_world.get("other_players", []):
                if raw_target == op["name"].lower() or raw_target in op["name"].lower():
                    found = op
                    is_other_player = True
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
            if is_other_player:
                if found["dim"] != pdim:
                    dim_lbl = found["dim"].split(":")[-1].replace("_", " ").title()
                    return GuardedResult(True, f"{found['name']} currently walks the {dim_lbl}.")
                approx = max(100, int(round(float(found["dist"]) / 100.0) * 100))
                return GuardedResult(
                    True,
                    f"{found['name']} lies roughly ~{approx}m {found['bearing']}.",
                )
            if found["dim"] != pdim:
                dim_lbl = found["dim"].split(":")[-1].replace("_", " ").title()
                return GuardedResult(True, f"{found['name']} is currently in {dim_lbl} (X={int(found['x'])}, Y={int(found['y'])}, Z={int(found['z'])}).")
            await self.cast_guiding_trail(
                player, (px, py, pz), (float(found["x"]), float(found["z"])), pdim, label=found["name"]
            )
            return GuardedResult(
                True,
                f"Guidance of Grace cast {found['bearing']} toward {found['name']} ({found['dist']}m, X={int(found['x'])}, Z={int(found['z'])}).",
            )

        # 8. Clear ordinary nearby monsters (30m cooldown, never touches bosses or NPCs, blocked in combat!)
        if tool == "clear_hostile_nearby":
            ok_c, rem_c = await self._check_not_in_combat(player, 15)
            if not ok_c:
                return GuardedResult(False, f"Banishing ward cannot be invoked mid-battle ({rem_c}s out of combat required).")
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
            await self.memory.set_cooldown(key, int(1800 * cd_mult))
            return GuardedResult(True, f"Radiant light banished nearby monsters around {player} (14 blocks).")

        # 9. Astral Recall -> Teleport back to exact Bed / Respawn Anchor / World Spawn (45m CD, max 2/day, cost + Astral Exhaustion!)
        if tool == "astral_recall":
            key = f"god:recall:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key, daily_limit=2)
            if not ok:
                reason = "daily limit of 2 reached" if wait == -1 else f"cooldown: {wait // 60 + 1}m remaining"
                return GuardedResult(False, f"Astral Recall unavailable ({reason}).")
            ok_c, rem_c = await self._check_not_in_combat(player, 15)
            if not ok_c:
                return GuardedResult(False, f"Cannot recall during battle! Survive {rem_c}s out of combat first.")
            emeralds = await self._count_item(player, "minecraft:emerald")
            gold = await self._count_item(player, "minecraft:gold_ingot")
            if emeralds < 4 and gold < 8:
                return GuardedResult(False, "Astral Recall requires an offering of 4 Emeralds or 8 Gold Ingots.")

            # 3-second channeling with radiant warning (blocks combat-log!)
            await self.rcon.command(f"execute at {player} run particle minecraft:portal ~ ~1 ~ 0.6 0.9 0.6 0.1 28 force")
            await self.rcon.command(f"execute at {player} run playsound minecraft:block.portal.trigger master {player} ~ ~ ~ 0.6 1.2")
            await self.rcon.action_bar(player, "✦ Channeling Astral Recall (3s) — remain out of combat!", "aqua")
            await asyncio.sleep(3.0)
            ok_c2, rem_c2 = await self._check_not_in_combat(player, 15)
            if not ok_c2:
                return GuardedResult(False, f"Astral Recall interrupted by combat ({rem_c2}s remaining)!")

            # Deduct AFTER 3s channel using take_item (blocks drop-during-channel exploit!), refund on failure!
            if await self.take_item(player, "minecraft:emerald", 4):
                paid_item, paid_qty, cost_lbl = "minecraft:emerald", 4, "4 Emeralds"
            elif await self.take_item(player, "minecraft:gold_ingot", 8):
                paid_item, paid_qty, cost_lbl = "minecraft:gold_ingot", 8, "8 Gold Ingots"
            else:
                return GuardedResult(False, "Astral Recall cancelled — offering of 4 Emeralds or 8 Gold Ingots was no longer in thy pack.")

            res = await self.rcon.command(f"humanai recall {player}")
            if not res.startswith("RECALLED"):
                await self.rcon.command(f"give {player} {paid_item} {paid_qty}")
                return GuardedResult(False, "Could not anchor thy spirit to a respawn point (offering refunded).")
            # Balanced Astral Exhaustion penalty
            await self.rcon.command(f"effect give {player} minecraft:hunger 25 1 true")
            await self.rcon.command(f"effect give {player} minecraft:weakness 20 0 true")
            await self.rcon.command(f"effect give {player} minecraft:nausea 6 0 true")
            await self.memory.set_cooldown(key, 2700)  # 45m cooldown
            await self.memory.log_world_event("god_recall", f"Seraph Aetherion recalled {player} to their respawn point.", player)
            return GuardedResult(True, f"Recalled to respawn point (-{cost_lbl} • Astral Exhaustion 25s).")

        # 10. Astral Tether -> Teleport to another consenting real player (60m CD, max 2/day, 8E+2 Pearl + Exhaustion!)
        if tool == "astral_tether":
            raw_target = str(args.get("target", "")).strip().lstrip("@").lower()
            key = f"god:tether:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key, daily_limit=2)
            if not ok:
                reason = "daily limit of 2 reached" if wait == -1 else f"cooldown: {wait // 60 + 1}m remaining"
                return GuardedResult(False, f"Astral Tether unavailable ({reason}).")
            ok_c, rem_c = await self._check_not_in_combat(player, 15)
            if not ok_c:
                return GuardedResult(False, f"Cannot tether during combat ({rem_c}s remaining).")
            other_players = (live_world or {}).get("other_players") or []
            tgt = None
            for op in other_players:
                if raw_target and (raw_target == op["name"].lower() or raw_target in op["name"].lower()):
                    tgt = op
                    break
            if not tgt and len(other_players) == 1:
                tgt = other_players[0]
            if not tgt:
                return GuardedResult(False, "No other mortal walks Valoria to tether unto right now.")
            pdim = ((live_world or {}).get("player_pos") or (0, 0, 0, "minecraft:overworld"))[3]
            if tgt["dim"] == "minecraft:the_end" and pdim != "minecraft:the_end":
                return GuardedResult(False, "Valoria's laws forbid tethering across the End barrier — enter the End Portal thyself!")
            pearls = await self._count_item(player, "minecraft:ender_pearl")
            emeralds = await self._count_item(player, "minecraft:emerald")
            gold = await self._count_item(player, "minecraft:gold_ingot")
            if pearls < 2 or (emeralds < 8 and gold < 12):
                return GuardedResult(False, "Astral Tether requires 2 Ender Pearls + (8 Emeralds or 12 Gold Ingots).")
            t_name = str(tgt["name"])
            self.pending_tethers[t_name.lower()] = (player, time.time() + 30.0, str(tgt["dim"]))
            invite_msg = (
                self.messages.format("astral_tether_invite", player=player)
                if self.messages
                else f"✦ {player} asks to tether to you. Say 'accept' within 30s to agree."
            )
            await self.rcon.system_notice(t_name, invite_msg, "aqua")
            return GuardedResult(True, f"Sent Astral Tether request to @{t_name} (awaits their 'accept' within 30s • Cost: 8E/12G + 2 Pearls).")

        # 11. Divine Offering / Altar Tribute (tribute | haste | explore | absolution | mend) — D9 diminishing Favor
        if tool == "divine_offering":
            kind = str(args.get("kind", "tribute")).strip().lower()
            if kind == "absolution":
                key = f"god:offer_abs:{player.lower()}"
                ok, wait = await self.memory.check_cooldown(key)
                if not ok:
                    return GuardedResult(False, f"Absolution rite on cooldown ({wait // 60 + 1}m remaining).")
                if not await self.take_item(player, "minecraft:emerald", 12):
                    return GuardedResult(False, "Absolution requires 12 Emeralds + 1 Golden Apple.")
                if not await self.take_item(player, "minecraft:golden_apple", 1):
                    await self.rcon.command(f"give {player} minecraft:emerald 12")
                    return GuardedResult(False, "Absolution requires 12 Emeralds + 1 Golden Apple.")
                await self.memory.adjust_reputation(player, 20, faction="valoria_guild")
                fav_gain = min(max(20, -favor), max(0, 15 - favor)) if favor < 15 else 0
                new_fav = await self.memory.adjust_divine_favor(player, fav_gain) if fav_gain > 0 else favor
                calmed = await self.memory.reduce_all_grudges(player, 25)
                await self.rcon.command(f"execute at {player} run particle minecraft:totem_of_undying ~ ~1.2 ~ 0.7 0.9 0.7 0.12 35 force")
                await self.memory.set_cooldown(key, 3600)
                if fav_gain > 0:
                    fav_note = f"+{fav_gain} Divine Favor ({new_fav}, capped at 15)"
                    abs_speech = (
                        f"Tội lỗi của ngươi đã được gột rửa, {player} — nhận +{fav_gain} Đức Tin (hiện {new_fav}, trần 15) và xoa dịu {calmed} mối hiềm khích."
                        if is_vi
                        else f"Thy sins are washed away, {player} — +{fav_gain} Divine Favor (now {new_fav}, cap 15) and {calmed} grudge(s) calmed."
                    )
                else:
                    fav_note = f"+0 Divine Favor ({new_fav}, already at/above 15 cap)"
                    abs_speech = (
                        f"Đức Tin của ngươi đã vượt trần Rửa Tội rồi, {player} — +0 Đức Tin (vẫn {new_fav}), nhưng danh vọng và {calmed} mối hiềm khích đã được xoa dịu."
                        if is_vi
                        else f"Thy standing is already past Absolution's grace, {player} — +0 Divine Favor (still {new_fav}), though thy reputation and grudges are eased."
                    )
                return GuardedResult(
                    True,
                    f"Absolution granted! +20 Valoria/Guild Rep, {fav_note}, calmed {calmed} rival grudge(s) (-25).",
                    speech_override=abs_speech,
                )

            if kind == "mend":
                key = f"god:offer_mend:{player.lower()}"
                ok, wait = await self.memory.check_cooldown(key)
                if not ok:
                    return GuardedResult(False, f"Mend Spark on cooldown ({wait // 60 + 1}m remaining).")
                if await self.take_item(player, "minecraft:amethyst_shard", 6):
                    paid_m_item, paid_m_qty, c_lbl = "minecraft:amethyst_shard", 6, "6 Amethyst Shards"
                elif await self.take_item(player, "minecraft:gold_ingot", 8):
                    paid_m_item, paid_m_qty, c_lbl = "minecraft:gold_ingot", 8, "8 Gold Ingots"
                else:
                    return GuardedResult(False, "Mend Spark requires 6 Amethyst Shards or 8 Gold Ingots (hold damaged gear in main hand).")
                m_res = await self.rcon.command(f"humanai mend {player} 0.35")
                if not m_res.startswith("MENDED"):
                    await self.rcon.command(f"give {player} {paid_m_item} {paid_m_qty}")
                    return GuardedResult(False, "Hold a damaged weapon, tool, or armor piece in thy main hand first (no tribute taken).")
                daily_n = await self.memory.increment_daily_counter(f"god:favor_offer_daily:{player.lower()}")
                fav_gain = compute_offering_favor("mend", daily_n)
                new_fav = await self.memory.adjust_divine_favor(player, fav_gain)
                await self.memory.set_cooldown(key, 2700)
                if is_vi:
                    dim_hint = " Cống nạp lặp lại hôm nay giảm điểm — hãy nhận Sắc Lệnh Thiên Giới hoặc làm nhiệm vụ Valoria để nhận thêm Đức Tin." if fav_gain < 4 else ""
                    mend_speech = f"Trang bị của ngươi đã được tu sửa, {player} — nhận +{fav_gain} Đức Tin (hiện {new_fav}).{dim_hint}"
                else:
                    dim_hint = " Repeated offerings yield less today — undertake a Celestial Decree or Valoria quest for greater Favor." if fav_gain < 4 else ""
                    mend_speech = f"Thy steel is renewed, {player} — +{fav_gain} Divine Favor (now {new_fav}).{dim_hint}"
                return GuardedResult(
                    True,
                    f"Mend Spark restored 35% durability ({m_res.replace('MENDED ', '')}, -{c_lbl}, +{fav_gain} Divine Favor -> {new_fav}).",
                    speech_override=mend_speech,
                )

            if kind in {"haste", "explore"}:
                key = f"god:offer_boon:{player.lower()}"
                ok, wait = await self.memory.check_cooldown(key)
                if not ok:
                    return GuardedResult(False, f"Offering boon on cooldown ({wait // 60 + 1}m remaining).")
                if await self.take_item(player, "minecraft:lapis_lazuli", 16):
                    c_lbl = "16 Lapis"
                elif await self.take_item(player, "minecraft:gold_ingot", 8):
                    c_lbl = "8 Gold"
                else:
                    return GuardedResult(False, "This boon offering requires 8 Gold Ingots or 16 Lapis Lazuli.")
                if kind == "haste":
                    await self.rcon.command(f"effect give {player} minecraft:haste 240 1 true")
                    boon_lbl = "Haste II (4m)"
                else:
                    await self.rcon.command(f"effect give {player} minecraft:night_vision 300 0 true")
                    await self.rcon.command(f"effect give {player} minecraft:water_breathing 300 0 true")
                    boon_lbl = "Night Vision + Water Breathing (5m)"
                daily_n = await self.memory.increment_daily_counter(f"god:favor_offer_daily:{player.lower()}")
                fav_gain = compute_offering_favor(kind, daily_n)
                new_fav = await self.memory.adjust_divine_favor(player, fav_gain)
                await self.rcon.command(f"execute at {player} run particle minecraft:enchant ~ ~1.2 ~ 0.7 0.7 0.7 0.25 30 force")
                await self.memory.set_cooldown(key, 1800)
                if is_vi:
                    dim_hint = " Cống nạp lặp lại hôm nay giảm điểm — hãy nhận Sắc Lệnh Thiên Giới hoặc làm nhiệm vụ Valoria để nhận thêm Đức Tin." if fav_gain < 4 else ""
                    boon_speech = f"Lễ vật của ngươi đã được chấp thuận, {player} — ban {boon_lbl} và +{fav_gain} Đức Tin (hiện {new_fav}).{dim_hint}"
                else:
                    dim_hint = " Repeated offerings yield less today — undertake a Celestial Decree or Valoria quest for greater Favor." if fav_gain < 4 else ""
                    boon_speech = f"Thy offering is accepted, {player} — {boon_lbl} and +{fav_gain} Divine Favor (now {new_fav}).{dim_hint}"
                return GuardedResult(
                    True,
                    f"Offering accepted (-{c_lbl}) -> {boon_lbl} & +{fav_gain} Divine Favor ({new_fav}).",
                    speech_override=boon_speech,
                )

            # Default: humble tribute (+8/+4/+2/+1 Divine Favor/day + Luck I 5m)
            key = f"god:offer_trib:{player.lower()}"
            ok, wait = await self.memory.check_cooldown(key)
            if not ok:
                return GuardedResult(False, f"Tribute altar resting ({wait // 60 + 1}m remaining).")
            if await self.take_item(player, "minecraft:gold_ingot", 4):
                c_lbl = "4 Gold Ingots"
            elif await self.take_item(player, "minecraft:emerald", 4):
                c_lbl = "4 Emeralds"
            else:
                return GuardedResult(False, "A Divine Tribute requires 4 Gold Ingots or 4 Emeralds.")
            daily_n = await self.memory.increment_daily_counter(f"god:favor_offer_daily:{player.lower()}")
            fav_gain = compute_offering_favor("tribute", daily_n)
            new_fav = await self.memory.adjust_divine_favor(player, fav_gain)
            await self.rcon.command(f"effect give {player} minecraft:luck 300 0 true")
            await self.rcon.command(f"execute at {player} run particle minecraft:end_rod ~ ~1.2 ~ 0.6 0.6 0.6 0.06 24 force")
            await self.memory.set_cooldown(key, 900)
            if is_vi:
                dim_hint = " Cống nạp lặp lại hôm nay giảm điểm — hãy nhận Sắc Lệnh Thiên Giới hoặc làm nhiệm vụ Valoria để nhận thêm Đức Tin." if fav_gain < 8 else ""
                trib_speech = f"Lễ vật cống nạp của ngươi đã được chứng giám, {player} — nhận +{fav_gain} Đức Tin (hiện {new_fav}) và Luck I.{dim_hint}"
            else:
                dim_hint = " Repeated offerings yield less today — undertake a Celestial Decree or Valoria quest for greater Favor." if fav_gain < 8 else ""
                trib_speech = f"Thy tribute is weighed, {player} — +{fav_gain} Divine Favor (now {new_fav}) and Luck I.{dim_hint}"
            return GuardedResult(
                True,
                f"Tribute accepted (-{c_lbl}) -> +{fav_gain} Divine Favor ({new_fav}) & Luck I (5m).",
                speech_override=trib_speech,
            )

        # 12. Celestial Decree (voluntary Divine Trial Quest for Favor + Golden Apples! Max 2/player/day)
        if tool == "celestial_decree":
            existing = await self.memory.get_active_quests(player, npc_id="god_aetherion")
            if existing:
                return GuardedResult(True, f"Active Celestial Decree: {existing[0]['summary']}")
            ok_ab, wait_ab = await self.memory.check_cooldown(f"quest_abandon:god_aetherion:{player.lower()}")
            if not ok_ab:
                return GuardedResult(False, f"Thou hast set aside my last decree — return in {wait_ab // 60 + 1}m.")
            d_key = f"god:decree:{player.lower()}"
            ok_d, _ = await self.memory.check_cooldown(d_key, daily_limit=2)
            if not ok_d:
                return GuardedResult(False, "Thou hast already received 2 Celestial Decrees today — return at tomorrow's dawn.")
            await self.memory.create_quest(
                player=player,
                npc_id="god_aetherion",
                npc_name="Seraph Aetherion",
                quest_type="slay_bandit",
                target="any",
                required_count=1,
                reward_emeralds=8,
                summary="Celestial Decree: Vanquish 1 Outlaw in fair battle (Reward: +15 Divine Favor, 2x Golden Apple, 8 Emeralds)",
            )
            await self.memory.set_cooldown(d_key, 0)
            return GuardedResult(True, "Accepted Celestial Decree: Vanquish 1 Outlaw in fair battle (+15 Favor & 2x Golden Apple)!")

        log.warning("Rejected unknown God tool '%s'", tool)
        return GuardedResult(False, "Action not permitted.")
