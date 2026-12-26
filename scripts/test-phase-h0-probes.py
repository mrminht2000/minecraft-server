#!/usr/bin/env python3
"""Isolated H0.1 empirical probes (T1-T4) against MC 26.4.1 via RCON."""

from __future__ import annotations

import argparse
import json
import re
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

from non_production import parse_args

POS_RE = re.compile(r"\[\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?\s*\]")
GAMETIME_RE = re.compile(r"time is (\d+)")
MSPT_RE = re.compile(r"Average time per tick:\s*([0-9.]+)ms")
SCORE_RE = re.compile(r"has\s+(-?\d+)")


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


def wait_ticks(rcon: Rcon, delta: int, timeout: float = 60.0) -> int:
    t0 = get_gametime(rcon)
    deadline = time.time() + timeout
    while time.time() < deadline:
        cur = get_gametime(rcon)
        if cur - t0 >= delta:
            return cur - t0
        time.sleep(0.25)
    return get_gametime(rcon) - t0


def spawn_bot(rcon: Rcon, name: str, x: float, y: float, z: float) -> None:
    rcon.cmd(f"player {name} kill")
    time.sleep(0.15)
    rcon.cmd(f"player {name} spawn at {x:.1f} {y:.1f} {z:.1f} facing 0 0 in minecraft:overworld in survival")
    deadline = time.time() + 6.0
    while time.time() < deadline:
        if get_pos(rcon, name) is not None:
            return
        time.sleep(0.1)
    raise RuntimeError(f"Bot {name} failed to join")


def docker_mem(container: str) -> str:
    if not container:
        return "n/a"
    try:
        out = subprocess.check_output(
            ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container],
            text=True,
            timeout=10,
        ).strip()
        return out
    except Exception as exc:  # noqa: BLE001
        return f"err:{exc}"


def query_mspt(rcon: Rcon) -> float | None:
    resp = rcon.cmd("tick query") or ""
    m = MSPT_RE.search(resp)
    return float(m.group(1)) if m else None


