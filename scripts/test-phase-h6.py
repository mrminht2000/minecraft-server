#!/usr/bin/env python3
"""Live acceptance harness for Phase H6 (Bram v2) on an isolated MC 26.4.1 server.

Scenarios:
  1. H6-MIXIN-ZERO-ERR               : 0 Mixin errors; builder flag toggles cleanly.
  2. H6-PAYBOX-FLAT-CHARGE-AND-REFUND: worker charge (2 emerald blocks -> 14E fee, 4E credit), insufficient reject, refund.
  3. H6-NAVIGATOR-AND-SCAFFOLDING    : grandmaster watchtower built via NpcNavigator + scaffolding to Y+9, 0 scaffolding left.
  4. H6-OFFLINE-MOVE-AND-IDLE-LOGOUT : MOVE finishes while owner is offline (src=0, dst=initial), then Bram auto-logs out.
"""

from __future__ import annotations

import argparse
import json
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


def wait_rcon_ready(host: str, port: int, password: str, max_wait: float = 200.0) -> RconClient:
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


def docker_logs(container: str) -> str:
    proc = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=False)
    return proc.stdout + "\n" + proc.stderr


def is_online(rc: RconClient, name: str) -> bool:
    resp = rc.cmd("list")
    m = re.search(r"online:\s*(.*)$", resp, flags=re.IGNORECASE)
    if not m:
        return False
    target = name.lower()
    return any(tok.strip().lower() == target for tok in m.group(1).split(",") if tok.strip())


def kill_bot(rc: RconClient, name: str) -> None:
    rc.cmd(f"humanai builder cancel {name}")
    rc.cmd(f"humanai detach {name}")
    rc.cmd(f"player {name} kill")
    deadline = time.time() + 5.0
    resent = False
    start = time.time()
    while time.time() < deadline:
        if not is_online(rc, name):
            return
        if not resent and (time.time() - start) >= 2.0:
            rc.cmd(f"player {name} kill")
            resent = True
        time.sleep(0.2)


def spawn_bot(rc: RconClient, name: str, x: float, y: float, z: float, yaw: float = 0.0) -> None:
    if is_online(rc, name):
        kill_bot(rc, name)
    rc.cmd(f"player {name} spawn at {x} {y} {z} facing {yaw} 0 in minecraft:overworld in survival")
    deadline = time.time() + 5.0
    while time.time() < deadline:
        if is_online(rc, name):
            rc.cmd(f"tp {name} {x} {y} {z}")
            return
        time.sleep(0.2)
    raise RuntimeError(f"Bot {name} did not appear in player list within 5.0s")


def count_non_air(rc: RconClient, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int) -> int:
    total = 0
    for y in range(min(y1, y2), max(y1, y2) + 1):
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for z in range(min(z1, z2), max(z1, z2) + 1):
                if not rc.cmd(f"execute if block {x} {y} {z} minecraft:air").startswith("Test passed"):
                    total += 1
    return total


def count_block(rc: RconClient, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int, block: str) -> int:
    total = 0
    for y in range(min(y1, y2), max(y1, y2) + 1):
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for z in range(min(z1, z2), max(z1, z2) + 1):
                if rc.cmd(f"execute if block {x} {y} {z} {block}").startswith("Test passed"):
                    total += 1
    return total


def test_mixin_and_flag(rc: RconClient, container: str) -> dict[str, Any]:
    logs = docker_logs(container)
    bad = [
        ln for ln in logs.splitlines()
        if ("MixinApplyError" in ln or "MixinTransformerError" in ln)
        and ("error" in ln.lower() or "fail" in ln.lower())
    ]
    f_off = rc.cmd("humanai builder flag false")
    f_on = rc.cmd("humanai builder flag true")
    ok = len(bad) == 0 and "BRAM_V2_FLAG=false" in f_off and "BRAM_V2_FLAG=true" in f_on
    return {"pass": ok, "error_lines": bad[:10], "flag_off": f_off, "flag_on": f_on}


