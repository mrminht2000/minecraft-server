"""Real-time async tailer for Minecraft latest.log (handles log rotation cleanly)."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

log = logging.getLogger("mc1.logwatch")

# Standard Fabric/Vanilla log line formats:
# [14:05:12] [Server thread/INFO]: <zygardoge> @god troi mua qua
CHAT_RE = re.compile(r":\s+<([A-Za-z0-9_]{2,20})>\s+(.+)$")
JOIN_RE = re.compile(r":\s+([A-Za-z0-9_]{2,20}) joined the game\s*$")
LEAVE_RE = re.compile(r":\s+([A-Za-z0-9_]{2,20}) left the game\s*$")

# Common death keywords in English/Vanilla death logs
DEATH_PHRASES = (
    " was slain by ",
    " was shot by ",
    " was blown up by ",
    " fell from a high place",
    " hit the ground too hard",
    " tried to swim in lava",
    " burned to death",
    " drowned",
    " suffocated in a wall",
    " went up in flames",
    " was killed by ",
    " starved to death",
    " fell out of the world",
    " withered away",
    " froze to death",
    " was impaled by ",
    " was fireballed by ",
    " experienced kinetic energy",
)


@dataclass
class LogEvent:
    kind: str  # "chat" | "join" | "leave" | "death" | "npc_provoked" | "npc_killed" | "match_report" | "npc_victory"
    player: str
    text: str


class MinecraftLogWatcher:
    def __init__(self, log_path: Path, on_event: Callable[[LogEvent], Awaitable[None]]) -> None:
        self.log_path = log_path
        self.on_event = on_event
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        log.info("Starting real-time log watcher on %s", self.log_path)
        while not self._stop.is_set():
            if not self.log_path.exists():
                await asyncio.sleep(2.0)
                continue

            try:
                stat = self.log_path.stat()
                inode = stat.st_ino
                pending_buf = ""
                with self.log_path.open("r", encoding="utf-8", errors="replace") as fh:
                    # Jump to end of file so we don't replay historical chat on container restart
                    fh.seek(0, 2)
                    while not self._stop.is_set():
                        chunk = fh.readline()
                        if chunk:
                            if not chunk.endswith("\n"):
                                pending_buf += chunk
                                continue
                            full_line = (pending_buf + chunk).rstrip("\r\n")
                            pending_buf = ""
                            try:
                                await self._handle_line(full_line)
                            except Exception as exc:  # noqa: BLE001
                                log.exception("Event handler error for line %r: %s", full_line[:160], exc)
                            continue

                        await asyncio.sleep(0.15)
                        # Check for log rotation or truncation
                        try:
                            cur = self.log_path.stat()
                            if cur.st_ino != inode or cur.st_size < fh.tell():
                                log.info("Detected latest.log rotation/truncation; reopening.")
                                pending_buf = ""
                                break
                        except FileNotFoundError:
                            pending_buf = ""
                            break
            except Exception as exc:  # noqa: BLE001
                log.warning("Log watcher error (%s); retrying in 2s", exc)
                await asyncio.sleep(2.0)

    async def _handle_line(self, line: str) -> None:
        # Ignore our own RCON command echoes & Chunky logs (do NOT skip all "System chat:" because
        # Minecraft 26.4.1 logs player joins, leaves & deaths under "System chat: <Player> ..."!)
        if "[RCON " in line or "[Rcon:" in line or "[Chunky]" in line:
            return

        # Fast-path structured hooks emitted directly by our server-side mc1-human-ai mod
        if "[MC1-HUMAN-AI] " in line:
            payload = line.split("[MC1-HUMAN-AI] ", 1)[1].strip()
            m_prov = re.match(r"^PROVOKED\s+([A-Za-z0-9_]+)\s+BY\s+([A-Za-z0-9_]+)\s+FROM\s+([A-Z]+)$", payload)
            if m_prov:
                bot_name, attacker, old_stance = m_prov.group(1), m_prov.group(2), m_prov.group(3)
                await self.on_event(LogEvent("npc_provoked", attacker, f"{bot_name}|{old_stance}"))
                return
            m_kill = re.match(
                r"^KILLED\s+([A-Za-z0-9_]+)\s+BY\s+([A-Za-z0-9_]+)"
                r"(?:\s+MODE\s+(FULL|BASIC_ONLY|NONE))?"
                r"(?:\s+AT\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+DIM\s+([a-z0-9_.:-]+))?$",
                payload,
            )
            if m_kill:
                bot_name, killer, mode = m_kill.group(1), m_kill.group(2), (m_kill.group(3) or "FULL")
                if m_kill.group(4) is not None:
                    text = f"{bot_name}|{mode}|{m_kill.group(4)}|{m_kill.group(5)}|{m_kill.group(6)}|{m_kill.group(7)}"
                else:
                    text = f"{bot_name}|{mode}"
                await self.on_event(LogEvent("npc_killed", killer, text))
                return
            m_vic_afk = re.match(r"^NPC_VICTORY_AFK\s+([A-Za-z0-9_]+)\s+OVER\s+([A-Za-z0-9_]+)$", payload)
            if m_vic_afk:
                bot_name, victim = m_vic_afk.group(1), m_vic_afk.group(2)
                await self.on_event(LogEvent("npc_victory_afk", victim, bot_name))
                return
            m_vic = re.match(r"^NPC_VICTORY\s+([A-Za-z0-9_]+)\s+OVER\s+([A-Za-z0-9_]+)$", payload)
            if m_vic:
                bot_name, victim = m_vic.group(1), m_vic.group(2)
                await self.on_event(LogEvent("npc_victory", victim, bot_name))
                return
            m_massault = re.match(r"^MERCHANT_ASSAULT\s+([A-Za-z0-9_]+)\s+BY\s+([A-Za-z0-9_]+)$", payload)
            if m_massault:
                bot_name, attacker = m_massault.group(1), m_massault.group(2)
                await self.on_event(LogEvent("merchant_assault", attacker, bot_name))
                return
            m_dis_n = re.match(
                r"^DISENGAGE_NEUTRAL\s+([A-Za-z0-9_]+)\s+FROM\s+([A-Za-z0-9_]+)\s+REASON\s+(\S+)$",
                payload,
            )
            if m_dis_n:
                bot_name, target, reason = m_dis_n.group(1), m_dis_n.group(2), m_dis_n.group(3)
                await self.on_event(LogEvent("npc_disengage_neutral", target, f"{bot_name}|{reason}"))
                return
            m_dis = re.match(r"^DISENGAGE\s+([A-Za-z0-9_]+)\s+FROM\s+([A-Za-z0-9_]+)$", payload)
            if m_dis:
                bot_name, target = m_dis.group(1), m_dis.group(2)
                await self.on_event(LogEvent("npc_disengage", target, bot_name))
                return
            m_sw = re.match(r"^GOD_SECOND_WIND\s+([A-Za-z0-9_]+)$", payload)
            if m_sw:
                await self.on_event(LogEvent("god_second_wind", m_sw.group(1), ""))
                return
            m_wi = re.match(r"^WORKER_INTERRUPTED\s+([A-Za-z0-9_]+)\s+owner=([A-Za-z0-9_]+)\s+reason=(\S+)$", payload)
            if m_wi:
                await self.on_event(LogEvent("worker_interrupted", m_wi.group(2), f"{m_wi.group(1)}|{m_wi.group(3)}"))
                return
            if payload.startswith("MATCH_REPORT "):
                raw_json = payload[len("MATCH_REPORT ") :].strip()
                await self.on_event(LogEvent("match_report", "system", raw_json))
                return
            m_cue = re.match(r"^COMBAT_CUE\s+([A-Za-z0-9_]+)\s+([A-Za-z0-9_]+)\s+([A-Z_]+)$", payload)
            if m_cue:
                await self.on_event(LogEvent("combat_cue", m_cue.group(2), f"{m_cue.group(1)}|{m_cue.group(3)}"))
                return
            if payload.startswith("COMBAT_SNAPSHOT "):
                raw_snap = payload[len("COMBAT_SNAPSHOT ") :].strip()
                await self.on_event(LogEvent("combat_snapshot", "system", raw_snap))
                return
            return

        if "[Server thread/INFO]: " not in line:
            return

        body = line.split("[Server thread/INFO]: ", 1)[1].strip()
        # Strip MC 26.4.1 offline-mode / system prefixes (`System chat: `, `[Not Secure] `, `[Secure] `)
        changed = True
        while changed:
            changed = False
            for prefix in ("System chat: ", "[Not Secure] ", "[Secure] "):
                if body.startswith(prefix):
                    body = body[len(prefix) :].strip()
                    changed = True
        if not body or body.startswith("[✦") or body.startswith("[Valoria]"):
            return

        m_chat = re.match(r"^<([A-Za-z0-9_]{2,20})>\s+(.+)$", body)
        if m_chat:
            player, msg = m_chat.group(1), m_chat.group(2).strip()
            if msg:
                await self.on_event(LogEvent("chat", player, msg))
            return

        m_join = re.match(r"^([A-Za-z0-9_]{2,20}) joined the game$", body)
        if m_join:
            await self.on_event(LogEvent("join", m_join.group(1), "joined"))
            return

        m_leave = re.match(r"^([A-Za-z0-9_]{2,20}) left the game$", body)
        if m_leave:
            await self.on_event(LogEvent("leave", m_leave.group(1), "left"))
            return

        for phrase in DEATH_PHRASES:
            if phrase in body:
                victim = body.split(" ", 1)[0]
                await self.on_event(LogEvent("death", victim, body))
                return