def run_probes(rcon: Rcon, container: str) -> dict:
    out: dict = {}
    rcon.cmd("gamerule spawn_mobs false")
    rcon.cmd("gamerule advance_weather false")
    rcon.cmd("weather clear")
    rcon.cmd("time set 6000")
    rcon.cmd("difficulty normal")
    rcon.cmd("tick rate 60")

    try:
        # ------------------------------------------------------------------
        # T1: Crop growth inside forceloaded chunk with ZERO players online
        # ------------------------------------------------------------------
        rcon.cmd("forceload add 2000 2000")
        rcon.cmd("fill 1998 62 1998 2002 62 2002 minecraft:dirt")
        rcon.cmd("setblock 2000 62 2000 minecraft:water")
        rcon.cmd("setblock 2001 62 2000 minecraft:farmland[moisture=7]")
        rcon.cmd("setblock 2001 63 2000 minecraft:wheat[age=0]")
        rcon.cmd("setblock 2001 65 2000 minecraft:glowstone")
        rcon.cmd("gamerule random_tick_speed 300")
        players_online = rcon.cmd("list")
        elapsed_t1 = wait_ticks(rcon, 200)
        still_age0 = "Test passed" in (rcon.cmd("execute if block 2001 63 2000 minecraft:wheat[age=0]") or "")
        grown_age = None
        for age in range(1, 8):
            if "Test passed" in (rcon.cmd(f"execute if block 2001 63 2000 minecraft:wheat[age={age}]") or ""):
                grown_age = age
                break
        rcon.cmd("gamerule random_tick_speed 3")
        rcon.cmd("forceload remove 2000 2000")
        out["T1_forceload_crop_growth_no_players"] = {
            "online_list": players_online,
            "ticks_elapsed": elapsed_t1,
            "still_age_0": still_age0,
            "observed_age": 0 if still_age0 else grown_age,
            "grew_without_players": (not still_age0 and grown_age is not None),
        }

        # ------------------------------------------------------------------
        # T2: Creeper targeting vs plain survival fake player vs god-invulnerable fake player
        # ------------------------------------------------------------------
        rcon.cmd("forceload add -16 -16 16 16")
        rcon.cmd("fill -12 62 -12 12 62 12 minecraft:stone")
        rcon.cmd("fill -12 63 -12 12 68 12 minecraft:air")

        # Control: plain survival fake player
        spawn_bot(rcon, "ProbePlain", 0.5, 63.0, 0.5)
        rcon.cmd("kill @e[type=minecraft:creeper]")
        rcon.cmd("summon minecraft:creeper 3.5 63.0 0.5 {Tags:[\"t2_plain\"],NoAI:0b}")
        wait_ticks(rcon, 120)
        plain_creeper_alive = "Test passed" in (rcon.cmd("execute if entity @e[tag=t2_plain]") or "")
        plain_hole = "Test failed" in (rcon.cmd("execute if block 1 62 0 minecraft:stone") or "")
        plain_hp = rcon.cmd("data get entity ProbePlain Health")
        rcon.cmd("kill @e[type=minecraft:creeper]")
        rcon.cmd("player ProbePlain kill")

        # Test: God-style invulnerable fake player (both setInvulnerable + abilities.invulnerable)
        rcon.cmd("fill -12 62 -12 12 62 12 minecraft:stone")
        rcon.cmd("fill -12 63 -12 12 68 12 minecraft:air")
        spawn_bot(rcon, "ProbeInv", 0.5, 63.0, 0.5)
        rcon.cmd("humanai god ProbeInv ProbeInv")
        inv_ab = rcon.cmd("data get entity ProbeInv abilities.invulnerable")
        inv_ent = rcon.cmd("data get entity ProbeInv Invulnerable")
        rcon.cmd("summon minecraft:creeper 3.5 63.0 0.5 {Tags:[\"t2_inv\"],NoAI:0b}")
        wait_ticks(rcon, 120)
        inv_creeper_alive = "Test passed" in (rcon.cmd("execute if entity @e[tag=t2_inv]") or "")
        inv_hole = "Test failed" in (rcon.cmd("execute if block 1 62 0 minecraft:stone") or "")
        inv_pos = rcon.cmd("data get entity @e[tag=t2_inv,limit=1] Pos")
        rcon.cmd("kill @e[type=minecraft:creeper]")
        rcon.cmd("humanai ungod ProbeInv")
        rcon.cmd("player ProbeInv kill")
        rcon.cmd("forceload remove -16 -16 16 16")
        out["T2_creeper_targeting"] = {
            "plain_control": {"creeper_alive_after_6s": plain_creeper_alive, "floor_damaged": plain_hole, "hp": plain_hp},
            "invulnerable_both": {
                "abilities_invulnerable": inv_ab,
                "entity_invulnerable": inv_ent,
                "creeper_alive_after_6s": inv_creeper_alive,
                "floor_damaged": inv_hole,
                "creeper_pos_after_6s": inv_pos,
            },
        }

        # ------------------------------------------------------------------
        # T3: Stats.TIME_SINCE_REST increments on a lone awake Carpet fake player
        # ------------------------------------------------------------------
        rcon.cmd("scoreboard objectives add h0_tsr minecraft.custom:minecraft.time_since_rest")
        spawn_bot(rcon, "ProbeAwake", 0.5, 63.0, 0.5)
        s0_raw = rcon.cmd("scoreboard players get ProbeAwake h0_tsr")
        elapsed_t3 = wait_ticks(rcon, 120)
        s1_raw = rcon.cmd("scoreboard players get ProbeAwake h0_tsr")
        rcon.cmd("player ProbeAwake kill")
        m0 = SCORE_RE.search(s0_raw or "")
        m1 = SCORE_RE.search(s1_raw or "")
        v0 = int(m0.group(1)) if m0 else 0
        v1 = int(m1.group(1)) if m1 else 0
        out["T3_time_since_rest_increments"] = {
            "ticks_elapsed": elapsed_t3,
            "before": v0,
            "after": v1,
            "raw_before": s0_raw,
            "raw_after": s1_raw,
            "increments": v1 > v0,
        }

        # ------------------------------------------------------------------
        # T4: MSPT & RAM with 0, 3, and 6 Carpet fake players spaced 300m apart
        # ------------------------------------------------------------------
        rcon.cmd("tick rate 20")
        t4_samples = []
        for count in (0, 3, 6):
            for i in range(count):
                name = f"ProbeW{i}"
                if get_pos(rcon, name) is None:
                    spawn_bot(rcon, name, float(i * 300), 63.0, 0.5)
            time.sleep(4.0)
            t4_samples.append({
                "fake_players": count,
                "mspt": query_mspt(rcon),
                "mem_usage": docker_mem(container),
            })
        for i in range(6):
            rcon.cmd(f"player ProbeW{i} kill")
        out["T4_fake_player_footprint"] = t4_samples
    finally:
        rcon.cmd("tick rate 20")
        rcon.cmd("gamerule random_tick_speed 3")
        rcon.cmd("forceload remove all")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--password-file", required=True)
    ap.add_argument("--container", default="")
    args = parse_args(ap)

    pw = Path(args.password_file).read_text(encoding="utf-8").strip()
    rcon = Rcon(args.host, args.port, pw)
    rcon.connect()
    try:
        res = run_probes(rcon, args.container)
    finally:
        rcon.close()
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
