"""World Director orchestrating NPC God, 5 Roaming Fantasy NPCs, and 4 Special Role Traders."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .config import Settings
from .fallback_engine import FallbackContext, fallback_decide
from .guardrails import GuardedActionExecutor, sanitize_player
from .llm_brain import LLMBrain
from .log_watcher import LogEvent
from .memory_store import MemoryStore
from .rcon_client import AsyncRconClient

log = logging.getLogger("mc1.director")

POS_RE = re.compile(r"\[\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?\s*\]")
DIM_RE = re.compile(r'"(minecraft:[a-z_]+)"')
LIST_PLAYERS_RE = re.compile(r"online:\s*(.*)$")


@dataclass
class ActiveRoamingNpc:
    npc_id: str
    display_name: str
    tag: str
    tier: int
    is_bandit: bool
    stance: str  # "friendly" | "warning" | "hostile"
    spawned_at: float
    last_interaction: float
    x: float
    y: float
    z: float
    warned_players: set[str] = field(default_factory=set)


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

        # Runtime state
        self.online_players: set[str] = set()
        self.player_positions: dict[str, tuple[float, float, float, str]] = {}
        self.god_active: bool = False
        self.god_last_active: float = 0.0
        self.god_summoner: str | None = None
        self.active_roaming: dict[str, ActiveRoamingNpc] = {}
        self.last_roaming_spawn: float = 0.0
        self.chat_rate_limit: dict[str, float] = {}
        self._stop = asyncio.Event()

    def _load_yaml(self, filename: str) -> dict[str, Any]:
        path = self.settings.personas_dir / filename
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def stop(self) -> None:
        self._stop.set()

    # =========================================================================
    # Helpers: Query live Minecraft state via RCON
    # =========================================================================
    async def refresh_online_players(self) -> set[str]:
        try:
            resp = await self.rcon.command("list")
            m = LIST_PLAYERS_RE.search(resp)
            names: set[str] = set()
            if m and m.group(1).strip():
                for token in m.group(1).split(","):
                    n = token.strip()
                    if n and n != self.god_cfg["mc_name"]:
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

    # =========================================================================
    # Event Handler from MinecraftLogWatcher
    # =========================================================================
    async def handle_log_event(self, ev: LogEvent) -> None:
        if ev.player == self.god_cfg["mc_name"]:
            return

        if ev.kind == "join":
            self.online_players.add(ev.player)
            await self.memory.log_world_event("player_join", f"{ev.player} đã bước vào vùng đất Valoria.", ev.player)
            return

        if ev.kind == "leave":
            self.online_players.discard(ev.player)
            self.player_positions.pop(ev.player, None)
            return

        if ev.kind == "death":
            await self._handle_death_event(ev)
            return

        if ev.kind == "chat":
            await self._handle_chat(ev.player, ev.text)

    async def _handle_death_event(self, ev: LogEvent) -> None:
        # Check if a real player died
        if ev.player in self.online_players or not ev.text.startswith(("Garrett", "Riven", "Vexia", "Sir", "Rowan")):
            await self.memory.log_world_event("player_death", ev.text, ev.player)
            log.info("Logged player death to chronicle: %s", ev.text)

    async def _handle_chat(self, player: str, message: str) -> None:
        lower = message.lower().strip()

        # --- Built-in utility & gameplay commands ---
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

        if lower == "!bounty":
            await self._handle_bounty_claim(player)
            return

        if lower.startswith("!pay "):
            parts = lower.split()
            if len(parts) >= 2:
                await self._handle_pay_toll(player, parts[1])
            return

        if lower.startswith("!trades"):
            parts = lower.split()
            npc_id = parts[1] if len(parts) >= 2 else "barnaby"
            await self._show_npc_trades(player, npc_id)
            return

        if lower.startswith("!trade "):
            parts = lower.split()
            if len(parts) >= 3:
                await self._execute_chat_trade(player, parts[1], parts[2])
            else:
                await self.rcon.system_notice(player, "Cú pháp: !trade <barnaby|orin|lyra|aldric> <mã_món> (xem mã bằng !trades <tên>)")
            return

        if lower == "!rep":
            score = await self.memory.get_reputation(player)
            rank = self.memory.reputation_rank(score)
            bounties = await self.memory.count_unclaimed_bounties(player)
            await self.rcon.system_notice(
                player,
                f"Danh vọng Valoria của {player}: {score} điểm ({rank}) | Chiến tích cướp đường chưa nhận thưởng: {bounties}",
                "aqua",
            )
            return

        # Per-player chat cooldown for LLM calls
        now = time.time()
        if now - self.chat_rate_limit.get(player.lower(), 0.0) < self.settings.chat_cooldown_sec:
            return

        # 1. Check NPC God summon / conversation
        if any(trig in lower for trig in self.god_cfg["summon_triggers"]):
            self.chat_rate_limit[player.lower()] = now
            await self._talk_to_god(player, message)
            return

        # If God is currently active and the summoner is still talking to them (without mentioning another NPC)
        if self.god_active and self.god_summoner == player and not lower.startswith("@") and not lower.startswith("!"):
            if any(d in lower for d in self.god_cfg["dismiss_triggers"]):
                self.chat_rate_limit[player.lower()] = now
                await self._talk_to_god(player, message)
                return

        # 2. Check explicit @mention of any Special Role NPC
        for npc_id, cfg in self.role_cfgs.items():
            if any(t in lower for t in cfg["triggers"]):
                self.chat_rate_limit[player.lower()] = now
                await self._talk_to_role_npc(player, npc_id, message)
                return

        # 3. Check explicit @mention of any Active Roaming NPC
        for npc_id, active in list(self.active_roaming.items()):
            cfg = self.roaming_cfgs[npc_id]
            if any(t in lower for t in cfg["triggers"]):
                self.chat_rate_limit[player.lower()] = now
                await self._talk_to_roaming_npc(player, active, message)
                return

        # 4. Proximity routing: if player speaks normally while standing within 14 blocks of an active Roaming NPC or God
        pos = await self.get_player_pos(player)
        if not pos:
            return
        px, py, pz, dim = pos
        if dim != "minecraft:overworld":
            return

        for active in list(self.active_roaming.values()):
            epos = await self.get_entity_pos(active.tag)
            if epos and self._dist((px, py, pz), epos) <= 14.0:
                self.chat_rate_limit[player.lower()] = now
                await self._talk_to_roaming_npc(player, active, message)
                return

    # =========================================================================
    # 1. NPC GOD: Seraph Aetherion (Carpet Creative Fake Player + Guardrails)
    # =========================================================================
    async def _summon_god_near(self, player: str) -> None:
        pos = await self.get_player_pos(player)
        if not pos:
            return
        x, y, z, dim = pos
        gx, gy, gz = x + 3.0, y + 2.2, z + 3.0
        mc_name = self.god_cfg["mc_name"]

        if not self.god_active:
            await self.rcon.command(
                f"player {mc_name} spawn at {gx:.1f} {gy:.1f} {gz:.1f} facing 0 0 in {dim} in creative"
            )
            await asyncio.sleep(0.4)
            # Apply celestial skin via SkinRestorer if available (safe no-op if unavailable)
            await self.rcon.command(f"skin set {self.god_cfg.get('skin_source', mc_name)} {mc_name}")
            await self.rcon.command(f"effect give {mc_name} minecraft:glowing 300 0 true")
            await self.rcon.command(f"effect give {mc_name} minecraft:levitation 2 0 true")
            await self.rcon.command(
                f"execute in {dim} run particle minecraft:end_rod {gx:.1f} {gy:.1f} {gz:.1f} 1.2 1.2 1.2 0.05 45 force"
            )
            await self.rcon.command(
                f"execute in {dim} run playsound minecraft:block.beacon.activate master @a[distance=..40] {gx:.1f} {gy:.1f} {gz:.1f} 0.8 1.2"
            )
            self.god_active = True
            log.info("Summoned Seraph Aetherion near %s at %.1f %.1f %.1f", player, gx, gy, gz)
        else:
            await self.rcon.command(f"tp {mc_name} {gx:.1f} {gy:.1f} {gz:.1f}")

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
            await self.rcon.command(f"player {mc_name} kill")
            if not silent:
                await self.rcon.system_notice("@a", "Ánh sáng của Seraph Aetherion tan biến vào bầu trời Valoria.")
        except Exception as exc:  # noqa: BLE001
            log.debug("dismiss_god cleanup note: %s", exc)
        finally:
            self.god_active = False
            self.god_summoner = None

    async def _talk_to_god(self, player: str, message: str) -> None:
        await self._summon_god_near(player)
        history = await self.memory.get_recent_turns("god_aetherion", player, limit=6)
        memories = await self.memory.get_memories("god_aetherion", player, limit=4)
        rep = await self.memory.get_reputation(player)
        events = await self.memory.get_recent_events(limit=4)

        user_ctx = (
            f"Người chơi: {player} (Danh vọng Valoria: {rep} - {self.memory.reputation_rank(rep)})\n"
            f"Ký ức cũ: {memories or ['Chưa có']}\n"
            f"Sự kiện gần đây: {[e['summary'] for e in events]}\n"
            f"Lời cầu nguyện / câu hỏi của {player}: {message}"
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

        # Execute strictly whitelisted tool if requested
        result = await self.guardrails.execute_god_tool(player, decision.tool, decision.args)
        speech = decision.speech
        if decision.tool not in {"none", "", "dismiss"} and result.note:
            speech = f"{speech} ({result.note})"

        await self.rcon.npc_say(
            "@a",
            self.god_cfg["display_name"],
            self.god_cfg["title"],
            self.god_cfg["chat_color"],
            speech,
            self.god_cfg["icon"],
        )

        await self.memory.add_turn("god_aetherion", player, "user", message)
        await self.memory.add_turn("god_aetherion", player, "assistant", decision.speech)
        if decision.memory_note:
            await self.memory.add_memory("god_aetherion", player, decision.memory_note, importance=6)

        if result.note == "DISMISS_GOD":
            await asyncio.sleep(1.5)
            await self.dismiss_god(silent=False)

    # =========================================================================
    # 2. ROAMING NPCs: 5 Western Fantasy Characters (Warning -> Combat + Loot)
    # =========================================================================
    async def spawn_roaming_near_player(self, player: str, forced_id: str | None = None) -> None:
        pos = await self.get_player_pos(player)
        if not pos:
            return
        px, py, pz, dim = pos
        if dim != "minecraft:overworld":
            return

        # Pick an inactive roaming NPC weighted by spawn_weight
        candidates = [
            cfg for nid, cfg in self.roaming_cfgs.items() if nid not in self.active_roaming
        ]
        if not candidates:
            return

        if forced_id and forced_id in self.roaming_cfgs and forced_id not in self.active_roaming:
            cfg = self.roaming_cfgs[forced_id]
        else:
            weights = [c["spawn_weight"] for c in candidates]
            cfg = random.choices(candidates, weights=weights, k=1)[0]

        angle = random.uniform(0, 2 * math.pi)
        dist = random.uniform(self.settings.roaming_min_dist, self.settings.roaming_max_dist)
        sx = int(px + math.cos(angle) * dist)
        sz = int(pz + math.sin(angle) * dist)
        sy = int(max(64, py + 2))

        npc_id = cfg["id"]
        tag = f"mc1_npc_{npc_id}"
        name_json = json.dumps({"text": cfg["display_name"], "color": cfg["chat_color"], "bold": True}, ensure_ascii=False)

        # Clean up any stale entity with same tag
        await self.rcon.command(f"kill @e[tag={tag}]")

        # Initial stance: use easy_npc:humanoid during peaceful/warning phase (real human model!)
        # If player escalates, we transition seamlessly into full combat AI!
        entity_type = "easy_npc:humanoid" if cfg["initial_stance"] in {"warning", "friendly"} else cfg["combat_entity"]
        nbt = (
            f'{{CustomName:\'{name_json}\',CustomNameVisible:1b,PersistenceRequired:1b,'
            f'Tags:["mc1_npc","mc1_roaming","{tag}"]}}'
        )
        resp = await self.rcon.command(f"summon {entity_type} {sx} {sy} {sz} {nbt}")
        # Fallback to combat_entity if easy_npc isn't loaded yet before v1.1.0 redeploy
        if "Unable to summon" in resp or "Unknown entity" in resp:
            entity_type = cfg["combat_entity"]
            await self.rcon.command(f"summon {entity_type} {sx} {sy} {sz} {nbt}")

        # Snap safely onto surface block (never spawns underground or inside solid walls)
        await self.rcon.command(f"spreadplayers {sx} {sz} 2 10 false @e[tag={tag},limit=1]")
        await self._equip_roaming_entity(tag, cfg)

        epos = await self.get_entity_pos(tag) or (float(sx), float(sy), float(sz))
        self.active_roaming[npc_id] = ActiveRoamingNpc(
            npc_id=npc_id,
            display_name=cfg["display_name"],
            tag=tag,
            tier=cfg["tier"],
            is_bandit=cfg["is_bandit"],
            stance=cfg["initial_stance"],
            spawned_at=time.time(),
            last_interaction=time.time(),
            x=epos[0],
            y=epos[1],
            z=epos[2],
        )
        self.last_roaming_spawn = time.time()
        log.info(
            "Spawned roaming NPC '%s' (tier %d, %s) at %.0f, %.0f, %.0f near %s",
            cfg["display_name"],
            cfg["tier"],
            entity_type,
            epos[0],
            epos[1],
            epos[2],
            player,
        )

    async def _equip_roaming_entity(self, tag: str, cfg: dict[str, Any]) -> None:
        slot_map = {
            "head": "armor.head",
            "chest": "armor.chest",
            "legs": "armor.legs",
            "feet": "armor.feet",
            "mainhand": "weapon.mainhand",
            "offhand": "weapon.offhand",
        }
        for key, item_spec in cfg.get("equipment", {}).items():
            slot = slot_map.get(key)
            if slot:
                await self.rcon.command(f"item replace entity @e[tag={tag},limit=1] {slot} with {item_spec}")
        max_hp = cfg.get("max_health", 24)
        await self.rcon.command(f"attribute @e[tag={tag},limit=1] minecraft:max_health base set {max_hp}")
        await self.rcon.command(f"effect give @e[tag={tag},limit=1] minecraft:instant_health 1 5 true")

    async def _escalate_roaming_to_combat(self, active: ActiveRoamingNpc, target_player: str) -> None:
        if active.stance == "hostile":
            return
        cfg = self.roaming_cfgs[active.npc_id]
        epos = await self.get_entity_pos(active.tag) or (active.x, active.y, active.z)
        x, y, z = epos
        name_json = json.dumps({"text": cfg["display_name"], "color": cfg["chat_color"], "bold": True}, ensure_ascii=False)

        # Replace peaceful/warning humanoid with live combat-AI entity at the exact same spot
        await self.rcon.command(f"tp @e[tag={active.tag}] 0 -200 0")
        await self.rcon.command(f"kill @e[tag={active.tag}]")

        nbt = (
            f'{{CustomName:\'{name_json}\',CustomNameVisible:1b,PersistenceRequired:1b,'
            f'Tags:["mc1_npc","mc1_roaming","{active.tag}"]}}'
        )
        await self.rcon.command(f"summon {cfg['combat_entity']} {x:.1f} {y:.1f} {z:.1f} {nbt}")
        await self._equip_roaming_entity(active.tag, cfg)
        await self.rcon.command(
            f"execute at @e[tag={active.tag},limit=1] run particle minecraft:angry_villager ~ ~1.8 ~ 0.5 0.5 0.5 0.05 12 force"
        )
        await self.rcon.command(
            f"execute at @e[tag={active.tag},limit=1] run playsound minecraft:entity.ravager.roar master @a[distance=..32] ~ ~ ~ 0.6 1.2"
        )
        active.stance = "hostile"
        active.last_interaction = time.time()
        await self.rcon.system_notice(
            "@a",
            f"{cfg['display_name']} (Tier {cfg['tier']}) đã rút vũ khí tấn công {target_player}!",
            "red",
        )
        log.info("Escalated roaming NPC %s to HOSTILE combat against %s", active.npc_id, target_player)

    async def _drop_roaming_loot(self, active: ActiveRoamingNpc, killer: str | None) -> None:
        cfg = self.roaming_cfgs[active.npc_id]
        x, y, z = active.x, active.y, active.z
        dropped_names: list[str] = []

        for entry in cfg.get("loot_table", []):
            if random.random() <= float(entry.get("chance", 1.0)):
                item = entry["item"]
                count = int(entry.get("count", 1))
                if killer:
                    await self.rcon.command(f"give {killer} {item} {count}")
                else:
                    await self.rcon.command(
                        f'summon minecraft:item {x:.1f} {y + 0.5:.1f} {z:.1f} {{Item:{{id:"{item.split("[")[0]}",count:{count}}}}}'
                    )
                dropped_names.append(f"{count}x {item.split('[')[0].split(':')[-1]}")

        await self.rcon.npc_say(
            "@a",
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            cfg["death_line"],
            cfg["icon"],
        )

        if killer:
            if active.is_bandit:
                await self.memory.record_bandit_kill(killer, active.npc_id, cfg["display_name"], active.tier)
                rep_gain = 3 * active.tier
                new_rep = await self.memory.adjust_reputation(killer, rep_gain)
                await self.memory.log_world_event(
                    "bandit_defeated",
                    f"{killer} đã hạ gục {cfg['display_name']} (Tier {active.tier}) và thu được chiến lợi phẩm!",
                    killer,
                )
                await self.rcon.system_notice(
                    killer,
                    f"Chiến lợi phẩm từ {cfg['display_name']}: {', '.join(dropped_names)} | +{rep_gain} Danh vọng (hiện tại: {new_rep}). Ghé Orin Ironforge (`!bounty`) nhận thưởng săn cướp!",
                    "green",
                )
            else:
                new_rep = await self.memory.adjust_reputation(killer, -12)
                await self.memory.log_world_event(
                    "innocent_slain",
                    f"{killer} đã hạ sát {cfg['display_name']} vô tội (-12 Danh vọng).",
                    killer,
                )
                await self.rcon.system_notice(
                    killer,
                    f"Bạn đã hạ sát lữ khách thân thiện {cfg['display_name']} (-12 Danh vọng Valoria, hiện tại: {new_rep}).",
                    "red",
                )

    async def _talk_to_roaming_npc(self, player: str, active: ActiveRoamingNpc, message: str) -> None:
        cfg = self.roaming_cfgs[active.npc_id]
        active.last_interaction = time.time()
        history = await self.memory.get_recent_turns(active.npc_id, player, limit=6)
        rep = await self.memory.get_reputation(player)

        user_ctx = (
            f"Người chơi: {player} (Danh vọng Valoria: {rep})\n"
            f"Trạng thái hiện tại của ngươi: {active.stance}\n"
            f"{player} vừa nói: {message}"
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

        await self.rcon.npc_say(
            "@a",
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            decision.speech,
            cfg["icon"],
        )
        await self.memory.add_turn(active.npc_id, player, "user", message)
        await self.memory.add_turn(active.npc_id, player, "assistant", decision.speech)
        if decision.memory_note:
            await self.memory.add_memory(active.npc_id, player, decision.memory_note)

        if decision.tool == "escalate_combat" and active.is_bandit:
            await self._escalate_roaming_to_combat(active, player)
        elif decision.tool == "stand_down":
            await self.rcon.command(f"tp @e[tag={active.tag}] 0 -200 0")
            await self.rcon.command(f"kill @e[tag={active.tag}]")
            self.active_roaming.pop(active.npc_id, None)
            await self.rcon.system_notice("@a", f"{cfg['display_name']} đã rút lui vào màn sương rừng.")

    async def _handle_pay_toll(self, player: str, npc_id: str) -> None:
        active = self.active_roaming.get(npc_id)
        if not active:
            await self.rcon.system_notice(player, f"Hiện không có {npc_id} nào đang xuất hiện gần đây.")
            return
        cfg = self.roaming_cfgs[npc_id]
        toll_item = cfg.get("toll_item")
        toll_count = int(cfg.get("toll_count", 0))
        if not toll_item or toll_count <= 0:
            await self.rcon.system_notice(player, f"{cfg['display_name']} không nhận lộ phí.")
            return

        p = sanitize_player(player)
        resp = await self.rcon.command(f"clear {p} {toll_item} {toll_count}")
        if "No items were found" in resp or "Removed 0" in resp:
            await self.rcon.system_notice(player, f"Bạn cần đủ {toll_count}x {toll_item.split(':')[-1]} trong túi để nộp lộ phí!")
            return

        await self.rcon.npc_say(
            "@a",
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            f"Haha, {player} thật biết điều! Cầm lấy đường sống của ngươi đi, hẹn ngày tái ngộ!",
            cfg["icon"],
        )
        await self.rcon.command(f"tp @e[tag={active.tag}] 0 -200 0")
        await self.rcon.command(f"kill @e[tag={active.tag}]")
        self.active_roaming.pop(npc_id, None)
        await self.memory.add_memory(npc_id, player, f"{player} đã chịu nộp {toll_count} sắt làm lộ phí.")

    # =========================================================================
    # 3. SPECIAL ROLE NPCs: Native Trade GUI + Bargaining + Bounties + Chronicle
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

    async def spawn_special_traders_at_player(self, player: str) -> None:
        pos = await self.get_player_pos(player)
        if not pos:
            return
        px, py, pz, dim = pos
        if dim != "minecraft:overworld":
            await self.rcon.system_notice(player, "Hãy đứng ở Overworld để lập Trạm Giao Thương Valoria!")
            return

        for npc_id, cfg in self.role_cfgs.items():
            tag = f"mc1_role_{npc_id}"
            ox, oy, oz = cfg.get("offset", [0, 0, 0])
            tx, ty, tz = px + ox, py + oy, pz + oz
            name_json = json.dumps({"text": cfg["display_name"], "color": cfg["chat_color"], "bold": True}, ensure_ascii=False)
            recipes = self._build_villager_recipes_nbt(cfg.get("trades", []))

            await self.rcon.command(f"kill @e[tag={tag}]")
            nbt = (
                f'{{CustomName:\'{name_json}\',CustomNameVisible:1b,Invulnerable:1b,PersistenceRequired:1b,'
                f'VillagerData:{{level:5,profession:"{cfg["profession"]}",type:"minecraft:plains"}},'
                f'Offers:{{Recipes:{recipes}}},Tags:["mc1_npc","mc1_role","{tag}"]}}'
            )
            await self.rcon.command(f"summon minecraft:villager {tx:.1f} {ty:.1f} {tz:.1f} {nbt}")
            await self.rcon.command(
                f"execute at @e[tag={tag},limit=1] run particle minecraft:happy_villager ~ ~1.5 ~ 0.6 0.6 0.6 0.1 15 force"
            )

        await self.memory.set_kv("trader_hub", {"x": px, "y": py, "z": pz, "dim": dim})
        await self.rcon.system_notice(
            "@a",
            "Đã triệu hồi 4 nhân vật Hội Valoria (Barnaby, Orin, Lyra, Aldric)! Click chuột phải để giao dịch hoặc chat @tên để trò chuyện!",
            "gold",
        )

    async def _talk_to_role_npc(self, player: str, npc_id: str, message: str) -> None:
        cfg = self.role_cfgs[npc_id]
        history = await self.memory.get_recent_turns(npc_id, player, limit=6)
        memories = await self.memory.get_memories(npc_id, player, limit=5)
        rep = await self.memory.get_reputation(player)
        events = await self.memory.get_recent_events(limit=6)
        unclaimed_bounties = await self.memory.count_unclaimed_bounties(player)
        death_board = await self.memory.get_death_leaderboard(limit=4) if npc_id == "aldric" else []

        vip_unlocked = bool(await self.memory.get_kv(f"vip_barnaby:{player.lower()}")) if npc_id == "barnaby" else False
        extra = ""
        if npc_id == "orin":
            extra = f"Chiến tích cướp đường chưa nhận thưởng của {player}: {unclaimed_bounties}\n"
        elif npc_id == "aldric":
            extra = f"Bảng thống kê tử nạn thật của server: {death_board}\n"
        elif npc_id == "barnaby":
            extra = f"Đã mở khóa gói VIP cho {player} chưa: {vip_unlocked}\n"

        user_ctx = (
            f"Người chơi: {player} (Danh vọng Valoria: {rep} - {self.memory.reputation_rank(rep)})\n"
            f"{extra}"
            f"Ký ức về {player}: {memories or ['Lần đầu gặp']}\n"
            f"Sự kiện gần đây ở Valoria: {[e['summary'] for e in events]}\n"
            f"{player} nói: {message}"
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

        await self.rcon.npc_say(
            "@a",
            cfg["display_name"],
            cfg["title"],
            cfg["chat_color"],
            decision.speech,
            cfg["icon"],
        )
        await self.memory.add_turn(npc_id, player, "user", message)
        await self.memory.add_turn(npc_id, player, "assistant", decision.speech)
        if decision.reputation_delta:
            await self.memory.adjust_reputation(player, decision.reputation_delta)
        if decision.memory_note:
            await self.memory.add_memory(npc_id, player, decision.memory_note)

        # Role-specific actions
        if npc_id == "barnaby" and decision.tool == "unlock_vip_discount":
            await self.memory.set_kv(f"vip_barnaby:{player.lower()}", True)
            # Upgrade Barnaby's live Villager Trade GUI to include VIP offers too!
            all_trades = cfg.get("trades", []) + cfg.get("vip_trades", [])
            recipes = self._build_villager_recipes_nbt(all_trades)
            await self.rcon.command(f"data merge entity @e[tag=mc1_role_barnaby,limit=1] {{Offers:{{Recipes:{recipes}}}}}")
            await self.rcon.system_notice(
                player,
                "Barnaby đã mở khóa Gói Hàng VIP giảm giá! Click chuột phải vào Barnaby hoặc gõ `!trades barnaby` để xem!",
                "gold",
            )
        elif npc_id == "orin" and decision.tool == "claim_bounty":
            await self._handle_bounty_claim(player)

    async def _handle_bounty_claim(self, player: str) -> None:
        bounties = await self.memory.pop_unclaimed_bounties(player)
        if not bounties:
            await self.rcon.system_notice(player, "Bạn chưa có chiến tích cướp đường nào mới để nhận thưởng từ Orin Ironforge.")
            return
        total_emeralds = sum(4 * int(b["tier"]) for b in bounties)
        p = sanitize_player(player)
        await self.rcon.command(f"give {p} minecraft:emerald {total_emeralds}")
        await self.rcon.command(
            f"execute at {p} run playsound minecraft:entity.player.levelup master {p} ~ ~ ~ 0.8 1.2"
        )
        names = ", ".join(b["bandit_name"] for b in bounties)
        await self.rcon.system_notice(
            "@a",
            f"Orin Ironforge thưởng {total_emeralds} Emerald cho {player} nhờ chiến tích hạ: {names}!",
            "gold",
        )

    async def _show_npc_trades(self, player: str, npc_id: str) -> None:
        cfg = self.role_cfgs.get(npc_id)
        if not cfg:
            await self.rcon.system_notice(player, "Các thương nhân: barnaby, orin, lyra, aldric")
            return
        trades = list(cfg.get("trades", []))
        if npc_id == "barnaby" and await self.memory.get_kv(f"vip_barnaby:{player.lower()}"):
            trades.extend(cfg.get("vip_trades", []))
        lines = " | ".join(f"{t['id']}: {t['label']}" for t in trades)
        await self.rcon.system_notice(player, f"Hàng của {cfg['display_name']} (!trade {npc_id} <mã>): {lines}", "yellow")

    async def _execute_chat_trade(self, player: str, npc_id: str, trade_id: str) -> None:
        cfg = self.role_cfgs.get(npc_id)
        if not cfg:
            return
        trades = list(cfg.get("trades", []))
        if npc_id == "barnaby" and await self.memory.get_kv(f"vip_barnaby:{player.lower()}"):
            trades.extend(cfg.get("vip_trades", []))
        chosen = next((t for t in trades if t["id"] == trade_id), None)
        if not chosen:
            await self.rcon.system_notice(player, f"Không tìm thấy mã '{trade_id}'. Gõ `!trades {npc_id}` để xem.")
            return

        p = sanitize_player(player)
        # Verify player actually has enough items before taking (check via clear 0 first!)
        check = await self.rcon.command(f"clear {p} {chosen['buy_item']} 0")
        m = re.search(r"Found (\d+) matching", check)
        have = int(m.group(1)) if m else 0
        need = int(chosen["buy_count"])
        if have < need:
            await self.rcon.system_notice(
                player,
                f"Bạn cần {need}x {chosen['buy_item'].split(':')[-1]} (hiện có {have}) để đổi {chosen['label']}.",
                "red",
            )
            return

        await self.rcon.command(f"clear {p} {chosen['buy_item']} {need}")
        await self.rcon.command(f"give {p} {chosen['sell_item']} {int(chosen['sell_count'])}")
        await self.memory.adjust_reputation(player, 1)
        await self.rcon.system_notice(player, f"Giao dịch thành công với {cfg['display_name']}: nhận {chosen['label']} (+1 Danh vọng)!", "green")

    async def _send_help(self, player: str) -> None:
        lines = [
            "=== Hệ thống AI NPC Valoria (qwen4-35B-A3B) ===",
            "• Gọi Thần hộ mệnh (Creative có giới hạn): gõ `@god <câu hỏi>` hoặc `thần ơi ...`",
            "• Trò chuyện Thương nhân/Vai trò: `@barnaby`, `@orin`, `@lyra`, `@aldric`",
            "• Lập trạm 4 Thương nhân tại chỗ đứng: `!npc spawn_traders`",
            "• Gọi thử 1 Roaming NPC gần đây: `!npc spawn_roaming` (hoặc thêm tên: garrett/riven/vexia/kaelen/rowan)",
            "• Xem/Đổi hàng nhanh: `!trades barnaby` | `!trade barnaby saddle` | Nhận thưởng diệt cướp: `!bounty` | Xem danh vọng: `!rep`",
        ]
        for line in lines:
            await self.rcon.system_notice(player, line, "aqua")

    # =========================================================================
    # Periodic World Director Loop (10s tick — sleeps completely when 0 players)
    # =========================================================================
    async def run_director_loop(self) -> None:
        log.info("Starting World Director loop (tick=%.1fs)", self.settings.director_tick_sec)
        while not self._stop.is_set():
            try:
                players = await self.refresh_online_players()
                now = time.time()

                # 1. Auto-dismiss Seraph Aetherion after idle timeout
                if self.god_active and (now - self.god_last_active) >= self.settings.god_idle_timeout_sec:
                    await self.dismiss_god(silent=False)

                # Zero CPU / zero LLM work when server is empty!
                if not players:
                    await asyncio.sleep(self.settings.director_tick_sec)
                    continue

                # Refresh coordinates of online players
                for p in list(players):
                    await self.get_player_pos(p)

                # 2. Check lifecycle of active Roaming NPCs (death detection, encounter warnings, despawn)
                for npc_id, active in list(self.active_roaming.items()):
                    epos = await self.get_entity_pos(active.tag)
                    if epos is None:
                        # Roaming NPC disappeared -> check if a player was close (killed by player!)
                        nearest_player = None
                        nearest_dist = 999.0
                        for p, (px, py, pz, dim) in self.player_positions.items():
                            if dim == "minecraft:overworld":
                                d = self._dist((px, py, pz), (active.x, active.y, active.z))
                                if d < nearest_dist:
                                    nearest_dist = d
                                    nearest_player = p
                        self.active_roaming.pop(npc_id, None)
                        if nearest_player and nearest_dist <= 28.0:
                            await self._drop_roaming_loot(active, nearest_player)
                        else:
                            log.info("Roaming NPC %s despawned naturally.", npc_id)
                        continue

                    active.x, active.y, active.z = epos

                    # Check player proximity to trigger first encounter warning (once per player)
                    for p, (px, py, pz, dim) in self.player_positions.items():
                        if dim != "minecraft:overworld":
                            continue
                        d = self._dist((px, py, pz), epos)
                        if d <= 20.0 and p not in active.warned_players:
                            active.warned_players.add(p)
                            active.last_interaction = now
                            cfg = self.roaming_cfgs[npc_id]
                            await self.rcon.npc_say(
                                "@a",
                                cfg["display_name"],
                                cfg["title"],
                                cfg["chat_color"],
                                cfg["encounter_line"],
                                cfg["icon"],
                            )
                        # If hostile bandit in warning stance and player walks right into their face (<5 blocks)
                        if active.is_bandit and active.stance == "warning" and d <= 5.0 and p in active.warned_players:
                            await self._escalate_roaming_to_combat(active, p)

                    # Despawn roaming NPC if idle for too long
                    if (now - active.last_interaction) >= self.settings.roaming_despawn_idle_sec:
                        await self.rcon.command(f"tp @e[tag={active.tag}] 0 -200 0")
                        await self.rcon.command(f"kill @e[tag={active.tag}]")
                        self.active_roaming.pop(npc_id, None)
                        log.info("Despawned idle roaming NPC %s", npc_id)

                # 3. Spawn new Roaming NPC periodically if under active cap
                if (
                    len(self.active_roaming) < self.settings.roaming_max_active
                    and (now - self.last_roaming_spawn) >= self.settings.roaming_spawn_interval_sec
                ):
                    overworld_players = [
                        p for p, (_, _, _, dim) in self.player_positions.items() if dim == "minecraft:overworld"
                    ]
                    if overworld_players:
                        chosen_player = random.choice(overworld_players)
                        await self.spawn_roaming_near_player(chosen_player)

            except Exception as exc:  # noqa: BLE001
                log.warning("World Director tick error: %s", exc)

            await asyncio.sleep(self.settings.director_tick_sec)
