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
    rcon.cmd(f"forceload add {ox - 2} {oz - 2} {ox + 12} {oz + 12}")
    rcon.cmd(f"fill {ox - 2} {oy - 1} {oz - 2} {ox + 12} {oy - 1} {oz + 12} minecraft:grass_block")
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
    save_all_flush(rcon)
    units = count_region_units(rcon, ox, oy, oz, ox + 9, oy + 5, oz + 9)
    rcon.cmd(f"forceload remove {ox - 2} {oz - 2} {ox + 12} {oz + 12}")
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
) -> tuple[dict[str, str], bool]:
    """Poll until job is IDLE or (for target_pct < 100) reaches `target_pct`. Returns `(audit, reached)`."""
    deadline = time.time() + timeout_s
    while True:
        st = rcon.cmd(f"humanai builder status {bot}")
        audit = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
        m = re.search(r"\((\d+)%\)", st)
        if st.startswith("IDLE") or (target_pct < 100 and m and int(m.group(1)) >= target_pct):
            return audit, True
        if time.time() >= deadline:
            return audit, False
        time.sleep(0.5)


def docker_restart_or_kill(container: str, hard_kill: bool, wait_ready: Callable[[], None]) -> None:
    cmd = ["docker", "kill", "-s", "SIGKILL", container] if hard_kill else ["docker", "restart", container]
    subprocess.run(cmd, check=True)
    if hard_kill:
        subprocess.run(["docker", "start", container], check=True)
    wait_ready()


