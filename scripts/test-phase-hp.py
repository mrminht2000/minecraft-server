#!/usr/bin/env python3
"""Isolated live acceptance harness for Phase HP (HP-1 .. HP-16) against MC 26.4.1 via RCON.

Runs only against an isolated server on 127.0.0.1 with --confirm-non-production.
Exits non-zero when any criterion fails.

Usage (common: --host 127.0.0.1 --port 25596 --password-file /path/pw --log /path/latest.log --confirm-non-production):
  python3 scripts/test-phase-hp.py <common> --mode baseline
  python3 scripts/test-phase-hp.py <common> --mode full
  python3 scripts/test-phase-hp.py <common> --mode compare --container <isolated container>
      --before-jar old.jar --after-jar new.jar --installed-jar /path/mods/mc1-human-ai-1.0.0.jar
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

POS_RE = re.compile(r"\[\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?,\s*(-?\d+(?:\.\d+)?)d?\s*\]")
HP_RE = re.compile(r"([0-9]+(?:\.\d+)?)f")
TP_LOG_RE = re.compile(
    r"\[MC1-HUMAN-AI\]\s+TELEPORT\s+(\S+)\s+move=(\S+)\s+combat=(true|false)\s+cd_ticks=(\d+)\s+dist=([0-9.]+)(?:\s+tick=(\d+))?"
)
GAMETIME_RE = re.compile(r"time is (\d+)")
DISENGAGE_RE = re.compile(r"\[MC1-HUMAN-AI\]\s+(DISENGAGE(?:_NEUTRAL)?)\s+(\S+)\s+FROM\s+(\S+)(?:\s+REASON\s+(\S+))?")
TICK_RE = re.compile(r"\[Server thread/INFO\]:")
MSPT_RE = re.compile(r"Average time per tick:\s*([0-9.]+)ms")
MAX_WIN_RATE_SHIFT_PCT = 10.0  # HP-11: a larger shift must be reported to the reviewer before merging
PRODUCTION_CONTAINER = "minecraft-server-k9wwdh"


def refuse_reason(host: str, container: str, confirmed: bool) -> str | None:
    """Return why this run must not start, or None for a confirmed, local, isolated server."""
    if not confirmed:
        return "pass --confirm-non-production"
    if host != "127.0.0.1":
        return "only an isolated server on 127.0.0.1 is allowed"
    if PRODUCTION_CONTAINER in container or container == "mc-1":
        return "target container appears to be production"
    return None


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
        raw_len = self._recv_exact(4)
        length = struct.unpack("<i", raw_len)[0]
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
    resp = rcon.cmd(f"data get entity {name} Pos")
    m = POS_RE.search(resp or "")
    if not m:
        return None
    return (float(m.group(1)), float(m.group(2)), float(m.group(3)))


def ensure_loaded(rcon: Rcon, x1: int, z1: int, x2: int, z2: int) -> None:
    rcon.cmd(f"forceload add {x1} {z1} {x2} {z2}")


def clear_loaded(rcon: Rcon) -> None:
    rcon.cmd("forceload remove all")


def get_hp(rcon: Rcon, name: str) -> float | None:
    resp = rcon.cmd(f"data get entity {name} Health")
    m = HP_RE.search(resp or "")
    return float(m.group(1)) if m else None


def get_gametime(rcon: Rcon) -> int | None:
    resp = rcon.cmd("time query gametime")
    m = GAMETIME_RE.search(resp or "")
    return int(m.group(1)) if m else None


def get_hurttime(rcon: Rcon, name: str) -> int:
    resp = rcon.cmd(f"data get entity {name} HurtTime")
    m = re.search(r"(\d+)s", resp or "")
    return int(m.group(1)) if m else 0


def player_place_cobble(
    rcon: Rcon,
    player: str,
    stand: tuple[float, float, float],
    look: tuple[float, float, float],
    target: tuple[int, int, int],
) -> bool:
    tx, ty, tz = target
    for _ in range(5):
        chk = rcon.cmd(f"execute if block {tx} {ty} {tz} minecraft:cobblestone")
        if "Test passed" in (chk or ""):
            return True
        rcon.cmd(f"item replace entity {player} weapon.mainhand with minecraft:cobblestone 64")
        rcon.cmd(f"tp {player} {stand[0]:.2f} {stand[1]:.2f} {stand[2]:.2f}")
        rcon.cmd(f"player {player} look at {look[0]:.2f} {look[1]:.2f} {look[2]:.2f}")
        time.sleep(0.12)
        rcon.cmd(f"player {player} use once")
        time.sleep(0.18)
    chk = rcon.cmd(f"execute if block {tx} {ty} {tz} minecraft:cobblestone")
    return "Test passed" in (chk or "")


def read_log_tail(log_path: Path, offset: int) -> tuple[str, int]:
    if not log_path.exists():
        return "", offset
    with log_path.open("r", encoding="utf-8", errors="replace") as f:
        f.seek(offset)
        data = f.read()
        return data, f.tell()


def log_size(log_path: Path) -> int:
    return log_path.stat().st_size if log_path.exists() else 0


def cmd_ok(rcon: Rcon, command: str) -> str:
    resp = rcon.cmd(command) or ""
    if any(tok in resp for tok in ("Incorrect", "Unknown", "ERR ", "ERR\n", "Could not")):
        raise RuntimeError(f"RCON command failed: {command!r} => {resp!r}")
    return resp


def spawn_bot(rcon: Rcon, name: str, x: float, y: float, z: float, mode: str = "survival") -> None:
    rcon.cmd(f"humanai detach {name}")
    rcon.cmd(f"humanai unmerchant {name}")
    rcon.cmd(f"humanai ungod {name}")
    rcon.cmd(f"effect clear {name}")
    rcon.cmd(f"player {name} kill")
    time.sleep(0.15)
    rcon.cmd(f"player {name} spawn at {x:.1f} {y:.1f} {z:.1f} facing 0 0 in minecraft:overworld in {mode}")
    deadline = time.time() + 6.0
    while time.time() < deadline:
        if get_pos(rcon, name) is not None:
            rcon.cmd(f"effect clear {name}")
            rcon.cmd(f"effect give {name} minecraft:instant_health 1 6 true")
            return
        time.sleep(0.1)
    raise RuntimeError(f"Fake player {name!r} failed to join within 6.0s")


def kill_bot(rcon: Rcon, name: str) -> None:
    rcon.cmd(f"humanai detach {name}")
    rcon.cmd(f"humanai unmerchant {name}")
    rcon.cmd(f"humanai ungod {name}")
    rcon.cmd(f"effect clear {name}")
    rcon.cmd(f"player {name} kill")
    time.sleep(0.15)


def equip_tier(rcon: Rcon, name: str, tier: int, is_archer: bool = False) -> None:
    if tier == 1:
        armor = ("leather", "leather", "leather", "leather")
        weapon = "minecraft:stone_sword"
    elif tier == 2:
        armor = ("chainmail", "iron", "chainmail", "iron")
        weapon = "minecraft:iron_sword"
    elif tier == 3:
        armor = ("iron", "iron", "iron", "iron")
        weapon = "minecraft:iron_sword"
    else:
        armor = ("diamond", "diamond", "iron", "diamond")
        weapon = "minecraft:diamond_sword"
    rcon.cmd(f"clear {name}")
    rcon.cmd(f"item replace entity {name} armor.head with minecraft:{armor[0]}_helmet")
    rcon.cmd(f"item replace entity {name} armor.chest with minecraft:{armor[1]}_chestplate")
    rcon.cmd(f"item replace entity {name} armor.legs with minecraft:{armor[2]}_leggings")
    rcon.cmd(f"item replace entity {name} armor.feet with minecraft:{armor[3]}_boots")
    # Use hotbar.0 (NOT weapon.mainhand) so hotbar.1 bow / hotbar.2 gapple never overwrite the sword!
    rcon.cmd(f"item replace entity {name} hotbar.0 with {weapon}")
    rcon.cmd(f"item replace entity {name} weapon.offhand with minecraft:shield")
    rcon.cmd(f"item replace entity {name} hotbar.2 with minecraft:golden_apple 1")
    if is_archer:
        rcon.cmd(f"item replace entity {name} hotbar.1 with minecraft:bow")
        rcon.cmd(f"item replace entity {name} inventory.0 with minecraft:arrow 64")
    elif tier >= 2:
        rcon.cmd(f"item replace entity {name} hotbar.1 with minecraft:bow")
        rcon.cmd(f"item replace entity {name} inventory.0 with minecraft:arrow 16")
    rcon.cmd(f"effect give {name} minecraft:instant_health 1 6 true")


def run_hp11_duels(
    rcon: Rcon,
    log_path: Path,
    duels_per_tier: int = 30,
    duel_windows: list[tuple[int, int, str, str]] | None = None,
) -> dict[str, dict[str, float]]:
    """Run controlled bot-vs-bot duels per Tier (T1..T4) with identical gear."""
    tiers = [
        ("T1", "Garrett", "rogue", 1, False),
        ("T2", "Riven", "swordsman", 2, False),
        ("T3", "Vexia", "archer", 3, True),
        ("T4", "Kaelen", "knight", 4, False),
    ]
    rcon.cmd("tick rate 150")
    ensure_loaded(rcon, 396, 396, 444, 444)
    rcon.cmd("fill 400 63 400 440 63 440 minecraft:stone")
    rcon.cmd("fill 400 64 400 440 76 440 minecraft:air")
    # Enclosed perimeter wall so knockback/kiting never causes ring-out fall deaths
    rcon.cmd("fill 400 64 400 440 68 400 minecraft:stone")
    rcon.cmd("fill 400 64 440 440 68 440 minecraft:stone")
    rcon.cmd("fill 400 64 400 400 68 440 minecraft:stone")
    rcon.cmd("fill 440 64 400 440 68 440 minecraft:stone")
    chk_floor = rcon.cmd("execute if block 412 63 420 minecraft:stone")
    if "Test passed" not in (chk_floor or ""):
        raise RuntimeError(f"HP-11 arena floor missing: {chk_floor!r}")
    rcon.cmd("kill @e[type=!player]")
    results: dict[str, dict[str, float]] = {}

    for label, bot_a, style_a, tier, is_archer in tiers:
        a_wins = 0
        b_wins = 0
        draws = 0
        bot_b = "TestOpp"
        for i in range(duels_per_tier):
            off_d = log_size(log_path)
            ax, bx = (412.5, 426.5) if (i % 2 == 0) else (426.5, 412.5)
            spawn_bot(rcon, bot_a, ax, 64.0, 420.5)
            spawn_bot(rcon, bot_b, bx, 64.0, 420.5)
            equip_tier(rcon, bot_a, tier, is_archer=is_archer)
            equip_tier(rcon, bot_b, tier, is_archer=False)
            cmd_ok(rcon, f"humanai attach {bot_a} {style_a} warning {ax} 64.0 420.5")
            cmd_ok(rcon, f"humanai attach {bot_b} swordsman warning {bx} 64.0 420.5")
            if i == 0 and bot_a == "Riven":
                eff = rcon.cmd("data get entity Riven active_effects") or ""
                if "regeneration" in eff.lower():
                    raise RuntimeError(f"Riven carried over regeneration into HP-11: {eff!r}")
            rcon.cmd(f"humanai duel {bot_a} {bot_b}")
            deadline = time.time() + 14.0
            winner = None
            while time.time() < deadline:
                ha = get_hp(rcon, bot_a)
                hb = get_hp(rcon, bot_b)
                if ha is None or ha <= 0.0:
                    winner = "B"
                    break
                if hb is None or hb <= 0.0:
                    winner = "A"
                    break
                time.sleep(0.25)
            if winner == "A":
                a_wins += 1
            elif winner == "B":
                b_wins += 1
            else:
                draws += 1
            kill_bot(rcon, bot_a)
            kill_bot(rcon, bot_b)
            if duel_windows is not None:
                duel_tail, _ = read_log_tail(log_path, off_d)
                duel_windows.append((f"{label}#{i}", duel_tail))
        decided = max(1, a_wins + b_wins)
        results[label] = {
            "a_wins": a_wins,
            "b_wins": b_wins,
            "draws": draws,
            "npc_win_rate_pct": round(100.0 * a_wins / decided, 1),
        }
        print(f"[HP-11] {label} ({bot_a}): npc_wins={a_wins} opp_wins={b_wins} draws={draws} npc_wr={results[label]['npc_win_rate_pct']}%", flush=True)
    rcon.cmd("tick rate 20")
    clear_loaded(rcon)
    return results


def compare_win_rates(before: dict[str, dict], after: dict[str, dict]) -> dict:
    """HP-11: NPC win rate per Tier before and after; fails on a shift above 10 points or a Tier without a result."""
    tiers = {}
    for label in sorted(set(before) | set(after)):
        b, a = before.get(label, {}), after.get(label, {})
        decided = all(r.get("a_wins", 0) + r.get("b_wins", 0) > 0 for r in (b, a))
        delta = round(a["npc_win_rate_pct"] - b["npc_win_rate_pct"], 1) if decided else None
        tiers[label] = {
            "before_pct": b.get("npc_win_rate_pct"),
            "after_pct": a.get("npc_win_rate_pct"),
            "delta_points": delta,
            "pass": delta is not None and abs(delta) <= MAX_WIN_RATE_SHIFT_PCT,
        }
    return {"tiers": tiers, "pass": bool(tiers) and all(t["pass"] for t in tiers.values())}


def sample_mspt(rcon: Rcon, samples: int = 5) -> float | None:
    """Mean of several `tick query` averages; each one covers the last 100 ticks (5 s at 20 TPS)."""
    vals = []
    for _ in range(samples):
        time.sleep(5.0)
        m = MSPT_RE.search(rcon.cmd("tick query") or "")
        if m:
            vals.append(float(m.group(1)))
    return round(sum(vals) / len(vals), 2) if len(vals) == samples else None


def test_mspt_unreachable_target(rcon: Rcon, mspt_limit: float) -> dict:
    """A6: 4 hostile NPCs whose target stands in a sealed obsidian house (no path exists)."""
    rcon.cmd("tick rate 20")
    ensure_loaded(rcon, 496, 496, 544, 544)
    rcon.cmd("fill 500 63 500 540 63 540 minecraft:stone")
    rcon.cmd("fill 500 64 500 540 74 540 minecraft:air")
    rcon.cmd("fill 518 63 518 522 67 522 minecraft:obsidian hollow")
    spawn_bot(rcon, "SealedOpp", 520.5, 64.0, 520.5)
    npcs = [("Garrett", 508.5, 508.5), ("Riven", 532.5, 508.5), ("Vexia", 508.5, 532.5), ("Kaelen", 532.5, 532.5)]
    for name, x, z in npcs:
        spawn_bot(rcon, name, x, 64.0, z)
        equip_tier(rcon, name, 2)
    idle = sample_mspt(rcon)
    for name, _, _ in npcs:
        cmd_ok(rcon, f"humanai attach {name} swordsman hostile")
        cmd_ok(rcon, f"humanai testtarget {name} SealedOpp")
    loaded = sample_mspt(rcon)
    # Non-vacuous: all four must still be fighting a living target that is still sealed in
    still_hostile = sum("HOSTILE" in (rcon.cmd(f"humanai status {name}") or "") for name, _, _ in npcs)
    opp = get_pos(rcon, "SealedOpp")
    sealed = opp is not None and abs(opp[0] - 520.5) < 1.6 and abs(opp[2] - 520.5) < 1.6
    for name in [n for n, _, _ in npcs] + ["SealedOpp"]:
        kill_bot(rcon, name)
    clear_loaded(rcon)
    return {
        "mspt_idle": idle,
        "mspt_4_hostile": loaded,
        "mspt_limit": mspt_limit,
        "still_hostile": still_hostile,
        "target_still_sealed": sealed,
        "pass": idle is not None and loaded is not None and loaded <= mspt_limit and still_hostile == 4 and sealed,
    }


def compare_input_error(before: Path, after: Path, installed: Path) -> str | None:
    """Check the three jar paths of --mode compare before anything on the server is touched."""
    for jar in (before, after, installed):
        if jar.suffix != ".jar" or not jar.is_file():
            return f"not a jar file: {jar}"
    if (Path(__file__).resolve().parent.parent / "mods-custom") in installed.resolve().parents:
        return "--installed-jar must be the isolated server's own mods folder, not mods-custom of this repository"
    if installed.resolve() in (before.resolve(), after.resolve()):
        return "--installed-jar is overwritten during the run, pass copies as --before-jar and --after-jar"
    if hashlib.sha256(before.read_bytes()).digest() == hashlib.sha256(after.read_bytes()).digest():
        return "--before-jar and --after-jar are the same build"
    return None


def restart_with_jar(rcon: Rcon, container: str, jar: Path, installed: Path) -> None:
    rcon.close()
    shutil.copyfile(jar, installed)
    subprocess.run(["docker", "restart", container], check=True)
    deadline = time.time() + 200.0
    while True:
        try:
            if "players online" in rcon.cmd("list"):
                break
        except (OSError, RuntimeError):
            rcon.close()
        if time.time() > deadline:
            raise RuntimeError("Server did not become RCON ready within 200s")
        time.sleep(2.0)
    prepare_world(rcon)


def run_compare(rcon: Rcon, log_path: Path, args: argparse.Namespace) -> dict[str, dict]:
    """HP-11 and the A6 MSPT load on both builds; the original jar is always put back."""
    installed = Path(args.installed_jar)
    original = installed.with_name(installed.name + ".hp11-original")
    shutil.copyfile(installed, original)
    duels: dict[str, dict] = {}
    mspt: dict[str, dict] = {}
    try:
        for label, jar in (("before", args.before_jar), ("after", args.after_jar)):
            restart_with_jar(rcon, args.container, Path(jar), installed)
            duels[label] = run_hp11_duels(rcon, log_path, args.duels_per_tier)
            try:
                mspt[label] = test_mspt_unreachable_target(rcon, args.mspt_limit)
            except RuntimeError as exc:  # an older build may not know every command
                mspt[label] = {"pass": False, "error": str(exc)}
    finally:
        restart_with_jar(rcon, args.container, original, installed)
        original.unlink()
    return {
        "HP-11": {**compare_win_rates(duels["before"], duels["after"]), "before": duels["before"], "after": duels["after"]},
        "MSPT-4-HOSTILE": {"before": mspt["before"], "after": mspt["after"], "pass": mspt["after"]["pass"]},
    }


def build_tank(rcon: Rcon, ox: int, oz: int, roof_block: str | None = None, bell: bool = False, player_plank: bool = False) -> None:
    ensure_loaded(rcon, ox - 8, oz - 8, ox + 8, oz + 8)
    rcon.cmd(f"fill {ox-3} 50 {oz-3} {ox+3} 70 {oz+3} minecraft:air")
    rcon.cmd(f"fill {ox-3} 50 {oz-3} {ox+3} 51 {oz+3} minecraft:stone")
    rcon.cmd(f"fill {ox-3} 52 {oz-3} {ox+3} 65 {oz+3} minecraft:stone hollow")
    rcon.cmd(f"fill {ox-2} 52 {oz-2} {ox+2} 63 {oz+2} minecraft:water")
    rcon.cmd(f"fill {ox-2} 64 {oz-2} {ox+2} 65 {oz+2} minecraft:air")
    if roof_block:
        rcon.cmd(f"fill {ox-2} 64 {oz-2} {ox+2} 64 {oz+2} {roof_block}")
        if player_plank:
            rcon.cmd(f"setblock {ox+2} 64 {oz+2} minecraft:oak_planks")
    if bell:
        rcon.cmd(f"setblock {ox} 65 {oz} minecraft:bell")


def test_hp1(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 60")
    escaped = 0
    drowned = 0
    for batch in range(4):
        names = []
        for slot in range(5):
            ox = 0 + slot * 16
            oz = 100
            build_tank(rcon, ox, oz)
            name = f"SwimB{slot}"
            names.append((name, ox, oz))
            spawn_bot(rcon, name, ox + 0.5, 53.0, oz + 0.5)
            cmd_ok(rcon, f"humanai attach {name} swordsman patrol {ox + 0.5} 66.0 {oz + 0.5}")
        deadline = time.time() + 10.0
        done: set[str] = set()
        while time.time() < deadline and len(done) < len(names):
            for name, _, _ in names:
                if name in done:
                    continue
                pos = get_pos(rcon, name)
                if pos is None:
                    drowned += 1
                    done.add(name)
                elif pos[1] >= 62.5:
                    escaped += 1
                    done.add(name)
            time.sleep(0.25)
        for name, _, _ in names:
            kill_bot(rcon, name)
    rcon.cmd("tick rate 20")
    return {"escaped": escaped, "drowned": drowned, "total": 20, "pass": escaped == 20 and drowned == 0}


def test_hp2(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 60")
    escaped = 0
    planks_broken = 0
    for batch in range(4):
        roof = "minecraft:packed_ice" if batch < 2 else "minecraft:stone"
        names = []
        for slot in range(5):
            ox = slot * 16
            oz = 140
            build_tank(rcon, ox, oz, roof_block=roof, player_plank=True)
            name = f"IceB{slot}"
            names.append((name, ox, oz))
            spawn_bot(rcon, name, ox + 0.5, 53.0, oz + 0.5)
            cmd_ok(rcon, f"humanai attach {name} swordsman patrol {ox + 0.5} 66.0 {oz + 0.5}")
        deadline = time.time() + 16.0
        done: set[str] = set()
        while time.time() < deadline and len(done) < len(names):
            for name, ox, oz in names:
                if name in done:
                    continue
                pos = get_pos(rcon, name)
                if pos is None:
                    done.add(name)
                elif pos[1] >= 64.0 or (abs(pos[0] - (ox + 0.5)) > 3.5 or abs(pos[2] - (oz + 0.5)) > 3.5):
                    escaped += 1
                    done.add(name)
            time.sleep(0.3)
        for name, ox, oz in names:
            chk = rcon.cmd(f"execute if block {ox+2} 64 {oz+2} minecraft:oak_planks")
            if "Test passed" not in (chk or ""):
                planks_broken += 1
            kill_bot(rcon, name)
    rcon.cmd("tick rate 20")
    return {"escaped": escaped, "planks_broken": planks_broken, "total": 20, "pass": escaped == 20 and planks_broken == 0}


def test_hp3(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 60")
    escaped = 0
    stone_broken = 0
    for trial in range(3):
        ox, oz = trial * 16, 180
        build_tank(rcon, ox, oz, roof_block="minecraft:stone", bell=True)
        name = f"BellSwim{trial}"
        spawn_bot(rcon, name, ox + 0.5, 53.0, oz + 0.5)
        cmd_ok(rcon, f"humanai attach {name} swordsman patrol {ox + 0.5} 66.0 {oz + 0.5}")
        deadline = time.time() + 14.0
        while time.time() < deadline:
            pos = get_pos(rcon, name)
            if pos and (pos[1] >= 64.2 or math.hypot(pos[0] - (ox + 0.5), pos[2] - (oz + 0.5)) > 3.5):
                escaped += 1
                break
            time.sleep(0.3)
        for rx in range(ox - 2, ox + 3):
            for rz in range(oz - 2, oz + 3):
                chk = rcon.cmd(f"execute if block {rx} 64 {rz} minecraft:stone")
                if "Test passed" not in (chk or ""):
                    stone_broken += 1
        kill_bot(rcon, name)
    rcon.cmd("tick rate 20")
    return {"escaped": escaped, "stone_broken": stone_broken, "total": 3, "pass": escaped == 3 and stone_broken == 0}


def test_hp4_and_hp7(rcon: Rcon, log_path: Path) -> tuple[dict, dict]:
    """HP-4 (10 game-min kite, 0 logout, damages player) and HP-7 (25 game-min continuous fight, 0 idle logout)."""
    ensure_loaded(rcon, 196, 196, 264, 264)
    rcon.cmd("fill 200 63 200 260 63 260 minecraft:grass_block")
    rcon.cmd("fill 200 64 200 260 76 260 minecraft:air")
    # Enclosed perimeter walls so 25-minute combat cannot drift off the floating platform
    rcon.cmd("fill 200 64 200 260 66 200 minecraft:stone")
    rcon.cmd("fill 200 64 260 260 66 260 minecraft:stone")
    rcon.cmd("fill 200 64 200 200 66 260 minecraft:stone")
    rcon.cmd("fill 260 64 200 260 66 260 minecraft:stone")
    off0 = log_size(log_path)
    spawn_bot(rcon, "Riven", 220.5, 64.0, 220.5)
    spawn_bot(rcon, "TestKiter", 232.5, 64.0, 220.5)
    equip_tier(rcon, "Riven", 2, is_archer=False)
    equip_tier(rcon, "TestKiter", 2, is_archer=True)
    rcon.cmd("effect give Riven minecraft:regeneration infinite 2 true")
    rcon.cmd("effect give TestKiter minecraft:health_boost infinite 4 true")
    rcon.cmd("effect give TestKiter minecraft:resistance infinite 1 true")
    rcon.cmd("effect give TestKiter minecraft:regeneration infinite 1 true")
    rcon.cmd("effect give TestKiter minecraft:instant_health 1 6 true")
    cmd_ok(rcon, "humanai attach Riven swordsman hostile")
    cmd_ok(rcon, "humanai testtarget Riven TestKiter")

    # HP-4: 10 game-minutes = 12,000 ticks (at tick rate 200 ≈ 60s wall if server keeps up)
    rcon.cmd("tick rate 200")
    gt4_start = get_gametime(rcon) or 0
    target_ticks_4 = 12000
    kited_dmg = False
    wall_end_4 = time.time() + 180.0
    step = 0
    while time.time() < wall_end_4:
        gt_now = get_gametime(rcon) or gt4_start
        if gt_now - gt4_start >= target_ticks_4:
            break
        step += 1
        ang = step * 0.45
        kx = 225.0 + math.cos(ang) * 11.0
        kz = 225.0 + math.sin(ang) * 11.0
        rcon.cmd(f"tp TestKiter {kx:.1f} 64.0 {kz:.1f}")
        hp_now = get_hp(rcon, "TestKiter")
        if (hp_now is not None and hp_now < 39.0) or get_hurttime(rcon, "TestKiter") > 0:
            kited_dmg = True
            if hp_now is not None and hp_now < 28.0:
                rcon.cmd("effect give TestKiter minecraft:instant_health 1 6 true")
        time.sleep(0.25)
    gt4_end = get_gametime(rcon) or gt4_start
    elapsed_4 = gt4_end - gt4_start
    tail, _ = read_log_tail(log_path, off0)
    disengages_4 = len(DISENGAGE_RE.findall(tail))
    hp4 = {
        "disengages": disengages_4,
        "damaged_kiter": kited_dmg,
        "game_ticks_elapsed": elapsed_4,
        "game_minutes": round(elapsed_4 / 1200.0, 2),
        "still_alive": get_pos(rcon, "Riven") is not None,
        "pass": disengages_4 == 0 and kited_dmg and elapsed_4 >= target_ticks_4 and get_pos(rcon, "Riven") is not None,
    }

    # HP-7: 25 game-minutes = 30,000 ticks continuous fight (at tick rate 200 ≈ 150s wall)
    rcon.cmd("effect give TestKiter minecraft:regeneration infinite 4 true")
    rcon.cmd("effect give TestKiter minecraft:instant_health 1 6 true")
    rcon.cmd("tp TestKiter 222.5 64.0 220.5")
    gt7_start = get_gametime(rcon) or 0
    target_ticks_7 = 30000
    wall_end_7 = time.time() + 300.0
    while time.time() < wall_end_7:
        gt_now = get_gametime(rcon) or gt7_start
        if gt_now - gt7_start >= target_ticks_7:
            break
        # Keep Riven & TestKiter within melee fight range inside walled arena [205..255]
        rp = get_pos(rcon, "Riven")
        if rp is not None:
            tx = min(255.0, max(205.0, rp[0] + (2.0 if rp[0] < 248.0 else -2.0)))
            tz = min(255.0, max(205.0, rp[2]))
            rcon.cmd(f"tp TestKiter {tx:.1f} {rp[1]:.1f} {tz:.1f}")
        time.sleep(1.0)
    gt7_end = get_gametime(rcon) or gt7_start
    elapsed_7 = gt7_end - gt7_start
    tail7, _ = read_log_tail(log_path, off0)
    disengages_7 = len(DISENGAGE_RE.findall(tail7))
    status7 = rcon.cmd("humanai status Riven")
    kill_bot(rcon, "Riven")
    kill_bot(rcon, "TestKiter")
    rcon.cmd("tick rate 20")
    hp7 = {
        "disengages": disengages_7,
        "game_ticks_elapsed": elapsed_7,
        "game_minutes": round(elapsed_7 / 1200.0, 2),
        "status": status7.strip(),
        "pass": disengages_7 == 0 and elapsed_7 >= target_ticks_7 and "HOSTILE" in (status7 or ""),
    }
    return hp4, hp7


def test_hp5(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 60")
    ensure_loaded(rcon, 276, 196, 314, 234)
    rcon.cmd("fill 280 63 200 310 63 230 minecraft:stone")
    rcon.cmd("fill 280 64 200 310 78 230 minecraft:air")
    # Pillar 6 blocks high
    rcon.cmd("fill 295 64 215 295 69 215 minecraft:stone")
    spawn_bot(rcon, "Riven", 288.5, 64.0, 215.5)
    spawn_bot(rcon, "HighGuy", 295.5, 70.0, 215.5)
    equip_tier(rcon, "Riven", 2, is_archer=False)
    cmd_ok(rcon, "humanai attach Riven swordsman hostile")
    cmd_ok(rcon, "humanai testtarget Riven HighGuy")
    rcon.cmd("effect give HighGuy minecraft:health_boost infinite 4 true")
    rcon.cmd("effect give HighGuy minecraft:regeneration infinite 4 true")
    rcon.cmd("effect give HighGuy minecraft:resistance infinite 3 true")
    rcon.cmd("effect give HighGuy minecraft:instant_health 1 6 true")
    p_init = get_pos(rcon, "Riven")
    time.sleep(4.0)
    p_after = get_pos(rcon, "Riven")
    pillar_ok = p_after is not None and p_init is not None and (p_after[1] > p_init[1] + 0.5 or math.dist(p_after, p_init) > 1.5)
    # Narrow slit wall (ensure HighGuy is alive & targeted!)
    rcon.cmd("fill 292 64 212 292 67 218 minecraft:stone")
    rcon.cmd("setblock 292 65 215 minecraft:air")
    if get_pos(rcon, "HighGuy") is None:
        spawn_bot(rcon, "HighGuy", 295.5, 64.0, 215.5)
        rcon.cmd("effect give HighGuy minecraft:health_boost infinite 4 true")
        rcon.cmd("effect give HighGuy minecraft:regeneration infinite 4 true")
        rcon.cmd("effect give HighGuy minecraft:resistance infinite 3 true")
        rcon.cmd("effect give HighGuy minecraft:instant_health 1 6 true")
        cmd_ok(rcon, "humanai testtarget Riven HighGuy")
    rcon.cmd("tp HighGuy 295.5 64.0 215.5")
    rcon.cmd("tp Riven 289.5 64.0 215.5")
    slit_init = get_pos(rcon, "Riven")
    time.sleep(5.0)
    slit_after = get_pos(rcon, "Riven")
    slit_moved = (
        slit_init is not None
        and slit_after is not None
        and (abs(slit_after[2] - slit_init[2]) > 0.8 or abs(slit_after[0] - slit_init[0]) > 1.5)
    )
    kill_bot(rcon, "Riven")
    kill_bot(rcon, "HighGuy")
    rcon.cmd("tick rate 20")
    return {"pillar_reacted": pillar_ok, "slit_repositioned": slit_moved, "pass": pillar_ok and slit_moved}


def test_hp6(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 20")
    ensure_loaded(rcon, 316, 196, 354, 234)
    rcon.cmd("fill 320 63 200 350 63 230 minecraft:stone")
    rcon.cmd("fill 320 64 200 350 72 230 minecraft:air")
    # Pre-existing cobble wall BEFORE combat (must remain 100% intact!)
    rcon.cmd("fill 330 64 210 330 66 218 minecraft:cobblestone")
    spawn_bot(rcon, "Riven", 336.5, 64.0, 214.5)
    spawn_bot(rcon, "CageOpp", 339.5, 64.0, 214.5)
    equip_tier(rcon, "Riven", 2, is_archer=False)
    cmd_ok(rcon, "humanai attach Riven swordsman hostile")
    cmd_ok(rcon, "humanai testtarget Riven CageOpp")
    # Hold Riven still strictly while unmanaged Carpet player CageOpp places cage blocks via UseBlockCallback
    rcon.cmd("effect give CageOpp minecraft:resistance infinite 4 true")
    rcon.cmd("effect give Riven minecraft:slowness 20 255 true")
    rcon.cmd("tp Riven 336.5 64.0 214.5")
    placements = [
        ((339.5, 64.0, 214.5), (337.5, 63.99, 214.5), (337, 64, 214)),
        ((333.5, 64.0, 214.5), (335.5, 63.99, 214.5), (335, 64, 214)),
        ((336.5, 64.0, 217.5), (336.5, 63.99, 215.5), (336, 64, 215)),
        ((336.5, 64.0, 211.5), (336.5, 63.99, 213.5), (336, 64, 213)),
        ((339.5, 64.0, 214.5), (337.5, 64.99, 214.5), (337, 65, 214)),
        ((333.5, 64.0, 214.5), (335.5, 64.99, 214.5), (335, 65, 214)),
        ((336.5, 64.0, 217.5), (336.5, 64.99, 215.5), (336, 65, 215)),
        ((336.5, 64.0, 211.5), (336.5, 64.99, 213.5), (336, 65, 213)),
        ((339.5, 65.0, 214.5), (337.5, 65.99, 214.5), (337, 66, 214)),  # roof support
        ((335.5, 66.0, 214.5), (337.00, 66.20, 214.5), (336, 66, 214)),  # roof cap
    ]
    placed_ok = 0
    failed_targets = []
    for stand, look, tgt in placements:
        rcon.cmd("tp Riven 336.5 64.0 214.5")
        if tgt == (337, 66, 214):
            rcon.cmd("setblock 339 64 214 minecraft:stone")
        if player_place_cobble(rcon, "CageOpp", stand, look, tgt):
            placed_ok += 1
        else:
            failed_targets.append(list(tgt))
        if tgt == (337, 66, 214):
            rcon.cmd("setblock 339 64 214 minecraft:air")
    rcon.cmd("tp CageOpp 342.5 64.0 214.5")
    rcon.cmd("effect clear Riven minecraft:slowness")
    gt0 = get_gametime(rcon) or 0
    rcon.cmd("tick rate 60")
    escaped = False
    deadline = time.time() + 12.0
    while time.time() < deadline:
        pos = get_pos(rcon, "Riven")
        if pos is not None and math.hypot(pos[0] - 336.5, pos[2] - 214.5) > 2.0:
            escaped = True
            break
        gt_now = get_gametime(rcon) or gt0
        if gt_now - gt0 >= 300:  # 15 game-seconds
            break
        time.sleep(0.2)
    gt1 = get_gametime(rcon) or gt0
    wall_broken = 0
    for wy in range(64, 67):
        for wz in range(210, 219):
            chk = rcon.cmd(f"execute if block 330 {wy} {wz} minecraft:cobblestone")
            if "Test passed" not in (chk or ""):
                wall_broken += 1
    # Escaping by blink alone is not enough: a cage block touching the NPC must really be gone
    cage_broken = [
        list(tgt) for _, _, tgt in placements
        if tgt != (337, 66, 214)  # roof support, does not touch the NPC
        and "Test passed" not in (rcon.cmd(f"execute if block {tgt[0]} {tgt[1]} {tgt[2]} minecraft:cobblestone") or "")
    ]
    kill_bot(rcon, "Riven")
    kill_bot(rcon, "CageOpp")
    rcon.cmd("tick rate 20")
    return {
        "adjacent_cage_blocks_broken": cage_broken,
        "player_placed_blocks": placed_ok,
        "expected_placed": len(placements),
        "failed_targets": failed_targets,
        "escape_ticks": gt1 - gt0,
        "escaped": escaped,
        "preexisting_wall_broken": wall_broken,
        "pass": (
            placed_ok == len(placements) and escaped and bool(cage_broken)
            and wall_broken == 0 and (gt1 - gt0) <= 320
        ),
    }


def test_hp8(rcon: Rcon, log_path: Path) -> dict:
    rcon.cmd("tick rate 100")
    ensure_loaded(rcon, 90, 90, 230, 110)
    rcon.cmd("fill 96 63 96 226 63 106 minecraft:stone")
    rcon.cmd("fill 96 64 96 226 70 106 minecraft:air")
    # Walled corridor so nobody gets knocked off to y=-60
    rcon.cmd("fill 96 64 96 226 66 96 minecraft:stone")
    rcon.cmd("fill 96 64 106 226 66 106 minecraft:stone")
    rcon.cmd("fill 96 64 96 96 66 106 minecraft:stone")
    rcon.cmd("fill 226 64 96 226 66 106 minecraft:stone")
    off0 = log_size(log_path)
    spawn_bot(rcon, "Riven", 100.5, 64.0, 100.5)
    spawn_bot(rcon, "FarPlayer", 106.5, 64.0, 100.5)
    equip_tier(rcon, "Riven", 2, is_archer=False)
    rcon.cmd("effect give FarPlayer minecraft:health_boost infinite 4 true")
    rcon.cmd("effect give FarPlayer minecraft:regeneration infinite 4 true")
    rcon.cmd("effect give FarPlayer minecraft:resistance infinite 4 true")
    rcon.cmd("effect give FarPlayer minecraft:instant_health 1 6 true")
    cmd_ok(rcon, "humanai attach Riven swordsman hostile")
    cmd_ok(rcon, "humanai testtarget Riven FarPlayer")
    # Non-vacuous check: stay within 64m for 65 game-seconds (1,300 ticks) -> must NOT disengage!
    gt_near0 = get_gametime(rcon) or 0
    while (get_gametime(rcon) or gt_near0) - gt_near0 < 1300:
        time.sleep(0.5)
    tail_near, _ = read_log_tail(log_path, off0)
    stayed_hostile_nearby = "DISENGAGE_NEUTRAL Riven" not in tail_near
    # Teleport FarPlayer to whichever end of the walled corridor is >= 100m away (> 64m)
    rp_now = get_pos(rcon, "Riven")
    far_x = 100.5 if (rp_now is not None and rp_now[0] > 160.0) else 220.5
    rcon.cmd(f"tp FarPlayer {far_x:.1f} 64.0 100.5")
    deadline = time.time() + 38.0
    found_neutral = False
    while time.time() < deadline:
        tail, _ = read_log_tail(log_path, off0)
        if "DISENGAGE_NEUTRAL Riven" in tail:
            found_neutral = True
            break
        time.sleep(0.5)
    kill_bot(rcon, "Riven")
    kill_bot(rcon, "FarPlayer")
    rcon.cmd("tick rate 20")
    return {
        "stayed_hostile_nearby": stayed_hostile_nearby,
        "disengage_neutral_logged": found_neutral,
        "pass": stayed_hostile_nearby and found_neutral,
    }


def test_hp10(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 60")
    build_tank(rcon, 0, 220)
    spawn_bot(rcon, "Thalassa", 0.5, 53.0, 220.5)
    spawn_bot(rcon, "DiveOpp", 2.5, 53.0, 220.5)
    rcon.cmd("effect give Thalassa minecraft:water_breathing infinite 0 true")
    rcon.cmd("effect give DiveOpp minecraft:water_breathing infinite 0 true")
    cmd_ok(rcon, "humanai attach Thalassa knight hostile")
    cmd_ok(rcon, "humanai testtarget Thalassa DiveOpp")
    time.sleep(4.0)
    pos = get_pos(rcon, "Thalassa")
    stayed_under = pos is not None and pos[1] <= 60.5
    kill_bot(rcon, "Thalassa")
    kill_bot(rcon, "DiveOpp")
    rcon.cmd("tick rate 20")
    return {"thalassa_y": pos[1] if pos else None, "stayed_underwater": stayed_under, "pass": stayed_under}


def build_pool_8(rcon: Rcon, ox: int, oz: int, rim: int = 0) -> None:
    """8-block deep open pool (water y=56..63) whose grass rim stands `rim` blocks above the water."""
    ensure_loaded(rcon, ox - 8, oz - 8, ox + 8, oz + 8)
    rcon.cmd(f"fill {ox-5} 52 {oz-5} {ox+5} 72 {oz+5} minecraft:air")
    rcon.cmd(f"fill {ox-5} 52 {oz-5} {ox+5} 55 {oz+5} minecraft:stone")
    rcon.cmd(f"fill {ox-5} 56 {oz-5} {ox+5} {63+rim} {oz+5} minecraft:grass_block")
    if rim:
        rcon.cmd(f"fill {ox-2} 64 {oz-2} {ox+2} {63+rim} {oz+2} minecraft:air")
    rcon.cmd(f"fill {ox-2} 56 {oz-2} {ox+2} 63 {oz+2} minecraft:water")


def on_pool_rim(pos: tuple[float, float, float], ox: int, oz: int, rim: int) -> bool:
    """Standing on the rim, not just bobbing at the surface above the 5x5 water area."""
    return pos[1] >= 63.9 + rim and max(abs(pos[0] - (ox + 0.5)), abs(pos[2] - (oz + 0.5))) > 2.2


def test_hp12(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 60")
    results = {}
    cases = [
        ("Cedric", "merchant", "stationary", 0),
        ("Cedric", "merchant", "moving", 0),
        ("Rowan", "patrol", "stationary", 0),
        ("Rowan", "patrol", "moving", 0),
        ("Sera", "companion", "stationary", 0),
        ("Sera", "companion", "moving", 0),
        ("Bram", "builder", "stationary", 0),
        ("Bram", "builder", "moving", 0),
        ("Cedric", "merchant", "stationary", 2),
        ("Rowan", "patrol", "moving", 2),
        ("Sera", "companion", "stationary", 2),
        ("Sera", "companion", "moving", 2),
        ("Bram", "builder", "stationary", 2),
    ]
    for idx, (name, role, motion, rim) in enumerate(cases):
        ox, oz = (idx % 8) * 18, 260 + (idx // 8) * 20
        stand_y = 64.0 + rim
        build_pool_8(rcon, ox, oz, rim)
        spawn_bot(rcon, name, ox + 0.5, 57.0, oz + 0.5)
        helper_name = None
        if role == "merchant":
            cmd_ok(rcon, f"humanai merchant {name} mc1_test_villager_{name}_{idx}")
            if motion == "moving":
                helper_name = f"PoolGoal{idx}"
                spawn_bot(rcon, helper_name, ox + 4.5, stand_y, oz + 0.5)
                cmd_ok(rcon, f"humanai merchantwalk {name} {helper_name}")
        elif role == "patrol":
            gx = ox + 0.5 if motion == "stationary" else ox + 4.5
            cmd_ok(rcon, f"humanai attach {name} archer patrol {gx} {stand_y} {oz+0.5}")
        elif role == "companion":
            # A real companion with an owner on the rim: guarding its spot, or following the owner
            helper_name = f"PoolOwn{idx}"
            spawn_bot(rcon, helper_name, ox + 4.5, stand_y, oz + 0.5)
            cmd_ok(rcon, f"humanai attach {name} knight patrol {ox+0.5} {stand_y} {oz+0.5}")
            mode = "guard" if motion == "stationary" else "follow"
            res = cmd_ok(rcon, f"humanai companion {name} {helper_name} {mode}")
            if "assigned to" not in res:
                raise RuntimeError(f"HP-12 companion not assigned: {res!r}")
        else:
            if motion == "moving":
                helper_name = f"BramOwn{idx}"
                rcon.cmd(f"fill {ox+4} 64 {oz-1} {ox+5} 64 {oz+1} minecraft:dirt")
                spawn_bot(rcon, helper_name, ox + 4.5, 64.0, oz + 0.5)
                cmd_ok(rcon, f"humanai builder box {helper_name} 2 3")
                cmd_ok(rcon, f"humanai builder start {name} {helper_name} flatten basic none north")
            # stationary: Bram stands idle with no active job (matches production hire state)
        deadline = time.time() + 14.0
        ok = False
        last_pos = None
        while time.time() < deadline:
            pos = get_pos(rcon, name)
            last_pos = pos
            if pos is None:
                break
            if on_pool_rim(pos, ox, oz, rim):
                ok = True
                break
            time.sleep(0.25)
        results[f"{name}_{motion}_rim{rim}"] = ok
        if not ok:
            print(f"[HP-12] {name}_{motion}_rim{rim} FAILED last_pos={last_pos}", flush=True)
        if role == "builder" and motion == "moving":
            rcon.cmd(f"humanai builder cancel {name}")
        kill_bot(rcon, name)
        if helper_name:
            kill_bot(rcon, helper_name)
    rcon.cmd("tick rate 20")
    return {"npcs": results, "pass": all(results.values())}


def count_blocks(rcon: Rcon, a: tuple[int, int, int], b: tuple[int, int, int], block: str) -> int:
    total = 0
    for x in range(a[0], b[0] + 1):
        for y in range(a[1], b[1] + 1):
            for z in range(a[2], b[2] + 1):
                if "Test passed" in (rcon.cmd(f"execute if block {x} {y} {z} {block}") or ""):
                    total += 1
    return total


def set_marker(rcon: Rcon, owner: str, pos: tuple[int, int, int], which: str) -> None:
    want = f"{which.upper()} {pos[0]} {pos[1]} {pos[2]}"
    for _ in range(5):
        rcon.cmd(f"tp {owner} {pos[0]} {pos[1]} {pos[2]}")
        res = cmd_ok(rcon, f"humanai builder marker {owner} {which}")
        if res.startswith(want):
            return
    raise RuntimeError(f"Marker {which} landed on the wrong block: wanted {want!r}, got {res!r}")


def wait_builder_idle(rcon: Rcon, bot: str, timeout: float) -> tuple[bool, str]:
    deadline = time.time() + timeout
    status = ""
    while time.time() < deadline:
        status = (rcon.cmd(f"humanai builder status {bot}") or "").strip()
        if status.startswith("IDLE"):
            return True, status
        time.sleep(0.5)
    return False, status


def test_bram_underwater(rcon: Rcon) -> dict:
    """A9: Bram must finish MOVE and BLUEPRINT whose blocks are under water, more than 4.6 blocks from any shore."""
    # Production runs with BRAM_CONTRACT_V2=false
    cmd_ok(rcon, "humanai builder flag false")
    ensure_loaded(rcon, -4, 496, 48, 528)
    rcon.cmd("fill 0 56 500 44 63 524 minecraft:stone")
    rcon.cmd("fill 0 64 500 44 74 524 minecraft:air")
    rcon.cmd("fill 2 60 502 42 63 522 minecraft:water")
    owner, bot = "LakeOwner", "Bram"
    spawn_bot(rcon, owner, 1.5, 64.0, 512.5)
    rcon.cmd(f"effect give {owner} minecraft:water_breathing infinite 0 true")
    bricks = "minecraft:stone_bricks"

    # MOVE: a 5x3x4 block standing on the lake floor, 10 blocks along the lake
    src_a, src_b = (10, 60, 510), (14, 62, 513)
    dst_a, dst_b = (24, 60, 510), (28, 62, 513)
    rcon.cmd(f"fill 10 60 510 14 62 513 {bricks}")
    before = count_blocks(rcon, src_a, src_b, bricks)
    set_marker(rcon, owner, src_a, "pos1")
    set_marker(rcon, owner, src_b, "pos2")
    set_marker(rcon, owner, dst_a, "dest")
    rcon.cmd(f"tp {owner} 1.5 64.0 512.5")
    spawn_bot(rcon, bot, 1.5, 64.0, 510.5)
    started = cmd_ok(rcon, f"humanai builder start {bot} {owner} move grandmaster none north")
    rcon.cmd("tick rate 100")
    move_done, move_status = wait_builder_idle(rcon, bot, 180.0)
    rcon.cmd("tick rate 20")
    src_left = count_blocks(rcon, src_a, src_b, bricks)
    dst_built = count_blocks(rcon, dst_a, dst_b, bricks)
    move_ok = started.startswith("STARTED") and move_done and before == 60 and src_left == 0 and dst_built == before
    if not move_done:
        rcon.cmd(f"humanai builder cancel {bot}")

    # BLUEPRINT: a wall on the lake floor, materials from a chest beside it (wall_segment = 109 bricks)
    rcon.cmd("fill 10 60 505 40 63 519 minecraft:water")
    rcon.cmd("setblock 14 60 510 minecraft:chest")
    for slot in range(3):
        rcon.cmd(f"item replace block 14 60 510 container.{slot} with {bricks} 64")
    rcon.cmd(f"clear {owner}")
    rcon.cmd(f"clear {bot}")
    set_marker(rcon, owner, (18, 60, 510), "pos1")
    rcon.cmd(f"tp {owner} 1.5 64.0 512.5")
    rcon.cmd(f"tp {bot} 1.5 64.0 510.5")
    started_bp = cmd_ok(rcon, f"humanai builder start {bot} {owner} blueprint grandmaster wall_segment north")
    rcon.cmd("tick rate 100")
    bp_done, bp_status = wait_builder_idle(rcon, bot, 180.0)
    rcon.cmd("tick rate 20")
    built = count_blocks(rcon, (18, 60, 510), (26, 65, 512), bricks)
    chest_raw = rcon.cmd("data get block 14 60 510 Items") or ""
    chest_left = sum(int(n) for n in re.findall(r"count:\s*(\d+)", chest_raw))
    bp_ok = started_bp.startswith("STARTED") and bp_done and built == 109 and chest_left == 192 - 109
    if not bp_done:
        rcon.cmd(f"humanai builder cancel {bot}")
    kill_bot(rcon, bot)
    kill_bot(rcon, owner)
    clear_loaded(rcon)
    return {
        "move": {"blocks": before, "src_left": src_left, "dst_built": dst_built, "status": move_status, "pass": move_ok},
        "blueprint": {"built": built, "chest_left": chest_left, "status": bp_status, "pass": bp_ok},
        "pass": move_ok and bp_ok,
    }


def test_hp13(rcon: Rcon) -> dict:
    rcon.cmd("tick rate 60")
    # Build land + 10-wide river + dry bridge 15 blocks away
    ensure_loaded(rcon, -4, 296, 44, 344)
    rcon.cmd("fill 0 60 300 40 63 340 minecraft:stone")
    rcon.cmd("fill 0 64 300 40 72 340 minecraft:air")
    rcon.cmd("fill 15 61 300 24 63 340 minecraft:water")
    rcon.cmd("fill 15 63 330 24 63 332 minecraft:oak_planks")  # dry bridge at z=330..332
    spawn_bot(rcon, "Cedric", 10.5, 64.0, 315.5)
    spawn_bot(rcon, "RiverGoal", 29.5, 64.0, 315.5)
    cmd_ok(rcon, "humanai merchant Cedric mc1_v_cedric_r")
    cmd_ok(rcon, "humanai merchantwalk Cedric RiverGoal")
    bridge = watch_river_crossing(rcon, "Cedric", 15.0)
    # Remove bridge & verify swims surface instead of sinking
    rcon.cmd("fill 15 63 330 24 63 332 minecraft:water")
    rcon.cmd("tp Cedric 10.5 64.0 315.5")
    cmd_ok(rcon, "humanai merchantwalk Cedric RiverGoal")
    swim = watch_river_crossing(rcon, "Cedric", 15.0)
    kill_bot(rcon, "Cedric")
    kill_bot(rcon, "RiverGoal")
    rcon.cmd("tick rate 20")
    return {
        "bridge": bridge,
        "swim": swim,
        "pass": bridge["arrived"] and bridge["max_z"] >= 325.0 and swim["arrived"] and swim["min_y"] >= 62.0,
    }


def on_far_bank(pos: tuple[float, float, float]) -> bool:
    """River water is x=15..24: arrived means standing on the ground beyond it."""
    return pos[0] >= 25.0 and pos[1] >= 63.9


def watch_river_crossing(rcon: Rcon, name: str, timeout: float) -> dict:
    max_z, min_y, arrived = 315.5, 64.0, False
    deadline = time.time() + timeout
    while time.time() < deadline and not arrived:
        p = get_pos(rcon, name)
        if p:
            max_z = max(max_z, p[2])
            min_y = min(min_y, p[1])
            arrived = on_far_bank(p)
        time.sleep(0.25)
    return {"arrived": arrived, "max_z": round(max_z, 1), "min_y": round(min_y, 2)}


def test_hp14(rcon: Rcon, log_path: Path) -> dict:
    rcon.cmd("tick rate 60")
    out = {}
    all_ok = True
    for idx, (name, role) in enumerate((("Cedric", "merchant"), ("Sera", "companion"))):
        ox = 80 + idx * 52
        ensure_loaded(rcon, ox - 4, 296, ox + 44, 334)
        rcon.cmd(f"fill {ox} 63 300 {ox+40} 63 330 minecraft:stone")
        rcon.cmd(f"fill {ox} 64 300 {ox+40} 72 330 minecraft:air")
        # Two consecutive sealed boxes along path (starting at y=63 so y=64..66 interior is air!)
        rcon.cmd(f"fill {ox+6} 63 311 {ox+10} 67 315 minecraft:stone hollow")
        rcon.cmd(f"fill {ox+20} 63 311 {ox+24} 67 315 minecraft:stone hollow")
        off0 = log_size(log_path)
        spawn_bot(rcon, name, ox + 8.5, 64.0, 313.5)
        tgt = f"NavTarget{idx}"
        spawn_bot(rcon, tgt, ox + 35.5, 64.0, 313.5)
        if role == "merchant":
            cmd_ok(rcon, f"humanai merchant {name} mc1_v_cedric_n_{idx}")
            cmd_ok(rcon, f"humanai merchantwalk {name} {tgt}")
        else:
            cmd_ok(rcon, f"humanai attach {name} knight patrol {ox+35.5} 64.0 313.5")
            cmd_ok(rcon, f"humanai companion {name} {tgt} follow")
        time.sleep(3.5)
        pos1 = get_pos(rcon, name)
        escaped1 = pos1 is not None and pos1[0] > ox + 11.0
        # Place back into second box to force a second consecutive out-of-combat blink
        rcon.cmd(f"tp {name} {ox+22.5} 64.0 313.5")
        if role == "merchant":
            cmd_ok(rcon, f"humanai merchantwalk {name} {tgt}")
        time.sleep(4.5)
        pos2 = get_pos(rcon, name)
        escaped2 = pos2 is not None and pos2[0] > ox + 25.0
        tail, _ = read_log_tail(log_path, off0)
        evs = [e for e in TP_LOG_RE.findall(tail) if e[0].lower() == name.lower() and e[2] == "false"]
        ticks = [int(e[5]) for e in evs if e[5]]
        gaps = [ticks[i] - ticks[i - 1] for i in range(1, len(ticks))]
        cd_ok = all(g >= 95 for g in gaps)
        ok = escaped1 and escaped2 and cd_ok and len(evs) >= 2
        out[name] = {
            "escaped1": escaped1,
            "escaped2": escaped2,
            "teleports": len(evs),
            "tick_gaps": gaps,
            "cd_ok": cd_ok,
        }
        all_ok = all_ok and ok
        kill_bot(rcon, name)
        kill_bot(rcon, tgt)
    rcon.cmd("tick rate 20")
    out["pass"] = all_ok
    return out


def test_hp15_and_hp16(rcon: Rcon) -> tuple[dict, dict]:
    rcon.cmd("tick rate 20")
    ensure_loaded(rcon, 136, 296, 214, 344)
    rcon.cmd("fill 140 63 300 210 63 340 minecraft:grass_block")
    rcon.cmd("fill 140 64 300 210 78 340 minecraft:air")
    spawn_bot(rcon, "GodOwner", 150.5, 64.0, 315.5)
    spawn_bot(rcon, "Aetherion", 150.5, 66.5, 315.5, mode="creative")
    rcon.cmd("humanai godhover Aetherion GodOwner")
    time.sleep(1.0)
    g0 = get_pos(rcon, "Aetherion")
    # Walk 20m away & talk -> God must STAY near g0
    rcon.cmd("tp GodOwner 170.5 64.0 315.5")
    rcon.cmd("humanai godtalk Aetherion GodOwner")
    time.sleep(1.5)
    g20 = get_pos(rcon, "Aetherion")
    stayed_20 = g0 is not None and g20 is not None and math.hypot(g20[0] - g0[0], g20[2] - g0[2]) <= 4.5
    # Move 40m away & re-summon -> God relocates!
    rcon.cmd("tp GodOwner 195.5 64.0 315.5")
    rcon.cmd("tp Aetherion 195.5 66.5 315.5")
    rcon.cmd("humanai godhover Aetherion GodOwner")
    time.sleep(1.0)
    g40 = get_pos(rcon, "Aetherion")
    moved_40 = g0 is not None and g40 is not None and math.hypot(g40[0] - g0[0], g40[2] - g0[2]) > 24.0
    hp15 = {"stayed_at_20m": stayed_20, "relocated_at_40m": moved_40, "pass": stayed_20 and moved_40}

    # HP-16: follow -> sprint 25m -> light vanish arrives -> stay here stops
    rcon.cmd("humanai godmode Aetherion follow GodOwner")
    rcon.cmd("tp GodOwner 165.5 64.0 325.5")
    time.sleep(1.5)
    gf = get_pos(rcon, "Aetherion")
    followed_ok = gf is not None and math.hypot(gf[0] - 165.5, gf[2] - 325.5) <= 6.5
    rcon.cmd("humanai godmode Aetherion hover GodOwner")
    g_stay0 = get_pos(rcon, "Aetherion")
    rcon.cmd("tp GodOwner 185.5 64.0 325.5")
    time.sleep(1.5)
    g_stay1 = get_pos(rcon, "Aetherion")
    stayed_after = g_stay0 is not None and g_stay1 is not None and math.hypot(g_stay1[0] - g_stay0[0], g_stay1[2] - g_stay0[2]) <= 2.5
    kill_bot(rcon, "Aetherion")
    kill_bot(rcon, "GodOwner")
    hp16 = {"followed_after_move": followed_ok, "stayed_after_hover": stayed_after, "pass": followed_ok and stayed_after}
    return hp15, hp16


def test_hp9_active_combat_blinks(rcon: Rcon, log_path: Path) -> tuple[dict, str]:
    """Actively trigger Vexia cave shadowblink (verify cooldown + same-Y cave) & Malakor wall blink for non-vacuous HP-9 audit."""
    off0 = log_size(log_path)
    ensure_loaded(rcon, 356, 196, 396, 274)
    # 1. Vexia in a solid stone-roofed cave room (roof y=68)
    rcon.cmd("tick rate 20")
    rcon.cmd("fill 360 63 200 390 63 230 minecraft:stone")
    rcon.cmd("fill 360 64 200 390 67 230 minecraft:air")
    rcon.cmd("fill 360 68 200 390 68 230 minecraft:stone")
    rcon.cmd("fill 360 64 200 390 67 200 minecraft:stone")
    rcon.cmd("fill 360 64 230 390 67 230 minecraft:stone")
    rcon.cmd("fill 360 64 200 360 67 230 minecraft:stone")
    rcon.cmd("fill 390 64 200 390 67 230 minecraft:stone")
    spawn_bot(rcon, "Vexia", 375.5, 64.0, 215.5)
    spawn_bot(rcon, "BlinkOpp", 382.5, 64.0, 215.5)
    equip_tier(rcon, "Vexia", 3, is_archer=True)
    cmd_ok(rcon, "humanai attach Vexia archer hostile")
    cmd_ok(rcon, "humanai stance Vexia hostile BlinkOpp")
    r1 = rcon.cmd("humanai shadowblink Vexia BlinkOpp") or ""
    vexia_started = "SHADOWBLINK_TELEGRAPH" in r1
    time.sleep(1.5)  # 30 ticks at 20 TPS -> fires 10-tick telegraph
    vpos = get_pos(rcon, "Vexia")
    vexia_in_cave = vpos is not None and vpos[1] <= 66.5
    r2 = rcon.cmd("humanai shadowblink Vexia BlinkOpp") or ""
    vexia_cd_blocked = "ERR cooldown" in r2
    kill_bot(rcon, "Vexia")
    kill_bot(rcon, "BlinkOpp")

    # 2. Malakor (voidwalker) behind a 4-high wall > 6m away with Ender Pearls
    rcon.cmd("tick rate 60")
    rcon.cmd("fill 360 63 240 390 63 270 minecraft:stone")
    rcon.cmd("fill 360 64 240 390 72 270 minecraft:air")
    rcon.cmd("fill 375 64 242 375 67 268 minecraft:stone")
    spawn_bot(rcon, "Malakor", 371.5, 64.0, 255.5)
    spawn_bot(rcon, "BlinkOpp", 379.5, 64.0, 255.5)
    equip_tier(rcon, "Malakor", 3, is_archer=False)
    rcon.cmd("item replace entity Malakor hotbar.3 with minecraft:ender_pearl 4")
    cmd_ok(rcon, "humanai attach Malakor voidwalker hostile")
    cmd_ok(rcon, "humanai policy Malakor 0.45 0.35 16 false true false 5")
    cmd_ok(rcon, "humanai stance Malakor hostile BlinkOpp")
    time.sleep(5.0)
    kill_bot(rcon, "Malakor")
    kill_bot(rcon, "BlinkOpp")
    rcon.cmd("tick rate 20")
    tail, _ = read_log_tail(log_path, off0)
    return {
        "vexia_r1": r1.strip(),
        "vexia_r2": r2.strip(),
        "vexia_started": vexia_started,
        "vexia_in_cave": vexia_in_cave,
        "vexia_cd_blocked": vexia_cd_blocked,
    }, tail


def audit_hp9(duel_slices: list[tuple[str, str]], active_meta: dict | None = None) -> dict:
    """Verify no consecutive combat teleport on the same bot violated the HP.3 table (except AIR_EMERGENCY_BLINK)."""
    violations = []
    missing_ticks = 0
    total_events = 0
    combat_count = 0
    min_cd = {
        "ARCANE_BLINK": 400,
        "SHADOW_STEP": 320,
        "EMERGENCY_BLINK": 900,
        "VAULT": 120,
        "VEXIA_SHADOW_BLINK": 400,
        "ENDER_PEARL": 400,
        "CHORUS_DODGE": 360,
        "VOID_SAVE": 1200,
    }
    for scope, text in duel_slices:
        events = TP_LOG_RE.findall(text)
        total_events += len(events)
        last_by_bot: dict[str, tuple[int, str]] = {}
        for bot, move, combat, cd_s, dist_s, tick_s in events:
            if combat != "true":
                continue
            combat_count += 1
            if move in min_cd and int(cd_s) < min_cd[move]:
                violations.append(f"[{scope}] {bot} {move} cd={cd_s} < {min_cd[move]}")
            if not tick_s:
                missing_ticks += 1
                continue
            tk = int(tick_s)
            bl = bot.lower()
            if move == "AIR_EMERGENCY_BLINK":
                last_by_bot[bl] = (tk, "EMERGENCY_BLINK")
                continue
            if bl in last_by_bot:
                prev_tk, prev_move = last_by_bot[bl]
                req = min_cd.get(prev_move, 0)
                if tk >= prev_tk and (tk - prev_tk) < req:
                    violations.append(f"[{scope}] {bot} {prev_move}->{move} delta={tk - prev_tk} < {req} (t={prev_tk}->{tk})")
            last_by_bot[bl] = (tk, move)
    meta_ok = True
    if active_meta is not None:
        meta_ok = bool(
            active_meta.get("vexia_started")
            and active_meta.get("vexia_in_cave")
            and active_meta.get("vexia_cd_blocked")
        )
    return {
        "slices_audited": len(duel_slices),
        "total_teleports": total_events,
        "combat_teleports": combat_count,
        "missing_ticks": missing_ticks,
        "violations": violations,
        "active_checks": active_meta,
        "pass": combat_count >= 1 and len(violations) == 0 and missing_ticks == 0 and meta_ok,
    }


def failed_criteria(report: dict[str, dict]) -> list[str]:
    return [k for k, v in report.items() if not v.get("pass")]


def finish(report: dict[str, dict]) -> int:
    failed = failed_criteria(report)
    print("=== FULL REPORT JSON ===")
    print(json.dumps(report, indent=2))
    print(f"FAILED: {', '.join(failed)}" if failed else "ALL PASSED", flush=True)
    return 1 if failed else 0


def prepare_world(rcon: Rcon) -> None:
    rcon.cmd("gamerule spawn_mobs false")
    rcon.cmd("gamerule advance_weather false")
    rcon.cmd("gamerule doMobSpawning false")
    rcon.cmd("gamerule doWeatherCycle false")
    rcon.cmd("kill @e[type=!player]")
    rcon.cmd("time set 6000")
    rcon.cmd("weather clear")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=25596)
    ap.add_argument("--password-file", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--mode", choices=["baseline", "full", "compare"], required=True)
    ap.add_argument("--duels-per-tier", type=int, default=30)
    ap.add_argument("--skip-hp11", action="store_true")
    ap.add_argument("--mspt-limit", type=float, default=35.0, help="Highest allowed MSPT with 4 hostile NPCs")
    ap.add_argument("--container", default="", help="Isolated server container, restarted by --mode compare")
    ap.add_argument("--before-jar", default="", help="Mod jar of the old build (--mode compare)")
    ap.add_argument("--after-jar", default="", help="Mod jar of the new build (--mode compare)")
    ap.add_argument("--installed-jar", default="", help="Mod jar inside the isolated server's mods folder (--mode compare)")
    ap.add_argument("--confirm-non-production", action="store_true")
    args = ap.parse_args()
    refused = refuse_reason(args.host, args.container, args.confirm_non_production)
    if not refused and args.mode == "compare":
        refused = (
            compare_input_error(Path(args.before_jar), Path(args.after_jar), Path(args.installed_jar))
            if args.container else "--mode compare needs --container"
        )
    if refused:
        print(f"REFUSED: {refused}", file=sys.stderr)
        return 2

    pw = Path(args.password_file).read_text(encoding="utf-8").strip()
    log_path = Path(args.log)
    rcon = Rcon(args.host, args.port, pw)
    rcon.connect()
    try:
        if args.mode == "compare":
            return finish(run_compare(rcon, log_path, args))
        prepare_world(rcon)

        if args.mode == "baseline":
            hp11 = run_hp11_duels(rcon, log_path, args.duels_per_tier)
            print(json.dumps({"HP-11-baseline": hp11}, indent=2))
            return 0

        report: dict[str, dict] = {}
        off_all = log_size(log_path)
        report["HP-1"] = test_hp1(rcon)
        print("HP-1:", report["HP-1"], flush=True)
        report["HP-2"] = test_hp2(rcon)
        print("HP-2:", report["HP-2"], flush=True)
        report["HP-3"] = test_hp3(rcon)
        print("HP-3:", report["HP-3"], flush=True)
        hp4, hp7 = test_hp4_and_hp7(rcon, log_path)
        report["HP-4"] = hp4
        report["HP-7"] = hp7
        print("HP-4:", report["HP-4"], flush=True)
        print("HP-7:", report["HP-7"], flush=True)
        report["HP-5"] = test_hp5(rcon)
        print("HP-5:", report["HP-5"], flush=True)
        report["HP-6"] = test_hp6(rcon)
        print("HP-6:", report["HP-6"], flush=True)
        report["HP-8"] = test_hp8(rcon, log_path)
        print("HP-8:", report["HP-8"], flush=True)
        report["HP-10"] = test_hp10(rcon)
        print("HP-10:", report["HP-10"], flush=True)
        duel_slices: list[tuple[str, str]] = []
        if not args.skip_hp11:
            tiers = run_hp11_duels(rcon, log_path, args.duels_per_tier, duel_windows=duel_slices)
            # Win rates are judged against the old build by --mode compare; here every Tier must at least produce results
            report["HP-11-post"] = {"tiers": tiers, "pass": all(t["a_wins"] + t["b_wins"] > 0 for t in tiers.values())}
        active_meta, active_slice = test_hp9_active_combat_blinks(rcon, log_path)
        duel_slices.append(("active_hp9", active_slice))
        report["HP-12"] = test_hp12(rcon)
        print("HP-12:", report["HP-12"], flush=True)
        report["HP-13"] = test_hp13(rcon)
        print("HP-13:", report["HP-13"], flush=True)
        report["BRAM-UNDERWATER"] = test_bram_underwater(rcon)
        print("BRAM-UNDERWATER:", report["BRAM-UNDERWATER"], flush=True)
        report["MSPT-4-HOSTILE"] = test_mspt_unreachable_target(rcon, args.mspt_limit)
        print("MSPT-4-HOSTILE:", report["MSPT-4-HOSTILE"], flush=True)
        report["HP-14"] = test_hp14(rcon, log_path)
        print("HP-14:", report["HP-14"], flush=True)
        hp15, hp16 = test_hp15_and_hp16(rcon)
        report["HP-15"] = hp15
        report["HP-16"] = hp16
        print("HP-15:", report["HP-15"], flush=True)
        print("HP-16:", report["HP-16"], flush=True)
        clear_loaded(rcon)
        report["HP-9"] = audit_hp9(duel_slices, active_meta=active_meta)
        print("HP-9:", report["HP-9"], flush=True)
        return finish(report)
    finally:
        rcon.close()


if __name__ == "__main__":
    sys.exit(main())