def test_paybox_flat_charge_and_refund(rc: RconClient) -> dict[str, Any]:
    rc.cmd("forceload add -16 -16 48 48")
    rc.cmd("setblock 2 -60 2 minecraft:chest")
    rc.cmd("item replace block 2 -60 2 container.0 with minecraft:emerald_block 2")
    created = rc.cmd("humanai worker create bram Bram OwnerH6")
    pay_set = rc.cmd('humanai worker setpaychest bram-ownerh6 "minecraft:overworld" 2 -60 2')
    charge1 = rc.cmd("humanai worker charge bram-ownerh6 14")
    chest_after = rc.cmd("data get block 2 -60 2 Items")
    charge2 = rc.cmd("humanai worker charge bram-ownerh6 10")
    refund1 = rc.cmd("humanai worker refund bram-ownerh6 14")
    ok = (
        created.startswith("CREATED id=bram-ownerh6")
        and pay_set.startswith("PAYCHEST_SET")
        and charge1 == "PAID fee=14 credit=4"
        and "minecraft:emerald_block" not in chest_after
        and charge2.startswith("ERR insufficient_funds")
        and refund1 == "REFUNDED fee=14 credit=18"
    )
    return {
        "pass": ok,
        "created": created,
        "pay_set": pay_set,
        "charge1": charge1,
        "chest_after": chest_after,
        "charge2": charge2,
        "refund1": refund1,
    }


