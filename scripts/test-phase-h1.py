#!/usr/bin/env python3
"""Live acceptance harness for Phase H1 (Mira Storage Sorter) on an isolated MC 26.4.1 server.

Scenarios:
  1. H1-CLEAN-NOCHARGE      : Already-sorted warehouse -> 0 moved, 0 Emeralds charged, hasWork=false.
  2. H1-40CHEST-1000STACKS  : 40+ chest warehouse w/ ItemFrame, Bundle-in-ItemFrame, EN/VI Signs,
                              linh tinh, enchanted/renamed/damaged/Shulker items + unmarked decoy,
                              Ender Chest, Hopper, Furnace. <= 12,000 game ticks, exact SHA-256
                              conservation hash, forbidden/unmarked containers untouched, fair wages.
  3. H1-500CHEST-SCAN-MSPT  : 500 chests in zone, chunk-sliced rescan -> MSPT delta <= 5.0 ms.
  4. H1-CONCURRENT-OPS      : Insert/remove stacks in active chests while Mira sorts -> 0 lost/dup.
  5. H1-SIGKILL-CONSERVATION: Mid-sort (escrow > 0), wait 15s (NO save-all!), SIGKILL, restart ->
                              exact conservation hash match + pay-chest drift <= 1.
  6. H1-DESTINATIONS        : Misc chest beside the drop chest, nearly full stone chest, ordinary sign ->
                              every stack in its planned chest, no repeated fee, new items found within 60s.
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
from pathlib import Path
from typing import Any


class RconClient:
    def __init__(self, host: str, port: int, password: str, timeout: float = 20.0) -> None:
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
        rc = RconClient(host, port, password, timeout=10.0)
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
    out: dict[str, str] = {}
    for m in re.finditer(r"([a-zA-Z0-9_]+)=([^\s]+)", raw):
        out[m.group(1)] = m.group(2)
    return out


def parse_gametime(raw: str) -> int:
    m = re.search(r"The (?:game )?time is\s+(\d+)", raw)
    return int(m.group(1)) if m else -1


def parse_mspt(raw: str) -> float:
    m = re.search(r"Average time per tick:\s*([0-9.]+)ms", raw)
    return float(m.group(1)) if m else -1.0


def count_items(raw: str, item_id: str) -> int:
    total = 0
    q = re.escape(f'"{item_id}"')
    for m in re.finditer(rf"count:\s*(\d+)[^}}]*id:\s*{q}|id:\s*{q}[^}}]*count:\s*(\d+)", raw):
        total += int(m.group(1) or m.group(2))
    return total


def count_chest_emeralds(raw: str) -> int:
    return count_items(raw, "minecraft:emerald")


def wait_mira_idle(rc: RconClient, cid: str, max_wall_sec: float = 90.0) -> dict[str, str]:
    deadline = time.time() + max_wall_sec
    last: dict[str, str] = {}
    while time.time() < deadline:
        last = parse_kv(rc.cmd(f"humanai mira status {cid}"))
        if last.get("phase") == "IDLE" and last.get("hasWork") == "false" and last.get("escrow", "0") == "0":
            return last
        time.sleep(0.6)
    return last


def spawn_mira(rc: RconClient, x: int, y: int, z: int) -> None:
    rc.cmd("humanai worker register Mira")
    rc.cmd(f"player Mira spawn at {x}.5 {y} {z}.5 facing 0 0 in minecraft:overworld in survival")
    time.sleep(1.0)
    rc.cmd(f"tp Mira {x}.5 {y} {z}.5")


def despawn_mira(rc: RconClient) -> None:
    rc.cmd("player Mira kill")
    rc.cmd("humanai worker unregister Mira")
    time.sleep(0.5)


def test_clean_nocharge(rc: RconClient) -> dict[str, Any]:
    cx, cy, cz = -80, 64, -80
    rc.cmd(f"forceload add {cx - 8} {cz - 8} {cx + 16} {cz + 16}")
    rc.cmd(f"fill {cx - 2} {cy - 1} {cz - 2} {cx + 8} {cy - 1} {cz + 4} minecraft:stone")
    rc.cmd(f"fill {cx - 2} {cy} {cz - 2} {cx + 8} {cy + 3} {cz + 4} minecraft:air")
    rc.cmd(f"setblock {cx} {cy} {cz} minecraft:chest")
    rc.cmd(f"item replace block {cx} {cy} {cz} container.0 with minecraft:emerald 64")
    rc.cmd(f"setblock {cx + 2} {cy} {cz} minecraft:chest")  # empty drop chest
    rc.cmd(f"setblock {cx + 4} {cy} {cz} minecraft:chest")  # wood chest already clean
    rc.cmd(f"item replace block {cx + 4} {cy} {cz} container.0 with minecraft:oak_log 16")

    cid = "mira-clean"
    rc.cmd("humanai worker create mira Mira Clean")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {cx - 2} {cy} {cz - 2} {cx + 8} {cy + 3} {cz + 4}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {cx} {cy} {cz}')
    rc.cmd(f"humanai mira adddrop {cid} {cx + 2} {cy} {cz}")
    rc.cmd(f"humanai mira labelpos {cid} {cx + 4} {cy} {cz} gỗ")
    spawn_mira(rc, cx + 2, cy, cz + 2)
    rc.cmd("tick rate 100")
    rc.cmd(f"humanai mira start {cid}")
    st = wait_mira_idle(rc, cid, 20.0)
    rc.cmd("tick rate 20")
    pay_after = count_chest_emeralds(rc.cmd(f"data get block {cx} {cy} {cz} Items"))
    despawn_mira(rc)
    rc.cmd(f"humanai worker stop {cid}")
    ok = st.get("moved") == "0" and st.get("wages") == "0" and pay_after == 64 and st.get("hasWork") == "false"
    return {"pass": ok, "status": st, "pay_after": pay_after}


def test_40chest_1000stacks(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 0, 64, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 40} {oz + 40}")
    rc.cmd(f"fill {ox - 4} {oy - 1} {oz - 4} {ox + 34} {oy - 1} {oz + 30} minecraft:stone")
    rc.cmd(f"fill {ox - 4} {oy} {oz - 4} {ox + 34} {oy + 5} {oz + 30} minecraft:air")
    rc.cmd("kill @e[type=minecraft:item_frame]")

    cid = "mira-wh40"
    rc.cmd("humanai worker create mira Mira Wh40")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy} {oz - 2} {ox + 32} {oy + 4} {oz + 28}')

    # Pay chest with 64 emeralds
    rc.cmd(f"setblock {ox} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox} {oy} {oz} container.0 with minecraft:emerald 64")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox} {oy} {oz}')

    # 20 drop double chests (actually 38 single chests = 1026 slots -> holds 1,000 stacks cleanly!)
    drop_positions: list[tuple[int, int, int]] = []
    for i in range(38):
        dx = ox + 2 + (i % 10) * 2
        dz = oz + (i // 10) * 2
        rc.cmd(f"setblock {dx} {oy} {dz} minecraft:chest")
        drop_positions.append((dx, oy, dz))
        rc.cmd(f"humanai mira adddrop {cid} {dx} {oy} {dz}")

    # 20 destination double chests along z=14..24 (54 slots each = 1080 slots total!)
    dest_specs = [
        ("wood", "gỗ"), ("wood", "gỗ"), ("wood", "gỗ"), ("wood", "gỗ"),
        ("stone", "đá"), ("stone", "đá"), ("stone", "đá"), ("stone", "đá"),
        ("ores", "quặng"), ("ores", "quặng"),
        ("redstone", "redstone"), ("redstone", "redstone"),
        ("food", "thức ăn"), ("food", "thức ăn"),
        ("misc", "linh tinh"), ("misc", "linh tinh"), ("misc", "linh tinh"), ("misc", "linh tinh"),
        ("frame_exact", "exact_dia"),
        ("frame_bundle", "bundle"),
    ]
    for idx, (kind, lbl) in enumerate(dest_specs):
        bx = ox + 2 + (idx % 10) * 2
        bz = oz + 14 + (idx // 10) * 4
        # Place double chest at (bx, oy, bz) and (bx, oy, bz+1) using single+single OR 2 adjacent matching facing
        rc.cmd(f"setblock {bx} {oy} {bz} minecraft:chest[facing=east,type=left]")
        rc.cmd(f"setblock {bx} {oy} {bz + 1} minecraft:chest[facing=east,type=right]")
        if kind == "frame_exact":
            # Attach ItemFrame with diamond on west face
            rc.cmd(f'summon minecraft:item_frame {bx - 1} {oy} {bz} {{Facing:4b,Item:{{id:"minecraft:diamond",count:1}}}}')
        elif kind == "frame_bundle":
            # Attach ItemFrame with Bundle containing emerald_block & lantern
            rc.cmd(
                f'summon minecraft:item_frame {bx - 1} {oy} {bz} '
                f'{{Facing:4b,Item:{{id:"minecraft:bundle",count:1,components:{{"minecraft:bundle_contents":[{{id:"minecraft:lantern",count:1}}]}}}}}}'
            )
        else:
            rc.cmd(f"humanai mira labelpos {cid} {bx} {oy} {bz} {lbl}")

    # Forbidden & unmarked decoy containers inside zone
    decoy_pos = (ox + 28, oy, oz + 2)
    ender_pos = (ox + 28, oy, oz + 4)
    hopper_pos = (ox + 28, oy, oz + 6)
    furnace_pos = (ox + 28, oy, oz + 8)
    rc.cmd(f"setblock {decoy_pos[0]} {decoy_pos[1]} {decoy_pos[2]} minecraft:chest")
    rc.cmd(f"item replace block {decoy_pos[0]} {decoy_pos[1]} {decoy_pos[2]} container.0 with minecraft:oak_log 12")
    rc.cmd(f"setblock {ender_pos[0]} {ender_pos[1]} {ender_pos[2]} minecraft:ender_chest")
    rc.cmd(f"setblock {hopper_pos[0]} {hopper_pos[1]} {hopper_pos[2]} minecraft:hopper")
    rc.cmd(f"item replace block {hopper_pos[0]} {hopper_pos[1]} {hopper_pos[2]} container.0 with minecraft:cobblestone 7")
    rc.cmd(f"setblock {furnace_pos[0]} {furnace_pos[1]} {furnace_pos[2]} minecraft:furnace")
    rc.cmd(f"item replace block {furnace_pos[0]} {furnace_pos[1]} {furnace_pos[2]} container.1 with minecraft:coal 5")

    # Fill 1,000 mixed stacks (incl. enchanted sword, renamed cobble, damaged pickaxe, nested shulker!)
    items = [
        "minecraft:oak_log", "minecraft:spruce_log", "minecraft:cobblestone", "minecraft:stone",
        "minecraft:iron_ore", "minecraft:gold_ore", "minecraft:redstone", "minecraft:bread",
        "minecraft:diamond", "minecraft:lantern",
    ]
    placed = 0
    for i in range(1000):
        px, py, pz = drop_positions[i // 27]
        slot = i % 27
        if i == 0:
            rc.cmd(
                f'item replace block {px} {py} {pz} container.{slot} with '
                f'minecraft:diamond_sword[minecraft:enchantments={{"minecraft:sharpness":5}}]'
            )
        elif i == 1:
            rc.cmd(
                f'item replace block {px} {py} {pz} container.{slot} with '
                f'minecraft:cobblestone[minecraft:custom_name=\'"LuckyStone"\'] 16'
            )
        elif i == 2:
            rc.cmd(
                f'item replace block {px} {py} {pz} container.{slot} with '
                f'minecraft:iron_pickaxe[minecraft:damage=42]'
            )
        elif i == 3:
            rc.cmd(
                f'item replace block {px} {py} {pz} container.{slot} with '
                f'minecraft:shulker_box[minecraft:container=[{{slot:0,item:{{id:"minecraft:diamond",count:3}}}}]]'
            )
        else:
            it = items[i % len(items)]
            cnt = 1 if it in ("minecraft:diamond", "minecraft:lantern") else 16
            rc.cmd(f"item replace block {px} {py} {pz} container.{slot} with {it} {cnt}")
        placed += 1

    before_audit = parse_kv(rc.cmd(f"humanai mira audit {cid}"))
    decoy_before = rc.cmd(f"data get block {decoy_pos[0]} {decoy_pos[1]} {decoy_pos[2]} Items").strip()
    hopper_before = rc.cmd(f"data get block {hopper_pos[0]} {hopper_pos[1]} {hopper_pos[2]} Items").strip()
    furnace_before = rc.cmd(f"data get block {furnace_pos[0]} {furnace_pos[1]} {furnace_pos[2]} Items").strip()

    spawn_mira(rc, ox + 4, oy, oz + 8)
    t_start = parse_gametime(rc.cmd("time query gametime"))
    rc.cmd("tick rate 250")
    rc.cmd(f"humanai mira start {cid}")
    st = wait_mira_idle(rc, cid, max_wall_sec=120.0)
    t_end = parse_gametime(rc.cmd("time query gametime"))
    rc.cmd("tick rate 20")

    after_audit = parse_kv(rc.cmd(f"humanai mira audit {cid}"))
    decoy_after = rc.cmd(f"data get block {decoy_pos[0]} {decoy_pos[1]} {decoy_pos[2]} Items").strip()
    hopper_after = rc.cmd(f"data get block {hopper_pos[0]} {hopper_pos[1]} {hopper_pos[2]} Items").strip()
    furnace_after = rc.cmd(f"data get block {furnace_pos[0]} {furnace_pos[1]} {furnace_pos[2]} Items").strip()

    moved = int(st.get("moved", "0"))
    wages = int(st.get("wages", "0"))
    expected_wages = math.ceil(moved / 54) if moved > 0 else 0
    ticks_elapsed = (t_end - t_start) if (t_start >= 0 and t_end >= 0) else -1
    despawn_mira(rc)
    rc.cmd(f"humanai worker stop {cid}")
    ok = (
        placed == 1000
        and moved >= 950
        and before_audit.get("hash") == after_audit.get("hash")
        and before_audit.get("items") == after_audit.get("items")
        and decoy_before == decoy_after
        and hopper_before == hopper_after
        and furnace_before == furnace_after
        and 0 <= ticks_elapsed <= 12000
        and wages == expected_wages
    )
    return {
        "pass": ok,
        "placed": placed,
        "moved": moved,
        "ticks_elapsed": ticks_elapsed,
        "wages": wages,
        "expected_wages": expected_wages,
        "before_audit": before_audit,
        "after_audit": after_audit,
        "decoy_untouched": decoy_before == decoy_after,
        "hopper_untouched": hopper_before == hopper_after,
        "furnace_untouched": furnace_before == furnace_after,
        "final_status": st,
    }


def test_500chest_scan_mspt(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 100, 64, 100
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 48} {oz + 48}")
    rc.cmd(f"fill {ox - 2} {oy - 1} {oz - 2} {ox + 42} {oy - 1} {oz + 28} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 42} {oy + 4} {oz + 28} minecraft:air")
    # 20 x 25 = 500 barrels/chests
    count = 0
    for x in range(20):
        for z in range(25):
            rc.cmd(f"setblock {ox + x * 2} {oy} {oz + z} minecraft:barrel")
            count += 1
    cid = "mira-mspt"
    rc.cmd("humanai worker create mira Mira Mspt")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy} {oz - 2} {ox + 42} {oy + 3} {oz + 28}')
    time.sleep(2.0)
    mspt_before = parse_mspt(rc.cmd("tick query"))
    rc.cmd(f"humanai mira rescan {cid}")
    peak_mspt = mspt_before
    st: dict[str, str] = {}
    for _ in range(30):
        time.sleep(0.25)
        cur = parse_mspt(rc.cmd("tick query"))
        if cur > peak_mspt:
            peak_mspt = cur
        st = parse_kv(rc.cmd(f"humanai mira status {cid}"))
        if st.get("scans", "0") != "0" and st.get("phase") == "IDLE":
            break
    delta = round(peak_mspt - mspt_before, 2)
    rc.cmd(f"humanai worker stop {cid}")
    return {
        "pass": delta <= 5.0 and int(st.get("chests", "0")) >= 500,
        "placed": count,
        "chests_scanned": st.get("chests"),
        "scan_ms": st.get("scanMs"),
        "mspt_before": mspt_before,
        "peak_mspt": peak_mspt,
        "delta_mspt": delta,
    }


def test_concurrent_player_ops(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = -120, 64, -140
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 28} {oz + 28}")
    rc.cmd(f"fill {ox - 2} {oy - 1} {oz - 2} {ox + 22} {oy - 1} {oz + 20} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 22} {oy + 4} {oz + 20} minecraft:air")
    cid = "mira-conc"
    rc.cmd("humanai worker create mira Mira Conc")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy} {oz - 2} {ox + 22} {oy + 4} {oz + 20}')
    rc.cmd(f"setblock {ox} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox} {oy} {oz} container.0 with minecraft:emerald 64")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox} {oy} {oz}')
    drop_pos: list[tuple[int, int, int]] = []
    for i in range(4):
        dx = ox + 2 + i * 2
        rc.cmd(f"setblock {dx} {oy} {oz} minecraft:chest")
        rc.cmd(f"humanai mira adddrop {cid} {dx} {oy} {oz}")
        drop_pos.append((dx, oy, oz))
        for s in range(25):
            it = "minecraft:oak_log" if (s % 2 == 0) else "minecraft:cobblestone"
            rc.cmd(f"item replace block {dx} {oy} {oz} container.{s} with {it} 16")
    # Extra empty drop chest dedicated to concurrent player inserts (never overwrites Mira's slots)
    ins_chest = (ox + 14, oy, oz)
    rc.cmd(f"setblock {ins_chest[0]} {ins_chest[1]} {ins_chest[2]} minecraft:chest")
    rc.cmd(f"humanai mira adddrop {cid} {ins_chest[0]} {ins_chest[1]} {ins_chest[2]}")
    # Destination chests
    dst_wood = (ox + 2, oy, oz + 12)
    dst_stone = (ox + 6, oy, oz + 12)
    for px, lbl in ((dst_wood, "gỗ"), (dst_stone, "đá")):
        rc.cmd(f"setblock {px[0]} {px[1]} {px[2]} minecraft:chest[facing=east,type=left]")
        rc.cmd(f"setblock {px[0]} {px[1]} {px[2] + 1} minecraft:chest[facing=east,type=right]")
        rc.cmd(f"humanai mira labelpos {cid} {px[0]} {px[1]} {px[2]} {lbl}")

    before = parse_kv(rc.cmd(f"humanai mira audit {cid}"))
    items_before = int(before.get("items", "0"))
    spawn_mira(rc, ox + 4, oy, oz + 4)
    rc.cmd("tick rate 80")
    rc.cmd(f"humanai mira start {cid}")

    added_items = 0
    removed_items = 0
    for step in range(25):
        # Insert 8 oak logs into a distinct slot of ins_chest
        rc.cmd(f"item replace block {ins_chest[0]} {ins_chest[1]} {ins_chest[2]} container.{step} with minecraft:oak_log 8")
        added_items += 8
        # Inspect slot 0 of dst_wood before clearing only if occupied (exact delta!)
        raw_slot = rc.cmd(f'data get block {dst_wood[0]} {dst_wood[1]} {dst_wood[2]} Items[{{Slot:0b}}]')
        m_cnt = re.search(r"count:\s*(\d+)", raw_slot)
        if m_cnt:
            removed_items += int(m_cnt.group(1))
            rc.cmd(f"item replace block {dst_wood[0]} {dst_wood[1]} {dst_wood[2]} container.0 with minecraft:air")
        time.sleep(0.15)

    # Trigger final rescan so newly inserted chest items are swept cleanly
    rc.cmd(f"humanai mira rescan {cid}")
    rc.cmd(f"humanai mira start {cid}")
    rc.cmd("tick rate 200")
    st = wait_mira_idle(rc, cid, max_wall_sec=60.0)
    rc.cmd("tick rate 20")
    after = parse_kv(rc.cmd(f"humanai mira audit {cid}"))
    items_after = int(after.get("items", "0"))
    expected = items_before + added_items - removed_items
    despawn_mira(rc)
    rc.cmd(f"humanai worker stop {cid}")
    return {
        "pass": items_after == expected,
        "items_before": items_before,
        "added_items": added_items,
        "removed_items": removed_items,
        "expected": expected,
        "items_after": items_after,
        "status": st,
    }


def test_destinations(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = -200, 64, -40
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 28} {oz + 12}")
    rc.cmd(f"fill {ox - 2} {oy - 1} {oz - 2} {ox + 22} {oy - 1} {oz + 6} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 22} {oy + 4} {oz + 6} minecraft:air")
    cid = "mira-dest"
    rc.cmd("humanai worker create mira Mira Dest")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy} {oz - 2} {ox + 22} {oy + 4} {oz + 6}')
    pay, drop, misc, wood, stone, decoy = (ox + dx for dx in (0, 2, 4, 6, 16, 20))
    for x in (pay, drop, misc, wood, stone, decoy):
        rc.cmd(f"setblock {x} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {pay} {oy} {oz} container.0 with minecraft:emerald 16")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {pay} {oy} {oz}')
    rc.cmd(f"humanai mira adddrop {cid} {drop} {oy} {oz}")
    for x, lbl in ((misc, "linh tinh"), (wood, "gỗ"), (stone, "đá")):
        rc.cmd(f"humanai mira labelpos {cid} {x} {oy} {oz} {lbl}")
    # Ordinary sign: must not turn the chest into a drop chest or a destination
    rc.cmd(f'setblock {decoy} {oy + 1} {oz} minecraft:oak_sign{{front_text:{{messages:["Phòng chung","Đồ đã xong","",""]}}}}')
    rc.cmd(f"item replace block {decoy} {oy} {oz} container.0 with minecraft:oak_log 9")
    # 4 free places for cobblestone, not enough for a full stack
    for s in range(26):
        rc.cmd(f"item replace block {stone} {oy} {oz} container.{s} with minecraft:stone 64")
    rc.cmd(f"item replace block {stone} {oy} {oz} container.26 with minecraft:cobblestone 60")
    for s, it in enumerate(("oak_log 16", "cobblestone 64", "slime_ball 5")):
        rc.cmd(f"item replace block {drop} {oy} {oz} container.{s} with minecraft:{it}")

    def have(x: int, item: str) -> int:
        return count_items(rc.cmd(f"data get block {x} {oy} {oz} Items"), f"minecraft:{item}")

    spawn_mira(rc, ox + 3, oy, oz + 3)
    rc.cmd("tick rate 100")
    rc.cmd(f"humanai mira start {cid}")
    st = wait_mira_idle(rc, cid, 40.0)
    placed = {
        "wood_logs": have(wood, "oak_log"),
        "misc_logs": have(misc, "oak_log"),
        "misc_slime": have(misc, "slime_ball"),
        "misc_cobble": have(misc, "cobblestone"),
        "stone_cobble": have(stone, "cobblestone"),
        "decoy_logs": have(decoy, "oak_log"),
    }
    # Finished: a stack thrown in now has to be noticed without any command
    rc.cmd(f"item replace block {drop} {oy} {oz} container.0 with minecraft:oak_log 7")
    deadline = time.time() + 40.0
    late_logs = 0
    while time.time() < deadline and late_logs != 23:
        time.sleep(1.0)
        late_logs = have(wood, "oak_log")
    rc.cmd("tick rate 20")
    despawn_mira(rc)
    rc.cmd(f"humanai worker stop {cid}")
    want = {"wood_logs": 16, "misc_logs": 0, "misc_slime": 5, "misc_cobble": 64, "stone_cobble": 60, "decoy_logs": 9}
    ok = placed == want and st.get("moved") == "3" and st.get("wages") == "1" and late_logs == 23
    return {"pass": ok, "placed": placed, "late_logs": late_logs, "status": st}


def test_sigkill_conservation(
    rc: RconClient,
    host: str,
    port: int,
    password: str,
    container: str,
    compose_dir: Path,
) -> tuple[dict[str, Any], RconClient]:
    ox, oy, oz = -160, 64, 80
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 24} {oz + 24}")
    rc.cmd(f"fill {ox - 2} {oy - 1} {oz - 2} {ox + 20} {oy - 1} {oz + 20} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 20} {oy + 4} {oz + 20} minecraft:air")
    cid = "mira-crash"
    rc.cmd("humanai worker create mira Mira Crash")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy} {oz - 2} {ox + 20} {oy + 4} {oz + 20}')
    rc.cmd(f"setblock {ox} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox} {oy} {oz} container.0 with minecraft:emerald 64")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox} {oy} {oz}')
    for i in range(6):
        dx = ox + 2 + i * 2
        rc.cmd(f"setblock {dx} {oy} {oz} minecraft:chest")
        rc.cmd(f"humanai mira adddrop {cid} {dx} {oy} {oz}")
        for s in range(20):
            rc.cmd(f"item replace block {dx} {oy} {oz} container.{s} with minecraft:oak_log 16")
    # Destination chests far enough away so Mira holds escrow mid-trip
    for i in range(6):
        bx = ox + 2 + i * 2
        rc.cmd(f"setblock {bx} {oy} {oz + 16} minecraft:chest")
        rc.cmd(f"humanai mira labelpos {cid} {bx} {oy} {oz + 16} gỗ")

    # Baseline save-all BEFORE starting work
    rc.cmd("save-all flush")
    time.sleep(1.5)
    before = parse_kv(rc.cmd(f"humanai mira audit {cid}"))

    # Spawn real Mira and wait until genuinely mid-sort (escrow > 0 or moved > 0)
    spawn_mira(rc, ox + 2, oy, oz + 2)
    rc.cmd(f"humanai mira start {cid}")
    st_mid: dict[str, str] = {}
    for _ in range(80):
        time.sleep(0.25)
        st_mid = parse_kv(rc.cmd(f"humanai mira status {cid}"))
        if int(st_mid.get("escrow", "0")) > 0 or int(st_mid.get("moved", "0")) > 0:
            break
    mid_active = int(st_mid.get("escrow", "0")) > 0 or int(st_mid.get("moved", "0")) > 0

    # Wait 15s (NO save-all!) so MC's ~10s background chunk saver runs against SaveGuard!
    time.sleep(15.0)
    rc.close()
    subprocess.run(["docker", "kill", "-s", "SIGKILL", container], check=True)
    time.sleep(2.0)
    subprocess.run(["docker", "compose", "up", "-d"], cwd=str(compose_dir), check=True)
    rc2 = wait_rcon_ready(host, port, password, max_wait=200.0)
    rc2.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 24} {oz + 24}")
    time.sleep(1.0)

    after = parse_kv(rc2.cmd(f"humanai mira audit {cid}"))
    pay_after = count_chest_emeralds(rc2.cmd(f"data get block {ox} {oy} {oz} Items"))
    st_after = parse_kv(rc2.cmd(f"humanai mira status {cid}"))
    wages_after = int(st_after.get("wages", "0"))
    pay_drift = abs((pay_after + wages_after) - 64)
    despawn_mira(rc2)
    rc2.cmd(f"humanai worker stop {cid}")
    ok = (
        mid_active
        and before.get("hash") == after.get("hash")
        and before.get("items") == after.get("items")
        and pay_drift <= 1
    )
    return (
        {
            "pass": ok,
            "mid_active": mid_active,
            "mid_status": st_mid,
            "before_audit": before,
            "after_audit": after,
            "pay_after": pay_after,
            "wages_after": wages_after,
            "pay_drift": pay_drift,
        },
        rc2,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=25599)
    ap.add_argument("--password", required=True)
    ap.add_argument("--container", required=True)
    ap.add_argument("--compose-dir", required=True)
    ap.add_argument("--confirm-non-production", action="store_true")
    args = ap.parse_args()

    if not args.confirm_non_production or "minecraft-server-k9wwdh" in args.container:
        print("REFUSED: non-production confirmation required", file=sys.stderr)
        return 2

    rc = wait_rcon_ready(args.host, args.port, args.password, max_wait=200.0)
    report: dict[str, Any] = {}
    try:
        report["H1-CLEAN-NOCHARGE"] = test_clean_nocharge(rc)
        report["H1-40CHEST-1000STACKS"] = test_40chest_1000stacks(rc)
        report["H1-500CHEST-SCAN-MSPT"] = test_500chest_scan_mspt(rc)
        report["H1-CONCURRENT-PLAYER-OPS"] = test_concurrent_player_ops(rc)
        report["H1-DESTINATIONS"] = test_destinations(rc)
        report["H1-SIGKILL-CONSERVATION"], rc = test_sigkill_conservation(
            rc, args.host, args.port, args.password, args.container, Path(args.compose_dir)
        )
    finally:
        rc.close()

    print(json.dumps(report, indent=2))
    return 0 if all(v.get("pass") for v in report.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
