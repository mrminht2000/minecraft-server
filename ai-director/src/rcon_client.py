"""Pure-Python async Source RCON client with auto-reconnect & safe tellraw helpers."""

from __future__ import annotations

import asyncio
import json
import logging
import struct
import time
from collections import deque
from typing import Any

log = logging.getLogger("mc1.rcon")

PACKET_AUTH = 3
PACKET_AUTH_RESPONSE = 2
PACKET_EXEC = 2
PACKET_RESPONSE = 0


def snbt_text(text: str, color: str = "white", bold: bool = True) -> str:
    """Format a Minecraft 1.21.5+ / 26.4.1 SNBT text component (for CustomName)."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    bold_part = ",bold:true" if bold else ""
    return f'{{text:"{escaped}",color:"{color}"{bold_part}}}'


def _snbt_esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


MAX_RCON_CMD_BYTES = 1446

_READONLY_PREFIXES = (
    "list",
    "data get ",
    "time query ",
    "difficulty",
    "locate ",
    "humanai activity ",
    "humanai status ",
    "humanai biome ",
    "humanai combatcheck ",
    "humanai snapshot",
    "humanai builder list",
    "humanai builder status ",
    "humanai builder audit ",
    "humanai builder estimate ",
)


def is_readonly_command(cmd: str) -> bool:
    s = cmd.strip()
    if s in {"list", "difficulty", "humanai snapshot", "humanai builder list"}:
        return True
    if any(s.startswith(p) for p in _READONLY_PREFIXES):
        return True
    # Also treat `execute ... run locate ...` as read-only
    if s.startswith("execute ") and " run locate " in s:
        return True
    return False


class RconError(RuntimeError):
    """Raised when RCON authentication or execution fails."""


class AsyncRconClient:
    """Thread/task-safe persistent async RCON client for Minecraft."""

    def __init__(self, host: str, port: int, password: str, timeout: float = 8.0) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()
        self._req_id = 10
        self.metrics_latencies_ms: deque[float] = deque(maxlen=500)
        self.metrics_cmd_count: int = 0

    def _record_metric(self, t0: float) -> None:
        self.metrics_cmd_count += 1
        self.metrics_latencies_ms.append((time.monotonic() - t0) * 1000.0)

    async def _connect(self) -> None:
        await self.close()
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port),
            timeout=self.timeout,
        )
        req_id = self._next_id()
        await self._send_packet(req_id, PACKET_AUTH, self.password)
        resp_id, _resp_type, _body = await self._read_packet()
        if resp_id == -1 or resp_id != req_id:
            await self.close()
            raise RconError("RCON authentication failed (check RCON_PASSWORD)")
        log.info("Connected & authenticated to RCON %s:%d", self.host, self.port)

    def _next_id(self) -> int:
        self._req_id = (self._req_id % 1_000_000) + 1
        return self._req_id

    async def _send_packet(self, req_id: int, pkt_type: int, payload: str) -> None:
        assert self._writer is not None
        encoded = payload.encode("utf-8")
        body = struct.pack("<ii", req_id, pkt_type) + encoded + b"\x00\x00"
        packet = struct.pack("<i", len(body)) + body
        self._writer.write(packet)
        await asyncio.wait_for(self._writer.drain(), timeout=self.timeout)

    async def _read_packet(self, timeout: float | None = None) -> tuple[int, int, str]:
        assert self._reader is not None
        eff_to = self.timeout if timeout is None else timeout
        raw_len = await asyncio.wait_for(self._reader.readexactly(4), timeout=eff_to)
        (pkt_len,) = struct.unpack("<i", raw_len)
        if pkt_len < 10 or pkt_len > 1_048_576:
            raise RconError(f"Invalid RCON packet length: {pkt_len}")
        data = await asyncio.wait_for(self._reader.readexactly(pkt_len), timeout=eff_to)
        req_id, pkt_type = struct.unpack("<ii", data[:8])
        payload = data[8:-2].decode("utf-8", errors="replace")
        return req_id, pkt_type, payload

    async def _read_response_for(self, req_id: int) -> str:
        """Read response matching req_id, discarding stale packets & reassembling fragments."""
        chunks: list[str] = []
        skipped = 0
        while True:
            resp_id, _ptype, payload = await self._read_packet()
            if resp_id != req_id:
                skipped += 1
                if skipped > 16:
                    raise RconError(f"Too many stale RCON packets while waiting for {req_id}")
                continue
            chunks.append(payload)
            # Reassemble fragmented multi-packet replies when payload nears vanilla ~4096B cap
            while len(payload.encode("utf-8")) >= 3800:
                try:
                    next_id, _nt, next_payload = await self._read_packet(timeout=0.08)
                except asyncio.TimeoutError:
                    break
                if next_id != req_id:
                    continue
                if not next_payload:
                    break
                chunks.append(next_payload)
                payload = next_payload
            return "".join(chunks)

    async def close(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
        self._reader = None
        self._writer = None

    async def command(self, cmd: str) -> str:
        """Execute a single Minecraft console command safely (never retries mutating commands after send)."""
        encoded_len = len(cmd.encode("utf-8"))
        if encoded_len > MAX_RCON_CMD_BYTES:
            raise RconError(
                f"RCON command too long ({encoded_len} bytes > {MAX_RCON_CMD_BYTES}B vanilla limit): {cmd[:80]}"
            )
        readonly = is_readonly_command(cmd)
        t0 = time.monotonic()
        try:
            async with self._lock:
                last_err: Exception | None = None
                for attempt in range(2):
                    sent = False
                    try:
                        if self._writer is None or self._writer.is_closing():
                            await self._connect()
                        req_id = self._next_id()
                        await self._send_packet(req_id, PACKET_EXEC, cmd)
                        sent = True
                        return await self._read_response_for(req_id)
                    except Exception as exc:  # noqa: BLE001
                        last_err = exc
                        await self.close()
                        if attempt == 0 and (not sent or readonly):
                            await asyncio.sleep(0.25)
                            continue
                        break
                raise RconError(f"RCON command failed ({cmd[:60]}): {last_err}")
        finally:
            self._record_metric(t0)

    async def tellraw(self, target: str, components: list[dict[str, Any]] | dict[str, Any]) -> None:
        """Send structured JSON chat via /tellraw safely."""
        payload = json.dumps(components, ensure_ascii=False)
        await self.command(f"tellraw {target} {payload}")

    async def action_bar(self, target: str, text: str, color: str = "gold") -> None:
        """Send a sleek non-intrusive Action Bar message to a player."""
        payload = json.dumps({"text": text[:160], "color": color}, ensure_ascii=False)
        await self.command(f"title {target} actionbar {payload}")

    async def npc_say(
        self,
        target: str,
        npc_name: str,
        title: str,
        color: str,
        message: str,
        icon: str = "✦",
        *,
        to_player: str | None = None,
        origin: str | None = None,
        radius: int = 28,
        bubble_host: str | None = None,
        bubble_ticks: int = 140,
    ) -> None:
        """Send a localized, styled Fantasy NPC chat line (tagging `@to_player`)
        and optionally float a 3D chat bubble (`minecraft:text_display`) above the NPC's head!
        """
        clean_msg = " ".join(message.replace("\n", " ").split())[:280]
        components: list[dict[str, Any]] = [
            {"text": f"[{icon} ", "color": "dark_gray"},
            {
                "text": npc_name,
                "color": color,
                "bold": True,
                "hover_event": {
                    "action": "show_text",
                    "value": [
                        {"text": f"{npc_name}\n", "color": color, "bold": True},
                        {"text": title, "color": "gray"},
                    ],
                },
            },
        ]
        if to_player:
            components.append({"text": " → ", "color": "dark_gray"})
            components.append({"text": f"@{to_player}", "color": "gold", "bold": True})
        components.append({"text": "] ", "color": "dark_gray"})
        components.append({"text": clean_msg, "color": "white"})

        payload = json.dumps(components, ensure_ascii=False)
        if origin:
            await self.command(f"execute at {origin} run tellraw @a[distance=..{int(radius)}] {payload}")
        else:
            await self.command(f"tellraw {target} {payload}")

        if bubble_host:
            await self.spawn_chat_bubble(
                host_key=bubble_host,
                npc_name=npc_name,
                color=color,
                icon=icon,
                message=clean_msg,
                to_player=to_player,
                duration_ticks=bubble_ticks,
            )

    async def spawn_chat_bubble(
        self,
        host_key: str,
        npc_name: str,
        color: str,
        icon: str,
        message: str,
        *,
        to_player: str | None = None,
        duration_ticks: int = 140,
    ) -> None:
        """Spawn a sleek 3D floating chat bubble (`minecraft:text_display`) above an NPC
        and attach it to mc1-human-ai's 20 TPS tracker so it smoothly follows the NPC's head.
        """
        host_sel = f"@e[tag={host_key},limit=1]" if host_key.startswith("mc1_") else host_key
        bubble_tag = f"mc1_bubble_{host_key.lower()}"
        bubble_msg = message if len(message) <= 155 else (message[:152] + "...")

        header_parts = [f'{{text:"{_snbt_esc(icon + " " + npc_name)}",color:"{color}",bold:true}}']
        if to_player:
            header_parts.append('{text:" → ",color:"gray"}')
            header_parts.append(f'{{text:"@{_snbt_esc(to_player)}",color:"gold",bold:true}}')
        header_parts.append(f'{{text:"\\n{_snbt_esc(bubble_msg)}",color:"white"}}')
        text_snbt = f'{{text:"",extra:[{",".join(header_parts)}]}}'

        try:
            await self.command(f"kill @e[tag={bubble_tag}]")
            await self.command(
                f'execute at {host_sel} run summon minecraft:text_display ~ ~2.35 ~ '
                f'{{billboard:"center",line_width:210,background:-1341123556,shadow:1b,'
                f'see_through:0b,view_range:0.55f,teleport_duration:2,'
                f'Tags:["mc1_bubble","{bubble_tag}"],text:{text_snbt}}}'
            )
            await self.command(f"humanai trackbubble {host_key} {bubble_tag} {int(duration_ticks)}")
        except Exception as exc:  # noqa: BLE001
            log.debug("spawn_chat_bubble note for %s: %s", host_key, exc)

    async def system_notice(self, target: str, text: str, color: str = "gray") -> None:
        await self.tellraw(
            target,
            [
                {"text": "[Valoria] ", "color": "gold", "bold": True},
                {"text": text, "color": color, "italic": True},
            ],
        )

    async def system_notice_near(self, origin: str, radius: int, text: str, color: str = "gray") -> None:
        payload = json.dumps(
            [
                {"text": "[Valoria] ", "color": "gold", "bold": True},
                {"text": text, "color": color, "italic": True},
            ],
            ensure_ascii=False,
        )
        await self.command(f"execute at {origin} run tellraw @a[distance=..{int(radius)}] {payload}")

    async def send_welcome_guide(self, player: str, reputation: int, rank: str) -> None:
        """Private welcome banner & NPC quick-start guide (visible ONLY to the joining player)."""
        lines: list[list[dict[str, Any]]] = [
            [
                {"text": "══════════ ", "color": "dark_gray"},
                {"text": "✦ Welcome to Valoria (MC1) ✦", "color": "gold", "bold": True},
                {"text": " ══════════", "color": "dark_gray"},
            ],
            [
                {"text": "Greetings, ", "color": "gray"},
                {"text": player, "color": "aqua", "bold": True},
                {"text": "! Your Valoria Reputation: ", "color": "gray"},
                {"text": f"{reputation} ({rank})", "color": "green", "bold": True},
            ],
            [
                {"text": "✦ Summon NPC God (Anywhere): ", "color": "aqua", "bold": True},
                {"text": "Type ", "color": "gray"},
                {"text": "@god <your request>", "color": "yellow"},
                {"text": " — clear rain, dawn, heal, minor buffs, biome hints, or mod help.", "color": "white"},
            ],
            [
                {"text": "⚔ Living World NPCs (Natural Chat): ", "color": "gold", "bold": True},
                {"text": "Tag ", "color": "gray"},
                {"text": "@name", "color": "yellow"},
                {"text": " within 18 blocks or simply chat within 12 blocks — no commands needed! Watch the ", "color": "white"},
                {"text": "3D chat bubble", "color": "aqua"},
                {"text": " above their head to see who they speak to.", "color": "white"},
            ],
            [
                {"text": "⚖ Traveling Guild Traders & Bounties: ", "color": "green", "bold": True},
                {"text": "Right-click merchants to browse, or buy/haggle/claim bandit bounties naturally in chat. Harming allies costs Reputation!", "color": "white"},
            ],
            [
                {"text": "🔔 Base Safety & AFK Protection: ", "color": "gold", "bold": True},
                {"text": "Place a ", "color": "white"},
                {"text": "Bell (minecraft:bell)", "color": "yellow", "bold": True},
                {"text": " at your base/farm for a ", "color": "white"},
                {"text": "24-block Sanctuary Zone", "color": "green"},
                {"text": " that blocks outlaw PvP spawns (does not stop active fights; sold by Master Cedric), or type ", "color": "white"},
                {"text": "!afk", "color": "aqua"},
                {"text": " before stepping away!", "color": "white"},
            ],
            [
                {"text": "Tip: ", "color": "dark_gray"},
                {"text": "!afk", "color": "yellow"},
                {"text": " (AFK Guard)  •  ", "color": "dark_gray"},
                {"text": "!rep", "color": "yellow"},
                {"text": " (Reputation)  •  ", "color": "dark_gray"},
                {"text": "!bond", "color": "yellow"},
                {"text": " (NPC Bonds)  •  ", "color": "dark_gray"},
                {"text": "!era", "color": "yellow"},
                {"text": " (Era/Nemeses)  •  ", "color": "dark_gray"},
                {"text": "!trial", "color": "yellow"},
                {"text": " (Trials)", "color": "dark_gray"},
            ],
        ]
        for line in lines:
            await self.tellraw(player, line)