def run_suite(args: argparse.Namespace) -> list[tuple[str, str, str]]:
    rcon = RconClient(args.host, args.port, args.password)
    results: list[tuple[str, str, str]] = []
    owner = args.owner
    bot = args.bot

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
    initial = build_test_house(rcon, ox, oy, oz)
    rcon.cmd(f"fill {dx} {oy} {dz} {dx + 9} {oy + 5} {dz + 9} minecraft:air")
    rcon.cmd(f"kill @e[type=minecraft:item,x={dx + 5},y={oy + 2},z={dz + 5},distance=..45]")
    rcon.cmd(f"kill @e[type=minecraft:chicken,x={dx + 5},y={oy + 2},z={dz + 5},distance=..45]")
    start1 = start_move_job(rcon, owner, bot, (ox, oy, oz), (ox + 9, oy + 5, oz + 9), (dx, oy, dz))
    if not is_move_started(start1):
        results.append(("F-1", "lỗi", f"start_failed={start1.strip()}"))
    else:
        audit1, reached1 = wait_for_pct(rcon, bot, 100, timeout_s=420.0)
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
    initial2 = build_test_house(rcon, ox2, oy, oz)
    rcon.cmd(f"fill {dx2} {oy} {dz} {dx2 + 9} {oy + 5} {dz + 9} minecraft:air")
    start2 = start_move_job(rcon, owner, bot, (ox2, oy, oz), (ox2 + 9, oy + 5, oz + 9), (dx2, oy, dz))
    if not is_move_started(start2):
        results.append(("F-2", "lỗi", f"start_failed={start2.strip()}"))
    else:
        # Mine 10 plain stone blocks along back row (oz+9) so no door/attached block pops off.
        for i in range(10):
            rcon.cmd(f"setblock {ox2 + i} {oy} {oz + 9} minecraft:air")
        audit2, reached2 = wait_for_pct(rcon, bot, 100, timeout_s=420.0)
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
    initial3 = build_test_house(rcon, ox3, oy, oz)
    rcon.cmd(f"fill {dx3} {oy} {dz} {dx3 + 9} {oy + 5} {dz + 9} minecraft:air")
    start3 = start_move_job(rcon, owner, bot, (ox3, oy, oz), (ox3 + 9, oy + 5, oz + 9), (dx3, oy, dz))
    if not is_move_started(start3):
        results.append(("F-3", "lỗi", f"start_failed={start3.strip()}"))
    else:
        audit3_pre, reached3 = wait_for_pct(rcon, bot, 50, timeout_s=420.0)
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
            audit4_pre, reached4_pre = wait_for_pct(rcon, bot, pct, timeout_s=420.0)
            if not reached4_pre or audit4_pre.get("mode") != "MOVE":
                ok_f4 = False
                notes4.append(f"{pct}%:pre_not_running(reached={reached4_pre},mode={audit4_pre.get('mode')})")
                continue
            save_all_flush(rcon)
            docker_restart_or_kill(args.container, hard_kill=False, wait_ready=wait_ready)
            ensure_actors_online(rcon, owner, bot, ox4 - 2, oy, oz)
            resume4 = rcon.cmd(f"humanai builder resume {bot}")
            if not is_move_resumed(resume4):
                ok_f4 = False
                notes4.append(f"{pct}%:resume_failed={resume4.strip()}")
                continue
            audit4, reached4 = wait_for_pct(rcon, bot, 100, timeout_s=420.0)
            src4 = count_region_units(rcon, ox4, oy, oz, ox4 + 9, oy + 5, oz + 9)
            dst4 = count_region_units(rcon, dx4, oy, dz, dx4 + 9, oy + 5, dz + 9)
            esc4 = int(audit4.get("escrow", "0") or 0)
            chest4 = count_refund_chest_items(rcon, [(ox4 - 2, oy, oz), (ox4 + 5, oy, oz + 5), (args.base_x, args.base_y, args.base_z)])
            ok_one, dupe4, loss4 = check_conservation(init4, src4, dst4, esc4, chest4, max_loss=0)
            ok_one = ok_one and reached4 and (src4 == 0) and (dst4 == init4) and (esc4 == 0)
            ok_f4 = ok_f4 and ok_one
            notes4.append(f"{pct}%:reached={reached4},src={src4},dst={dst4},dupe={dupe4},loss={loss4}")
        results.append(("F-4", "đạt" if ok_f4 else "lỗi", ", ".join(notes4)))

        # F-5: SIGKILL at 10%, 50%, 90%, 3 runs each (must finish, src=0, dst >= init-5, 0 dupe)
        ok_f5 = True
        notes5: list[str] = []
        for pct_idx, pct in enumerate((10, 50, 90)):
            for run_i in range(3):
                ox5 = args.base_x + 700 + pct_idx * 240 + run_i * 80
                dx5 = ox5 + 40
                init5 = build_test_house(rcon, ox5, oy, oz)
                rcon.cmd(f"fill {dx5} {oy} {dz} {dx5 + 9} {oy + 5} {dz + 9} minecraft:air")
                start5 = start_move_job(rcon, owner, bot, (ox5, oy, oz), (ox5 + 9, oy + 5, oz + 9), (dx5, oy, dz))
                if not is_move_started(start5):
                    ok_f5 = False
                    notes5.append(f"{pct}%#{run_i + 1}:start_failed={start5.strip()}")
                    continue
                audit5_pre, reached5_pre = wait_for_pct(rcon, bot, pct, timeout_s=420.0)
                if not reached5_pre or audit5_pre.get("mode") != "MOVE":
                    ok_f5 = False
                    notes5.append(f"{pct}%#{run_i + 1}:pre_not_running(reached={reached5_pre},mode={audit5_pre.get('mode')})")
                    continue
                save_all_flush(rcon)
                docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                ensure_actors_online(rcon, owner, bot, ox5 - 2, oy, oz)
                resume5 = rcon.cmd(f"humanai builder resume {bot}")
                if not is_move_resumed(resume5):
                    ok_f5 = False
                    notes5.append(f"{pct}%#{run_i + 1}:resume_failed={resume5.strip()}")
                    continue
                audit5, reached5 = wait_for_pct(rcon, bot, 100, timeout_s=420.0)
                src5 = count_region_units(rcon, ox5, oy, oz, ox5 + 9, oy + 5, oz + 9)
                dst5 = count_region_units(rcon, dx5, oy, dz, dx5 + 9, oy + 5, dz + 9)
                esc5 = int(audit5.get("escrow", "0") or 0)
                chest5 = count_refund_chest_items(rcon, [(ox5 - 2, oy, oz), (ox5 + 5, oy, oz + 5), (args.base_x, args.base_y, args.base_z)])
                ok_one, dupe5, loss5 = check_conservation(init5, src5, dst5, esc5, chest5, max_loss=5)
                ok_one = ok_one and reached5 and (src5 == 0) and (init5 - 5 <= dst5 <= init5) and (esc5 == 0)
                ok_f5 = ok_f5 and ok_one
                notes5.append(f"{pct}%#{run_i + 1}:reached={reached5},src={src5},dst={dst5},dupe={dupe5},loss={loss5}")
        results.append(("F-5", "đạt" if ok_f5 else "lỗi", ", ".join(notes5)))
    else:
        results.append(("F-4", "chưa chạy", "Thiếu --container"))
        results.append(("F-5", "chưa chạy", "Thiếu --container"))

    # F-6: Destination blocked by chest -> refuses with exact coordinates, chest intact
    ox6 = args.base_x + 1500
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

    # F-7: Force chunk unload attempt mid-MOVE followed by SIGKILL (must finish, src=0, dst >= init-5, 0 dupe)
    if args.container:
        ox7 = args.base_x + 1700
        dx7 = ox7 + 40
        init7 = build_test_house(rcon, ox7, oy, oz)
        rcon.cmd(f"forceload add {dx7} {dz} {dx7 + 9} {dz + 9}")
        rcon.cmd(f"fill {dx7} {oy} {dz} {dx7 + 9} {oy + 5} {dz + 9} minecraft:air")
        rcon.cmd(f"forceload remove {dx7} {dz} {dx7 + 9} {dz + 9}")
        start7 = start_move_job(rcon, owner, bot, (ox7, oy, oz), (ox7 + 9, oy + 5, oz + 9), (dx7, oy, dz))
        if not is_move_started(start7):
            results.append(("F-7", "lỗi", f"start_failed={start7.strip()}"))
        else:
            audit7_pre, reached7_pre = wait_for_pct(rcon, bot, 40, timeout_s=420.0)
            if not reached7_pre or audit7_pre.get("mode") != "MOVE":
                results.append(("F-7", "lỗi", f"pre_not_running(reached={reached7_pre},mode={audit7_pre.get('mode')})"))
            else:
                rcon.cmd(f"forceload remove {ox7} {oz} {ox7 + 9} {oz + 9}")
                save_all_flush(rcon)
                docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                ensure_actors_online(rcon, owner, bot, ox7 - 2, oy, oz)
                resume7 = rcon.cmd(f"humanai builder resume {bot}")
                if not is_move_resumed(resume7):
                    results.append(("F-7", "lỗi", f"resume_failed={resume7.strip()}"))
                else:
                    audit7, reached7 = wait_for_pct(rcon, bot, 100, timeout_s=420.0)
                    src7 = count_region_units(rcon, ox7, oy, oz, ox7 + 9, oy + 5, oz + 9)
                    dst7 = count_region_units(rcon, dx7, oy, dz, dx7 + 9, oy + 5, dz + 9)
                    esc7 = int(audit7.get("escrow", "0") or 0)
                    chest7 = count_refund_chest_items(rcon, [(ox7 - 2, oy, oz), (ox7 + 5, oy, oz + 5), (args.base_x, args.base_y, args.base_z)])
                    ok_f7, dupe7, loss7 = check_conservation(init7, src7, dst7, esc7, chest7, max_loss=5)
                    ok_f7 = ok_f7 and reached7 and (src7 == 0) and (init7 - 5 <= dst7 <= init7) and (esc7 == 0)
                    results.append((
                        "F-7",
                        "đạt" if ok_f7 else "lỗi",
                        f"reached={reached7} initial={init7} src={src7} dst={dst7} escrow={esc7} chest={chest7} dupe={dupe7} loss={loss7}",
                    ))
    else:
        results.append(("F-7", "chưa chạy", "Thiếu --container"))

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
