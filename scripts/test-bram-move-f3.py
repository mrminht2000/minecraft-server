#!/usr/bin/env python3
"""Automated RCON acceptance harness for Bram MOVE scenarios F-1 through F-7.

SAFETY:
- Run ONLY against a dedicated NON-PRODUCTION test Minecraft server.
- Requires explicit `--confirm-non-production` flag and refuses hostnames/containers
  matching the production stack (`minecraft-server-k9wwdh`).
- Uses Python standard library only (zero external dependencies).
"""

from __future__ import annotations

import argparse
import random
import re
import socket
import struct
import subprocess
import sys
import time
from typing import Callable


PACKET_AUTH = 3
PACKET_EXEC = 2


class RconClient:
    def __init__(self, host: str, port: int, password: str, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self._req_id = 1
        self._sock: socket.socket | None = None

    def connect(self) -> None:
        self.close()
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        self._sock = sock
        rid = self._send(PACKET_AUTH, self.password)
        resp_id, _ = self._recv()
        if resp_id == -1 or resp_id != rid:
            self.close()
            raise RuntimeError("RCON authentication failed")

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _send(self, pkt_type: int, payload: str) -> int:
        assert self._sock is not None
        self._req_id += 1
        rid = self._req_id
        body = struct.pack("<ii", rid, pkt_type) + payload.encode("utf-8") + b"\x00\x00"
        self._sock.sendall(struct.pack("<i", len(body)) + body)
        return rid

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("RCON connection closed")
            buf.extend(chunk)
        return bytes(buf)

    def _recv(self) -> tuple[int, str]:
        (pkt_len,) = struct.unpack("<i", self._recv_exact(4))
        data = self._recv_exact(pkt_len)
        rid, _ptype = struct.unpack("<ii", data[:8])
        return rid, data[8:-2].decode("utf-8", errors="replace")

    def cmd(self, command: str) -> str:
        if self._sock is None:
            self.connect()
        rid = self._send(PACKET_EXEC, command)
        while True:
            resp_id, body = self._recv()
            if resp_id == rid:
                return body


def parse_audit(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for tok in raw.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def count_region_units(rcon: RconClient, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int) -> int:
    """Count non-air blocks normalized to vanilla unenchanted iron-pickaxe drop units."""
    total = 0
    for y in range(min(y1, y2), max(y1, y2) + 1):
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for z in range(min(z1, z2), max(z1, z2) + 1):
                if rcon.cmd(f"execute if block {x} {y} {z} minecraft:air").startswith("Test passed"):
                    continue
                if rcon.cmd(f"execute if block {x} {y} {z} minecraft:oak_door[half=upper]").startswith("Test passed"):
                    continue
                if rcon.cmd(f"execute if block {x} {y} {z} minecraft:red_bed[part=head]").startswith("Test passed"):
                    continue
                if rcon.cmd(f"execute if block {x} {y} {z} minecraft:oak_slab[type=double]").startswith("Test passed"):
                    total += 2
                elif rcon.cmd(f"execute if block {x} {y} {z} minecraft:white_candle[candles=3]").startswith("Test passed"):
                    total += 3
                else:
                    total += 1
    return total


def parse_chest_items_count(raw: str) -> int:
    """Sum item counts from MC 26.4.1 `data get block x y z Items` SNBT output."""
    if not raw or "has the following block data:" not in raw:
        return 0
    payload = raw.split("has the following block data:", 1)[1].strip()
    if payload in {"[]", ""}:
        return 0
    total = 0
    for compound in re.findall(r"\{[^{}]*\}", payload):
        if "id:" not in compound:
            continue
        m_cnt = re.search(r"\bcount:\s*(\d+)", compound)
        total += int(m_cnt.group(1)) if m_cnt else 1
    return total


def count_refund_chest_items(rcon: RconClient, centers: list[tuple[int, int, int]], radius: int = 4) -> int:
    """Find any chests placed near refund anchors and sum their contained item counts."""
    visited: set[tuple[int, int, int]] = set()
    total = 0
    for cx, cy, cz in centers:
        for y in range(cy - 2, cy + 3):
            for x in range(cx - radius, cx + radius + 1):
                for z in range(cz - radius, cz + radius + 1):
                    pos = (x, y, z)
                    if pos in visited:
                        continue
                    visited.add(pos)
                    if rcon.cmd(f"execute if block {x} {y} {z} minecraft:chest").startswith("Test passed"):
                        raw = rcon.cmd(f"data get block {x} {y} {z} Items")
                        total += parse_chest_items_count(raw)
    return total


def check_conservation(
    initial: int,
    src: int,
    dst: int,
    escrow: int,
    chest_items: int,
    *,
    max_loss: int = 0,
) -> tuple[bool, int, int]:
    """Return `(ok, dupe, loss)`. Fails immediately if even 1 extra unit exists (`dupe > 0`)."""
    total = src + dst + escrow + chest_items
    dupe = total - initial
    loss = initial - total
    return (dupe <= 0 and 0 <= loss <= max_loss), dupe, loss


def save_all_flush(rcon: RconClient) -> None:
    rcon.cmd("save-all flush")
    time.sleep(0.5)


def ensure_actors_online(
    rcon: RconClient,
    owner: str,
    bot: str,
    base_x: int,
    base_y: int,
    base_z: int,
    timeout_s: float = 30.0,
) -> None:
    """Ensure owner and bot fake players are spawned and listed online before resuming MOVE."""
    online_raw = rcon.cmd("list")
    if owner not in online_raw:
        rcon.cmd(f"player {owner} spawn at {base_x} {base_y} {base_z} facing 0 0 in minecraft:overworld in survival")
    if bot not in online_raw:
        rcon.cmd(f"player {bot} spawn at {base_x + 2} {base_y} {base_z} facing 0 0 in minecraft:overworld in survival")
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        online_raw = rcon.cmd("list")
        if owner in online_raw and bot in online_raw:
            return
        time.sleep(0.5)
    raise RuntimeError(f"Actors not online before resume: owner={owner} bot={bot} list={online_raw!r}")


def count_dropped_items(rcon: RconClient, cx: int, cy: int, cz: int, radius: int = 40) -> int:
    raw = rcon.cmd(f"execute if entity @e[type=minecraft:item,x={cx},y={cy},z={cz},distance=..{radius}]")
    m = re.search(r"count:\s*(\d+)", raw)
    if m:
        return int(m.group(1))
    return 0 if raw.startswith("Test failed") else 1


def build_test_house(rcon: RconClient, ox: int, oy: int, oz: int) -> int:
    """Build a ~300-block test house including doors, torches, ladders, rails, double slabs, candles, and beds."""
    rcon.cmd(f"forceload add {ox - 6} {oz - 6} {ox + 12} {oz + 12}")
    rcon.cmd(f"fill {ox - 6} {oy - 1} {oz - 6} {ox + 12} {oy - 1} {oz + 12} minecraft:grass_block")
    rcon.cmd(f"fill {ox} {oy} {oz} {ox + 10} {oy + 10} {oz + 10} minecraft:air")
    # 10x6x10 stone + plank shell (~475 blocks / 575 drop units)
    stone_res = rcon.cmd(f"fill {ox} {oy} {oz} {ox + 9} {oy} {oz + 9} minecraft:stone")
    if "not loaded" in stone_res.lower():
        raise RuntimeError(f"build_test_house chunk not loaded at ({ox},{oy},{oz}): {stone_res!r}")
    rcon.cmd(f"fill {ox} {oy + 1} {oz} {ox + 9} {oy + 4} {oz + 9} minecraft:oak_planks hollow")
    rcon.cmd(f"fill {ox} {oy + 5} {oz} {ox + 9} {oy + 5} {oz + 9} minecraft:oak_slab[type=double]")
    # Doorway with oak door
    rcon.cmd(f"setblock {ox + 4} {oy + 1} {oz} minecraft:oak_door[half=lower,facing=south]")
    rcon.cmd(f"setblock {ox + 4} {oy + 2} {oz} minecraft:oak_door[half=upper,facing=south]")
    # Bed (primary foot + secondary head)
    rcon.cmd(f"setblock {ox + 2} {oy + 1} {oz + 7} minecraft:red_bed[part=foot,facing=south]")
    rcon.cmd(f"setblock {ox + 2} {oy + 1} {oz + 8} minecraft:red_bed[part=head,facing=south]")
    # Torches, ladders, rails, multi-candle
    rcon.cmd(f"setblock {ox + 2} {oy + 2} {oz + 1} minecraft:wall_torch[facing=south]")
    rcon.cmd(f"setblock {ox + 7} {oy + 2} {oz + 1} minecraft:wall_torch[facing=south]")
    rcon.cmd(f"setblock {ox + 1} {oy + 1} {oz + 3} minecraft:ladder[facing=east]")
    rcon.cmd(f"setblock {ox + 1} {oy + 2} {oz + 3} minecraft:ladder[facing=east]")
    rcon.cmd(f"setblock {ox + 5} {oy + 1} {oz + 4} minecraft:rail[shape=north_south]")
    rcon.cmd(f"setblock {ox + 5} {oy + 1} {oz + 5} minecraft:rail[shape=north_south]")
    rcon.cmd(f"setblock {ox + 7} {oy + 1} {oz + 7} minecraft:white_candle[candles=3,lit=false]")
    rcon.cmd(f"kill @e[type=minecraft:item,x={ox + 5},y={oy + 3},z={oz + 5},distance=..30]")
    rcon.cmd(f"kill @e[type=minecraft:villager,x={ox + 5},y={oy + 3},z={oz + 5},distance=..45]")
    save_all_flush(rcon)
    units = count_region_units(rcon, ox, oy, oz, ox + 9, oy + 5, oz + 9)
    rcon.cmd(f"forceload remove {ox - 6} {oz - 6} {ox + 12} {oz + 12}")
    return units


def start_move_job(
    rcon: RconClient,
    owner: str,
    bot: str,
    src_a: tuple[int, int, int],
    src_b: tuple[int, int, int],
    dst: tuple[int, int, int],
    tier: str = "grandmaster",
) -> str:
    rcon.cmd(f"tp {owner} {src_a[0]} {src_a[1]} {src_a[2]}")
    rcon.cmd(f"humanai builder marker {owner} pos1")
    rcon.cmd(f"tp {owner} {src_b[0]} {src_b[1]} {src_b[2]}")
    rcon.cmd(f"humanai builder marker {owner} pos2")
    rcon.cmd(f"tp {owner} {dst[0]} {dst[1]} {dst[2]}")
    rcon.cmd(f"humanai builder marker {owner} dest")
    rcon.cmd(f"tp {bot} {src_a[0] - 2} {src_a[1]} {src_a[2]}")
    res = rcon.cmd(f"humanai builder start {bot} {owner} move {tier} none north")
    # Step owner outside the destination footprint so rebuilt walls cannot suffocate the fake player.
    rcon.cmd(f"tp {owner} {dst[0] - 2} {dst[1]} {dst[2] - 2}")
    return res


def is_move_started(res: str) -> bool:
    return bool(res) and ("ERR" not in res) and res.startswith("STARTED")


def is_move_resumed(res: str) -> bool:
    return bool(res) and ("ERR" not in res) and res.startswith("RESUMED")


def wait_for_pct(
    rcon: RconClient,
    bot: str,
    target_pct: int,
    timeout_s: float = 120.0,
    *,
    tick_rate: int = 20,
) -> tuple[dict[str, str], bool]:
    """Poll until job is IDLE or (for target_pct < 100) reaches `target_pct`. Returns `(audit, reached)`."""
    deadline = time.time() + timeout_s
    if tick_rate > 20:
        rcon.cmd(f"tick rate {tick_rate}")
    try:
        while True:
            st = rcon.cmd(f"humanai builder status {bot}")
            audit = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
            m = re.search(r"\((\d+)%\)", st)
            if st.startswith("IDLE") or (target_pct < 100 and m and int(m.group(1)) >= target_pct):
                return audit, True
            if time.time() >= deadline:
                return audit, False
            time.sleep(0.5)
    finally:
        if tick_rate > 20:
            try:
                rcon.cmd("tick rate 20")
            except Exception:
                pass


def wait_for_autosave_and_pct(
    rcon: RconClient,
    bot: str,
    container: str,
    mtime_before: float,
    target_pct: int,
    timeout_s: float = 420.0,
    *,
    tick_rate: int = 20,
) -> tuple[bool, int, bool, str]:
    """Wait at `tick_rate` until natural autosave updates the ledger during MOVE AND `target_pct` is reached."""
    autosave_detected = False
    autosave_pct = -1
    reached = False
    last_mode = ""
    deadline = time.time() + timeout_s
    if tick_rate > 20:
        rcon.cmd(f"tick rate {tick_rate}")
    try:
        while time.time() < deadline:
            st = rcon.cmd(f"humanai builder status {bot}")
            audit = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
            last_mode = audit.get("mode", "")
            m = re.search(r"\((\d+)%\)", st)
            cur_pct = int(m.group(1)) if m else 0
            cur_mtime = get_ledger_mtime(container)
            if not autosave_detected and cur_mtime > mtime_before and last_mode == "MOVE" and cur_pct >= 10:
                autosave_detected = True
                autosave_pct = cur_pct
                print(f"[AUTOSAVE-DETECTED] F-10b pct={autosave_pct}%", flush=True)
            if st.startswith("IDLE"):
                break
            if autosave_detected and cur_pct >= target_pct and last_mode == "MOVE":
                reached = True
                break
            time.sleep(0.5)
    finally:
        if tick_rate > 20:
            try:
                rcon.cmd("tick rate 20")
            except Exception:
                pass
    return autosave_detected, autosave_pct, reached, last_mode


def docker_restart_or_kill(container: str, hard_kill: bool, wait_ready: Callable[[], None]) -> None:
    cmd = ["docker", "kill", "-s", "SIGKILL", container] if hard_kill else ["docker", "restart", container]
    subprocess.run(cmd, check=True)
    if hard_kill:
        subprocess.run(["docker", "start", container], check=True)
    wait_ready()


def get_ledger_mtime(container: str) -> float:
    """Return mtime epoch seconds of `/data/world/mc1-builder-jobs.nbt`, or 0.0 if absent."""
    try:
        proc = subprocess.run(
            ["docker", "exec", container, "stat", "-c", "%Y", "/data/world/mc1-builder-jobs.nbt"],
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        if proc.returncode == 0 and proc.stdout.strip().isdigit():
            return float(proc.stdout.strip())
    except Exception:
        pass
    return 0.0


def get_autosave_age_s(container: str, boot_ts: float) -> tuple[str, float]:
    """Return `(label, seconds)` since last ledger autosave (or since server boot if no ledger yet)."""
    mtime = get_ledger_mtime(container)
    if mtime >= boot_ts - 2.0:
        age = max(0.0, time.time() - mtime)
        return f"autosave={age:.1f}s", age
    age = max(0.0, time.time() - boot_ts)
    return f"no_autosave_yet(boot={age:.1f}s)", age


def count_block_matches(rcon: RconClient, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int, block_id: str) -> int:
    total = 0
    for y in range(min(y1, y2), max(y1, y2) + 1):
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for z in range(min(z1, z2), max(z1, z2) + 1):
                if rcon.cmd(f"execute if block {x} {y} {z} {block_id}").startswith("Test passed"):
                    total += 1
    return total


def parse_only_set(raw: str) -> set[str]:
    if not raw or not raw.strip():
        return set()
    return {tok.strip().upper() for tok in raw.split(",") if tok.strip()}


def want_scenario(only_set: set[str], sid: str) -> bool:
    return not only_set or sid.upper() in only_set


def count_specific_item_in_chests(rcon: RconClient, centers: list[tuple[int, int, int]], item_id: str, radius: int = 4) -> int:
    """Count total stacks of a specific item ID inside nearby chests."""
    visited: set[tuple[int, int, int]] = set()
    total = 0
    for cx, cy, cz in centers:
        for y in range(cy - 2, cy + 3):
            for x in range(cx - radius, cx + radius + 1):
                for z in range(cz - radius, cz + radius + 1):
                    pos = (x, y, z)
                    if pos in visited:
                        continue
                    visited.add(pos)
                    if rcon.cmd(f"execute if block {x} {y} {z} minecraft:chest").startswith("Test passed"):
                        raw = rcon.cmd(f"data get block {x} {y} {z} Items")
                        if raw and "has the following block data:" in raw:
                            payload = raw.split("has the following block data:", 1)[1].strip()
                            for compound in re.findall(r"\{[^{}]*\}", payload):
                                if f'id: "{item_id}"' in compound:
                                    m_cnt = re.search(r"\bcount:\s*(\d+)", compound)
                                    total += int(m_cnt.group(1)) if m_cnt else 1
    return total


def wait_random_before_kill(container: str, boot_ts: float, tag: str, *, min_s: int = 15, max_s: int = 60, max_boot_age_s: float | None = None) -> tuple[int, str]:
    """Wait 15-60s randomly (no save-all!) before SIGKILL and print timing relative to last autosave."""
    wait_s = random.randint(min_s, max_s)
    if max_boot_age_s is not None:
        rem = int(max_boot_age_s - (time.time() - boot_ts))
        wait_s = max(15, min(wait_s, rem))
    time.sleep(wait_s)
    as_label, _ = get_autosave_age_s(container, boot_ts)
    print(f"[KILL-TIMING] {tag} wait_s={wait_s} {as_label}", flush=True)
    return wait_s, as_label


def verify_after_sigkill(
    rcon: RconClient,
    owner: str,
    bot: str,
    ox: int,
    oy: int,
    oz: int,
    dx: int,
    dz: int,
    init_units: int,
    base_pos: tuple[int, int, int],
    *,
    max_loss: int = 5,
    extra_note: str = "",
    tick_rate: int = 20,
) -> tuple[bool, str]:
    """Check conservation after SIGKILL (handles both resumed autosaved jobs and clean pre-autosave rollbacks)."""
    ensure_actors_online(rcon, owner, bot, ox - 5, oy, oz - 5)
    resume = rcon.cmd(f"humanai builder resume {bot}")
    if is_move_resumed(resume):
        audit, reached = wait_for_pct(rcon, bot, 100, timeout_s=420.0, tick_rate=tick_rate)
        src = count_region_units(rcon, ox, oy, oz, ox + 9, oy + 5, oz + 9)
        dst = count_region_units(rcon, dx, oy, dz, dx + 9, oy + 5, dz + 9)
        esc = int(audit.get("escrow", "0") or 0)
        chest = count_refund_chest_items(rcon, [(ox - 5, oy, oz - 5), (ox - 2, oy, oz), (ox + 5, oy, oz + 5), (dx - 2, oy, dz - 2), base_pos])
        ok, dupe, loss = check_conservation(init_units, src, dst, esc, chest, max_loss=max_loss)
        ok = ok and reached and (src == 0) and (init_units - max_loss <= dst <= init_units) and (esc == 0)
        return ok, f"mode=resumed,reached={reached},src={src},dst={dst},dupe={dupe},loss={loss}{extra_note}"
    if "ERR no_job" in resume:
        # Clean rollback to pre-autosave state: no job ledger existed yet, so world must still conserve all blocks!
        src = count_region_units(rcon, ox, oy, oz, ox + 9, oy + 5, oz + 9)
        dst = count_region_units(rcon, dx, oy, dz, dx + 9, oy + 5, dz + 9)
        chest = count_refund_chest_items(rcon, [(ox - 5, oy, oz - 5), (ox - 2, oy, oz), (ox + 5, oy, oz + 5), (dx - 2, oy, dz - 2), base_pos])
        ok, dupe, loss = check_conservation(init_units, src, dst, 0, chest, max_loss=max_loss)
        return ok, f"mode=rolled_back,src={src},dst={dst},chest={chest},dupe={dupe},loss={loss}{extra_note}"
    return False, f"resume_failed={resume.strip()}{extra_note}"


def clear_dest_box(rcon: RconClient, dx: int, oy: int, dz: int) -> None:
    rcon.cmd(f"forceload add {dx} {dz} {dx + 9} {dz + 9}")
    rcon.cmd(f"fill {dx} {oy} {dz} {dx + 9} {oy + 5} {dz + 9} minecraft:air")
    rcon.cmd(f"forceload remove {dx} {dz} {dx + 9} {dz + 9}")


def run_suite(args: argparse.Namespace) -> list[tuple[str, str, str]]:
    rcon = RconClient(args.host, args.port, args.password)
    results: list[tuple[str, str, str]] = []
    owner = args.owner
    bot = args.bot
    tick_rate = max(20, int(getattr(args, "tick_rate", 20)))
    only = parse_only_set(getattr(args, "only", ""))
    f11_max_loss = int(getattr(args, "f11_max_loss", 15))

    def wait_ready() -> None:
        rcon.close()
        deadline = time.time() + 180.0
        while time.time() < deadline:
            try:
                rcon.connect()
                rcon.cmd("list")
                return
            except Exception:
                time.sleep(2.0)
        raise RuntimeError("Test server did not come back ready after restart")

    rcon.connect()
    boot_ts = time.time()
    # Ensure a solid landing pad exists at base_y-1 before spawning survival actors (e.g. flat worlds at y=-60).
    rcon.cmd(f"forceload add {args.base_x - 2} {args.base_z - 2} {args.base_x + 12} {args.base_z + 12}")
    rcon.cmd(f"fill {args.base_x - 2} {args.base_y - 1} {args.base_z - 2} {args.base_x + 12} {args.base_y - 1} {args.base_z + 12} minecraft:grass_block")
    rcon.cmd(f"fill {args.base_x - 2} {args.base_y} {args.base_z - 2} {args.base_x + 12} {args.base_y + 3} {args.base_z + 12} minecraft:air")
    rcon.cmd(f"forceload remove {args.base_x - 2} {args.base_z - 2} {args.base_x + 12} {args.base_z + 12}")
    rcon.cmd(f"player {owner} spawn at {args.base_x} {args.base_y} {args.base_z} facing 0 0 in minecraft:overworld in survival")
    rcon.cmd(f"player {bot} spawn at {args.base_x + 2} {args.base_y} {args.base_z} facing 0 0 in minecraft:overworld in survival")
    ensure_actors_online(rcon, owner, bot, args.base_x, args.base_y, args.base_z)

    # F-1: ~300-block move with doors, torches, ladders, rails, double slabs, candles, beds -> 0 dropped items, 0 dupe
    ox, oy, oz = args.base_x, args.base_y, args.base_z
    dx, dz = ox + 40, oz
    if want_scenario(only, "F-1"):
        initial = build_test_house(rcon, ox, oy, oz)
        rcon.cmd(f"fill {dx} {oy} {dz} {dx + 9} {oy + 5} {dz + 9} minecraft:air")
        rcon.cmd(f"kill @e[type=minecraft:item,x={dx + 5},y={oy + 2},z={dz + 5},distance=..45]")
        rcon.cmd(f"kill @e[type=minecraft:chicken,x={dx + 5},y={oy + 2},z={dz + 5},distance=..45]")
        start1 = start_move_job(rcon, owner, bot, (ox, oy, oz), (ox + 9, oy + 5, oz + 9), (dx, oy, dz))
        if not is_move_started(start1):
            results.append(("F-1", "lỗi", f"start_failed={start1.strip()}"))
        else:
            audit1, reached1 = wait_for_pct(rcon, bot, 100, timeout_s=420.0, tick_rate=tick_rate)
            time.sleep(1.5)
            src1 = count_region_units(rcon, ox, oy, oz, ox + 9, oy + 5, oz + 9)
            dst1 = count_region_units(rcon, dx, oy, dz, dx + 9, oy + 5, dz + 9)
            esc1 = int(audit1.get("escrow", "0") or 0)
            chest1 = count_refund_chest_items(rcon, [(dx, oy, dz), (ox + 5, oy, oz + 5)])
            dropped = count_dropped_items(rcon, dx + 5, oy + 2, dz + 5)
            ok_f1, dupe1, loss1 = check_conservation(initial, src1, dst1, esc1, chest1, max_loss=0)
            ok_f1 = ok_f1 and reached1 and (src1 == 0) and (dst1 == initial) and (esc1 == 0) and (dropped == 0)
            results.append((
                "F-1",
                "đạt" if ok_f1 else "lỗi",
                f"reached={reached1} initial={initial} src={src1} dst={dst1} escrow={esc1} chest={chest1} dupe={dupe1} loss={loss1} dropped={dropped}",
            ))

    # F-2: Owner mines 10 blocks mid-MOVE -> destination missing exact 10 blocks, source 0, 0 dupe
    ox2 = args.base_x + 120
    dx2 = ox2 + 40
    if want_scenario(only, "F-2"):
        initial2 = build_test_house(rcon, ox2, oy, oz)
        rcon.cmd(f"fill {dx2} {oy} {dz} {dx2 + 9} {oy + 5} {dz + 9} minecraft:air")
        start2 = start_move_job(rcon, owner, bot, (ox2, oy, oz), (ox2 + 9, oy + 5, oz + 9), (dx2, oy, dz))
        if not is_move_started(start2):
            results.append(("F-2", "lỗi", f"start_failed={start2.strip()}"))
        else:
            # Mine 10 plain stone blocks along back row (oz+9) so no door/attached block pops off.
            for i in range(10):
                rcon.cmd(f"setblock {ox2 + i} {oy} {oz + 9} minecraft:air")
            audit2, reached2 = wait_for_pct(rcon, bot, 100, timeout_s=420.0, tick_rate=tick_rate)
            src2 = count_region_units(rcon, ox2, oy, oz, ox2 + 9, oy + 5, oz + 9)
            dst2 = count_region_units(rcon, dx2, oy, dz, dx2 + 9, oy + 5, dz + 9)
            esc2 = int(audit2.get("escrow", "0") or 0)
            chest2 = count_refund_chest_items(rcon, [(dx2, oy, dz), (ox2 + 5, oy, oz + 5)])
            ok_f2, dupe2, loss2 = check_conservation(initial2 - 10, src2, dst2, esc2, chest2, max_loss=0)
            ok_f2 = ok_f2 and reached2 and (src2 == 0) and (dst2 == initial2 - 10) and (esc2 == 0)
            results.append((
                "F-2",
                "đạt" if ok_f2 else "lỗi",
                f"reached={reached2} expected={initial2 - 10} src={src2} dst={dst2} escrow={esc2} chest={chest2} dupe={dupe2} loss={loss2}",
            ))

    # F-3: Cancel at 50% -> blocks must have left source, refund chest non-empty, exact conservation
    ox3 = args.base_x + 240
    dx3 = ox3 + 40
    if want_scenario(only, "F-3"):
        initial3 = build_test_house(rcon, ox3, oy, oz)
        rcon.cmd(f"fill {dx3} {oy} {dz} {dx3 + 9} {oy + 5} {dz + 9} minecraft:air")
        start3 = start_move_job(rcon, owner, bot, (ox3, oy, oz), (ox3 + 9, oy + 5, oz + 9), (dx3, oy, dz))
        if not is_move_started(start3):
            results.append(("F-3", "lỗi", f"start_failed={start3.strip()}"))
        else:
            audit3_pre, reached3 = wait_for_pct(rcon, bot, 50, timeout_s=420.0, tick_rate=tick_rate)
            mode3_ok = audit3_pre.get("mode") == "MOVE"
            src3_pre = count_region_units(rcon, ox3, oy, oz, ox3 + 9, oy + 5, oz + 9)
            rcon.cmd(f"humanai builder cancel {bot}")
            audit3 = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
            src3 = count_region_units(rcon, ox3, oy, oz, ox3 + 9, oy + 5, oz + 9)
            dst3 = count_region_units(rcon, dx3, oy, dz, dx3 + 9, oy + 5, dz + 9)
            esc3 = int(audit3.get("escrow", "0") or 0)
            chest3 = count_refund_chest_items(rcon, [(dx3, oy, dz), (ox3 + 5, oy, oz + 5)])
            ok_f3, dupe3, loss3 = check_conservation(initial3, src3, dst3, esc3, chest3, max_loss=0)
            ok_f3 = ok_f3 and reached3 and mode3_ok and (src3_pre < initial3) and (chest3 > 0)
            results.append((
                "F-3",
                "đạt" if ok_f3 else "lỗi",
                f"reached={reached3} mode_ok={mode3_ok} initial={initial3} src_pre={src3_pre} src={src3} dst={dst3} escrow={esc3} chest={chest3} dupe={dupe3} loss={loss3}",
            ))

    # F-4: Clean restart at 10%, 50%, 90%
    if args.container:
        if want_scenario(only, "F-4"):
            ok_f4 = True
            notes4: list[str] = []
            for idx, pct in enumerate((10, 50, 90)):
                ox4 = args.base_x + 360 + idx * 80
                dx4 = ox4 + 40
                init4 = build_test_house(rcon, ox4, oy, oz)
                rcon.cmd(f"fill {dx4} {oy} {dz} {dx4 + 9} {oy + 5} {dz + 9} minecraft:air")
                start4 = start_move_job(rcon, owner, bot, (ox4, oy, oz), (ox4 + 9, oy + 5, oz + 9), (dx4, oy, dz))
                if not is_move_started(start4):
                    ok_f4 = False
                    notes4.append(f"{pct}%:start_failed={start4.strip()}")
                    continue
                audit4_pre, reached4_pre = wait_for_pct(rcon, bot, pct, timeout_s=420.0, tick_rate=tick_rate)
                if not reached4_pre or audit4_pre.get("mode") != "MOVE":
                    ok_f4 = False
                    notes4.append(f"{pct}%:pre_not_running(reached={reached4_pre},mode={audit4_pre.get('mode')})")
                    continue
                save_all_flush(rcon)
                docker_restart_or_kill(args.container, hard_kill=False, wait_ready=wait_ready)
                ensure_actors_online(rcon, owner, bot, ox4 - 5, oy, oz - 5)
                resume4 = rcon.cmd(f"humanai builder resume {bot}")
                if not is_move_resumed(resume4):
                    ok_f4 = False
                    notes4.append(f"{pct}%:resume_failed={resume4.strip()}")
                    continue
                audit4, reached4 = wait_for_pct(rcon, bot, 100, timeout_s=420.0, tick_rate=tick_rate)
                src4 = count_region_units(rcon, ox4, oy, oz, ox4 + 9, oy + 5, oz + 9)
                dst4 = count_region_units(rcon, dx4, oy, dz, dx4 + 9, oy + 5, dz + 9)
                esc4 = int(audit4.get("escrow", "0") or 0)
                chest4 = count_refund_chest_items(rcon, [(ox4 - 5, oy, oz - 5), (ox4 - 2, oy, oz), (ox4 + 5, oy, oz + 5), (args.base_x, args.base_y, args.base_z)])
                ok_one, dupe4, loss4 = check_conservation(init4, src4, dst4, esc4, chest4, max_loss=0)
                ok_one = ok_one and reached4 and (src4 == 0) and (dst4 == init4) and (esc4 == 0)
                ok_f4 = ok_f4 and ok_one
                notes4.append(f"{pct}%:reached={reached4},src={src4},dst={dst4},dupe={dupe4},loss={loss4}")
            results.append(("F-4", "đạt" if ok_f4 else "lỗi", ", ".join(notes4)))

        # F-5: SIGKILL at 10%, 50%, 90%, 3 runs each (NO save-all! Random 15-60s wait after milestone!)
        if want_scenario(only, "F-5"):
            ok_f5 = True
            notes5: list[str] = []
            for pct_idx, pct in enumerate((10, 50, 90)):
                for run_i in range(3):
                    ox5 = args.base_x + 700 + pct_idx * 240 + run_i * 80
                    dx5 = ox5 + 40
                    init5 = build_test_house(rcon, ox5, oy, oz)
                    clear_dest_box(rcon, dx5, oy, dz)
                    start5 = start_move_job(rcon, owner, bot, (ox5, oy, oz), (ox5 + 9, oy + 5, oz + 9), (dx5, oy, dz))
                    if not is_move_started(start5):
                        ok_f5 = False
                        notes5.append(f"{pct}%#{run_i + 1}:start_failed={start5.strip()}")
                        continue
                    audit5_pre, reached5_pre = wait_for_pct(rcon, bot, pct, timeout_s=420.0, tick_rate=tick_rate)
                    if not reached5_pre or audit5_pre.get("mode") != "MOVE":
                        ok_f5 = False
                        notes5.append(f"{pct}%#{run_i + 1}:pre_not_running(reached={reached5_pre},mode={audit5_pre.get('mode')})")
                        continue
                    wait_s5, as5 = wait_random_before_kill(args.container, boot_ts, f"F-5/{pct}%#{run_i + 1}")
                    docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                    boot_ts = time.time()
                    ok_one, detail_one = verify_after_sigkill(
                        rcon, owner, bot, ox5, oy, oz, dx5, dz, init5, (args.base_x, args.base_y, args.base_z),
                        max_loss=5, extra_note=f",wait={wait_s5}s,{as5}", tick_rate=tick_rate,
                    )
                    ok_f5 = ok_f5 and ok_one
                    notes5.append(f"{pct}%#{run_i + 1}:{detail_one}")
            results.append(("F-5", "đạt" if ok_f5 else "lỗi", ", ".join(notes5)))

        # F-5b: No save-all, random 15-60s delay at 10%/50%/90% + 1 extra run guaranteed before first autosave (< 240s)
        if want_scenario(only, "F-5b"):
            ok_f5b = True
            notes5b: list[str] = []
            for idx_b, (label_b, pct_b, force_before_first) in enumerate([
                ("10%", 10, False),
                ("50%", 50, False),
                ("90%", 90, False),
                ("pre_first_autosave", 15, True),
            ]):
                ox5b = args.base_x + 1500 + idx_b * 80
                dx5b = ox5b + 40
                if force_before_first:
                    # Fresh clean restart so we guarantee killing strictly before the first 300s autosave.
                    docker_restart_or_kill(args.container, hard_kill=False, wait_ready=wait_ready)
                    boot_ts = time.time()
                    ensure_actors_online(rcon, owner, bot, ox5b - 5, oy, oz - 5)
                init5b = build_test_house(rcon, ox5b, oy, oz)
                clear_dest_box(rcon, dx5b, oy, dz)
                start5b = start_move_job(rcon, owner, bot, (ox5b, oy, oz), (ox5b + 9, oy + 5, oz + 9), (dx5b, oy, dz))
                if not is_move_started(start5b):
                    ok_f5b = False
                    notes5b.append(f"{label_b}:start_failed={start5b.strip()}")
                    continue
                audit5b_pre, reached5b_pre = wait_for_pct(rcon, bot, pct_b, timeout_s=420.0, tick_rate=tick_rate)
                if not reached5b_pre or audit5b_pre.get("mode") != "MOVE":
                    ok_f5b = False
                    notes5b.append(f"{label_b}:pre_not_running(reached={reached5b_pre},mode={audit5b_pre.get('mode')})")
                    continue
                wait_sb, as_b = wait_random_before_kill(
                    args.container, boot_ts, f"F-5b/{label_b}",
                    max_boot_age_s=240.0 if force_before_first else None,
                )
                docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                boot_ts = time.time()
                ok_one, detail_one = verify_after_sigkill(
                    rcon, owner, bot, ox5b, oy, oz, dx5b, dz, init5b, (args.base_x, args.base_y, args.base_z),
                    max_loss=5, extra_note=f",wait={wait_sb}s,{as_b}", tick_rate=tick_rate,
                )
                ok_f5b = ok_f5b and ok_one
                notes5b.append(f"{label_b}:{detail_one}")
            results.append(("F-5b", "đạt" if ok_f5b else "lỗi", ", ".join(notes5b)))
    else:
        for sid in ("F-4", "F-5", "F-5b"):
            if want_scenario(only, sid):
                results.append((sid, "chưa chạy", "Thiếu --container"))

    # F-6: Destination blocked by chest -> refuses with exact coordinates, chest intact
    if want_scenario(only, "F-6"):
        ox6 = args.base_x + 1900
        dx6 = ox6 + 40
        bx6, by6, bz6 = dx6 + 2, oy + 1, dz + 2
        build_test_house(rcon, ox6, oy, oz)
        rcon.cmd(f"forceload add {dx6} {dz} {dx6 + 9} {dz + 9}")
        rcon.cmd(f"fill {dx6} {oy} {dz} {dx6 + 9} {oy + 5} {dz + 9} minecraft:air")
        chest_set = rcon.cmd(f"setblock {bx6} {by6} {bz6} minecraft:chest")
        if "not loaded" in chest_set.lower():
            rcon.cmd(f"forceload remove {dx6} {dz} {dx6 + 9} {dz + 9}")
            raise RuntimeError(f"F-6 chest chunk not loaded at ({bx6},{by6},{bz6}): {chest_set!r}")
        res6 = start_move_job(rcon, owner, bot, (ox6, oy, oz), (ox6 + 9, oy + 5, oz + 9), (dx6, oy, dz))
        chest_ok = rcon.cmd(f"execute if block {bx6} {by6} {bz6} minecraft:chest").startswith("Test passed")
        rcon.cmd(f"forceload remove {dx6} {dz} {dx6 + 9} {dz + 9}")
        has_coords = (f"{bx6} {by6} {bz6}" in res6) or (f"{bx6},{by6},{bz6}" in res6)
        results.append((
            "F-6",
            "đạt" if ("ERR" in res6 and chest_ok and has_coords) else "lỗi",
            f"res={res6.strip()} chest_intact={chest_ok} coords={has_coords} expected=({bx6},{by6},{bz6})",
        ))

    # F-7, F-7b, F-8, F-9, F-10, F-10b, F-11
    if args.container:
        if want_scenario(only, "F-7"):
            ox7 = args.base_x + 2060
            dx7 = ox7 + 40
            init7 = build_test_house(rcon, ox7, oy, oz)
            clear_dest_box(rcon, dx7, oy, dz)
            start7 = start_move_job(rcon, owner, bot, (ox7, oy, oz), (ox7 + 9, oy + 5, oz + 9), (dx7, oy, dz))
            if not is_move_started(start7):
                results.append(("F-7", "lỗi", f"start_failed={start7.strip()}"))
            else:
                audit7_pre, reached7_pre = wait_for_pct(rcon, bot, 40, timeout_s=420.0, tick_rate=tick_rate)
                if not reached7_pre or audit7_pre.get("mode") != "MOVE":
                    results.append(("F-7", "lỗi", f"pre_not_running(reached={reached7_pre},mode={audit7_pre.get('mode')})"))
                else:
                    rcon.cmd(f"forceload remove {ox7} {oz} {ox7 + 9} {oz + 9}")
                    wait_s7, as7 = wait_random_before_kill(args.container, boot_ts, "F-7")
                    docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                    boot_ts = time.time()
                    ok_f7, det7 = verify_after_sigkill(
                        rcon, owner, bot, ox7, oy, oz, dx7, dz, init7, (args.base_x, args.base_y, args.base_z),
                        max_loss=5, extra_note=f",wait={wait_s7}s,{as7}", tick_rate=tick_rate,
                    )
                    results.append(("F-7", "đạt" if ok_f7 else "lỗi", f"initial={init7},{det7}"))

        # F-7b: Same as F-7 (no save-all, 15-60s random) + extra run with save-off enabled
        if want_scenario(only, "F-7b"):
            ok_f7b = True
            notes7b: list[str] = []
            for idx7b, (lbl7b, use_save_off) in enumerate([("normal", False), ("save_off", True)]):
                ox7b = args.base_x + 2200 + idx7b * 80
                dx7b = ox7b + 40
                init7b = build_test_house(rcon, ox7b, oy, oz)
                clear_dest_box(rcon, dx7b, oy, dz)
                save_all_flush(rcon)  # Persist the initial empty-dst / intact-src test house BEFORE testing save-off!
                if use_save_off:
                    rcon.cmd("save-off")
                start7b = start_move_job(rcon, owner, bot, (ox7b, oy, oz), (ox7b + 9, oy + 5, oz + 9), (dx7b, oy, dz))
                if not is_move_started(start7b):
                    if use_save_off:
                        rcon.cmd("save-on")
                    ok_f7b = False
                    notes7b.append(f"{lbl7b}:start_failed={start7b.strip()}")
                    continue
                audit7b_pre, reached7b_pre = wait_for_pct(rcon, bot, 40, timeout_s=420.0, tick_rate=tick_rate)
                if not reached7b_pre or audit7b_pre.get("mode") != "MOVE":
                    if use_save_off:
                        rcon.cmd("save-on")
                    ok_f7b = False
                    notes7b.append(f"{lbl7b}:pre_not_running(reached={reached7b_pre},mode={audit7b_pre.get('mode')})")
                    continue
                rcon.cmd(f"forceload remove {ox7b} {oz} {ox7b + 9} {oz + 9}")
                wait_s7b, as7b = wait_random_before_kill(args.container, boot_ts, f"F-7b/{lbl7b}")
                docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                boot_ts = time.time()
                if use_save_off:
                    rcon.cmd("save-on")
                ok_one, det_one = verify_after_sigkill(
                    rcon, owner, bot, ox7b, oy, oz, dx7b, dz, init7b, (args.base_x, args.base_y, args.base_z),
                    max_loss=5, extra_note=f",wait={wait_s7b}s,{as7b}", tick_rate=tick_rate,
                )
                ok_f7b = ok_f7b and ok_one
                notes7b.append(f"{lbl7b}:{det_one}")
            results.append(("F-7b", "đạt" if ok_f7b else "lỗi", ", ".join(notes7b)))

        # F-8: Source includes dirt floor layer, destination ALREADY has identical dirt floor layer. Restart at 60%.
        if want_scenario(only, "F-8"):
            ox8 = args.base_x + 2440
            dx8 = ox8 + 40
            rcon.cmd(f"forceload add {ox8 - 6} {oz - 6} {dx8 + 12} {oz + 12}")
            init8_house = build_test_house(rcon, ox8, oy + 1, oz)
            rcon.cmd(f"forceload add {ox8 - 6} {oz - 6} {dx8 + 12} {oz + 12}")
            # Keep owner respawn apron (ox8-6..ox8-1, oz-6..oz-1) open at y=oy with grass at y=oy-1 so refund chest lands cleanly outside src!
            rcon.cmd(f"fill {ox8 - 6} {oy - 1} {oz - 6} {ox8 + 12} {oy - 1} {oz + 12} minecraft:grass_block")
            rcon.cmd(f"fill {ox8 - 6} {oy} {oz - 6} {ox8 + 12} {oy} {oz - 1} minecraft:air")
            rcon.cmd(f"fill {ox8 - 6} {oy} {oz} {ox8 - 1} {oy} {oz + 12} minecraft:air")
            rcon.cmd(f"fill {ox8} {oy} {oz} {ox8 + 9} {oy} {oz + 9} minecraft:dirt")
            rcon.cmd(f"fill {dx8} {oy} {dz} {dx8 + 9} {oy} {dz + 9} minecraft:dirt")
            rcon.cmd(f"fill {dx8} {oy + 1} {dz} {dx8 + 9} {oy + 6} {dz + 9} minecraft:air")
            init8_src = init8_house + 100
            init8_dst_dirt = 100
            rcon.cmd(f"forceload remove {ox8 - 6} {oz - 6} {dx8 + 12} {oz + 12}")
            start8 = start_move_job(rcon, owner, bot, (ox8, oy, oz), (ox8 + 9, oy + 6, oz + 9), (dx8, oy, dz))
            if not is_move_started(start8):
                results.append(("F-8", "lỗi", f"start_failed={start8.strip()}"))
            else:
                audit8_pre, reached8_pre = wait_for_pct(rcon, bot, 60, timeout_s=420.0, tick_rate=tick_rate)
                if not reached8_pre or audit8_pre.get("mode") != "MOVE":
                    results.append(("F-8", "lỗi", f"pre_not_running(reached={reached8_pre},mode={audit8_pre.get('mode')})"))
                else:
                    save_all_flush(rcon)
                    docker_restart_or_kill(args.container, hard_kill=False, wait_ready=wait_ready)
                    boot_ts = time.time()
                    ensure_actors_online(rcon, owner, bot, ox8 - 5, oy, oz - 5)
                    resume8 = rcon.cmd(f"humanai builder resume {bot}")
                    if not is_move_resumed(resume8):
                        results.append(("F-8", "lỗi", f"resume_failed={resume8.strip()}"))
                    else:
                        audit8, reached8 = wait_for_pct(rcon, bot, 100, timeout_s=420.0, tick_rate=tick_rate)
                        src8 = count_region_units(rcon, ox8, oy, oz, ox8 + 9, oy + 6, oz + 9)
                        dst8 = count_region_units(rcon, dx8, oy, dz, dx8 + 9, oy + 6, dz + 9)
                        esc8 = int(audit8.get("escrow", "0") or 0)
                        chest8_centers = [(ox8 - 5, oy, oz - 5), (dx8 - 2, oy, dz - 2), (dx8, oy, dz), (ox8 - 2, oy, oz), (ox8 + 5, oy, oz + 5)]
                        chest8 = count_refund_chest_items(rcon, chest8_centers)
                        chest8_dirt = count_specific_item_in_chests(rcon, chest8_centers, "minecraft:dirt")
                        ok_f8, dupe8, loss8 = check_conservation(init8_src + init8_dst_dirt, src8, dst8, esc8, chest8, max_loss=0)
                        ok_f8 = ok_f8 and reached8 and (src8 == 0) and (dst8 == init8_src) and (esc8 == 0) and (chest8_dirt == 100)
                        results.append((
                            "F-8",
                            "đạt" if ok_f8 else "lỗi",
                            f"reached={reached8} expected_total={init8_src + init8_dst_dirt} src={src8} dst={dst8} escrow={esc8} chest={chest8} chest_dirt={chest8_dirt} dupe={dupe8} loss={loss8}",
                        ))

        # F-9: Overlapping move shifted by +3 blocks on X. Clean restart at 30% and 70%.
        if want_scenario(only, "F-9"):
            ok_f9 = True
            notes9: list[str] = []
            for idx9, pct9 in enumerate((30, 70)):
                ox9 = args.base_x + 2600 + idx9 * 80
                dx9 = ox9 + 3
                init9 = build_test_house(rcon, ox9, oy, oz)
                rcon.cmd(f"forceload add {ox9} {oz} {dx9 + 9} {oz + 9}")
                rcon.cmd(f"fill {ox9 + 10} {oy} {dz} {dx9 + 9} {oy + 5} {dz + 9} minecraft:air")
                rcon.cmd(f"forceload remove {ox9} {oz} {dx9 + 9} {oz + 9}")
                start9 = start_move_job(rcon, owner, bot, (ox9, oy, oz), (ox9 + 9, oy + 5, oz + 9), (dx9, oy, dz))
                if not is_move_started(start9):
                    ok_f9 = False
                    notes9.append(f"{pct9}%:start_failed={start9.strip()}")
                    continue
                audit9_pre, reached9_pre = wait_for_pct(rcon, bot, pct9, timeout_s=420.0, tick_rate=tick_rate)
                if not reached9_pre or audit9_pre.get("mode") != "MOVE":
                    ok_f9 = False
                    notes9.append(f"{pct9}%:pre_not_running(reached={reached9_pre},mode={audit9_pre.get('mode')})")
                    continue
                save_all_flush(rcon)
                docker_restart_or_kill(args.container, hard_kill=False, wait_ready=wait_ready)
                boot_ts = time.time()
                ensure_actors_online(rcon, owner, bot, ox9 - 5, oy, oz - 5)
                resume9 = rcon.cmd(f"humanai builder resume {bot}")
                if not is_move_resumed(resume9):
                    ok_f9 = False
                    notes9.append(f"{pct9}%:resume_failed={resume9.strip()}")
                    continue
                audit9, reached9 = wait_for_pct(rcon, bot, 100, timeout_s=420.0, tick_rate=tick_rate)
                src9_only = count_region_units(rcon, ox9, oy, oz, ox9 + 2, oy + 5, oz + 9)
                dst9 = count_region_units(rcon, dx9, oy, dz, dx9 + 9, oy + 5, dz + 9)
                esc9 = int(audit9.get("escrow", "0") or 0)
                chest9 = count_refund_chest_items(rcon, [(ox9 - 5, oy, oz - 5), (dx9 - 2, oy, dz - 2), (ox9 - 2, oy, oz)])
                ok_one, dupe9, loss9 = check_conservation(init9, src9_only, dst9, esc9, chest9, max_loss=0)
                ok_one = ok_one and reached9 and (src9_only == 0) and (dst9 == init9) and (esc9 == 0)
                ok_f9 = ok_f9 and ok_one
                notes9.append(f"{pct9}%:reached={reached9},src_only={src9_only},dst={dst9},chest={chest9},dupe={dupe9},loss={loss9}")
            results.append(("F-9", "đạt" if ok_f9 else "lỗi", ", ".join(notes9)))

        # F-10: Cancel at 50%, wait 15s (past eager save window), SIGKILL (NO save-all!)
        if want_scenario(only, "F-10"):
            ox10 = args.base_x + 2840
            dx10 = ox10 + 40
            init10 = build_test_house(rcon, ox10, oy, oz)
            clear_dest_box(rcon, dx10, oy, dz)
            start10 = start_move_job(rcon, owner, bot, (ox10, oy, oz), (ox10 + 9, oy + 5, oz + 9), (dx10, oy, dz))
            if not is_move_started(start10):
                results.append(("F-10", "lỗi", f"start_failed={start10.strip()}"))
            else:
                audit10_pre, reached10_pre = wait_for_pct(rcon, bot, 50, timeout_s=420.0, tick_rate=tick_rate)
                if not reached10_pre or audit10_pre.get("mode") != "MOVE":
                    results.append(("F-10", "lỗi", f"pre_not_running(reached={reached10_pre},mode={audit10_pre.get('mode')})"))
                else:
                    rcon.cmd(f"humanai builder cancel {bot}")
                    time.sleep(15.0)
                    as10, _ = get_autosave_age_s(args.container, boot_ts)
                    print(f"[KILL-TIMING] F-10 post_cancel_wait_s=15 {as10}", flush=True)
                    docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                    boot_ts = time.time()
                    ensure_actors_online(rcon, owner, bot, ox10 - 5, oy, oz - 5)
                    audit10_after = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
                    rolled_back_mode = audit10_after.get("mode")
                    if rolled_back_mode == "MOVE":
                        # Convert restored escrow into exact vanilla drops so conservation uses identical drop units!
                        rcon.cmd(f"humanai builder cancel {bot}")
                        audit10_after = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
                    src10 = count_region_units(rcon, ox10, oy, oz, ox10 + 9, oy + 5, oz + 9)
                    dst10 = count_region_units(rcon, dx10, oy, dz, dx10 + 9, oy + 5, dz + 9)
                    esc10 = int(audit10_after.get("escrow", "0") or 0)
                    chest10 = count_refund_chest_items(rcon, [(ox10 - 5, oy, oz - 5), (dx10 - 2, oy, dz - 2), (dx10, oy, dz), (ox10 - 2, oy, oz), (ox10 + 5, oy, oz + 5)])
                    ok_f10, dupe10, loss10 = check_conservation(init10, src10, dst10, esc10, chest10, max_loss=5)
                    results.append((
                        "F-10",
                        "đạt" if ok_f10 else "lỗi",
                        f"initial={init10} restored_mode={rolled_back_mode} src={src10} dst={dst10} escrow={esc10} chest={chest10} dupe={dupe10} loss={loss10} {as10}",
                    ))

        # F-10b: Natural autosave mid-MOVE (~20-35%, apprentice 24t/op), continue to 50%, cancel, wait 15s, SIGKILL (NO save-all!).
        # After restart, ledger MUST restore mode=MOVE with escrow > 0, no dupe, loss <= 5.
        if want_scenario(only, "F-10b"):
            ox10b = args.base_x + 3000
            dx10b = ox10b + 40
            if (time.time() - boot_ts) > 35.0:
                docker_restart_or_kill(args.container, hard_kill=False, wait_ready=wait_ready)
                boot_ts = time.time()
                ensure_actors_online(rcon, owner, bot, ox10b - 5, oy, oz - 5)
            init10b = build_test_house(rcon, ox10b, oy, oz)
            clear_dest_box(rcon, dx10b, oy, dz)
            mtime_before = get_ledger_mtime(args.container)
            start10b = start_move_job(rcon, owner, bot, (ox10b, oy, oz), (ox10b + 9, oy + 5, oz + 9), (dx10b, oy, dz), tier="apprentice")
            if not is_move_started(start10b):
                results.append(("F-10b", "lỗi", f"start_failed={start10b.strip()}"))
            else:
                autosave_detected, autosave_pct, reached_50, last_mode = wait_for_autosave_and_pct(
                    rcon, bot, args.container, mtime_before, 50, timeout_s=420.0, tick_rate=tick_rate,
                )
                if not autosave_detected or not reached_50 or last_mode != "MOVE":
                    results.append((
                        "F-10b",
                        "lỗi",
                        f"pre_failed autosave_detected={autosave_detected} autosave_pct={autosave_pct} reached_50={reached_50} mode={last_mode}",
                    ))
                else:
                    rcon.cmd(f"humanai builder cancel {bot}")
                    time.sleep(15.0)
                    as10b, _ = get_autosave_age_s(args.container, boot_ts)
                    print(f"[KILL-TIMING] F-10b autosave_at={autosave_pct}% post_cancel_wait_s=15 {as10b}", flush=True)
                    docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                    boot_ts = time.time()
                    ensure_actors_online(rcon, owner, bot, ox10b - 5, oy, oz - 5)
                    audit10b_after = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
                    restored_mode = audit10b_after.get("mode", "")
                    restored_escrow = int(audit10b_after.get("escrow", "0") or 0)
                    if restored_mode == "MOVE":
                        rcon.cmd(f"humanai builder cancel {bot}")
                        audit10b_post = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
                    else:
                        audit10b_post = audit10b_after
                    src10b = count_region_units(rcon, ox10b, oy, oz, ox10b + 9, oy + 5, oz + 9)
                    dst10b = count_region_units(rcon, dx10b, oy, dz, dx10b + 9, oy + 5, dz + 9)
                    esc10b = int(audit10b_post.get("escrow", "0") or 0)
                    chest10b = count_refund_chest_items(rcon, [(ox10b - 5, oy, oz - 5), (dx10b - 2, oy, dz - 2), (dx10b, oy, dz), (ox10b - 2, oy, oz), (ox10b + 5, oy, oz + 5)])
                    ok_cons, dupe10b, loss10b = check_conservation(init10b, src10b, dst10b, esc10b, chest10b, max_loss=5)
                    ok_f10b = ok_cons and (restored_mode == "MOVE") and (restored_escrow > 0) and (esc10b == 0)
                    results.append((
                        "F-10b",
                        "đạt" if ok_f10b else "lỗi",
                        f"initial={init10b} autosave_pct={autosave_pct}% restored_mode={restored_mode} restored_escrow={restored_escrow} src={src10b} dst={dst10b} escrow={esc10b} chest={chest10b} dupe={dupe10b} loss={loss10b} {as10b}",
                    ))

        # F-11: BLUEPRINT draws materials from a supply chest in a DIFFERENT chunk (<= 12 blocks away).
        # Wait 15-60s randomly (no save-all!), SIGKILL, verify built_blocks + remaining_chest conservation.
        if want_scenario(only, "F-11"):
            bx11 = ((args.base_x + 3200) // 16) * 16 + 1  # footprint bx11..bx11+8 wholly inside chunk bx11 >> 4
            cx11 = bx11 - 4                               # guaranteed adjacent chunk (bx11 >> 4) - 1, dist=4 <= 12
            rcon.cmd(f"forceload add {cx11 - 2} {oz - 2} {bx11 + 10} {oz + 6}")
            rcon.cmd(f"fill {cx11 - 2} {oy - 1} {oz - 2} {bx11 + 10} {oy - 1} {oz + 6} minecraft:grass_block")
            rcon.cmd(f"fill {cx11 - 2} {oy} {oz - 2} {bx11 + 10} {oy + 8} {oz + 6} minecraft:air")
            rcon.cmd(f"clear {owner}")
            rcon.cmd(f"clear {bot}")
            rcon.cmd(f"setblock {cx11} {oy} {oz} minecraft:chest")
            rcon.cmd(f"item replace block {cx11} {oy} {oz} container.0 with minecraft:stone_bricks 64")
            rcon.cmd(f"item replace block {cx11} {oy} {oz} container.1 with minecraft:stone_bricks 64")
            rcon.cmd(f"item replace block {cx11} {oy} {oz} container.2 with minecraft:stone_bricks 64")
            init11 = parse_chest_items_count(rcon.cmd(f"data get block {cx11} {oy} {oz} Items"))
            save_all_flush(rcon)
            rcon.cmd(f"forceload remove {cx11 - 2} {oz - 2} {bx11 + 10} {oz + 6}")
            if init11 != 192:
                results.append(("F-11", "lỗi", f"chest_setup_failed init_chest={init11} expected=192"))
            else:
                rcon.cmd(f"tp {owner} {bx11} {oy} {oz}")
                rcon.cmd(f"humanai builder marker {owner} pos1")
                rcon.cmd(f"tp {bot} {bx11 - 1} {oy} {oz}")
                start11 = rcon.cmd(f"humanai builder start {bot} {owner} blueprint apprentice wall_segment north")
                rcon.cmd(f"tp {owner} {cx11 - 2} {oy} {oz}")
                if not is_move_started(start11):
                    results.append(("F-11", "lỗi", f"start_failed={start11.strip()}"))
                else:
                    audit11_pre, reached11_pre = wait_for_pct(rcon, bot, 20, timeout_s=420.0, tick_rate=tick_rate)
                    if not reached11_pre or audit11_pre.get("mode") != "BLUEPRINT":
                        results.append(("F-11", "lỗi", f"pre_not_running(reached={reached11_pre},mode={audit11_pre.get('mode')})"))
                    else:
                        wait_s11, as11 = wait_random_before_kill(args.container, boot_ts, "F-11")
                        docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                        boot_ts = time.time()
                        ensure_actors_online(rcon, owner, bot, cx11 - 2, oy, oz)
                        rcon.cmd(f"humanai builder cancel {bot}")
                        built11 = count_block_matches(rcon, bx11, oy, oz, bx11 + 8, oy + 5, oz + 2, "minecraft:stone_bricks")
                        chest11 = parse_chest_items_count(rcon.cmd(f"data get block {cx11} {oy} {oz} Items"))
                        total11 = built11 + chest11
                        dupe11 = total11 - init11
                        loss11 = init11 - total11
                        ok_f11 = (built11 > 0) and (loss11 <= f11_max_loss)
                        results.append((
                            "F-11",
                            "đạt" if ok_f11 else "lỗi",
                            f"initial={init11} chest_chunk={cx11 >> 4} build_chunk={bx11 >> 4} dist={bx11 - cx11} built={built11} chest={chest11} total={total11} dupe={dupe11} loss={loss11} wait={wait_s11}s {as11}",
                        ))
    else:
        for sid in ("F-7", "F-7b", "F-8", "F-9", "F-10", "F-10b", "F-11"):
            if want_scenario(only, sid):
                results.append((sid, "chưa chạy", "Thiếu --container"))

    rcon.close()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Bram MOVE F-1..F-7 RCON harness (NON-PRODUCTION ONLY)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=25575)
    parser.add_argument("--password", required=True)
    parser.add_argument("--container", default="", help="Dedicated test container name for F-4/F-5/F-7 restarts")
    parser.add_argument("--owner", default="MoveTester")
    parser.add_argument("--bot", default="Bram")
    parser.add_argument("--base-x", type=int, default=5000)
    parser.add_argument("--base-y", type=int, default=100)
    parser.add_argument("--base-z", type=int, default=5000)
    parser.add_argument("--tick-rate", type=int, default=20, help="Optional MC tick rate during Bram work loops (always restored to 20 TPS during pre-SIGKILL/post-cancel waits)")
    parser.add_argument("--only", default="", help="Comma-separated scenario IDs to run (e.g. F-1,F-5b,F-10,F-10b,F-11)")
    parser.add_argument("--f11-max-loss", type=int, default=15, help="Maximum allowed material loss ceiling for F-11 comparison")
    parser.add_argument("--confirm-non-production", action="store_true", required=True)
    args = parser.parse_args()

    if "minecraft-server-k9wwdh" in args.container or "mc-1" == args.container:
        print("REFUSED: production container name detected!", file=sys.stderr)
        return 2

    rows = run_suite(args)
    print("| ID | Kết quả | Chi tiết |")
    print("|---|---|---|")
    for sid, status, detail in rows:
        print(f"| {sid} | {status} | {detail} |")
    return 0 if all(s != "lỗi" for _, s, _ in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
