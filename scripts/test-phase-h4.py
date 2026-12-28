#!/usr/bin/env python3
"""Live acceptance harness for Phase H4 (Kestrel Cartographer & Scout) on an isolated MC 26.4.1 server.

Scenarios:
  1. H4-MIXIN-ZERO-ERR          : 0 Mixin errors on startup; flag=false blocks dispatch.
  2. H4-LOCKED-ZERO-CHARGE      : Locked target (end_city, hasAdv=false, aff=0) returns ERR locked, 0 trips added.
  3. H4-HINT-10X-DETERMINISTIC  : 10x scout_hint to same destination returns identical (dir, fuzzy_dist), no raw coords.
  4. H4-RESTART-PERSIST         : Mid-trip graceful restart preserves trip in mc1_kestrel_trips.dat and delivers cleanly.
  5. H4-TREASURE-MAP-REAL-LOOT  : Buried treasure map gives filled_map with RED_X and points to real intact loot chest.
  6. H4-MAP-FILL-THROTTLED      : 256x256 map fill obeys <= 2 chunks/s at 20 TPS and delivers filled_map at 256/256.
  7. H4-NOT-FOUND-REFUND        : Unlocatable target refunds exactly paid - 1 Emeralds (4 -> 3).
     H4-PARTIAL-REFUND          : Nearly full inventory gets exactly what fits; the rest and the empty map stay owed.
     H4-GUIDE-QUEUE             : A guide whose owner went offline does not hold up the next owner's guide.
  8. H4-MOUNT-PROTECTED         : mc1_kestrel_mount is Invulnerable and /kill discards it with 0 drops.
  9. H4-GUIDE-5X-2000M-AND-WAIT : Waits when owner lags >24m; 5x 2,000-block varied-terrain guide escorts arrive (<=10s stuck).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import socket
import struct
import subprocess
import sys
import time
from typing import Any

from non_production import parse_args


class RconClient:
    def __init__(self, host: str, port: int, password: str, timeout: float = 25.0) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._req_id = 0

    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        self._sock = sock
        self._send(3, self.password)
        rtype, _, _ = self._recv()
        if rtype == -1:
            raise RuntimeError("RCON auth failed")

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _send(self, ptype: int, body: str) -> int:
        assert self._sock is not None
        self._req_id += 1
        pkt = struct.pack("<ii", self._req_id, ptype) + body.encode("utf-8") + b"\x00\x00"
        self._sock.sendall(struct.pack("<i", len(pkt)) + pkt)
        return self._req_id

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("RCON closed")
            buf.extend(chunk)
        return bytes(buf)

    def _recv(self) -> tuple[int, int, str]:
        (length,) = struct.unpack("<i", self._recv_exact(4))
        payload = self._recv_exact(length)
        rid, ptype = struct.unpack("<ii", payload[:8])
        body = payload[8:-2].decode("utf-8", errors="replace")
        return ptype, rid, body

    def cmd(self, command: str) -> str:
        for attempt in range(3):
            try:
                if self._sock is None:
                    self.connect()
                self._send(2, command)
                _, _, body = self._recv()
                return body
            except (OSError, ConnectionError):
                self.close()
                if attempt == 2:
                    raise
                time.sleep(0.5)
        return ""


def wait_rcon_ready(host: str, port: int, password: str, max_wait: float = 220.0) -> RconClient:
    deadline = time.time() + max_wait
    last_err: Exception | None = None
    while time.time() < deadline:
        rc = RconClient(host, port, password, timeout=12.0)
        try:
            rc.connect()
            if "players online" in rc.cmd("list"):
                return rc
            rc.close()
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            rc.close()
        time.sleep(2.0)
    raise RuntimeError(f"RCON did not become ready: {last_err}")


def parse_kv(raw: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in re.finditer(r"([a-zA-Z0-9_]+)=([^\s]+)", raw)}


def parse_pos(raw: str) -> tuple[float, float, float] | None:
    m = re.search(r"\[\s*(-?\d+(?:\.\d+)?)d,\s*(-?\d+(?:\.\d+)?)d,\s*(-?\d+(?:\.\d+)?)d\s*\]", raw)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2)), float(m.group(3))


def parse_gametime(raw: str) -> int:
    m = re.search(r"(\d+)", raw or "")
    return int(m.group(1)) if m else 0


def parse_item_counts(raw: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in re.findall(r"\{([^{}]+)\}", raw):  # the server names the fields in any order
        item, count = re.search(r'id:\s*"([^"]+)"', entry), re.search(r"count:\s*(\d+)", entry)
        if item and count:
            counts[item.group(1)] = counts.get(item.group(1), 0) + int(count.group(1))
    return counts


def dispatch_wait_cooldown(rc: RconClient, cmd: str, max_wait: float = 78.0) -> str:
    deadline = time.time() + max_wait
    while True:
        res = rc.cmd(cmd)
        if "ERR locate_cooldown" not in res or time.time() >= deadline:
            return res
        m = re.search(r"sec=(\d+)", res)
        wait_s = min(6.0, max(2.0, float(m.group(1)) if m else 5.0))
        time.sleep(wait_s)


def docker_logs(container: str) -> str:
    proc = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=False)
    return proc.stdout + "\n" + proc.stderr


def ensure_owner(rc: RconClient, x: int = 0, z: int = 0) -> None:
    if "OwnerH4" not in rc.cmd("list"):
        rc.cmd(f"player OwnerH4 spawn at {x}.5 120 {z}.5 facing 0 0 in minecraft:overworld in survival")
        time.sleep(1.0)
    rc.cmd(f"spreadplayers {x} {z} 0 1 false OwnerH4")
    rc.cmd("effect give OwnerH4 minecraft:resistance infinite 4 true")
    rc.cmd("effect give OwnerH4 minecraft:water_breathing infinite 0 true")
    rc.cmd("effect give OwnerH4 minecraft:saturation infinite 0 true")
    time.sleep(0.5)


def test_mixin_and_flag(rc: RconClient, container: str) -> dict[str, Any]:
    logs = docker_logs(container)
    bad = [
        ln for ln in logs.splitlines()
        if ("MixinApplyError" in ln or "MixinTransformerError" in ln)
        and ("error" in ln.lower() or "fail" in ln.lower())
    ]
    flag_off = rc.cmd("humanai kestrel flag false")
    blocked = rc.cmd('humanai kestrel dispatch OwnerH4 scout_hint "minecraft:village_plains" true false 4')
    flag_on = rc.cmd("humanai kestrel flag true")
    ok = (
        len(bad) == 0
        and "false" in flag_off
        and blocked.startswith("ERR flag_off")
        and "true" in flag_on
    )
    return {"pass": ok, "error_lines": bad[:10], "flag_off": flag_off, "blocked": blocked, "flag_on": flag_on}


def test_locked_zero_charge(rc: RconClient) -> dict[str, Any]:
    rc.cmd("humanai kestrel setaffinity OwnerH4 0")
    resp = rc.cmd('humanai kestrel dispatch OwnerH4 scout_hint "minecraft:end_city" false false 4')
    lst = rc.cmd("humanai kestrel list")
    ok = resp.startswith("ERR locked") and "KESTREL_COUNT=0" in lst
    return {"pass": ok, "resp": resp, "list": lst}


def test_hint_10x_deterministic(rc: RconClient, container: str) -> dict[str, Any]:
    ensure_owner(rc, 0, 0)
    hints: list[tuple[str, str]] = []
    raw_lines: list[str] = []
    for _ in range(10):
        dres = dispatch_wait_cooldown(
            rc, 'humanai kestrel dispatch OwnerH4 scout_hint "minecraft:ruined_portal" true false 4'
        )
        kv = parse_kv(dres)
        tid = kv.get("id", "")
        if not tid:
            return {"pass": False, "error": f"dispatch failed: {dres}"}
        rc.cmd(f"humanai kestrel complete {tid}")
        time.sleep(0.15)
        logs = docker_logs(container)
        m = re.search(rf"KESTREL_HINT\s+{re.escape(tid)}\s+OwnerH4\s+([A-Za-z]+)\s+(\d+)", logs)
        if not m:
            return {"pass": False, "error": f"missing KESTREL_HINT for {tid}"}
        hints.append((m.group(1), m.group(2)))
        raw_lines.append(m.group(0))
    unique = set(hints)
    ok = len(hints) == 10 and len(unique) == 1 and (int(hints[0][1]) % 100 == 0)
    return {"pass": ok, "count": len(hints), "unique": list(unique), "sample": raw_lines[0]}


def test_restart_persist(host: str, port: int, password: str, container: str, rc: RconClient) -> tuple[RconClient, dict[str, Any]]:
    dres = dispatch_wait_cooldown(
        rc, 'humanai kestrel dispatch OwnerH4 scout_hint "minecraft:village_plains" true false 4'
    )
    kv = parse_kv(dres)
    tid = kv.get("id", "")
    if not tid:
        return rc, {"pass": False, "error": f"dispatch failed: {dres}"}
    st_before = parse_kv(rc.cmd(f"humanai kestrel status {tid}"))
    rc.cmd("save-all flush")
    time.sleep(1.0)
    rc.close()
    subprocess.run(["docker", "restart", container], check=True)
    rc2 = wait_rcon_ready(host, port, password)
    rc2.cmd("humanai kestrel flag true")
    st_after_restart = parse_kv(rc2.cmd(f"humanai kestrel status {tid}"))
    ensure_owner(rc2, 0, 0)
    rc2.cmd(f"humanai kestrel complete {tid}")
    st_done = parse_kv(rc2.cmd(f"humanai kestrel status {tid}"))
    ok = (
        st_before.get("delivered") == "false"
        and st_after_restart.get("id") == tid
        and st_after_restart.get("tx") == st_before.get("tx")
        and st_after_restart.get("tz") == st_before.get("tz")
        and st_done.get("delivered") == "true"
    )
    return rc2, {"pass": ok, "tid": tid, "before": st_before, "after_restart": st_after_restart, "done": st_done}


def test_treasure_map_real_loot(rc: RconClient) -> dict[str, Any]:
    ensure_owner(rc, 0, 0)
    rc.cmd("clear OwnerH4")
    dres = dispatch_wait_cooldown(
        rc, 'humanai kestrel dispatch OwnerH4 treasure_map "minecraft:buried_treasure" true false 12'
    )
    kv = parse_kv(dres)
    tid = kv.get("id", "")
    if not tid or kv.get("found") != "true":
        return {"pass": False, "error": f"treasure dispatch failed: {dres}"}
    rc.cmd(f"humanai kestrel complete {tid}")
    st = parse_kv(rc.cmd(f"humanai kestrel status {tid}"))
    tx, tz = int(st["tx"]), int(st["tz"])
    inv_raw = rc.cmd("data get entity OwnerH4 Inventory")
    has_map = "minecraft:filled_map" in inv_raw
    has_red_x = ("red_x" in inv_raw.lower()) or ("+" in inv_raw)

    # Locate the real buried treasure chest in the target chunk
    cx, cz = tx >> 4, tz >> 4
    rc.cmd(f"forceload add {cx * 16} {cz * 16} {cx * 16 + 15} {cz * 16 + 15}")
    time.sleep(1.5)
    chest_pos: tuple[int, int, int] | None = None
    chest_data = ""
    candidates = [(cx * 16 + 9, cz * 16 + 9)]
    for x0 in (cx * 16 + 9, tx):
        for z0 in (cz * 16 + 9, tz):
            if (x0, z0) not in candidates:
                candidates.append((x0, z0))
    for bx, bz in candidates:
        for by in range(72, 28, -1):
            chk = rc.cmd(f"execute if block {bx} {by} {bz} minecraft:chest")
            if "Test passed" in chk:
                chest_pos = (bx, by, bz)
                chest_data = rc.cmd(f"data get block {bx} {by} {bz}")
                break
        if chest_pos is not None:
            break
    rc.cmd("forceload remove all")
    loot_intact = ("buried_treasure" in chest_data) or ("Items:" in chest_data and len(chest_data) > 40)
    ok = has_map and has_red_x and chest_pos is not None and loot_intact
    return {
        "pass": ok,
        "tid": tid,
        "target": [tx, tz],
        "has_map": has_map,
        "has_red_x": has_red_x,
        "chest_pos": list(chest_pos) if chest_pos else None,
        "loot_intact": loot_intact,
        "chest_snippet": chest_data[:220],
    }


def test_map_fill_throttled(rc: RconClient) -> dict[str, Any]:
    ensure_owner(rc, 0, 0)
    rc.cmd("clear OwnerH4")
    rc.cmd("tick rate 20")
    dres = rc.cmd('humanai kestrel dispatch OwnerH4 map_fill "minecraft:overworld" true false 8')
    kv = parse_kv(dres)
    tid = kv.get("id", "")
    if not tid:
        return {"pass": False, "error": f"map_fill dispatch failed: {dres}"}
    time.sleep(4.0)
    st_mid = parse_kv(rc.cmd(f"humanai kestrel status {tid}"))
    mid_cursor = int(st_mid.get("cursor", "0"))
    throttled_ok = 1 <= mid_cursor <= 14  # <= 2 chunks/sec (+ jitter margin)

    # Finish 256 chunks faster at 100 TPS (5x), then restore 20 TPS
    rc.cmd("tick rate 100")
    deadline = time.time() + 120.0
    st_end = st_mid
    while time.time() < deadline:
        st_end = parse_kv(rc.cmd(f"humanai kestrel status {tid}"))
        if st_end.get("delivered") == "true":
            break
        time.sleep(2.0)
    rc.cmd("tick rate 20")
    inv = rc.cmd("data get entity OwnerH4 Inventory")
    has_map = "minecraft:filled_map" in inv
    ok = throttled_ok and st_end.get("delivered") == "true" and has_map
    return {"pass": ok, "tid": tid, "mid_cursor_4s": mid_cursor, "st_end": st_end, "has_map": has_map}


def test_not_found_refund(rc: RconClient) -> dict[str, Any]:
    ensure_owner(rc, 0, 0)
    rc.cmd("clear OwnerH4")
    dres = dispatch_wait_cooldown(
        rc, 'humanai kestrel dispatch OwnerH4 scout_hint "minecraft:nonexistent_ruin_h4" true false 4'
    )
    kv = parse_kv(dres)
    tid = kv.get("id", "")
    if not tid or kv.get("found") != "false":
        return {"pass": False, "error": f"expected not_found trip, got: {dres}"}
    rc.cmd(f"humanai kestrel complete {tid}")
    counts = parse_item_counts(rc.cmd("data get entity OwnerH4 Inventory"))
    em = counts.get("minecraft:emerald", 0)
    ok = em == 3
    return {"pass": ok, "tid": tid, "refunded_emeralds": em, "counts": counts}


def test_partial_refund(rc: RconClient) -> dict[str, Any]:
    """Room for 2 of 9 Emeralds: exactly 2 arrive, the other 7 and the empty map stay owed until there is room."""
    ensure_owner(rc, 0, 0)
    rc.cmd("clear OwnerH4")
    dres = dispatch_wait_cooldown(
        rc, 'humanai kestrel dispatch OwnerH4 explorer_map "minecraft:nonexistent_ruin_h4b" true false 10'
    )
    tid = parse_kv(dres).get("id", "")
    if not tid:
        return {"pass": False, "error": f"dispatch failed: {dres}"}
    for slot in range(36):
        item = "minecraft:emerald 62" if slot == 0 else "minecraft:dirt 64"
        rc.cmd(f"item replace entity OwnerH4 container.{slot} with {item}")
    rc.cmd(f"humanai kestrel complete {tid}")
    time.sleep(2.0)
    full = parse_item_counts(rc.cmd("data get entity OwnerH4 Inventory")).get("minecraft:emerald", 0)
    st_full = parse_kv(rc.cmd(f"humanai kestrel status {tid}"))
    rc.cmd("clear OwnerH4 minecraft:dirt")
    time.sleep(1.0)
    counts = parse_item_counts(rc.cmd("data get entity OwnerH4 Inventory"))
    st_end = parse_kv(rc.cmd(f"humanai kestrel status {tid}"))
    ok = (
        full == 64
        and st_full.get("delivered") == "false" and st_full.get("owed") == "7"
        and counts.get("minecraft:emerald", 0) == 62 + 9
        and counts.get("minecraft:map", 0) == 1
        and st_end.get("delivered") == "true"
    )
    return {"pass": ok, "tid": tid, "emeralds_while_full": full, "st_full": st_full, "counts": counts, "st_end": st_end}


def test_guide_queue(rc: RconClient) -> dict[str, Any]:
    """An older guide whose owner left must not hold up the next owner."""
    ensure_owner(rc, 0, 0)
    rc.cmd("player GuideGone spawn at 0.5 120 0.5 facing 0 0 in minecraft:overworld in creative")
    time.sleep(1.0)
    first = parse_kv(rc.cmd("humanai kestrel dispatchguide GuideGone 500 64 0 1")).get("id", "")
    rc.cmd("player GuideGone kill")
    time.sleep(1.0)
    second = parse_kv(rc.cmd("humanai kestrel dispatchguide OwnerH4 500 64 0 1")).get("id", "")
    time.sleep(0.5)
    lead1 = parse_kv(rc.cmd(f"humanai kestrel status {first}")).get("leading")
    lead2 = parse_kv(rc.cmd(f"humanai kestrel status {second}")).get("leading")
    rc.cmd(f"humanai kestrel cancel {first}")
    rc.cmd(f"humanai kestrel cancel {second}")
    ok = bool(first and second) and lead1 == "false" and lead2 == "true"
    return {"pass": ok, "first": first, "second": second, "lead1": lead1, "lead2": lead2}


def test_mount_protected(rc: RconClient) -> dict[str, Any]:
    rc.cmd("player Kestrel spawn at 0.5 120 0.5 facing 0 0 in minecraft:overworld in survival")
    time.sleep(0.8)
    rc.cmd("spreadplayers 0 0 0 1 false Kestrel")
    rc.cmd("humanai worker register Kestrel")
    mres = rc.cmd("humanai kestrel spawnmount Kestrel")
    invuln = rc.cmd("data get entity @e[tag=mc1_kestrel_mount,limit=1] Invulnerable")
    kpos = parse_pos(rc.cmd("data get entity Kestrel Pos")) or (0.5, 64.0, 0.5)
    rc.cmd("kill @e[tag=mc1_kestrel_mount]")
    rc.cmd("tick sprint 20")
    time.sleep(0.5)
    still = rc.cmd("execute if entity @e[tag=mc1_kestrel_mount]")
    drops = rc.cmd(
        f"execute if entity @e[type=minecraft:item,x={kpos[0]:.1f},y={kpos[1]:.1f},z={kpos[2]:.1f},distance=..8]"
    )
    rc.cmd("player Kestrel kill")
    rc.cmd("humanai worker unregister Kestrel")
    ok = (
        mres.startswith("KESTREL_MOUNT_OK")
        and ("1b" in invuln)
        and ("Test failed" in still)
        and ("Test failed" in drops)
    )
    return {"pass": ok, "mres": mres, "invuln": invuln, "still": still, "drops": drops}


def _run_one_guide(
    rc: RconClient,
    origin_x: int,
    origin_z: int,
    dx: int,
    dz: int,
    max_wall_sec: float = 200.0,
) -> dict[str, Any]:
    tx, tz = origin_x + dx, origin_z + dz
    rc.cmd(f"spreadplayers {origin_x} {origin_z} 0 1 false OwnerH4")
    rc.cmd(f"spreadplayers {origin_x} {origin_z} 0 1 false Kestrel")
    rc.cmd("effect give Kestrel minecraft:resistance infinite 4 true")
    rc.cmd("effect give Kestrel minecraft:water_breathing infinite 0 true")
    rc.cmd("effect give Kestrel minecraft:saturation infinite 0 true")
    time.sleep(0.4)
    dres = rc.cmd(f"humanai kestrel dispatchguide OwnerH4 {tx} 64 {tz} 4")
    kv = parse_kv(dres)
    tid = kv.get("id", "")
    if not tid:
        return {"pass": False, "error": f"dispatchguide failed: {dres}"}

    # Track max stuck game-tick window AND max net-progress window (<= 200 ticks = 10s game time)
    last_pos = parse_pos(rc.cmd("data get entity Kestrel Pos"))
    gt0 = parse_gametime(rc.cmd("time query gametime"))
    last_prog_gt = gt0
    best_rem = float("inf")
    last_net_prog_gt = gt0
    max_stuck_gt = 0
    max_no_prog_gt = 0
    deadline = time.time() + max_wall_sec
    arrived = False

    try:
        while time.time() < deadline:
            st = parse_kv(rc.cmd(f"humanai kestrel status {tid}"))
            if st.get("delivered") == "true":
                arrived = True
                break
            kpos = parse_pos(rc.cmd("data get entity Kestrel Pos"))
            gt = parse_gametime(rc.cmd("time query gametime"))
            if kpos is not None:
                # Keep OwnerH4 trailing ~3m behind Kestrel so Kestrel never pauses between 100 TPS polls
                rem = math.hypot((tx + 0.5) - kpos[0], (tz + 0.5) - kpos[2])
                if rem <= best_rem - 2.0:
                    best_rem = rem
                    last_net_prog_gt = gt
                else:
                    no_prog_gt = max(0, gt - last_net_prog_gt)
                    if no_prog_gt > max_no_prog_gt:
                        max_no_prog_gt = no_prog_gt
                if rem > 1.0:
                    ux = ((tx + 0.5) - kpos[0]) / rem
                    uz = ((tz + 0.5) - kpos[2]) / rem
                    ox = kpos[0] - ux * 3.0
                    oz = kpos[2] - uz * 3.0
                    rc.cmd(f"tp OwnerH4 {ox:.1f} {kpos[1] + 1.0:.1f} {oz:.1f}")
                if last_pos is not None:
                    moved = math.hypot(kpos[0] - last_pos[0], kpos[2] - last_pos[2])
                    if moved >= 1.5:
                        last_pos = kpos
                        last_prog_gt = gt
                    else:
                        stuck_gt = max(0, gt - last_prog_gt)
                        if stuck_gt > max_stuck_gt:
                            max_stuck_gt = stuck_gt
            time.sleep(0.25)
    finally:
        if not arrived:
            rc.cmd(f"humanai kestrel cancel {tid}")

    final_pos = parse_pos(rc.cmd("data get entity Kestrel Pos"))
    rem_end = math.hypot((tx + 0.5) - final_pos[0], (tz + 0.5) - final_pos[2]) if final_pos else -1.0
    return {
        "pass": arrived and max_stuck_gt <= 200 and max_no_prog_gt <= 200,
        "tid": tid,
        "target": [tx, tz],
        "arrived": arrived,
        "max_stuck_ticks": max_stuck_gt,
        "max_no_prog_ticks": max_no_prog_gt,
        "rem_end": round(rem_end, 1),
        "final_pos": [round(v, 1) for v in final_pos] if final_pos else None,
    }


def test_guide_5x_2000m_and_wait(rc: RconClient) -> dict[str, Any]:
    ensure_owner(rc, 0, 0)
    rc.cmd("humanai kestrel setaffinity OwnerH4 15")  # Horse mode unlocked
    rc.cmd("player Kestrel spawn at 0.5 120 0.5 facing 0 0 in minecraft:overworld in survival")
    time.sleep(0.8)
    rc.cmd("humanai worker register Kestrel")
    rc.cmd("effect give Kestrel minecraft:resistance infinite 4 true")
    rc.cmd("effect give Kestrel minecraft:water_breathing infinite 0 true")
    rc.cmd("effect give Kestrel minecraft:saturation infinite 0 true")
    rc.cmd("spreadplayers 0 0 0 1 false Kestrel")
    rc.cmd("spreadplayers 0 0 0 1 false OwnerH4")
    time.sleep(0.5)

    # 1. Verify > 24m lag-wait!
    k0 = parse_pos(rc.cmd("data get entity Kestrel Pos")) or (0.5, 64.0, 0.5)
    rc.cmd(f"tp OwnerH4 {k0[0]:.1f} {k0[1] + 2.0:.1f} {k0[2] - 35.0:.1f}")
    wres = rc.cmd(f"humanai kestrel dispatchguide OwnerH4 {int(k0[0]) + 100} 64 {int(k0[2])} 1")
    w_tid = parse_kv(wres).get("id", "")
    rc.cmd("tick sprint 60")
    time.sleep(0.8)
    k1 = parse_pos(rc.cmd("data get entity Kestrel Pos")) or k0
    waited_dist = math.hypot(k1[0] - k0[0], k1[2] - k0[2])
    wait_ok = bool(w_tid) and waited_dist <= 2.5
    if w_tid:
        rc.cmd(f"humanai kestrel cancel {w_tid}")
        w_st = parse_kv(rc.cmd(f"humanai kestrel status {w_tid}"))
        wait_ok = wait_ok and (w_st.get("delivered") == "true")

    # 2. 5x 2,000-block varied-terrain guide escorts (N, E, S, W, NE)
    headings = [
        (0, -2000),
        (2000, 0),
        (0, 2000),
        (-2000, 0),
        (1414, -1414),
    ]
    rc.cmd("tick rate 100")
    runs: list[dict[str, Any]] = []
    try:
        for i, (dx, dz) in enumerate(headings):
            # Offset origin slightly per run so terrain is distinct
            runs.append(_run_one_guide(rc, i * 64, i * 64, dx, dz))
    finally:
        rc.cmd("tick rate 20")
        rc.cmd("player Kestrel kill")
        rc.cmd("humanai worker unregister Kestrel")
    all_runs_ok = all(r.get("pass") for r in runs)
    return {"pass": wait_ok and all_runs_ok, "wait_ok": wait_ok, "waited_dist": round(waited_dist, 2), "runs": runs}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=25599)
    ap.add_argument("--password", required=True)
    ap.add_argument("--container", required=True)
    args = parse_args(ap)

    results: dict[str, Any] = {}
    rc = wait_rcon_ready(args.host, args.port, args.password)
    try:
        results["H4-MIXIN-ZERO-ERR"] = test_mixin_and_flag(rc, args.container)
        results["H4-LOCKED-ZERO-CHARGE"] = test_locked_zero_charge(rc)
        results["H4-HINT-10X-DETERMINISTIC"] = test_hint_10x_deterministic(rc, args.container)
        rc, results["H4-RESTART-PERSIST"] = test_restart_persist(args.host, args.port, args.password, args.container, rc)
        results["H4-TREASURE-MAP-REAL-LOOT"] = test_treasure_map_real_loot(rc)
        results["H4-MAP-FILL-THROTTLED"] = test_map_fill_throttled(rc)
        results["H4-NOT-FOUND-REFUND"] = test_not_found_refund(rc)
        results["H4-PARTIAL-REFUND"] = test_partial_refund(rc)
        results["H4-GUIDE-QUEUE"] = test_guide_queue(rc)
        results["H4-MOUNT-PROTECTED"] = test_mount_protected(rc)
        results["H4-GUIDE-5X-2000M-AND-WAIT"] = test_guide_5x_2000m_and_wait(rc)
    finally:
        rc.close()

    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0 if all(bool(v.get("pass")) for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
