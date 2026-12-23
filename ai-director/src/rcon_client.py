"""Pure-Python async Source RCON client with auto-reconnect & safe tellraw helpers."""

from __future__ import annotations

import asyncio
import json
import logging
import struct
from typing import Any

log = logging.getLogger("mc1.rcon")

PACKET_AUTH = 3
PACKET_AUTH_RESPONSE = 2
PACKET_EXEC = 2
PACKET_RESPONSE = 0


def snbt_text(text: str, color: str = "white", bold: bool = True) -> str:
    """Format a Minecraft 1.21.5+ / 26.4.1 SNBT text component (for CustomName)."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    bold_part = ",bold:true" if bold else ""
    return f'{{text:"{escaped}",color:"{color}"{bold_part}}}'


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

    async def _read_packet(self) -> tuple[int, int, str]:
        assert self._reader is not None
        raw_len = await asyncio.wait_for(self._reader.readexactly(4), timeout=self.timeout)
        (pkt_len,) = struct.unpack("<i", raw_len)
        if pkt_len < 10 or pkt_len > 1_048_576:
            raise RconError(f"Invalid RCON packet length: {pkt_len}")
        data = await asyncio.wait_for(self._reader.readexactly(pkt_len), timeout=self.timeout)
        req_id, pkt_type = struct.unpack("<ii", data[:8])
        payload = data[8:-2].decode("utf-8", errors="replace")
        return req_id, pkt_type, payload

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
        """Execute a single Minecraft console command with 1 automatic retry."""
        async with self._lock:
            last_err: Exception | None = None
            for attempt in range(2):
                try:
                    if self._writer is None or self._writer.is_closing():
                        await self._connect()
                    req_id = self._next_id()
                    await self._send_packet(req_id, PACKET_EXEC, cmd)
                    resp_id, _ptype, payload = await self._read_packet()
                    if resp_id != req_id:
                        raise RconError(f"Mismatched RCON response id ({resp_id} != {req_id})")
                    return payload
                except Exception as exc:  # noqa: BLE001
                    last_err = exc
                    await self.close()
                    if attempt == 0:
                        await asyncio.sleep(0.5)
            raise RconError(f"RCON command failed after retry ({cmd[:60]}): {last_err}")

    async def tellraw(self, target: str, components: list[dict[str, Any]] | dict[str, Any]) -> None:
        """Send structured JSON chat via /tellraw safely."""
        payload = json.dumps(components, ensure_ascii=False)
        await self.command(f"tellraw {target} {payload}")

    async def npc_say(
        self,
        target: str,
        npc_name: str,
        title: str,
        color: str,
        message: str,
        icon: str = "✦",
    ) -> None:
        """Broadcast a styled, immersive Fantasy NPC line to target (`@a` or player name)."""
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
            {"text": "] ", "color": "dark_gray"},
            {"text": clean_msg, "color": "white"},
        ]
        await self.tellraw(target, components)

    async def system_notice(self, target: str, text: str, color: str = "gray") -> None:
        await self.tellraw(
            target,
            [
                {"text": "[Valoria] ", "color": "gold", "bold": True},
                {"text": text, "color": color, "italic": True},
            ],
        )
