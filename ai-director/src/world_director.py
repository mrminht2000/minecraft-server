"""World Director orchestrating NPC God, 5 Roaming Fantasy NPCs, and 4 Special Role Traders.

Key Gameplay Rules:
- Natural chat interaction (no !trade / !pay / !bounty prefixes needed).
- `@god` / `@aetherion` works from ANYWHERE in the world.
- All other NPCs (`@name` or plain nearby chat) ONLY respond when within earshot (<= 18 blocks).
- Challenging tactical combat abilities + rare battle-worn randomized loot with anti-farm protection.
- Friendly & Guild NPCs retaliate (guards / spells / bow) and penalize Reputation when struck!
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

import yaml

from .combat_harness import (
    ERA_LABELS,
    advance_world_era,
    build_adaptive_loadout,
    default_policy_for_style,
    drain_one_reflection,
    inspect_player_gear,
    process_match_report,
)
from .config import Settings
from .fallback_engine import FallbackContext, fallback_decide
from .guardrails import GuardedActionExecutor, sanitize_player
from .llm_brain import LLMBrain
from .log_watcher import LogEvent
from .loot_and_combat import (
    apply_combat_stats,
    get_entity_health,
    grant_ascension_rewards,
    grant_nemesis_revenge_bonus,
    roll_loot_drops,
    run_tactical_combat_tick,
    trigger_merchant_retaliation,
)
from .memory_store import MemoryStore
from .rcon_client import AsyncRconClient, snbt_text

log = logging.getLogger("mc1.director")

POS_RE = re.compile(r"\[\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?\s*\]")
DIM_RE = re.compile(r'"(minecraft:[a-z_]+)"')
LIST_PLAYERS_RE = re.compile(r"online:\s*(.*)$")


@dataclass
class ActiveRoamingNpc:
    npc_id: str
    mc_name: str
    display_name: str
    tag: str
    dimension: str
    tier: int
    is_bandit: bool
    stance: str  # "friendly" | "warning" | "hostile"
    spawned_at: float
    last_interaction: float
    x: float
    y: float
    z: float
    last_health: float = 40.0
    is_fake_player: bool = True
    adaptation_level: int = 0
    nemesis_rank: int = 0
    nemesis_suffix: str = ""
    custom_taunt: str = ""
    squad_id: str = ""
    trial_id: str = ""
    warned_players: set[str] = field(default_factory=set)
    combat_state: dict[str, Any] = field(default_factory=dict)


@dataclass
class ActiveAscensionTrial:
    trial_id: str
    player: str
    tier: int
    dimension: str
    remaining_npc_ids: set[str]
    started_at: float


@dataclass
class ActiveRoleNpc:
    npc_id: str
    display_name: str
    tag: str
    dimension: str
    spawned_at: float
    depart_at: float
    x: float
    y: float
    z: float
    permanent: bool = False


class WorldDirector:
    def __init__(
        self,
        settings: Settings,
        rcon: AsyncRconClient,
        memory: MemoryStore,
        brain: LLMBrain,
    ) -> None:
        self.settings = settings
        self.rcon = rcon
        self.memory = memory
        self.brain = brain
        self.guardrails = GuardedActionExecutor(rcon, memory)

        # Load YAML personas
        self.god_cfg: dict[str, Any] = self._load_yaml("god_aetherion.yaml")
        self.roaming_cfgs: dict[str, dict[str, Any]] = {
            item["id"]: item for item in self._load_yaml("roaming_npcs.yaml")["npcs"]
        }
        self.role_cfgs: dict[str, dict[str, Any]] = {
            item["id"]: item for item in self._load_yaml("special_roles.yaml")["npcs"]
        }

        # Track all Carpet Fake Player names so they are excluded from real online player counts
        self._managed_bot_names: set[str] = {self.god_cfg["mc_name"].lower()} | {
            str(cfg.get("mc_name", nid)).lower() for nid, cfg in self.roaming_cfgs.items()
        }

        # Runtime state
        self.online_players: set[str] = set()
        self.player_positions: dict[str, tuple[float, float, float, str]] = {}
        self.god_active: bool = False
        self.god_last_active: float = 0.0
        self.god_summoner: str | None = None
        self.active_roaming: dict[str, ActiveRoamingNpc] = {}
        self.active_roles: dict[str, ActiveRoleNpc] = {}
        self.active_trials: dict[str, ActiveAscensionTrial] = {}
        self.last_roaming_spawn: float = 0.0
        self.last_special_spawn: float = 0.0
        self.first_player_seen_at: float = 0.0
        self.priority_special_queue: list[str] = []
        self.role_last_health: dict[str, float] = {}
        self.role_retaliation_cd: dict[str, float] = {}
        self.guards_despawn_at: float = 0.0
        self.chat_rate_limit: dict[str, float] = {}
        self._stop = asyncio.Event()

    def _load_yaml(self, filename: str) -> dict[str, Any]:
        path = self.settings.personas_dir / filename
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def stop(self) -> None:
        self._stop.set()

    async def startup_cleanup(self) -> None:
        """Clear any orphaned dynamic NPCs/minions/Fake Players left over from a previous lifecycle."""
        try:
            await self.rcon.command(f"player {self.god_cfg['mc_name']} kill")
            for nid, cfg in self.roaming_cfgs.items():
                mc_name = str(cfg.get("mc_name", nid.capitalize()))
                await self.rcon.command(f"humanai detach {mc_name}")
                await self.rcon.command(f"player {mc_name} kill")
            for tag in ("mc1_roaming", "mc1_role", "mc1_guard", "mc1_minion", "mc1_probe", "mc1_bubble"):
                await self.rcon.command(f"tp @e[tag={tag}] 0 -200 0")
                await self.rcon.command(f"kill @e[tag={tag}]")
            log.info("Startup cleanup completed (no orphaned NPC entities or Fake Players).")
        except Exception as exc:  # noqa: BLE001
            log.debug("startup_cleanup note: %s", exc)

    # =========================================================================
    # Helpers: Query live Minecraft state via RCON
    # =========================================================================
    def _find_active_roaming_by_bot(self, bot_name: str) -> ActiveRoamingNpc | None:
        low = bot_name.lower()
        for active in self.active_roaming.values():
            if active.mc_name.lower() == low:
                return active
        return None

    def _find_roaming_cfg_by_bot(self, bot_name: str) -> tuple[str | None, dict[str, Any] | None]:
        low = bot_name.lower()
        for nid, cfg in self.roaming_cfgs.items():
            if str(cfg.get("mc_name", nid)).lower() == low:
                return nid, cfg
        return None, None

    async def _despawn_roaming(self, active: ActiveRoamingNpc) -> None:
        if active.is_fake_player:
            await self.rcon.command(f"humanai detach {active.mc_name}")
            await self.rcon.command(f"player {active.mc_name} kill")
        else:
            await self.rcon.command(f"tp @e[tag={active.tag}] 0 -200 0")
            await self.rcon.command(f"kill @e[tag={active.tag}]")

    async def get_roaming_pos(self, active: ActiveRoamingNpc) -> tuple[float, float, float] | None:
        if active.is_fake_player:
            try:
                resp = await self.rcon.command(f"data get entity {active.mc_name} Pos")
                mp = POS_RE.search(resp)
                if not mp:
                    return None
                return float(mp.group(1)), float(mp.group(2)), float(mp.group(3))
            except Exception:  # noqa: BLE001
                return None
        return await self.get_entity_pos(active.tag)

    async def refresh_online_players(self) -> set[str]:
        try:
            resp = await self.rcon.command("list")
            m = LIST_PLAYERS_RE.search(resp)
            names: set[str] = set()
            if m and m.group(1).strip():
                for token in m.group(1).split(","):
                    n = token.strip()
                    if n and n.lower() not in self._managed_bot_names:
                        names.add(n)
            self.online_players = names
            return names
        except Exception as exc:  # noqa: BLE001
            log.debug("refresh_online_players error: %s", exc)
            return self.online_players

    async def get_player_pos(self, player: str) -> tuple[float, float, float, str] | None:
        try:
            p = sanitize_player(player)
            pos_raw = await self.rcon.command(f"data get entity {p} Pos")
            dim_raw = await self.rcon.command(f"data get entity {p} Dimension")
            mp = POS_RE.search(pos_raw)
            if not mp:
                return None
            x, y, z = float(mp.group(1)), float(mp.group(2)), float(mp.group(3))
            md = DIM_RE.search(dim_raw)
            dim = md.group(1) if md else "minecraft:overworld"
            self.player_positions[p] = (x, y, z, dim)
            return x, y, z, dim
        except Exception:  # noqa: BLE001
            return None

    async def get_entity_pos(self, tag: str) -> tuple[float, float, float] | None:
        try:
            resp = await self.rcon.command(f"data get entity @e[tag={tag},limit=1] Pos")
            mp = POS_RE.search(resp)
            if not mp:
                return None
            return float(mp.group(1)), float(mp.group(2)), float(mp.group(3))
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _dist(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
        return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)

    def _nearest_player_in_dim(self, pos: tuple[float, float, float], dim: str) -> tuple[str | None, float]:
        nearest_player: str | None = None
        nearest_dist = 9999.0
        for p, (px, py, pz, pdim) in self.player_positions.items():
            if pdim == dim:
                d = self._dist((px, py, pz), pos)
                if d < nearest_dist:
                    nearest_dist = d
                    nearest_player = p
        return nearest_player, nearest_dist

    async def _place_on_safe_ground(
        self,
        dim: str,
        px: float,
        py: float,
        pz: float,
        min_d: float,
        max_d: float,
        tag: str,
        attempts: int = 6,
    ) -> tuple[float, float, float] | None:
        """Repeatedly test candidate spots so NPCs ONLY spawn on open solid ground:
        - NEVER on tree leaves, logs, planks, fences, roofs, water, or lava
        - NEVER in underground caves (Overworld y >= 60 + open sky clearance)
        - NEVER inside narrow player-dug 1x1 / 2x2 holes (3x3 chest-height clearance)
        - In Nether: strictly inside cavern floor (32 <= y <= 116), never bedrock roof or lava
        """
        for _ in range(attempts):
            angle = random.uniform(0, 2 * math.pi)
            dist = random.uniform(min_d, max_d)
            sx = int(px + math.cos(angle) * dist)
            sz = int(pz + math.sin(angle) * dist)

            if dim == "minecraft:the_end":
                await self.rcon.command(
                    f"execute in {dim} run spreadplayers {sx} {sz} 2 6 false @e[tag={tag},limit=1]"
                )
                check_cmd = (
                    f"execute in {dim} at @e[tag={tag},limit=1] "
                    f"if block ~ ~-1 ~ minecraft:end_stone "
                    f"if block ~ ~1 ~ minecraft:air "
                    f"if block ~ ~2 ~ minecraft:air "
                    f"if block ~1 ~1 ~ minecraft:air "
                    f"if block ~-1 ~1 ~ minecraft:air "
                    f"if block ~ ~1 ~1 minecraft:air "
                    f"if block ~ ~1 ~-1 minecraft:air "
                    f"run data get entity @e[tag={tag},limit=1] Pos"
                )
            elif dim == "minecraft:the_nether":
                ceiling = min(116, max(36, int(py) + 10))
                await self.rcon.command(
                    f"execute in {dim} run spreadplayers {sx} {sz} 2 6 under {ceiling} false @e[tag={tag},limit=1]"
                )
                check_cmd = (
                    f"execute in {dim} at @e[tag={tag},limit=1] "
                    f"unless block ~ ~-1 ~ minecraft:lava "
                    f"unless block ~ ~-1 ~ minecraft:fire "
                    f"unless block ~ ~-1 ~ minecraft:soul_fire "
                    f"unless block ~ ~-1 ~ minecraft:magma_block "
                    f"unless block ~ ~-1 ~ minecraft:bedrock "
                    f"unless block ~ ~-1 ~ minecraft:air "
                    f"if block ~ ~1 ~ minecraft:air "
                    f"if block ~ ~2 ~ minecraft:air "
                    f"if block ~1 ~1 ~ minecraft:air "
                    f"if block ~-1 ~1 ~ minecraft:air "
                    f"if block ~ ~1 ~1 minecraft:air "
                    f"if block ~ ~1 ~-1 minecraft:air "
                    f"run data get entity @e[tag={tag},limit=1] Pos"
                )
            else:
                await self.rcon.command(
                    f"execute in {dim} run spreadplayers {sx} {sz} 2 6 false @e[tag={tag},limit=1]"
                )
                check_cmd = (
                    f"execute in {dim} at @e[tag={tag},limit=1] "
                    f"unless block ~ ~-1 ~ #minecraft:leaves "
                    f"unless block ~ ~-1 ~ #minecraft:logs "
                    f"unless block ~ ~-1 ~ #minecraft:planks "
                    f"unless block ~ ~-1 ~ #minecraft:fences "
                    f"unless block ~ ~-1 ~ minecraft:water "
                    f"unless block ~ ~-1 ~ minecraft:lava "
                    f"unless block ~ ~-1 ~ minecraft:air "
                    f"if block ~ ~1 ~ minecraft:air "
                    f"if block ~ ~2 ~ minecraft:air "
                    f"if block ~ ~5 ~ minecraft:air "
                    f"if block ~1 ~1 ~ minecraft:air "
                    f"if block ~-1 ~1 ~ minecraft:air "
                    f"if block ~ ~1 ~1 minecraft:air "
                    f"if block ~ ~1 ~-1 minecraft:air "
                    f"run data get entity @e[tag={tag},limit=1] Pos"
                )

            resp = await self.rcon.command(check_cmd)
            mp = POS_RE.search(resp)
            if not mp:
                continue
            x, y, z = float(mp.group(1)), float(mp.group(2)), float(mp.group(3))
            if dim == "minecraft:overworld" and y < 60.0:
                continue
            if dim == "minecraft:the_nether" and not (32.0 <= y <= 116.0):
                continue
            if dim == "minecraft:the_end" and y < 45.0:
                continue
            return (x, y, z)

        return None

    # =========================================================================
    # Event Handler from MinecraftLogWatcher
    # =========================================================================
    async def handle_log_event(self, ev: LogEvent) -> None:
        # Handle instant server-side mod events from mc1-human-ai (<150ms latency!)
        if ev.kind == "npc_provoked":
            parts = ev.text.split("|", 1)
            bot_name = parts[0]
            active = self._find_active_roaming_by_bot(bot_name)
            if active and active.stance != "hostile":
                await self._escalate_roaming_to_combat(
                    active,
                    ev.player,
                    provoked_innocent=(not active.is_bandit),
                    already_hostile_in_mod=True,
                )
            return

        if ev.kind == "npc_killed":
            bot_name = ev.text
            active = self._find_active_roaming_by_bot(bot_name)
            if active:
                self.active_roaming.pop(active.npc_id, None)
                killer = ev.player if (ev.player and ev.player != "unknown") else None
                await self._drop_roaming_loot(active, killer)
            return

        if ev.kind == "match_report":
            try:
                report = json.loads(ev.text)
                bot_name = str(report.get("bot", ""))
                npc_id, cfg = self._find_roaming_cfg_by_bot(bot_name)
                if npc_id and cfg and cfg.get("is_bandit", True):
                    res = await process_match_report(
                        self.memory, npc_id, cfg["display_name"], str(cfg.get("combat_style", "swordsman")), report
                    )
                    player = str(report.get("player", ""))
                    if player and player != "unknown" and not report.get("won"):
                        await self.rcon.system_notice(
                            player,
                            f"{cfg['display_name']} studied your fighting style (Adaptation Lv.{res['adaptation_level']}) — expect counter-tactics next time!",
                            "yellow",
                        )
                    # Trigger non-blocking Core LLM Strategic Reasoning right away if ANY provider (1->4) is online!
                    if self.brain.is_ready:
                        asyncio.create_task(drain_one_reflection(self.memory, self.brain))
            except Exception as exc:  # noqa: BLE001
                log.debug("match_report parse error: %s", exc)
            return

        if ev.kind == "npc_victory":
            bot_name = ev.text
            victim = ev.player
            npc_id, cfg = self._find_roaming_cfg_by_bot(bot_name)
            if npc_id and cfg and victim and victim != "unknown":
                nem = await self.memory.promote_nemesis(npc_id, victim)
                await self.memory.log_world_event(
                    "nemesis_promoted",
                    f"{cfg['display_name']} slew {victim} and rose as '{nem['title_suffix']}' (Nemesis Rank {nem['rank']})!",
                    victim,
                )
                active = self._find_active_roaming_by_bot(bot_name)
                origin = active.mc_name if active else victim
                await self.rcon.npc_say(
                    victim,
                    f"{cfg['display_name']}, {nem['title_suffix']}",
                    f"Nemesis Rank {nem['rank']}",
                    cfg["chat_color"],
                    f"Fall before me, {victim}! I claim the title '{nem['title_suffix']}' — come find me when your blade grows sharper!",
                    cfg["icon"],
                    to_player=victim,
                    origin=origin,
                    radius=36,
                    bubble_host=active.mc_name if active else None,
                )
                # If victim died during an active Ascension Trial, end the trial cleanly
                for tid, tr in list(self.active_trials.items()):
                    if tr.player.lower() == victim.lower():
                        await self._cancel_trial(tid, f"Ascension Trial {tr.tier} failed — {victim} fell in battle!")
            return

        if ev.player.lower() in self._managed_bot_names:
            return

        if ev.kind == "join":
            self.online_players.add(ev.player)
            await self.memory.log_world_event("player_join", f"{ev.player} entered the realm of Valoria.", ev.player)
            asyncio.create_task(self._send_welcome_guide_delayed(ev.player))
            return

        if ev.kind == "leave":
            self.online_players.discard(ev.player)
            self.player_positions.pop(ev.player, None)
            return

        if ev.kind == "death":
            if ev.player in self.online_players or not ev.text.startswith(("Garrett", "Riven", "Vexia", "Sir", "Rowan", "Kaelen", "Malakor", "Ignis")):
                await self.memory.log_world_event("player_death", ev.text, ev.player)
                # Lyra Starweaver naturally visits sooner after a player suffers a tragic death
                if "lyra" not in self.active_roles and "lyra" not in self.priority_special_queue:
                    self.priority_special_queue.append("lyra")
            return

        if ev.kind == "chat":
            await self._handle_chat(ev.player, ev.text)

    async def _handle_chat(self, player: str, message: str) -> None:
        lower = message.lower().strip()

        # --- Minimal admin/setup helpers (regular players never need `!` prefixes!) ---
        if lower in {"!npc", "!npc help"}:
            await self._send_help(player)
            return
        if lower == "!npc spawn_traders":
            await self.spawn_special_traders_at_player(player)
            return
        if lower.startswith("!npc spawn_roaming"):
            parts = lower.split()
            target_id = parts[2] if len(parts) >= 3 else None
            await self.spawn_roaming_near_player(player, forced_id=target_id)
            return
        if lower == "!rep":
            score = await self.memory.get_reputation(player)
            rank = self.memory.reputation_rank(score)
            bounties = await self.memory.count_unclaimed_bounties(player)
            await self.rcon.system_notice(
                player,
                f"Valoria Reputation for {player}: {score} ({rank}) | Unclaimed bounties: {bounties}",
                "aqua",
            )
            return
        if lower in {"!era", "!nemesis", "!status"}:
            await self._send_progression_status(player)
            return
        if lower in {"!llm", "!llm status"}:
            pending = await self.memory.count_pending_reflections()
            await self.rcon.system_notice(
                player,
                f"Multi-LLM Router: {self.brain.get_router_status()} | Queued reflections: {pending}",
                "aqua",
            )
            return
        if lower == "!trial" or lower.startswith("!trial "):
            parts = lower.split()
            req_tier: int | None = None
            if len(parts) >= 2 and parts[1].isdigit():
                req_tier = max(1, min(5, int(parts[1])))
            await self.start_ascension_trial(player, requested_tier=req_tier)
            return

        # Per-player chat cooldown for LLM calls
        now = time.time()
        if now - self.chat_rate_limit.get(player.lower(), 0.0) < self.settings.chat_cooldown_sec:
            return

        # ---------------------------------------------------------------------
        # 1. NPC GOD (@god / @aetherion) — Reachable from ANYWHERE in the world!
        # ---------------------------------------------------------------------
        if any(trig in lower for trig in self.god_cfg["summon_triggers"]):
            self.chat_rate_limit[player.lower()] = now
            await self._talk_to_god(player, message)
            return

        # Fetch player's live position for all local/nearby NPC interactions
        pos = await self.get_player_pos(player)
        if not pos:
            return
        px, py, pz, dim = pos

        # If God is currently summoned right next to the summoner (<= 14 blocks) and they keep talking naturally
        if self.god_active and self.god_summoner == player and not lower.startswith("@") and not lower.startswith("!"):
            god_pos = await self.get_player_pos(self.god_cfg["mc_name"])
            if god_pos and god_pos[3] == dim and self._dist((px, py, pz), (god_pos[0], god_pos[1], god_pos[2])) <= 14.0:
                if any(d in lower for d in self.god_cfg["dismiss_triggers"]) or (now - self.god_last_active) <= 45.0:
                    # Only hijack plain chat if no other NPC is closer
                    if not await self._find_closest_local_npc((px, py, pz), dim, max_dist=10.0):
                        self.chat_rate_limit[player.lower()] = now
                        await self._talk_to_god(player, message)
                        return

        earshot = self.settings.nearby_chat_radius  # default 18 blocks

        # ---------------------------------------------------------------------
        # 2. Explicit `@name` tagging for Special Role NPCs (ONLY when nearby in same dim!)
        # ---------------------------------------------------------------------
        for npc_id, cfg in self.role_cfgs.items():
            if f"@{npc_id}" in lower or any(t in lower for t in cfg["triggers"] if t.startswith("@")):
                npc_dim = cfg.get("dimension", "minecraft:overworld")
                epos = await self.get_entity_pos(f"mc1_role_{npc_id}") if dim == npc_dim else None
                if not epos or self._dist((px, py, pz), epos) > earshot:
                    await self.rcon.system_notice(
                        player,
                        f"Your voice fades into the wind — {cfg['display_name']} is not within earshot.",
                    )
                    return
                self.chat_rate_limit[player.lower()] = now
                await self._talk_to_role_npc(player, npc_id, message)
                return

        # ---------------------------------------------------------------------
        # 3. Explicit `@name` tagging for Roaming NPCs (ONLY when nearby in same dim!)
        # ---------------------------------------------------------------------
        for npc_id, cfg in self.roaming_cfgs.items():
            if f"@{npc_id}" in lower:
                active = self.active_roaming.get(npc_id)
                epos = await self.get_roaming_pos(active) if (active and dim == active.dimension) else None
                if not active or not epos or self._dist((px, py, pz), epos) > earshot:
                    await self.rcon.system_notice(
                        player,
                        f"Your voice fades into the wind — {cfg['display_name']} is nowhere nearby.",
                    )
                    return
                self.chat_rate_limit[player.lower()] = now
                await self._talk_to_roaming_npc(player, active, message)
                return

        # ---------------------------------------------------------------------
        # 4. Natural Proximity Chat (NO `@` or `!` needed when standing <= 12 blocks!)
        # ---------------------------------------------------------------------
        if lower.startswith("!") or dim not in {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}:
            return

        for npc_id, cfg in self.role_cfgs.items():
            if npc_id in lower and dim == cfg.get("dimension", "minecraft:overworld"):
                epos = await self.get_entity_pos(f"mc1_role_{npc_id}")
                if epos and self._dist((px, py, pz), epos) <= earshot:
                    self.chat_rate_limit[player.lower()] = now
                    await self._talk_to_role_npc(player, npc_id, message)
                    return

        for npc_id, active in list(self.active_roaming.items()):
            if npc_id in lower and dim == active.dimension:
                epos = await self.get_roaming_pos(active)
                if epos and self._dist((px, py, pz), epos) <= earshot:
                    self.chat_rate_limit[player.lower()] = now
                    await self._talk_to_roaming_npc(player, active, message)
                    return

        closest = await self._find_closest_local_npc((px, py, pz), dim, max_dist=12.0)
        if closest:
            kind, npc_id = closest
            self.chat_rate_limit[player.lower()] = now
            if kind == "roaming" and npc_id in self.active_roaming:
                await self._talk_to_roaming_npc(player, self.active_roaming[npc_id], message)
            elif kind == "role":
                await self._talk_to_role_npc(player, npc_id, message)

    async def _find_closest_local_npc(
        self, player_pos: tuple[float, float, float], dim: str, max_dist: float
    ) -> tuple[str, str] | None:
        if dim not in {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}:
            return None
        best: tuple[str, str] | None = None
        best_dist = max_dist
        for npc_id, active in list(self.active_roaming.items()):
            if active.dimension != dim:
                continue
            epos = await self.get_roaming_pos(active)
            if epos:
                d = self._dist(player_pos, epos)
                if d <= best_dist:
                    best_dist = d
                    best = ("roaming", npc_id)
        for npc_id, cfg in self.role_cfgs.items():
            if cfg.get("dimension", "minecraft:overworld") != dim:
                continue
            epos = await self.get_entity_pos(f"mc1_role_{npc_id}")
            if epos:
                d = self._dist(player_pos, epos)
                if d <= best_dist:
                    best_dist = d
                    best = ("role", npc_id)
        return best

    # =========================================================================
    # 1. NPC GOD: Seraph Aetherion (Carpet Creative Fake Player + Guardrails)
    # =========================================================================
    async def _summon_god_near(self, player: str) -> None:
        pos = await self.get_player_pos(player)
        if not pos:
            return
        x, y, z, dim = pos
        gx, gy, gz = x + 1.8, y + 0.8, z + 1.8
        mc_name = self.god_cfg["mc_name"]

        if not self.god_active:
            await self.rcon.command(
                f"player {mc_name} spawn at {gx:.1f} {gy:.1f} {gz:.1f} facing 0 0 in {dim} in creative"
            )
            await asyncio.sleep(0.4)
            await self.rcon.command(f"skin set mojang {self.god_cfg.get('skin_source', mc_name)} {mc_name}")
            await self.rcon.command(f"effect give {mc_name} minecraft:glowing 300 0 true")
            await self.rcon.command(f"effect give {mc_name} minecraft:levitation 2 0 true")
            await self.rcon.command(
                f"execute in {dim} run particle minecraft:end_rod {gx:.1f} {gy:.1f} {gz:.1f} 1.2 1.2 1.2 0.05 45 force"
            )
            await self.rcon.command(
                f"execute in {dim} run playsound minecraft:block.beacon.activate master @a[distance=..40] {gx:.1f} {gy:.1f} {gz:.1f} 0.8 1.2"
            )
            self.god_active = True
            log.info("Summoned Seraph Aetherion near %s at %.1f %.1f %.1f (%s)", player, gx, gy, gz, dim)
        else:
            await self.rcon.command(f"execute in {dim} run tp {mc_name} {gx:.1f} {gy:.1f} {gz:.1f}")

        await self.rcon.command(f"player {mc_name} look at {x:.1f} {y + 1.6:.1f} {z:.1f}")
        self.god_last_active = time.time()
        self.god_summoner = player

    async def dismiss_god(self, silent: bool = False) -> None:
        if not self.god_active:
            return
        mc_name = self.god_cfg["mc_name"]
        try:
            await self.rcon.command(
                f"execute at {mc_name} run particle minecraft:end_rod ~ ~1 ~ 1.0 1.0 1.0 0.08 40 force"
            )
            await self.rcon.command(
                f"execute at {mc_name} run playsound minecraft:block.beacon.deactivate master @a[distance=..40] ~ ~ ~ 0.7 1.3"
            )
            if not silent:
                await self.rcon.system_notice_near(
                    mc_name, 36, "Seraph Aetherion's radiance fades back into the skies of Valoria."
                )
            await self.rcon.command(f"kill @e[tag=mc1_bubble_{mc_name.lower()}]")
            await self.rcon.command(f"player {mc_name} kill")
        except Exception as exc:  # noqa: BLE001
            log.debug("dismiss_god cleanup note: %s", exc)
        finally:
            self.god_active = False
            self.god_summoner = None

    async def _build_human_memory_block(self, npc_id: str, player: str, message: str) -> str:
        """Assemble Layer 2 (FTS5 associative recall) + Layer 3 (Social Relationship + Cross-NPC Gossip)."""
        rel = await self.memory.get_relationship(npc_id, player)
        recalled = await self.memory.recall_memories(npc_id, player, query_text=message, limit=5)
        gossip = await self.memory.get_realm_gossip(player, exclude_npc_id=npc_id, limit=2)
        imp_line = rel["impression_summary"] or "First impressions still forming."
        lines = [
            f"Relationship with {player}: {rel['familiarity']} ({rel['interactions']} talks, mood={rel['mood']}) — {imp_line}",
            f"Relevant memories of {player}: {recalled or ['None yet']}",
        ]
        if gossip:
            lines.append(f"Realm rumors heard from other NPCs: {gossip}")
        return "\n".join(lines)

    async def _post_chat_memory_update(self, npc_id: str, npc_name: str, player: str, user_msg: str, reply: str, note: str, importance: int = 5) -> None:
        await self.memory.add_turn(npc_id, player, "user", user_msg)
        await self.memory.add_turn(npc_id, player, "assistant", reply)
        if note:
            await self.memory.add_memory(npc_id, player, note, importance=importance)
        _, needs_consolidation = await self.memory.touch_relationship(npc_id, player)
        if needs_consolidation:
            await self.memory.enqueue_reflection(npc_id, npc_name, player, {"trigger": "dialogue"}, job_type="memory")
            if self.brain.is_ready:
                asyncio.create_task(drain_one_reflection(self.memory, self.brain))

    async def _talk_to_god(self, player: str, message: str) -> None:
        await self._summon_god_near(player)
        history = await self.memory.get_recent_turns("god_aetherion", player, limit=6)
        rep = await self.memory.get_reputation(player)
        events = await self.memory.get_recent_events(limit=4)
        mem_block = await self._build_human_memory_block("god_aetherion", player, message)

        user_ctx = (
            f"Player: {player} (Valoria Reputation: {rep} - {self.memory.reputation_rank(rep)})\n"
            f"{mem_block}\n"
            f"Recent realm events: {[e['summary'] for e in events]}\n"
            f"{player} says: {message}"
        )

        decision = await self.brain.decide(
            system_prompt=self.god_cfg["system_prompt"],
            history=history,
            user_context=user_ctx,
            fallback_speech=self.god_cfg["fallback_speech"],
            fallback_fn=lambda: fallback_decide(
                FallbackContext(
                    npc_id="god_aetherion",
                    player=player,
                    message=message,
                    reputation=rep,
                    recent_events=events,
                ),
                self.god_cfg["fallback_speech"],
            ),
        )

        result = await self.guardrails.execute_god_tool(player, decision.tool, decision.args)
        speech = decision.speech
        if decision.tool not in {"none", "", "dismiss"} and result.note:
            speech = f"{speech} ({result.note})"

        god_mc = self.god_cfg["mc_name"]
        await self.rcon.npc_say(
            player,
            self.god_cfg["display_name"],
            self.god_cfg["title"],
            self.god_cfg["chat_color"],
            speech,
            self.god_cfg["icon"],
            to_player=player,
            origin=god_mc,
            radius=32,
            bubble_host=god_mc,
            bubble_ticks=160,
        )

        await self._post_chat_memory_update(
            "god_aetherion", self.god_cfg["display_name"], player, message, decision.speech, decision.memory_note, importance=6
        )

        if result.note == "DISMISS_GOD":
            await asyncio.sleep(1.5)
            await self.dismiss_god(silent=False)

    # =========================================================================
    # 2. ROAMING NPCs: Adaptive Gear Scaling, Self-Learning Harness, Nemesis & The End
    # =========================================================================
    async def spawn_roaming_near_player(self, player: str, forced_id: str | None = None) -> None:
        pos = await self.get_player_pos(player)
        if not pos:
            return
        px, py, pz, dim = pos
        if dim not in {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}:
            return

        # Inspect player's live gear & advance World Era cleanly
        gear = await inspect_player_gear(self.rcon, player)
        asc_rec = await self.memory.get_ascension(player)
        era, newly_unlocked = await advance_world_era(self.memory, gear, dim, int(asc_rec["total_clears"]))
        if newly_unlocked:
            era_label = ERA_LABELS.get(era, era)
            await self.memory.log_world_event("era_unlocked", f"{player} ushered Valoria into {era_label}!", player)
            await self.rcon.system_notice("@a", f"Valoria has entered {era_label}! Stronger foes and trials await.", "gold")

        # Natural Era IV Endgame Raiding Party (when >= 2 players are online in Overworld)
        if (
            not forced_id
            and era == "ascendant"
            and dim == "minecraft:overworld"
            and len(self.online_players) >= 2
            and not self.active_roaming
            and py >= 52.0
            and random.random() < 0.25
        ):
            await self._spawn_endgame_raiding_squad(player, dim, (px, py, pz), gear)
            return

        candidates = [
            cfg
            for nid, cfg in self.roaming_cfgs.items()
            if nid not in self.active_roaming
            and not cfg.get("squad_only", False)
            and cfg.get("dimension", "minecraft:overworld") == dim
        ]
        if not candidates:
            return

        if forced_id and forced_id in self.roaming_cfgs and forced_id not in self.active_roaming:
            cfg = self.roaming_cfgs[forced_id]
            dim = cfg.get("dimension", dim)
        else:
            # Nemesis Hunt Priority: 60% chance an active Nemesis in this dimension hunts the player!
            nemeses = await self.memory.get_active_nemeses_for_player(player)
            nem_match = next(
                (c for c in candidates if any(n["npc_id"] == c["id"] for n in nemeses)),
                None,
            )
            if nem_match and random.random() < 0.60:
                cfg = nem_match
            else:
                weights = [c["spawn_weight"] for c in candidates]
                cfg = random.choices(candidates, weights=weights, k=1)[0]

        if dim == "minecraft:overworld" and py < 52.0 and not forced_id:
            return

        min_d = 22 if dim in {"minecraft:the_nether", "minecraft:the_end"} else self.settings.roaming_min_dist
        max_d = 44 if dim in {"minecraft:the_nether", "minecraft:the_end"} else self.settings.roaming_max_dist
        await self._spawn_adaptive_fake_player(
            player=player,
            cfg=cfg,
            dim=dim,
            anchor=(px, py, pz),
            min_d=min_d,
            max_d=max_d,
            gear=gear,
            forced_stance=None,
            squad_id="",
            trial_id="",
            ascension_tier=0,
        )

    async def _spawn_adaptive_fake_player(
        self,
        *,
        player: str,
        cfg: dict[str, Any],
        dim: str,
        anchor: tuple[float, float, float],
        min_d: float,
        max_d: float,
        gear: Any,
        forced_stance: str | None = None,
        squad_id: str = "",
        trial_id: str = "",
        ascension_tier: int = 0,
    ) -> ActiveRoamingNpc | None:
        px, py, pz = anchor
        sx, sz = int(px), int(pz)
        sy = int(min(114, max(36, py + 1))) if dim == "minecraft:the_nether" else int(max(64, py + 2))
        if dim == "minecraft:the_end":
            sy = int(max(50, py + 2))

        npc_id = cfg["id"]
        mc_name = str(cfg.get("mc_name", npc_id.capitalize()))
        tag = f"mc1_npc_{npc_id}"
        probe_tag = "mc1_probe"

        # Step 1: Invisible marker probe finds guaranteed clean open ground (never void/trees/lava/caves)
        await self.rcon.command(f"kill @e[tag={probe_tag}]")
        await self.rcon.command(
            f'execute in {dim} run summon minecraft:marker {sx} {sy} {sz} {{Tags:["{probe_tag}"]}}'
        )
        epos = await self._place_on_safe_ground(dim, px, py, pz, min_d, max_d, probe_tag)
        await self.rcon.command(f"kill @e[tag={probe_tag}]")
        if not epos:
            log.info("Skipped spawning roaming NPC '%s' (no clean open ground near %s)", npc_id, player)
            return None

        ex, ey, ez = epos

        # Step 2: Load learned Combat Harness policy + Nemesis rank for (npc_id, player)
        tactics_rec = await self.memory.get_npc_tactics(npc_id, player)
        nem_rec = await self.memory.get_nemesis(npc_id, player)
        combat_style = str(cfg.get("combat_style", "swordsman"))
        policy = tactics_rec["policy"] if tactics_rec else default_policy_for_style(combat_style)
        adapt_lvl = int(tactics_rec["adaptation_level"]) if tactics_rec else 0
        if ascension_tier > 0:
            adapt_lvl = max(adapt_lvl, min(5, ascension_tier))
            if ascension_tier >= 2:
                policy = dict(policy)
                policy["axe_shield_break"] = True
            if ascension_tier >= 3:
                policy = dict(policy)
                policy["use_ender_pearl"] = True
                policy["anti_pillar_bow"] = True
        nem_rank = int(nem_rec["rank"]) if nem_rec else 0
        nem_suffix = str(nem_rec["title_suffix"]) if nem_rec else ""
        custom_taunt = str(tactics_rec["custom_taunt"]) if (tactics_rec and tactics_rec.get("custom_taunt")) else ""

        eq, hotbar, scaled_stats = build_adaptive_loadout(
            cfg, gear, policy, adaptation_level=adapt_lvl, nemesis_rank=nem_rank, ascension_tier=ascension_tier
        )

        # Step 3: Spawn Carpet Fake Player in Survival mode + Skin + Adaptive Loadout
        await self.rcon.command(f"humanai detach {mc_name}")
        await self.rcon.command(f"player {mc_name} kill")
        await asyncio.sleep(0.15)
        await self.rcon.command(
            f"player {mc_name} spawn at {ex:.2f} {ey:.2f} {ez:.2f} facing 0 0 in {dim} in survival"
        )
        await asyncio.sleep(0.9)

        skin_source = cfg.get("skin_source", mc_name)
        await self.rcon.command(f"skin set mojang {skin_source} {mc_name}")
        await self._equip_roaming_fake_player(mc_name, eq, hotbar, scaled_stats)

        # Step 4: Attach 20 TPS mc1-human-ai brain + apply Learned Tactical Policy + Squad ID
        init_stance = forced_stance or cfg["initial_stance"]
        ai_stance = "patrol" if init_stance == "friendly" else init_stance
        await self.rcon.command(
            f"humanai attach {mc_name} {combat_style} {ai_stance} {ex:.2f} {ey:.2f} {ez:.2f}"
        )
        squad_arg = squad_id if squad_id else "none"
        await self.rcon.command(
            f"humanai policy {mc_name} "
            f"{float(policy.get('gapple_hp', 0.45)):.2f} "
            f"{float(policy.get('crit_chance', 0.34)):.2f} "
            f"{int(policy.get('strafe_flip', 22))} "
            f"{str(bool(policy.get('axe_shield_break', False))).lower()} "
            f"{str(bool(policy.get('use_ender_pearl', False))).lower()} "
            f"{str(bool(policy.get('anti_pillar_bow', False))).lower()} "
            f"{adapt_lvl} {squad_arg}"
        )
        if ai_stance == "hostile":
            await self.rcon.command(f"humanai stance {mc_name} hostile {sanitize_player(player)}")

        display_full = f"{cfg['display_name']}, {nem_suffix}" if nem_suffix else cfg["display_name"]
        hp = await get_entity_health(self.rcon, mc_name) or float(scaled_stats.get("max_health", 40))
        active = ActiveRoamingNpc(
            npc_id=npc_id,
            mc_name=mc_name,
            display_name=display_full,
            tag=tag,
            dimension=dim,
            tier=cfg["tier"],
            is_bandit=cfg["is_bandit"],
            stance=init_stance,
            spawned_at=time.time(),
            last_interaction=time.time(),
            x=ex,
            y=ey,
            z=ez,
            last_health=hp,
            is_fake_player=True,
            adaptation_level=adapt_lvl,
            nemesis_rank=nem_rank,
            nemesis_suffix=nem_suffix,
            custom_taunt=custom_taunt,
            squad_id=squad_id,
            trial_id=trial_id,
        )
        self.active_roaming[npc_id] = active
        self.last_roaming_spawn = time.time()
        log.info(
            "Spawned adaptive NPC '%s' (FakePlayer=%s, style=%s, %s, gearTier=%d, adapt=Lv.%d, nemesis=%d, squad=%s) at %.0f, %.0f, %.0f",
            display_full,
            mc_name,
            combat_style,
            dim,
            gear.gear_tier,
            adapt_lvl,
            nem_rank,
            squad_arg,
            ex,
            ey,
            ez,
        )
        return active

    async def _equip_roaming_fake_player(
        self,
        mc_name: str,
        equipment: dict[str, str],
        hotbar: dict[str, str],
        stats_cfg: dict[str, Any],
    ) -> None:
        slot_map = {
            "head": "armor.head",
            "chest": "armor.chest",
            "legs": "armor.legs",
            "feet": "armor.feet",
            "mainhand": "hotbar.0",
            "offhand": "weapon.offhand",
        }
        await self.rcon.command(f"clear {mc_name}")
        for key, item_spec in equipment.items():
            slot = slot_map.get(key)
            if slot:
                await self.rcon.command(f"item replace entity {mc_name} {slot} with {item_spec}")
        for slot, item_spec in hotbar.items():
            await self.rcon.command(f"item replace entity {mc_name} {slot} with {item_spec}")
        await apply_combat_stats(self.rcon, mc_name, stats_cfg, is_fake_player=True)

    # =========================================================================
    # Phase 3: Endgame Ascension Trials (I..V) & Coordinated Raiding Squads
    # =========================================================================
    async def _spawn_endgame_raiding_squad(
        self, player: str, dim: str, anchor: tuple[float, float, float], gear: Any
    ) -> None:
        squad_id = f"raid_{int(time.time()) % 10000}"
        spawned: list[ActiveRoamingNpc] = []
        for nid in ("vanguard", "duskshot", "acolyte"):
            cfg = self.roaming_cfgs.get(nid)
            if cfg and nid not in self.active_roaming:
                act = await self._spawn_adaptive_fake_player(
                    player=player,
                    cfg=cfg,
                    dim=dim,
                    anchor=anchor,
                    min_d=24,
                    max_d=38,
                    gear=gear,
                    forced_stance="warning",
                    squad_id=squad_id,
                    ascension_tier=3,
                )
                if act:
                    spawned.append(act)
        if spawned:
            await self.rcon.system_notice_near(
                player,
                48,
                f"An Endgame Valoria Raiding Squad ({len(spawned)} heroes: Vanguard, Duskshot & Acolyte) has arrived near @{player}!",
                "red",
            )

    async def start_ascension_trial(self, player: str, requested_tier: int | None = None) -> None:
        p = sanitize_player(player)
        for tr in self.active_trials.values():
            if tr.player.lower() == p.lower():
                await self.rcon.system_notice(p, f"You already have an active Ascension Trial (Tier {tr.tier}) underway!", "yellow")
                return

        pos = await self.get_player_pos(p)
        if not pos:
            return
        px, py, pz, dim = pos
        if dim not in {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}:
            return

        asc_rec = await self.memory.get_ascension(p)
        highest = int(asc_rec["highest_tier"])
        tier = requested_tier if requested_tier is not None else min(5, highest + 1)
        if tier > highest + 1:
            await self.rcon.system_notice(
                p,
                f"Clear Ascension Trial {highest + 1} first before challenging Tier {tier}!",
                "yellow",
            )
            return

        rosters: dict[int, tuple[str, list[str]]] = {
            1: ("Ascension I: Oathbreaker's Reckoning", ["kaelen"]),
            2: ("Ascension II: Steel & Shadow Duo", ["vanguard", "duskshot"]),
            3: ("Ascension III: The Valoria Vanguard Squad", ["vanguard", "duskshot", "acolyte"]),
            4: ("Ascension IV: Embers & Void Dual Bosses", ["ignis", "valkyr"]),
            5: ("Ascension V (Mythic): Lord Malrec & Sovereign Guard", ["malrec", "vanguard", "acolyte"]),
        }
        trial_title, member_ids = rosters[tier]
        gear = await inspect_player_gear(self.rcon, p)
        trial_id = f"trial_{p.lower()}_{tier}"
        squad_id = f"sq_{p.lower()}_{tier}"

        spawned_ids: set[str] = set()
        for nid in member_ids:
            cfg = self.roaming_cfgs.get(nid)
            if not cfg:
                continue
            # Cleanly replace if already roaming elsewhere
            if nid in self.active_roaming:
                await self._despawn_roaming(self.active_roaming.pop(nid))
            act = await self._spawn_adaptive_fake_player(
                player=p,
                cfg=cfg,
                dim=dim,
                anchor=(px, py, pz),
                min_d=14,
                max_d=24,
                gear=gear,
                forced_stance="hostile",
                squad_id=squad_id,
                trial_id=trial_id,
                ascension_tier=tier,
            )
            if act:
                spawned_ids.add(nid)

        if not spawned_ids:
            await self.rcon.system_notice(
                p,
                "Could not find clean open ground around you for the Ascension Trial — move to an open clearing and try again!",
                "yellow",
            )
            return

        self.active_trials[trial_id] = ActiveAscensionTrial(
            trial_id=trial_id,
            player=p,
            tier=tier,
            dimension=dim,
            remaining_npc_ids=spawned_ids,
            started_at=time.time(),
        )
        await self.rcon.command(
            f"execute at {p} run playsound minecraft:event.raid.horn master @a[distance=..48] ~ ~ ~ 0.9 0.9"
        )
        await self.rcon.system_notice_near(
            p,
            48,
            f"⚔ {trial_title} has begun for @{p}! Defeat all {len(spawned_ids)} challenger(s) to claim Endgame spoils!",
            "gold",
        )

    async def _cancel_trial(self, trial_id: str, reason: str) -> None:
        tr = self.active_trials.pop(trial_id, None)
        if not tr:
            return
        await self.rcon.system_notice_near(tr.player, 48, reason, "red")
        for nid in list(tr.remaining_npc_ids):
            act = self.active_roaming.pop(nid, None)
            if act:
                await self._despawn_roaming(act)

    async def _send_progression_status(self, player: str) -> None:
        p = sanitize_player(player)
        gear = await inspect_player_gear(self.rcon, p)
        era = (await self.memory.get_kv("world_era")) or "iron"
        asc = await self.memory.get_ascension(p)
        nems = await self.memory.get_active_nemeses_for_player(p)
        nem_text = (
            ", ".join(f"{self.roaming_cfgs[n['npc_id']]['display_name']} ({n['title_suffix']}, Rank {n['rank']})" for n in nems if n["npc_id"] in self.roaming_cfgs)
            if nems
            else "None (unbeaten!)"
        )
        await self.rcon.system_notice(
            p,
            f"World Era: {ERA_LABELS.get(era, era)} | Your Gear Tier: {gear.gear_tier}/5 | Highest Ascension: Tier {asc['highest_tier']}/5 ({asc['total_clears']} clears)",
            "aqua",
        )
        await self.rcon.system_notice(p, f"Active Nemeses hunting you: {nem_text}", "gold")

    async def _escalate_roaming_to_combat(
        self,
        active: ActiveRoamingNpc,
        target_player: str,
        provoked_innocent: bool = False,
        already_hostile_in_mod: bool = False,
    ) -> None:
        if active.stance == "hostile":
            return
        cfg = self.roaming_cfgs[active.npc_id]
        target = active.mc_name if active.is_fake_player else f"@e[tag={active.tag},limit=1]"

        if active.is_fake_player and not already_hostile_in_mod:
            await self.rcon.command(f"humanai stance {active.mc_name} hostile {sanitize_player(target_player)}")

        await self.rcon.command(
            f"execute at {target} run particle minecraft:angry_villager ~ ~1.8 ~ 0.5 0.5 0.5 0.05 14 force"
        )
        await self.rcon.command(
            f"execute at {target} run playsound minecraft:entity.ravager.roar master @a[distance=..32] ~ ~ ~ 0.6 1.2"
        )
        active.stance = "hostile"
        active.last_interaction = time.time()

        if provoked_innocent:
            new_rep = await self.memory.adjust_reputation(target_player, -15)
            await self.memory.log_world_event(
                "ally_attacked",
                f"{target_player} attacked the friendly wayfarer {cfg['display_name']} (-15 Reputation)!",
                target_player,
            )
            await self.rcon.npc_say(
                target_player,
                cfg["display_name"],
                cfg["title"],
                cfg["chat_color"],
                f"Treachery! You raise a blade against an ally, {target_player}?! Then taste a ranger's arrows!",
                cfg["icon"],
                to_player=target_player,
                origin=target,
                radius=28,
                bubble_host=active.mc_name,
            )
            await self.rcon.system_notice(
                target_player,
                f"Attacking {cfg['display_name']} cost you -15 Valoria Reputation (now {new_rep})!",
                "red",
            )
        else:
            await self.rcon.system_notice_near(
                target,
                32,
                f"{cfg['display_name']} (Tier {cfg['tier']}) drew steel against @{target_player}!",
                "red",
            )
        log.info("Escalated human-AI roaming NPC %s to HOSTILE combat against %s", active.npc_id, target_player)

    async def _drop_roaming_loot(self, active: ActiveRoamingNpc, killer: str | None) -> None:
        cfg = self.roaming_cfgs[active.npc_id]

        # Anti-farm diminishing returns: repeated kills within 20 minutes halve rare gear drop odds
        anti_farm_mult = 1.0
        if killer:
            farm_key = f"farm_loot:{killer.lower()}"
            ok, _ = await self.memory.check_cooldown(farm_key)
            if not ok:
                anti_farm_mult = 0.5
            await self.memory.set_cooldown(farm_key, 1200)

        drops = roll_loot_drops(cfg, anti_farm_multiplier=anti_farm_mult)
        dropped_labels: list[str] = []
        for item_spec, count, label in drops:
            if killer:
                await self.rcon.command(f"give {killer} {item_spec} {count}")
            dropped_labels.append(label)

        await self.rcon.npc_say(
            killer or "@a",
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            cfg["death_line"],
            cfg["icon"],
            to_player=killer,
            origin=killer if killer else None,
            radius=32,
        )

        # Clean up any leftover boss minions on defeat
        if active.npc_id == "kaelen":
            await self.rcon.command("kill @e[tag=mc1_kaelen_minion]")
        elif active.npc_id == "ignis":
            await self.rcon.command("kill @e[tag=mc1_ignis_minion]")
        elif active.npc_id == "malrec":
            await self.rcon.command("kill @e[tag=mc1_malrec_minion]")

        # Check Nemesis Revenge victory!
        if killer and active.is_bandit:
            cleared_nem = await self.memory.clear_nemesis(active.npc_id, killer)
            if cleared_nem:
                nrank = int(cleared_nem["rank"])
                bonus_text = await grant_nemesis_revenge_bonus(self.rcon, killer, nrank)
                rep_nem = 10 * nrank
                await self.memory.adjust_reputation(killer, rep_nem)
                await self.memory.log_world_event(
                    "nemesis_vanquished",
                    f"{killer} avenged their defeat and slew Nemesis {cfg['display_name']} ({cleared_nem['title_suffix']})!",
                    killer,
                )
                await self.rcon.system_notice_near(
                    killer,
                    48,
                    f"NEMESIS AVENGED! @{killer} slew {cfg['display_name']} ({cleared_nem['title_suffix']})! Bonus: {bonus_text} (+{rep_nem} Reputation)",
                    "gold",
                )

        # Check Endgame Ascension Trial progress!
        if active.trial_id and active.trial_id in self.active_trials:
            tr = self.active_trials[active.trial_id]
            tr.remaining_npc_ids.discard(active.npc_id)
            if not tr.remaining_npc_ids:
                self.active_trials.pop(active.trial_id, None)
                winner = killer or tr.player
                await self.memory.record_ascension_clear(winner, tr.tier)
                rewards_txt = await grant_ascension_rewards(self.rcon, winner, tr.tier)
                rep_bonus = 12 * tr.tier
                await self.memory.adjust_reputation(winner, rep_bonus)
                await self.memory.log_world_event(
                    "ascension_cleared",
                    f"{winner} conquered Valoria Ascension Trial Tier {tr.tier}!",
                    winner,
                )
                await self.rcon.system_notice_near(
                    winner,
                    64,
                    f"✦ ASCENSION TRIAL TIER {tr.tier} CONQUERED by @{winner}! Rewards: {rewards_txt} (+{rep_bonus} Reputation)",
                    "gold",
                )

        if killer:
            if active.is_bandit:
                await self.memory.record_bandit_kill(killer, active.npc_id, cfg["display_name"], active.tier)
                # Orin Ironforge naturally visits soon after a bandit is slain to pay bounties!
                if "orin" not in self.active_roles and "orin" not in self.priority_special_queue:
                    self.priority_special_queue.append("orin")
                if active.tier >= 3 and "aldric" not in self.active_roles and "aldric" not in self.priority_special_queue:
                    self.priority_special_queue.append("aldric")
                rep_gain = 3 * active.tier
                new_rep = await self.memory.adjust_reputation(killer, rep_gain)
                await self.memory.log_world_event(
                    "bandit_defeated",
                    f"{killer} vanquished {cfg['display_name']} (Tier {active.tier}) in combat!",
                    killer,
                )
                loot_text = ", ".join(dropped_labels) if dropped_labels else "only battered scraps (no salvageable gear)"
                await self.rcon.system_notice(
                    killer,
                    f"Spoils from {cfg['display_name']}: {loot_text} | +{rep_gain} Reputation (now {new_rep}). Tell Orin Ironforge to claim your bounty!",
                    "green",
                )
            else:
                new_rep = await self.memory.adjust_reputation(killer, -15)
                await self.memory.log_world_event(
                    "innocent_slain",
                    f"{killer} slew the friendly wayfarer {cfg['display_name']} (-15 Reputation).",
                    killer,
                )
                await self.rcon.system_notice(
                    killer,
                    f"You slew {cfg['display_name']} (-15 Valoria Reputation, now {new_rep}). The Guild will remember this.",
                    "red",
                )

    async def _talk_to_roaming_npc(self, player: str, active: ActiveRoamingNpc, message: str) -> None:
        cfg = self.roaming_cfgs[active.npc_id]
        active.last_interaction = time.time()
        history = await self.memory.get_recent_turns(active.npc_id, player, limit=6)
        rep = await self.memory.get_reputation(player)
        mem_block = await self._build_human_memory_block(active.npc_id, player, message)

        user_ctx = (
            f"Player: {player} (Valoria Reputation: {rep})\n"
            f"{mem_block}\n"
            f"Your current stance: {active.stance} | Adaptation: Lv.{active.adaptation_level} | Nemesis Rank: {active.nemesis_rank}\n"
            f"{player} says: {message}"
        )
        decision = await self.brain.decide(
            system_prompt=cfg["system_prompt"],
            history=history,
            user_context=user_ctx,
            fallback_speech=cfg["fallback_speech"],
            fallback_fn=lambda: fallback_decide(
                FallbackContext(
                    npc_id=active.npc_id,
                    player=player,
                    message=message,
                    reputation=rep,
                    stance=active.stance,
                ),
                cfg["fallback_speech"],
            ),
        )

        # Handle natural toll payment directly before printing final reply
        if decision.tool == "pay_toll":
            paid = await self._try_pay_toll(player, active)
            if paid:
                return
            toll_label = str(cfg.get("toll_item", "minecraft:iron_ingot")).split(":")[-1].replace("_", " ")
            decision.speech = f"Empty pockets, {player}? You don't have {cfg.get('toll_count', 3)} {toll_label}s on you — stop wasting my time!"

        await self.rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            decision.speech,
            cfg["icon"],
            to_player=player,
            origin=active.mc_name,
            radius=28,
            bubble_host=active.mc_name,
        )
        await self._post_chat_memory_update(
            active.npc_id, cfg["display_name"], player, message, decision.speech, decision.memory_note, importance=6
        )

        if decision.tool == "escalate_combat" and active.is_bandit:
            await self._escalate_roaming_to_combat(active, player)
        elif decision.tool == "stand_down":
            await self.rcon.system_notice_near(
                active.mc_name, 28, f"{cfg['display_name']} slipped back into the forest mist."
            )
            await self._despawn_roaming(active)
            self.active_roaming.pop(active.npc_id, None)

    async def _try_pay_toll(self, player: str, active: ActiveRoamingNpc) -> bool:
        cfg = self.roaming_cfgs[active.npc_id]
        toll_item = cfg.get("toll_item")
        toll_count = int(cfg.get("toll_count", 0))
        if not toll_item or toll_count <= 0:
            return False

        p = sanitize_player(player)
        check = await self.rcon.command(f"clear {p} {toll_item} 0")
        m = re.search(r"Found (\d+) matching", check)
        have = int(m.group(1)) if m else 0
        if have < toll_count:
            return False

        await self.rcon.command(f"clear {p} {toll_item} {toll_count}")
        await self.rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"Haha, smart choice, {player}! Take your safe passage — until we cross paths again!",
            cfg["icon"],
            to_player=player,
            origin=active.mc_name,
            radius=28,
        )
        await self._despawn_roaming(active)
        self.active_roaming.pop(active.npc_id, None)
        toll_label = toll_item.split(":")[-1].replace("_", " ")
        await self.memory.add_memory(active.npc_id, player, f"{player} paid {toll_count} {toll_label}(s) as road toll.")
        return True

    # =========================================================================
    # 3. SPECIAL ROLE NPCs: Natural Chat Trading + GUI + Retaliation on Attack
    # =========================================================================
    def _build_villager_recipes_nbt(self, trades: list[dict[str, Any]]) -> str:
        recipes = []
        for t in trades:
            recipes.append(
                f'{{buy:{{id:"{t["buy_item"]}",count:{int(t["buy_count"])}}},'
                f'sell:{{id:"{t["sell_item"]}",count:{int(t["sell_count"])}}},'
                f'maxUses:999,uses:0,xp:2,priceMultiplier:0.0f}}'
            )
        return "[" + ",".join(recipes) + "]"

    async def _query_daytime(self) -> int:
        """Query Minecraft world time of day (0-23999; 0-12500=day, 12500-23500=dusk/night)."""
        try:
            resp = await self.rcon.command("time query daytime")
            m = re.search(r"(\d+)", resp)
            return int(m.group(1)) % 24000 if m else 6000
        except Exception:  # noqa: BLE001
            return 6000

    async def spawn_single_role_npc_near(self, player: str, npc_id: str, permanent: bool = False) -> bool:
        """Naturally spawn a visiting Special Role NPC near a player in their dimension."""
        pos = await self.get_player_pos(player)
        if not pos:
            return False
        px, py, pz, dim = pos
        cfg = self.role_cfgs.get(npc_id)
        if not cfg:
            return False
        npc_dim = cfg.get("dimension", "minecraft:overworld")
        if dim != npc_dim:
            return False

        # Skip Overworld visits if player is deep underground mining (y < 52)
        if dim == "minecraft:overworld" and py < 52.0:
            return False

        tag = f"mc1_role_{npc_id}"
        min_d = 16 if dim == "minecraft:the_nether" else self.settings.special_min_dist
        max_d = 30 if dim == "minecraft:the_nether" else self.settings.special_max_dist
        tx, tz = int(px), int(pz)
        ty = int(min(114, max(36, py + 1))) if dim == "minecraft:the_nether" else int(max(64, py + 2))

        name_snbt = snbt_text(cfg["display_name"], cfg["chat_color"], bold=True)
        trades = list(cfg.get("trades", []))
        if cfg.get("vip_trades"):
            for op in self.online_players:
                if await self.memory.get_kv(f"vip_{npc_id}:{op.lower()}"):
                    trades.extend(cfg.get("vip_trades", []))
                    break
        recipes = self._build_villager_recipes_nbt(trades)
        vtype = cfg.get("villager_type", "minecraft:plains")

        await self.rcon.command(f"kill @e[tag={tag}]")
        nbt = (
            f'{{CustomName:{name_snbt},CustomNameVisible:1b,PersistenceRequired:1b,'
            f'VillagerData:{{level:5,profession:"{cfg["profession"]}",type:"{vtype}"}},'
            f'Offers:{{Recipes:{recipes}}},Tags:["mc1_npc","mc1_role","{tag}"]}}'
        )
        await self.rcon.command(f"execute in {dim} run summon minecraft:villager {tx} {ty} {tz} {nbt}")
        epos = await self._place_on_safe_ground(dim, px, py, pz, min_d, max_d, tag)
        if not epos:
            await self.rcon.command(f"tp @e[tag={tag}] 0 -200 0")
            await self.rcon.command(f"kill @e[tag={tag}]")
            log.info("Skipped visiting Guild NPC '%s' (no clean open ground near %s)", npc_id, player)
            return False

        await self.rcon.command(f"attribute @e[tag={tag},limit=1] minecraft:max_health base set 120.0")
        await self.rcon.command(f"effect give @e[tag={tag},limit=1] minecraft:instant_health 1 6 true")
        if cfg.get("fire_immune"):
            await self.rcon.command(f"effect give @e[tag={tag},limit=1] minecraft:fire_resistance infinite 0 true")
        p_effect = "minecraft:soul_fire_flame" if dim == "minecraft:the_nether" else "minecraft:happy_villager"
        await self.rcon.command(
            f"execute at @e[tag={tag},limit=1] run particle {p_effect} ~ ~1.5 ~ 0.8 0.8 0.8 0.08 24 force"
        )
        await self.rcon.command(
            f"execute at @e[tag={tag},limit=1] run playsound minecraft:block.bell.use master @a[distance=..56] ~ ~ ~ 0.6 1.2"
        )

        now = time.time()
        self.active_roles[npc_id] = ActiveRoleNpc(
            npc_id=npc_id,
            display_name=cfg["display_name"],
            tag=tag,
            dimension=dim,
            spawned_at=now,
            depart_at=now + self.settings.special_stay_sec,
            x=epos[0],
            y=epos[1],
            z=epos[2],
            permanent=permanent,
        )
        self.role_last_health[npc_id] = 120.0
        self.last_special_spawn = now

        arrival = cfg.get("arrival_line", f"{cfg['display_name']} has arrived nearby!")
        await self.rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"{arrival} (near X={int(epos[0])}, Z={int(epos[2])})",
            cfg["icon"],
            to_player=player,
            origin=f"@e[tag={tag},limit=1]",
            radius=48,
            bubble_host=tag,
            bubble_ticks=160,
        )
        log.info("Natural visit: spawned %s (%s) at %.0f, %.0f, %.0f near %s", cfg["display_name"], dim, epos[0], epos[1], epos[2], player)
        return True

    async def _maybe_spawn_natural_role_npc(self, now: float) -> None:
        if len(self.active_roles) >= self.settings.special_max_active:
            return
        eligible_players = [
            (p, pdim)
            for p, (_, _, _, pdim) in self.player_positions.items()
            if pdim in {"minecraft:overworld", "minecraft:the_nether"}
        ]
        if not eligible_players:
            return

        has_priority = any(nid not in self.active_roles for nid in self.priority_special_queue)
        if self.last_special_spawn == 0.0:
            if (now - self.first_player_seen_at) < self.settings.special_first_visit_delay_sec:
                return
        else:
            min_gap = 180.0 if has_priority else float(self.settings.special_visit_interval_sec)
            if (now - self.last_special_spawn) < min_gap:
                return

        # Prioritize Nether visitor if someone is actively exploring the Nether and Vesper isn't spawned yet
        nether_players = [p for p, d in eligible_players if d == "minecraft:the_nether"]
        if nether_players and "vesper" in self.role_cfgs and "vesper" not in self.active_roles:
            await self.spawn_single_role_npc_near(random.choice(nether_players), "vesper", permanent=False)
            return

        overworld_players = [p for p, d in eligible_players if d == "minecraft:overworld"]
        if not overworld_players:
            return

        chosen_id: str | None = None
        while self.priority_special_queue:
            cand = self.priority_special_queue.pop(0)
            if cand in self.role_cfgs and cand not in self.active_roles and self.role_cfgs[cand].get("dimension", "minecraft:overworld") == "minecraft:overworld":
                chosen_id = cand
                break

        if not chosen_id:
            daytime = await self._query_daytime()
            is_night = 12500 <= daytime <= 23200
            candidates = []
            weights = []
            for nid, cfg in self.role_cfgs.items():
                if nid in self.active_roles or cfg.get("dimension", "minecraft:overworld") != "minecraft:overworld":
                    continue
                pref = cfg.get("preferred_time", "any")
                if pref == "night" and not is_night:
                    w = max(4, int(cfg.get("visit_weight", 25) * 0.25))
                elif pref == "day" and is_night:
                    w = max(4, int(cfg.get("visit_weight", 25) * 0.35))
                else:
                    w = int(cfg.get("visit_weight", 25))
                candidates.append(nid)
                weights.append(w)
            if not candidates:
                return
            chosen_id = random.choices(candidates, weights=weights, k=1)[0]

        await self.spawn_single_role_npc_near(random.choice(overworld_players), chosen_id, permanent=False)

    async def spawn_special_traders_at_player(self, player: str) -> None:
        pos = await self.get_player_pos(player)
        if not pos:
            return
        px, py, pz, dim = pos
        if dim != "minecraft:overworld":
            await self.rcon.system_notice(player, "Stand in the Overworld to establish the Valoria Trading Outpost!")
            return

        for npc_id, cfg in self.role_cfgs.items():
            if cfg.get("dimension", "minecraft:overworld") != dim:
                continue
            tag = f"mc1_role_{npc_id}"
            ox, oy, oz = cfg.get("offset", [0, 0, 0])
            tx, ty, tz = px + ox, py + oy, pz + oz
            name_snbt = snbt_text(cfg["display_name"], cfg["chat_color"], bold=True)
            recipes = self._build_villager_recipes_nbt(cfg.get("trades", []))

            await self.rcon.command(f"kill @e[tag={tag}]")
            nbt = (
                f'{{CustomName:{name_snbt},CustomNameVisible:1b,PersistenceRequired:1b,'
                f'VillagerData:{{level:5,profession:"{cfg["profession"]}",type:"{cfg.get("villager_type", "minecraft:plains")}"}},'
                f'Offers:{{Recipes:{recipes}}},Tags:["mc1_npc","mc1_role","{tag}"]}}'
            )
            await self.rcon.command(f"execute in {dim} run summon minecraft:villager {tx:.1f} {ty:.1f} {tz:.1f} {nbt}")
            await self.rcon.command(f"attribute @e[tag={tag},limit=1] minecraft:max_health base set 120.0")
            await self.rcon.command(f"effect give @e[tag={tag},limit=1] minecraft:instant_health 1 6 true")
            await self.rcon.command(
                f"execute at @e[tag={tag},limit=1] run particle minecraft:happy_villager ~ ~1.5 ~ 0.6 0.6 0.6 0.1 15 force"
            )
            self.role_last_health[npc_id] = 120.0
            self.active_roles[npc_id] = ActiveRoleNpc(
                npc_id=npc_id,
                display_name=cfg["display_name"],
                tag=tag,
                dimension=dim,
                spawned_at=time.time(),
                depart_at=0.0,
                x=tx,
                y=ty,
                z=tz,
                permanent=True,
            )

        await self.memory.set_kv("trader_hub", {"x": px, "y": py, "z": pz, "dim": dim})
        await self.rcon.system_notice(
            "@a",
            "The 4 Valoria Guild NPCs (Barnaby, Orin, Lyra, Aldric) have arrived! Walk near them to speak naturally or right-click to browse wares.",
            "gold",
        )

    async def _talk_to_role_npc(self, player: str, npc_id: str, message: str) -> None:
        cfg = self.role_cfgs[npc_id]
        rep = await self.memory.get_reputation(player)

        role_tag = f"mc1_role_{npc_id}"
        role_sel = f"@e[tag={role_tag},limit=1]"

        # Traitors with very low reputation are refused until they redeem themselves!
        if rep <= -20:
            await self.rcon.npc_say(
                player,
                cfg["display_name"],
                cfg["title"],
                cfg["chat_color"],
                f"Step away, traitor {player}. The Guild refuses your coin until you redeem your honor by slaying Valoria's brigands!",
                cfg["icon"],
                to_player=player,
                origin=role_sel,
                radius=28,
                bubble_host=role_tag,
            )
            return

        # Extend visiting NPC's stay by 5 minutes whenever a player chats with them!
        active_role = self.active_roles.get(npc_id)
        if active_role and not active_role.permanent:
            active_role.depart_at = max(active_role.depart_at, time.time() + 300.0)

        history = await self.memory.get_recent_turns(npc_id, player, limit=6)
        events = await self.memory.get_recent_events(limit=6)
        unclaimed_bounties = await self.memory.count_unclaimed_bounties(player)
        death_board = await self.memory.get_death_leaderboard(limit=4) if npc_id == "aldric" else []
        vip_unlocked = bool(await self.memory.get_kv(f"vip_{npc_id}:{player.lower()}")) if cfg.get("vip_trades") else False
        mem_block = await self._build_human_memory_block(npc_id, player, message)

        extra = ""
        if npc_id == "orin":
            extra = f"Unclaimed bandit bounties for {player}: {unclaimed_bounties}\n"
        elif npc_id == "aldric":
            extra = f"Real server death leaderboard: {death_board}\n"
        elif cfg.get("vip_trades"):
            extra = f"VIP stock already unlocked for {player}: {vip_unlocked}\n"

        user_ctx = (
            f"Player: {player} (Valoria Reputation: {rep} - {self.memory.reputation_rank(rep)})\n"
            f"{extra}"
            f"{mem_block}\n"
            f"Recent Valoria events: {[e['summary'] for e in events]}\n"
            f"{player} says: {message}"
        )

        decision = await self.brain.decide(
            system_prompt=cfg["system_prompt"],
            history=history,
            user_context=user_ctx,
            fallback_speech=cfg["fallback_speech"],
            fallback_fn=lambda: fallback_decide(
                FallbackContext(
                    npc_id=npc_id,
                    player=player,
                    message=message,
                    reputation=rep,
                    unclaimed_bounties=unclaimed_bounties,
                    vip_unlocked=vip_unlocked,
                    recent_events=events,
                    death_leaderboard=death_board,
                ),
                cfg["fallback_speech"],
            ),
        )

        # Execute natural-language trade if requested by LLM/fallback
        trade_note = ""
        if decision.tool == "execute_trade":
            tid = str(decision.args.get("trade_id", "")).strip().lower()
            ok, note = await self._execute_natural_trade(player, npc_id, tid)
            trade_note = f" ({note})" if note else ""
            if not ok:
                decision.speech = f"Easy there, {player} — {note}"
                trade_note = ""

        await self.rcon.npc_say(
            player,
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"{decision.speech}{trade_note}",
            cfg["icon"],
            to_player=player,
            origin=role_sel,
            radius=28,
            bubble_host=role_tag,
        )
        await self._post_chat_memory_update(
            npc_id, cfg["display_name"], player, message, decision.speech, decision.memory_note, importance=6
        )
        if decision.reputation_delta:
            await self.memory.adjust_reputation(player, decision.reputation_delta)

        if cfg.get("vip_trades") and decision.tool == "unlock_vip_discount":
            await self.memory.set_kv(f"vip_{npc_id}:{player.lower()}", True)
            all_trades = cfg.get("trades", []) + cfg.get("vip_trades", [])
            recipes = self._build_villager_recipes_nbt(all_trades)
            await self.rcon.command(f"data merge entity @e[tag=mc1_role_{npc_id},limit=1] {{Offers:{{Recipes:{recipes}}}}}")
            await self.rcon.system_notice(player, f"{cfg['display_name']} unlocked secret VIP stock for you!", "gold")
        elif npc_id == "orin" and decision.tool == "claim_bounty":
            await self._handle_bounty_claim(player)
        elif npc_id == "orin" and decision.tool == "start_ascension_trial":
            await self.start_ascension_trial(player)

    async def _handle_bounty_claim(self, player: str) -> None:
        bounties = await self.memory.pop_unclaimed_bounties(player)
        if not bounties:
            return
        total_emeralds = sum(3 * int(b["tier"]) for b in bounties)
        p = sanitize_player(player)
        await self.rcon.command(f"give {p} minecraft:emerald {total_emeralds}")
        await self.rcon.command(
            f"execute at {p} run playsound minecraft:entity.player.levelup master {p} ~ ~ ~ 0.8 1.2"
        )
        names = ", ".join(b["bandit_name"] for b in bounties)
        await self.rcon.system_notice_near(
            p,
            32,
            f"Orin Ironforge awarded {total_emeralds} Emeralds to @{player} for slaying: {names}!",
            "gold",
        )

    async def _execute_natural_trade(self, player: str, npc_id: str, trade_id: str) -> tuple[bool, str]:
        cfg = self.role_cfgs.get(npc_id)
        if not cfg:
            return False, "Unknown merchant."
        trades = list(cfg.get("trades", []))
        if cfg.get("vip_trades") and await self.memory.get_kv(f"vip_{npc_id}:{player.lower()}"):
            trades.extend(cfg.get("vip_trades", []))
        chosen = next((t for t in trades if t["id"] == trade_id), None)
        if not chosen:
            return False, "I do not carry that ware."

        p = sanitize_player(player)
        check = await self.rcon.command(f"clear {p} {chosen['buy_item']} 0")
        m = re.search(r"Found (\d+) matching", check)
        have = int(m.group(1)) if m else 0
        need = int(chosen["buy_count"])
        if have < need:
            return False, f"you need {need} {chosen['buy_item'].split(':')[-1]}(s), but carry only {have}."

        await self.rcon.command(f"clear {p} {chosen['buy_item']} {need}")
        await self.rcon.command(f"give {p} {chosen['sell_item']} {int(chosen['sell_count'])}")
        await self.memory.adjust_reputation(player, 1)
        return True, f"Received {chosen['label']} • +1 Reputation"

    async def _send_welcome_guide_delayed(self, player: str) -> None:
        try:
            await asyncio.sleep(1.8)
            if player not in self.online_players:
                return
            await self._send_help(player)
        except Exception as exc:  # noqa: BLE001
            log.debug("welcome_guide note for %s: %s", player, exc)

    async def _send_help(self, player: str) -> None:
        p = sanitize_player(player)
        rep = await self.memory.get_reputation(p)
        rank = self.memory.reputation_rank(rep)
        await self.rcon.send_welcome_guide(p, rep, rank)

    # =========================================================================
    # Periodic World Director + Fast Tactical Combat & Retaliation Loop (3s)
    # =========================================================================
    async def run_director_loop(self) -> None:
        log.info("Starting World Director + Tactical Combat loop (tick=3.0s)")
        tick_counter = 0
        while not self._stop.is_set():
            try:
                tick_counter += 1
                now = time.time()

                # Refresh online player list every ~9s (3 ticks)
                if tick_counter % 3 == 1:
                    await self.refresh_online_players()

                if self.god_active and (now - self.god_last_active) >= self.settings.god_idle_timeout_sec:
                    await self.dismiss_god(silent=False)

                # Clean up expired Guild Guards after 90s
                if self.guards_despawn_at > 0 and now >= self.guards_despawn_at:
                    await self.rcon.command("kill @e[tag=mc1_guard]")
                    self.guards_despawn_at = 0.0

                if not self.online_players:
                    self.first_player_seen_at = 0.0
                    # Despawn all active Fake Player Roaming NPCs when 0 real players are online
                    # so MC server PAUSE_WHEN_EMPTY_SECONDS & mc-backup idle pause still work!
                    if self.active_roaming:
                        for nid, act in list(self.active_roaming.items()):
                            await self._despawn_roaming(act)
                            self.active_roaming.pop(nid, None)
                        log.info("Despawned active Roaming Fake Players (server empty).")
                    await asyncio.sleep(6.0)
                    continue

                if self.first_player_seen_at == 0.0:
                    self.first_player_seen_at = now

                # Refresh online player coordinates
                for p in list(self.online_players):
                    await self.get_player_pos(p)

                # 1. Monitor Roaming NPCs across Overworld & Nether (Fake Players driven by mc1-human-ai)
                for npc_id, active in list(self.active_roaming.items()):
                    epos = await self.get_roaming_pos(active)
                    if epos is None:
                        nearest_player, nearest_dist = self._nearest_player_in_dim((active.x, active.y, active.z), active.dimension)
                        self.active_roaming.pop(npc_id, None)
                        if nearest_player and nearest_dist <= 28.0:
                            await self._drop_roaming_loot(active, nearest_player)
                        else:
                            log.info("Roaming NPC %s despawned naturally.", npc_id)
                        continue

                    active.x, active.y, active.z = epos
                    nearest_player, nearest_dist = self._nearest_player_in_dim(epos, active.dimension)
                    cfg = self.roaming_cfgs[npc_id]
                    target_sel = active.mc_name if active.is_fake_player else active.tag

                    if active.stance == "hostile" and nearest_player and nearest_dist <= 28.0:
                        await run_tactical_combat_tick(
                            self.rcon,
                            npc_id,
                            target_sel,
                            cfg,
                            epos,
                            nearest_player,
                            nearest_dist,
                            active.combat_state,
                        )

                    for p, (px, py, pz, pdim) in self.player_positions.items():
                        if pdim != active.dimension:
                            continue
                        d = self._dist((px, py, pz), epos)
                        if d <= 20.0 and p not in active.warned_players:
                            active.warned_players.add(p)
                            active.last_interaction = now
                            enc_line = active.custom_taunt or cfg["encounter_line"]
                            if active.adaptation_level > 0 and not active.custom_taunt:
                                enc_line = f"{enc_line} [Adapted Lv.{active.adaptation_level}]"
                            await self.rcon.npc_say(
                                p,
                                active.display_name,
                                cfg["title"],
                                cfg["chat_color"],
                                enc_line,
                                cfg["icon"],
                                to_player=p,
                                origin=target_sel,
                                radius=28,
                                bubble_host=active.mc_name,
                            )
                        if (
                            active.is_bandit
                            and active.stance == "warning"
                            and d <= 3.5
                            and p in active.warned_players
                            and (now - active.spawned_at) >= 10.0
                        ):
                            await self._escalate_roaming_to_combat(active, p)

                    if (now - active.last_interaction) >= self.settings.roaming_despawn_idle_sec:
                        await self._despawn_roaming(active)
                        self.active_roaming.pop(npc_id, None)

                # 2. Monitor Special Guild NPCs across Overworld & Nether
                for npc_id, cfg in self.role_cfgs.items():
                    tag = f"mc1_role_{npc_id}"
                    npc_dim = cfg.get("dimension", "minecraft:overworld")
                    epos = await self.get_entity_pos(tag)
                    active_role = self.active_roles.get(npc_id)
                    if not epos:
                        if active_role:
                            self.active_roles.pop(npc_id, None)
                        continue
                    if active_role:
                        active_role.x, active_role.y, active_role.z = epos
                        _, nd_check = self._nearest_player_in_dim(epos, npc_dim)
                        if not active_role.permanent and now >= active_role.depart_at:
                            if nd_check <= 6.0:
                                active_role.depart_at = now + 90.0
                            else:
                                dep_line = cfg.get("departure_line", f"{cfg['display_name']} departs for distant lands.")
                                await self.rcon.npc_say(
                                    "@a",
                                    cfg["display_name"],
                                    cfg["title"],
                                    cfg["chat_color"],
                                    dep_line,
                                    cfg["icon"],
                                    origin=f"@e[tag={tag},limit=1]",
                                    radius=48,
                                )
                                await self.rcon.command(f"tp @e[tag={tag}] 0 -200 0")
                                await self.rcon.command(f"kill @e[tag={tag}]")
                                self.active_roles.pop(npc_id, None)
                                log.info("Visiting Guild NPC %s departed gracefully.", npc_id)
                                continue

                    nearest_player, nearest_dist = self._nearest_player_in_dim(epos, npc_dim)
                    if not nearest_player or nearest_dist > 14.0:
                        continue
                    hp = await get_entity_health(self.rcon, tag)
                    if hp is None:
                        continue
                    prev_hp = self.role_last_health.get(npc_id, hp)
                    if hp < prev_hp - 0.5 and (now - self.role_retaliation_cd.get(npc_id, 0.0)) >= 20.0:
                        self.role_retaliation_cd[npc_id] = now
                        new_rep = await self.memory.adjust_reputation(nearest_player, -20)
                        await self.memory.set_kv(f"vip_{npc_id}:{nearest_player.lower()}", False)
                        await self.memory.log_world_event(
                            "guild_assault",
                            f"{nearest_player} treacherously assaulted {cfg['display_name']} (-20 Reputation)!",
                            nearest_player,
                        )
                        await trigger_merchant_retaliation(self.rcon, npc_id, cfg, epos, nearest_player)
                        self.guards_despawn_at = now + 90.0
                        await self.rcon.system_notice(
                            nearest_player,
                            f"Assaulting {cfg['display_name']} cost you -20 Valoria Reputation (now {new_rep}) and revoked VIP privileges!",
                            "red",
                        )
                        self.role_last_health[npc_id] = 120.0
                    else:
                        self.role_last_health[npc_id] = hp

                # 3. Natural visiting schedule for Special Guild NPCs (Overworld + Nether)
                await self._maybe_spawn_natural_role_npc(now)

                # 4. Spawn new Roaming NPC periodically in player's dimension (Overworld + Nether + The End)
                if (
                    len(self.active_roaming) < self.settings.roaming_max_active
                    and (now - self.last_roaming_spawn) >= self.settings.roaming_spawn_interval_sec
                ):
                    eligible_roam = [
                        p
                        for p, (_, _, _, pdim) in self.player_positions.items()
                        if pdim in {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}
                    ]
                    if eligible_roam:
                        await self.spawn_roaming_near_player(random.choice(eligible_roam))

                # 5. Deferred low-priority LLM Strategic Reflection drain (every ~30s when GPU is free)
                if tick_counter % 10 == 0 and self.brain.is_ready:
                    await drain_one_reflection(self.memory, self.brain)

            except Exception as exc:  # noqa: BLE001
                log.warning("World Director tick error: %s", exc)

            await asyncio.sleep(3.0)