def test_navigator_and_scaffolding(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 16, -60, 0
    rc.cmd(f"fill {ox - 4} {oy} {oz - 4} {ox + 10} {oy + 14} {oz + 10} minecraft:air")
    rc.cmd(f"setblock {ox - 2} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox - 2} {oy} {oz} container.0 with minecraft:cobblestone 64")
    rc.cmd(f"item replace block {ox - 2} {oy} {oz} container.1 with minecraft:cobblestone 64")
    rc.cmd(f"item replace block {ox - 2} {oy} {oz} container.2 with minecraft:oak_log 64")
    rc.cmd(f"item replace block {ox - 2} {oy} {oz} container.3 with minecraft:oak_planks 64")
    rc.cmd(f"item replace block {ox - 2} {oy} {oz} container.4 with minecraft:oak_planks 64")
    rc.cmd(f"item replace block {ox - 2} {oy} {oz} container.5 with minecraft:glass 64")
    rc.cmd(f"item replace block {ox - 2} {oy} {oz} container.6 with minecraft:lantern 16")
    spawn_bot(rc, "OwnerH6", ox, oy, oz)
    rc.cmd("humanai builder marker OwnerH6 pos1")
    spawn_bot(rc, "Bram", ox - 1, oy, oz + 2)
    rc.cmd("humanai worker register Bram")
    start_res = rc.cmd("humanai builder start Bram OwnerH6 blueprint grandmaster watchtower north")
    rc.cmd("tick rate 100")
    st = ""
    deadline = time.time() + 180.0
    while time.time() < deadline:
        st = rc.cmd("humanai builder status Bram")
        if st.strip() == "IDLE" or "PAUSED" in st:
            break
        time.sleep(0.5)
    rc.cmd("tick rate 20")
    lantern_ok = rc.cmd(f"execute if block {ox + 2} {oy + 9} {oz + 2} minecraft:lantern").startswith("Test passed")
    scaf_left = count_block(rc, ox - 4, oy, oz - 4, ox + 8, oy + 14, oz + 8, "minecraft:scaffolding")
    kill_bot(rc, "Bram")
    kill_bot(rc, "OwnerH6")
    ok = start_res.startswith("STARTED") and st.strip() == "IDLE" and lantern_ok and scaf_left == 0
    return {
        "pass": ok,
        "start": start_res,
        "final_status": st,
        "lantern_at_y9": lantern_ok,
        "scaffolding_left": scaf_left,
    }


def test_offline_move_and_idle_logout(rc: RconClient, container: str) -> dict[str, Any]:
    sx, sy, sz = 0, -60, 20
    dx, dy, dz = 12, -60, 20
    rc.cmd(f"fill {sx - 2} {sy} {sz - 2} {dx + 8} {sy + 8} {sz + 8} minecraft:air")
    # Small 3x3x3 oak house
    rc.cmd(f"fill {sx} {sy} {sz} {sx + 2} {sy + 2} {sz + 2} minecraft:oak_planks")
    rc.cmd(f"setblock {sx + 1} {sy + 1} {sz + 1} minecraft:air")
    init_blocks = count_non_air(rc, sx, sy, sz, sx + 2, sy + 2, sz + 2)
    log_start = len(docker_logs(container))

    spawn_bot(rc, "OwnerH6", sx, sy, sz)
    rc.cmd("humanai builder marker OwnerH6 pos1")
    rc.cmd(f"tp OwnerH6 {sx + 2} {sy + 2} {sz + 2}")
    rc.cmd("humanai builder marker OwnerH6 pos2")
    rc.cmd(f"tp OwnerH6 {dx} {dy} {dz}")
    rc.cmd("humanai builder marker OwnerH6 dest")
    spawn_bot(rc, "Bram", sx - 1, sy, sz)
    rc.cmd("humanai worker register Bram")
    start_res = rc.cmd("humanai builder start Bram OwnerH6 move grandmaster none north")

    # Disconnect owner immediately while MOVE runs!
    kill_bot(rc, "OwnerH6")
    owner_online_during = is_online(rc, "OwnerH6")

    rc.cmd("tick rate 100")
    st = ""
    deadline = time.time() + 120.0
    while time.time() < deadline:
        st = rc.cmd("humanai builder status Bram")
        if st.strip() == "IDLE" or "PAUSED" in st:
            break
        time.sleep(0.4)
    rc.cmd("tick rate 20")

    src_after = count_non_air(rc, sx, sy, sz, sx + 2, sy + 2, sz + 2)
    dst_after = count_non_air(rc, dx, dy, dz, dx + 2, dy + 2, dz + 2)

    # Give Bram > 40 ticks idle grace with owner offline so it logs itself out
    rc.cmd("tick sprint 100")
    time.sleep(1.5)
    bram_still_online = is_online(rc, "Bram")
    new_logs = docker_logs(container)[log_start:]
    logout_logged = "WORKER_IDLE_LOGOUT bram OwnerH6 bram" in new_logs

    rc.cmd("humanai worker stop bram-ownerh6")
    rc.cmd("forceload remove all")
    ok = (
        start_res.startswith("STARTED")
        and not owner_online_during
        and st.strip() == "IDLE"
        and src_after == 0
        and dst_after == init_blocks
        and not bram_still_online
        and logout_logged
    )
    return {
        "pass": ok,
        "start": start_res,
        "owner_online_during": owner_online_during,
        "final_status": st,
        "initial": init_blocks,
        "src_after": src_after,
        "dst_after": dst_after,
        "bram_online_after_idle": bram_still_online,
        "logout_logged": logout_logged,
    }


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
        for gr in (
            "gamerule doDaylightCycle false",
            "gamerule advance_time false",
            "gamerule doMobSpawning false",
            "gamerule spawn_mobs false",
            "gamerule doWeatherCycle false",
            "gamerule advance_weather false",
            "time set noon",
            "weather clear",
            "kill @e[type=minecraft:slime]",
        ):
            rc.cmd(gr)
        results["H6-MIXIN-ZERO-ERR"] = test_mixin_and_flag(rc, args.container)
        results["H6-PAYBOX-FLAT-CHARGE-AND-REFUND"] = test_paybox_flat_charge_and_refund(rc)
        results["H6-NAVIGATOR-AND-SCAFFOLDING"] = test_navigator_and_scaffolding(rc)
        results["H6-OFFLINE-MOVE-AND-IDLE-LOGOUT"] = test_offline_move_and_idle_logout(rc, args.container)
    finally:
        rc.close()

    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0 if all(bool(v.get("pass")) for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
