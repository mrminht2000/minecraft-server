#!/usr/bin/env python3
"""Isolated live smoke & safety harness for Phase HT jar on MC 26.4.1 via RCON.

Checks what can be tested headlessly WITHOUT a real Minecraft client:
- HT-SMOKE: jar loads cleanly, /humanai notechat, /humanai policy squadId, /humanai snapshot 1 work with 0 exceptions.
- HT-FAKE-GUARD: hostile NPC facing a Carpet EntityPlayerMPFake emits 0 COMBAT_CUE and 0 COMBAT_SNAPSHOT
  (real-player-only gate in HumanAiController.tickCombatBarksAndSnapshot & HumanAiManager.isPlayerAfkForBark).
- Note: real-player timing tests for HT-6/HT-7/HT-8/HT-10 are verified in HtCombatBarkPolicyTest (44 assertions)
  and must be confirmed with a real vanilla client alongside HT-11.
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import struct
import sys
import time
from pathlib import Path

from non_production import parse_args

POS_RE = re.compile(r"\[\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?\s*\]")
GAMETIME_RE = re.compile(r"time is (\d+)")
CUE_RE = re.compile(r"\[MC1-HUMAN-AI\]\s+COMBAT_CUE\s+(\S+)\s+(\S+)\s+([A-Z_]+)")
SNAP_RE = re.compile(r"\[MC1-HUMAN-AI\]\s+COMBAT_SNAPSHOT\s+(\{.*\})")


class Rcon:
    def __init__(self, host: str, port: int, password: str, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self.sock: socket.socket | None = None
        self.req_id = 1

    def connect(self) -> None:
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self._send(3, self.password)

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def _send(self, ptype: int, payload: str) -> str:
        assert self.sock is not None
        rid = self.req_id
        self.req_id += 1
        body = payload.encode("utf-8") + b"\x00\x00"
        pkt = struct.pack("<ii", rid, ptype) + body
        self.sock.sendall(struct.pack("<i", len(pkt)) + pkt)
        length = struct.unpack("<i", self._recv_exact(4))[0]
        data = self._recv_exact(length)
        resp_id, _ = struct.unpack("<ii", data[:8])
        if resp_id == -1:
            raise RuntimeError("RCON authentication failed")
        return data[8:-2].decode("utf-8", errors="replace")

    def _recv_exact(self, n: int) -> bytes:
        assert self.sock is not None
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise RuntimeError("RCON connection closed")
            buf.extend(chunk)
        return bytes(buf)

    def cmd(self, command: str) -> str:
        try:
            return self._send(2, command)
        except Exception:
            self.close()
            self.connect()
            return self._send(2, command)


def get_pos(rcon: Rcon, name: str) -> tuple[float, float, float] | None:
    m = POS_RE.search(rcon.cmd(f"data get entity {name} Pos") or "")
    return (float(m.group(1)), float(m.group(2)), float(m.group(3))) if m else None


def get_gametime(rcon: Rcon) -> int:
    m = GAMETIME_RE.search(rcon.cmd("time query gametime") or "")
    return int(m.group(1)) if m else 0


def read_log_tail(log_path: Path, offset: int) -> tuple[str, int]:
    if not log_path.exists():
        return "", offset
    with log_path.open("r", encoding="utf-8", errors="replace") as f:
        f.seek(offset)
        data = f.read()
        return data, f.tell()


def log_size(log_path: Path) -> int:
    return log_path.stat().st_size if log_path.exists() else 0


def spawn_bot(rcon: Rcon, name: str, x: float, y: float, z: float) -> None:
    rcon.cmd(f"humanai detach {name}")
    rcon.cmd(f"effect clear {name}")
    rcon.cmd(f"clear {name}")
    rcon.cmd(f"player {name} kill")
    time.sleep(0.15)
    rcon.cmd(f"player {name} spawn at {x:.1f} {y:.1f} {z:.1f} facing 0 0 in minecraft:overworld in survival")
    deadline = time.time() + 6.0
    while time.time() < deadline:
        if get_pos(rcon, name) is not None:
            rcon.cmd(f"effect clear {name}")
            rcon.cmd(f"effect give {name} minecraft:saturation 600 10 true")
            rcon.cmd(f"effect give {name} minecraft:resistance 600 3 true")
            return
        time.sleep(0.1)
    raise RuntimeError(f"Bot {name} failed to join")


def kill_bot(rcon: Rcon, name: str) -> None:
    rcon.cmd(f"humanai detach {name}")
    rcon.cmd(f"player {name} kill")


def run_all(rcon: Rcon, log_path: Path) -> list[dict]:
    results: list[dict] = []
    full_log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    init_ok = "MC1 Human AI" in full_log and "initialized" in full_log

    rcon.cmd("gamerule spawn_mobs false")
    rcon.cmd("gamerule advance_weather false")
    rcon.cmd("weather clear")
    rcon.cmd("time set 6000")
    rcon.cmd("forceload add -32 -32 48 48")
    rcon.cmd("fill -24 62 -24 40 62 24 minecraft:stone")
    rcon.cmd("fill -24 63 -24 40 72 24 minecraft:air")
    rcon.cmd("tick rate 60")
    try:
        off = log_size(log_path)
        spawn_bot(rcon, "HtTarget", 0.5, 63.0, 0.5)
        spawn_bot(rcon, "HtBot1", 22.5, 63.0, 0.5)
        spawn_bot(rcon, "HtBot2", 22.5, 63.0, 2.5)
        att1 = rcon.cmd("humanai attach HtBot1 knight hostile")
        pol1 = rcon.cmd("humanai policy HtBot1 0.35 0.30 20 false false false 1 sqht")
        st1 = rcon.cmd("humanai stance HtBot1 hostile HtTarget")
        att2 = rcon.cmd("humanai attach HtBot2 knight hostile")
        pol2 = rcon.cmd("humanai policy HtBot2 0.35 0.30 20 false false false 1 sqht")
        st2 = rcon.cmd("humanai stance HtBot2 hostile HtTarget")
        note_r = rcon.cmd("humanai notechat HtTarget")
        snap_r = rcon.cmd("humanai snapshot 1")
        status_r = rcon.cmd("humanai status HtBot1")

        cmd_ok = (
            init_ok
            and "OK" in note_r
            and snap_r.startswith("SNAPSHOT ")
            and "sqht" in status_r
            and all("ERR" not in (r or "") and "Incorrect" not in (r or "") for r in (att1, pol1, st1, att2, pol2, st2))
        )
        results.append({
            "id": "HT-LIVE-SMOKE",
            "status": "PASS" if cmd_ok else "FAIL",
            "detail": f"init={init_ok} notechat={note_r!r} snap_prefix={snap_r[:40]!r} status={status_r!r}",
        })

        # Keep bots fighting/separated for 240 game ticks (~12s) -> fake-player target must yield 0 cues & 0 snapshots
        t0 = get_gametime(rcon)
        while get_gametime(rcon) - t0 < 240:
            rcon.cmd("tp HtTarget 0.5 63.0 0.5")
            rcon.cmd("tp HtBot1 22.5 63.0 0.5")
            rcon.cmd("tp HtBot2 22.5 63.0 2.5")
            time.sleep(0.15)
        tail, _ = read_log_tail(log_path, off)
        cues = CUE_RE.findall(tail)
        snaps = SNAP_RE.findall(tail)
        errs = [
            ln for ln in tail.splitlines()
            if ("Exception" in ln or "ERROR" in ln)
            and "Couldn't find any profile with name" not in ln
            and "com.mojang.authlib" not in ln
        ]
        guard_ok = len(cues) == 0 and len(snaps) == 0 and len(errs) == 0
        results.append({
            "id": "HT-FAKE-GUARD",
            "status": "PASS" if guard_ok else "FAIL",
            "detail": f"cues={cues} snaps={len(snaps)} errors={errs[:3]} ticks_elapsed={get_gametime(rcon) - t0}",
        })
    finally:
        rcon.cmd("tick rate 20")
        rcon.cmd("forceload remove all")
        for b in ("HtBot1", "HtBot2", "HtTarget"):
            kill_bot(rcon, b)
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--password-file", required=True)
    ap.add_argument("--log", required=True)
    args = parse_args(ap)

    pw = Path(args.password_file).read_text(encoding="utf-8").strip()
    rcon = Rcon(args.host, args.port, pw)
    rcon.connect()
    try:
        res = run_all(rcon, Path(args.log))
    finally:
        rcon.close()

    print(json.dumps(res, indent=2))
    return 1 if any(r["status"] != "PASS" for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
