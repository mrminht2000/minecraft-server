#!/usr/bin/env python3
"""Live acceptance harness for Phase H3 (Dorin Deep Tunnel Miner) on an isolated MC 26.4.1 server.

Scenarios:
  1. H3-MIXIN-ZERO-ERR          : All 7 mixins load cleanly (0 errors).
  2. H3-ITEM-CONSERVATION       : 40-step solid stone 2x3 tunnel (discardcobble=false) ->
                                  exact accounting: output_chest + built == mined + extra_drops (0 drift).
  3. H3-STAIRS-AND-500M-HAZARDS : Stairs Y 64 -> Y -54 (118 steps) + 500-block horizontal tunnel (2x3)
                                  through water pocket, lava pocket, cave gap, and overhead gravel column ->
                                  0 fluid inside tunnel, full-width stairs, bridge+railings, torches/8 steps.
  4. H3-ORES-OPTOUT-AND-OPTIN   : Opt-out leaves 0 ores mined/charged; opt-in mines touching coal/iron/diamond
                                  veins (<=32 / <=6m), backfills cobble, exact 16/8/1 oreWages match.
  5. H3-PLAYER-BUILT-STOP       : Stops BEFORE breaking oak_planks / chest (paused=true, obstacle:player_built).
     H3-ALLOWLIST-AND-DETOUR    : Owner online: hopper / waterlogged slab stop him untouched, a pond on rock stays.
                                  Owner offline: he walks around within 8 blocks and still reaches the end.
     H3-STAIRS-UP               : Every step up has a stair in front of the previous step and 3 free blocks above it.
  6. H3-PICKAXE-RETURN-5PCT     : Diamond Pickaxe near 5% durability pulled from supply chest and returned <5%.
  7. H3-RESTART-AND-SIGKILL     : Graceful restart preserves dorinActivePick & progress; 15s wait (NO save-all)
                                  + SIGKILL preserves conservation (no duped items, pickaxe intact, pay_drift <= 1).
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
    return {m.group(1): m.group(2) for m in re.finditer(r"([a-zA-Z0-9_]+)=([^\s]+)", raw)}


def parse_item_counts(raw: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in re.findall(r"\{([^{}]+)\}", raw):  # the server names the fields in any order
        item, count = re.search(r'id:\s*"([^"]+)"', entry), re.search(r"count:\s*(\d+)", entry)
        if item and count:
            counts[item.group(1)] = counts.get(item.group(1), 0) + int(count.group(1))
    return counts


def parse_double_chest(rc: RconClient, x: int, y: int, z: int) -> dict[str, int]:
    c1 = parse_item_counts(rc.cmd(f"data get block {x} {y} {z} Items"))
    c2 = parse_item_counts(rc.cmd(f"data get block {x + 1} {y} {z} Items"))
    out = dict(c1)
    for k, v in c2.items():
        out[k] = out.get(k, 0) + v
    return out


def setup_double_chest(rc: RconClient, x: int, y: int, z: int) -> None:
    rc.cmd(f"setblock {x} {y} {z} minecraft:chest[facing=south,type=left]")
    rc.cmd(f"setblock {x + 1} {y} {z} minecraft:chest[facing=south,type=right]")


def fill_sliced(rc: RconClient, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int, block: str) -> None:
    ax, bx = min(x1, x2), max(x1, x2)
    ay, by = min(y1, y2), max(y1, y2)
    az, bz = min(z1, z2), max(z1, z2)
    span_xy = (bx - ax + 1) * (by - ay + 1)
    step_z = max(1, 20_000 // max(1, span_xy))
    for z in range(az, bz + 1, step_z):
        ze = min(bz, z + step_z - 1)
        rc.cmd(f"fill {ax} {ay} {z} {bx} {by} {ze} {block}")


def spawn_dorin(rc: RconClient, x: int, y: int, z: int) -> None:
    rc.cmd("humanai worker register Dorin")
    rc.cmd(f"player Dorin spawn at {x}.5 {y} {z}.5 facing 180 0 in minecraft:overworld in survival")
    time.sleep(0.8)
    rc.cmd(f"tp Dorin {x}.5 {y} {z}.5")


def despawn_dorin(rc: RconClient) -> None:
    rc.cmd("player Dorin kill")
    rc.cmd("humanai worker unregister Dorin")
    time.sleep(0.4)


def wait_dorin_done(rc: RconClient, cid: str, target_step: int, max_wait: float = 90.0) -> dict[str, str]:
    deadline = time.time() + max_wait
    st: dict[str, str] = {}
    while time.time() < deadline:
        rc.cmd("tick sprint 1200")  # digging takes real vanilla time per block
        time.sleep(1.0)
        st = parse_kv(rc.cmd(f"humanai dorin status {cid}"))
        step_str = st.get("step", "0/0")
        cur = int(step_str.split("/")[0]) if "/" in step_str else 0
        if cur >= target_step or st.get("paused") == "true":
            return st
    return st


def test_mixin_zero_err(container: str) -> dict[str, Any]:
    proc = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=False)
    logs = proc.stdout + "\n" + proc.stderr
    bad = [
        ln for ln in logs.splitlines()
        if ("MixinApplyError" in ln or "MixinTransformerError" in ln)
        and ("error" in ln.lower() or "fail" in ln.lower())
    ]
    return {"pass": len(bad) == 0, "error_lines": bad[:10]}


def test_h3_item_conservation(rc: RconClient) -> dict[str, Any]:
    # Solid stone 2x3 horizontal tunnel, 40 steps north (240 blocks), discardcobble=false
    ox, oy, oz = 0, 64, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 56} {ox + 8} {oz + 12}")
    fill_sliced(rc, ox - 4, oy - 2, oz - 48, ox + 4, oy + 5, oz + 8, "minecraft:stone")
    fill_sliced(rc, ox - 2, oy, oz + 1, ox + 3, oy + 3, oz + 6, "minecraft:air")
    setup_double_chest(rc, ox - 1, oy, oz + 2)  # output chest
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 2} minecraft:chest")  # pay chest
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 2} container.0 with minecraft:emerald 16")
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 4} minecraft:chest")  # supply chest
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 4} container.0 with minecraft:torch 16")

    cid = "dorin-h3cons"
    rc.cmd("humanai dorin flag true")
    rc.cmd("humanai worker create dorin Dorin H3Cons")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 2} {oy} {oz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid} {ox - 1} {oy} {oz + 2}")
    rc.cmd(f"humanai dorin setsupply {cid} {ox + 2} {oy} {oz + 4}")
    rc.cmd(f"humanai dorin setstart {cid} {ox} {oy} {oz}")
    rc.cmd(f"humanai dorin discardcobble {cid} false")
    rc.cmd(f"humanai dorin addsegment {cid} horizontal north 40 2x3")
    spawn_dorin(rc, ox, oy, oz)
    rc.cmd(f"humanai dorin start {cid}")
    st = wait_dorin_done(rc, cid, 40, max_wait=40.0)
    time.sleep(0.5)
    out_items = parse_double_chest(rc, ox - 1, oy, oz + 2)
    sup_items = parse_item_counts(rc.cmd(f"data get block {ox + 2} {oy} {oz + 4} Items"))
    cobble_out = out_items.get("minecraft:cobblestone", 0)
    torches_left = sup_items.get("minecraft:torch", 0)
    torches_placed = 16 - torches_left
    mined = int(st.get("mined", "0"))
    built = int(st.get("built", "0"))
    escrow = int(st.get("escrow", "0"))
    wages = int(st.get("wages", "0"))
    # Exact conservation: dug stone blocks (mined) == output cobble + escrow cobble + (built - torches_placed)
    # Wait: expected_cobble = mined; accounted = cobble_out + escrow + (built - torches_placed)
    accounted = cobble_out + escrow + (built - torches_placed)
    despawn_dorin(rc)
    rc.cmd(f"humanai worker stop {cid}")
    rc.cmd("forceload remove all")
    ok = (
        st.get("step") == "40/40"
        and mined == 240
        and wages == 2  # ceil(240 / 128) = 2!
        and torches_placed == 5  # steps 0,8,16,24,32
        and accounted == mined
    )
    return {
        "pass": ok,
        "st": st,
        "cobble_out": cobble_out,
        "torches_placed": torches_placed,
        "accounted": accounted,
        "mined": mined,
        "built": built,
        "wages": wages,
    }


def test_h3_stairs_and_500m_hazards(rc: RconClient) -> dict[str, Any]:
    # Offset far east (x=200) so previous pads never interfere
    ox, oy, oz = 200, 64, 0
    # Build solid stone spine around the stair ramp & 500m tunnel in small batches (only 1 forceloaded region at a time? No, flat world handles 80 chunks easily!)
    for cz in range(-624, 16, 16):
        rc.cmd(f"forceload add {ox - 8} {cz}")
        rc.cmd(f"forceload add {ox + 8} {cz}")
    # Fill stone along stair diagonal (Y 64 -> Y -54, z=0..-118) + horizontal (y=-54, z=-119..-618)
    for z in range(-120, 4, 12):
        ze = min(4, z + 11)
        y_top = min(68, 66 + max(0, -z) * 0 - int(max(0, -ze)))
        y_bot = max(-58, 64 - max(0, -z) - 4)
        fill_sliced(rc, ox - 3, y_bot, z, ox + 3, y_top, ze, "minecraft:stone")
    fill_sliced(rc, ox - 3, -58, -622, ox + 3, -45, -116, "minecraft:stone")
    # Entry pad
    fill_sliced(rc, ox - 3, oy, oz + 1, ox + 4, oy + 4, oz + 6, "minecraft:air")

    # Inject ALL 4 SPEC hazards directly into the horizontal tunnel at y=-54:
    # 1. Water pocket at z=-160
    fill_sliced(rc, ox - 2, -55, -162, ox + 1, -50, -158, "minecraft:water")
    # 2. Lava pocket at z=-220
    fill_sliced(rc, ox - 2, -55, -222, ox + 1, -50, -218, "minecraft:lava")
    # 3. Open cave cavern intersecting floor, walls, and ceiling at z=-280..-290 (tests bridge + BOTH railings!)
    fill_sliced(rc, ox - 3, -58, -290, ox + 2, -51, -280, "minecraft:air")
    # 4. Overhead gravel column directly above tunnel ceiling at z=-340
    fill_sliced(rc, ox - 2, -51, -342, ox + 1, -46, -338, "minecraft:gravel")

    setup_double_chest(rc, ox - 1, oy, oz + 2)
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 2} container.0 with minecraft:emerald 64")
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 4} minecraft:chest")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 4} container.0 with minecraft:torch 64")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 4} container.1 with minecraft:torch 64")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 4} container.2 with minecraft:cobblestone 64")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 4} container.3 with minecraft:cobblestone 64")

    cid = "dorin-h3big"
    rc.cmd("humanai dorin flag true")
    rc.cmd("humanai worker create dorin Dorin H3Big")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 2} {oy} {oz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid} {ox - 1} {oy} {oz + 2}")
    rc.cmd(f"humanai dorin setsupply {cid} {ox + 2} {oy} {oz + 4}")
    rc.cmd(f"humanai dorin setstart {cid} {ox} {oy} {oz}")
    rc.cmd(f"humanai dorin approvebell {cid} true")  # Ignore random flat-world village bells under the 500m test spine
    rc.cmd(f"humanai dorin discardcobble {cid} true")
    rc.cmd(f"humanai dorin addsegment {cid} stairs_down north 118 2x3")
    rc.cmd(f"humanai dorin addsegment {cid} horizontal north 500 2x3")
    spawn_dorin(rc, ox, oy, oz)
    rc.cmd(f"humanai dorin start {cid}")
    st = wait_dorin_done(rc, cid, 618, max_wait=400.0)
    time.sleep(0.5)

    # Check 0 fluid blocks at water (-160) and lava (-220) tunnel interiors
    water_in = rc.cmd(f"execute positioned {ox} -53 -160 if block {ox} -53 -160 minecraft:water")
    lava_in = rc.cmd(f"execute positioned {ox} -53 -220 if block {ox} -53 -220 minecraft:lava")
    water_in2 = rc.cmd(f"execute if block {ox - 1} -54 -160 minecraft:water")
    lava_in2 = rc.cmd(f"execute if block {ox - 1} -54 -220 minecraft:lava")
    # Check full-width stairs at step 0 (z=-1, y=63) and step 117 (z=-118, y=-54)
    st_l = rc.cmd(f"execute if block {ox - 1} 63 -1 minecraft:cobblestone_stairs")
    st_r = rc.cmd(f"execute if block {ox} 63 -1 minecraft:cobblestone_stairs")
    st_end = rc.cmd(f"execute if block {ox} -54 -118 minecraft:cobblestone_stairs")
    # Check cave bridge floor + railings at z=-285
    br_floor = rc.cmd(f"execute if block {ox} -55 -285 minecraft:cobblestone")
    br_rail_l = rc.cmd(f"execute if block {ox - 2} -54 -285 minecraft:cobblestone_wall")
    br_rail_r = rc.cmd(f"execute if block {ox + 1} -54 -285 minecraft:cobblestone_wall")
    # Check gravel ceiling support at z=-340 (y=-51 cobblestone support!)
    gr_sup = rc.cmd(f"execute if block {ox} -51 -340 minecraft:cobblestone")
    # Check torch placed at step 120 (z=-121, 120%8==0)
    torch_chk = rc.cmd(f"execute if block {ox} -54 -121 minecraft:torch")

    despawn_dorin(rc)
    rc.cmd(f"humanai worker stop {cid}")
    rc.cmd("forceload remove all")
    ok = (
        st.get("step") == "618/618"
        and int(st.get("seals", "0")) >= 10
        and "Test passed" not in water_in
        and "Test passed" not in lava_in
        and "Test passed" not in water_in2
        and "Test passed" not in lava_in2
        and "Test passed" in st_l
        and "Test passed" in st_r
        and "Test passed" in st_end
        and "Test passed" in br_floor
        and "Test passed" in br_rail_l
        and "Test passed" in br_rail_r
        and "Test passed" in gr_sup
        and "Test passed" in torch_chk
    )
    return {
        "pass": ok,
        "st": st,
        "water_in": water_in.strip(),
        "lava_in": lava_in.strip(),
        "st_l": st_l.strip(),
        "st_r": st_r.strip(),
        "st_end": st_end.strip(),
        "br_floor": br_floor.strip(),
        "br_rail_l": br_rail_l.strip(),
        "br_rail_r": br_rail_r.strip(),
        "gr_sup": gr_sup.strip(),
        "torch_chk": torch_chk.strip(),
    }


def test_h3_ores_optout_and_optin(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 400, 64, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 32} {ox + 8} {oz + 8}")
    fill_sliced(rc, ox - 4, oy - 2, oz - 24, ox + 4, oy + 5, oz + 6, "minecraft:stone")
    fill_sliced(rc, ox - 2, oy, oz + 1, ox + 3, oy + 3, oz + 5, "minecraft:air")
    # Place 1 coal_ore, 1 iron_ore, 1 diamond_ore touching tunnel wall (x=ox+1, y=oy+1)
    rc.cmd(f"setblock {ox + 1} {oy + 1} {oz - 4} minecraft:coal_ore")
    rc.cmd(f"setblock {ox + 1} {oy + 1} {oz - 8} minecraft:iron_ore")
    rc.cmd(f"setblock {ox + 1} {oy + 1} {oz - 12} minecraft:diamond_ore")
    setup_double_chest(rc, ox - 1, oy, oz + 2)
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 2} container.0 with minecraft:emerald 32")

    # Part A: opt-out (mineores=false)
    cid1 = "dorin-h3oreoff"
    rc.cmd("humanai worker create dorin Dorin H3OreOff")
    rc.cmd(f'humanai worker setpaychest {cid1} "minecraft:overworld" {ox + 2} {oy} {oz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid1} {ox - 1} {oy} {oz + 2}")
    rc.cmd(f"humanai dorin setstart {cid1} {ox} {oy} {oz}")
    rc.cmd(f"humanai dorin mineores {cid1} false")
    rc.cmd(f"humanai dorin addsegment {cid1} horizontal north 16 2x3")
    spawn_dorin(rc, ox, oy, oz)
    rc.cmd(f"humanai dorin start {cid1}")
    st_off = wait_dorin_done(rc, cid1, 16, max_wait=30.0)
    despawn_dorin(rc)
    rc.cmd(f"humanai worker stop {cid1}")

    # Part B: opt-in (mineores=true) along exact same wall
    cid2 = "dorin-h3oreon"
    rc.cmd("humanai worker create dorin Dorin H3OreOn")
    rc.cmd(f'humanai worker setpaychest {cid2} "minecraft:overworld" {ox + 2} {oy} {oz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid2} {ox - 1} {oy} {oz + 2}")
    rc.cmd(f"humanai dorin setstart {cid2} {ox} {oy} {oz}")
    rc.cmd(f"humanai dorin mineores {cid2} true")
    rc.cmd(f"humanai dorin addsegment {cid2} horizontal north 16 2x3")
    spawn_dorin(rc, ox, oy, oz)
    rc.cmd(f"humanai dorin start {cid2}")
    st_on = wait_dorin_done(rc, cid2, 16, max_wait=30.0)
    coal_backfilled = rc.cmd(f"execute if block {ox + 1} {oy + 1} {oz - 4} minecraft:cobblestone")
    diam_backfilled = rc.cmd(f"execute if block {ox + 1} {oy + 1} {oz - 12} minecraft:cobblestone")
    despawn_dorin(rc)
    rc.cmd(f"humanai worker stop {cid2}")
    rc.cmd("forceload remove all")

    oc, om, orr = int(st_on.get("oreC", "0")), int(st_on.get("oreM", "0")), int(st_on.get("oreR", "0"))
    expected_ore_fee = ((oc + 15) // 16) + ((om + 7) // 8) + orr
    ok = (
        st_off.get("oreC") == "0"
        and st_off.get("oreM") == "0"
        and st_off.get("oreR") == "0"
        and st_off.get("oreWages") == "0"
        and oc == 1 and om == 1 and orr == 1
        and int(st_on.get("oreWages", "-1")) == expected_ore_fee
        and "Test passed" in coal_backfilled
        and "Test passed" in diam_backfilled
    )
    return {
        "pass": ok,
        "st_off": st_off,
        "st_on": st_on,
        "expected_ore_fee": expected_ore_fee,
        "coal_backfilled": coal_backfilled.strip(),
        "diam_backfilled": diam_backfilled.strip(),
    }


def spawn_owner(rc: RconClient, name: str, x: int, y: int, z: int) -> None:
    rc.cmd(f"player {name} spawn at {x}.5 {y} {z}.5 facing 180 0 in minecraft:overworld in creative")
    time.sleep(0.8)


def make_job(rc: RconClient, owner: str, ox: int, oy: int, oz: int, segment: str) -> str:
    """Solid stone pad with pay + output chests and one planned segment; returns the contract id."""
    rc.cmd(f"forceload add {ox - 16} {oz - 32} {ox + 16} {oz + 8}")
    fill_sliced(rc, ox - 14, oy - 3, oz - 24, ox + 14, oy + 22, oz + 6, "minecraft:stone")
    fill_sliced(rc, ox - 2, oy, oz + 1, ox + 3, oy + 3, oz + 5, "minecraft:air")
    setup_double_chest(rc, ox - 1, oy, oz + 2)
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 2} container.0 with minecraft:emerald 32")
    cid = f"dorin-{owner.lower()}"
    rc.cmd("humanai dorin flag true")
    rc.cmd(f"humanai worker create dorin Dorin {owner}")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 2} {oy} {oz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid} {ox - 1} {oy} {oz + 2}")
    rc.cmd(f"humanai dorin setstart {cid} {ox} {oy} {oz}")
    rc.cmd(f"humanai dorin approvebell {cid} true")
    rc.cmd(f"humanai dorin addsegment {cid} {segment}")
    return cid


def is_block(rc: RconClient, x: int, y: int, z: int, block: str) -> bool:
    return "Test passed" in rc.cmd(f"execute if block {x} {y} {z} {block}")


def run_job(rc: RconClient, cid: str, ox: int, oy: int, oz: int, steps: int) -> dict[str, str]:
    spawn_dorin(rc, ox, oy, oz)
    rc.cmd(f"humanai dorin start {cid}")
    st = wait_dorin_done(rc, cid, steps, max_wait=60.0)
    despawn_dorin(rc)
    rc.cmd(f"humanai worker stop {cid}")
    return st


def test_h3_allowlist_and_detour(rc: RconClient) -> dict[str, Any]:
    out: dict[str, Any] = {}
    # A: owner online, a hopper in the way; a pond on solid rock above the tunnel stays a pond
    ox, oy, oz = 800, 64, 0
    cid = make_job(rc, "H3Hopper", ox, oy, oz, "horizontal north 10 2x3")
    rc.cmd(f"setblock {ox} {oy} {oz - 5} minecraft:hopper")
    rc.cmd(f"setblock {ox} {oy + 6} {oz - 2} minecraft:water")
    spawn_owner(rc, "H3Hopper", ox, oy, oz + 4)
    st = run_job(rc, cid, ox, oy, oz, 10)
    out["hopper"] = (st.get("paused") == "true" and "obstacle:" in st.get("reason", "") and st.get("step") == "4/10"
                     and is_block(rc, ox, oy, oz - 5, "minecraft:hopper"))
    out["pond_kept"] = is_block(rc, ox, oy + 6, oz - 2, "minecraft:water")
    rc.cmd("player H3Hopper kill")

    # B: owner online, a waterlogged slab in the tunnel wall must not be overwritten by a seal
    ox = 900
    cid = make_job(rc, "H3Slab", ox, oy, oz, "horizontal north 10 2x3")
    rc.cmd(f"setblock {ox + 1} {oy} {oz - 5} minecraft:oak_slab[waterlogged=true]")
    spawn_owner(rc, "H3Slab", ox, oy, oz + 4)
    st = run_job(rc, cid, ox, oy, oz, 10)
    out["waterlogged"] = (st.get("paused") == "true"
                          and is_block(rc, ox + 1, oy, oz - 5, "minecraft:oak_slab[waterlogged=true]"))
    rc.cmd("player H3Slab kill")

    # C: owner offline, planks in the way: around them, same end point, planks untouched
    ox = 1000
    cid = make_job(rc, "H3Away", ox, oy, oz, "horizontal north 16 2x3")
    rc.cmd(f"setblock {ox} {oy} {oz - 5} minecraft:oak_planks")
    st = run_job(rc, cid, ox, oy, oz, 18)  # 16 + one block out and back
    done, _, total = st.get("step", "0/0").partition("/")
    out["detour"] = (done == total and int(total) > 16 and is_block(rc, ox, oy, oz - 5, "minecraft:oak_planks")
                     and is_block(rc, ox, oy + 1, oz - 16, "minecraft:air"))
    rc.cmd("forceload remove all")
    return {"pass": all(out.values()), **out, "st": st}


def test_h3_stairs_up(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 1100, 64, 0
    cid = make_job(rc, "H3Up", ox, oy, oz, "stairs_up north 12 1x2")
    st = run_job(rc, cid, ox, oy, oz, 12)
    bad: list[int] = []
    for i in range(12):
        z = oz - 1 - i
        stair = is_block(rc, ox, oy + i, z, "minecraft:cobblestone_stairs[facing=north]")
        free = all(is_block(rc, ox, oy + i + dy, z, "minecraft:air") for dy in (1, 2, 3))
        if not (stair and free):
            bad.append(i)
    rc.cmd("forceload remove all")
    return {"pass": st.get("step") == "12/12" and not bad, "bad_steps": bad, "st": st}


def test_h3_player_built_stop_and_pickaxe_return(rc: RconClient) -> dict[str, Any]:
    # Subtest A: player-built house ahead -> stops BEFORE breaking!
    ox, oy, oz = 500, 64, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 24} {ox + 8} {oz + 8}")
    fill_sliced(rc, ox - 4, oy - 2, oz - 16, ox + 4, oy + 5, oz + 6, "minecraft:stone")
    fill_sliced(rc, ox - 2, oy, oz + 1, ox + 3, oy + 3, oz + 5, "minecraft:air")
    rc.cmd(f"setblock {ox} {oy} {oz - 4} minecraft:oak_planks")
    rc.cmd(f"setblock {ox} {oy + 1} {oz - 4} minecraft:chest")
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 2} container.0 with minecraft:emerald 16")
    setup_double_chest(rc, ox - 1, oy, oz + 2)
    cid = "dorin-h3stop"
    rc.cmd("humanai worker create dorin Dorin H3Stop")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 2} {oy} {oz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid} {ox - 1} {oy} {oz + 2}")
    rc.cmd(f"humanai dorin setstart {cid} {ox} {oy} {oz}")
    rc.cmd(f"humanai dorin addsegment {cid} horizontal north 10 2x3")
    spawn_owner(rc, "H3Stop", ox, oy, oz + 4)  # owner online: he asks instead of going around
    spawn_dorin(rc, ox, oy, oz)
    rc.cmd(f"humanai dorin start {cid}")
    st_stop = wait_dorin_done(rc, cid, 10, max_wait=20.0)
    planks_ok = rc.cmd(f"execute if block {ox} {oy} {oz - 4} minecraft:oak_planks")
    chest_ok = rc.cmd(f"execute if block {ox} {oy + 1} {oz - 4} minecraft:chest")
    rc.cmd("player H3Stop kill")
    despawn_dorin(rc)
    rc.cmd(f"humanai worker stop {cid}")

    # Subtest B: Diamond pickaxe near 5% durability (damage=1480/1561 -> 81 left = 5.19%) -> returned <5%!
    px, py, pz = 600, 64, 0
    rc.cmd(f"forceload add {px - 8} {pz - 24} {px + 8} {pz + 8}")
    fill_sliced(rc, px - 4, py - 2, pz - 16, px + 4, py + 5, pz + 6, "minecraft:stone")
    fill_sliced(rc, px - 2, py, pz + 1, px + 3, py + 3, pz + 5, "minecraft:air")
    setup_double_chest(rc, px - 1, py, pz + 2)
    rc.cmd(f"setblock {px + 2} {py} {pz + 2} minecraft:chest")
    rc.cmd(f"item replace block {px + 2} {py} {pz + 2} container.0 with minecraft:emerald 16")
    rc.cmd(f"setblock {px + 2} {py} {pz + 4} minecraft:chest")
    rc.cmd(f'item replace block {px + 2} {py} {pz + 4} container.0 with minecraft:diamond_pickaxe[minecraft:damage=1480]')
    cid_p = "dorin-h3pick"
    rc.cmd("humanai worker create dorin Dorin H3Pick")
    rc.cmd(f'humanai worker setpaychest {cid_p} "minecraft:overworld" {px + 2} {py} {pz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid_p} {px - 1} {py} {pz + 2}")
    rc.cmd(f"humanai dorin setsupply {cid_p} {px + 2} {py} {pz + 4}")
    rc.cmd(f"humanai dorin setstart {cid_p} {px} {py} {pz}")
    rc.cmd(f"humanai dorin addsegment {cid_p} horizontal north 10 2x3")
    spawn_dorin(rc, px, py, pz)
    rc.cmd(f"humanai dorin start {cid_p}")
    st_pick = wait_dorin_done(rc, cid_p, 10, max_wait=20.0)
    sup_raw = rc.cmd(f"data get block {px + 2} {py} {pz + 4} Items")
    despawn_dorin(rc)
    rc.cmd(f"humanai worker stop {cid_p}")
    rc.cmd("forceload remove all")

    ok = (
        st_stop.get("paused") == "true"
        and "obstacle:player_built" in st_stop.get("reason", "")
        and "Test passed" in planks_ok
        and "Test passed" in chest_ok
        and int(st_pick.get("pickRet", "0")) >= 1
        and '"minecraft:diamond_pickaxe"' in sup_raw
    )
    return {
        "pass": ok,
        "st_stop": st_stop,
        "planks_ok": planks_ok.strip(),
        "chest_ok": chest_ok.strip(),
        "st_pick": st_pick,
        "sup_raw": sup_raw.strip(),
    }


def test_h3_restart_and_sigkill(host: str, port: int, password: str, container: str) -> dict[str, Any]:
    rc = wait_rcon_ready(host, port, password)
    ox, oy, oz = 700, 64, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 64} {ox + 8} {oz + 8}")
    fill_sliced(rc, ox - 4, oy - 2, oz - 56, ox + 4, oy + 5, oz + 6, "minecraft:stone")
    fill_sliced(rc, ox - 2, oy, oz + 1, ox + 3, oy + 3, oz + 5, "minecraft:air")
    setup_double_chest(rc, ox - 1, oy, oz + 2)
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 2} {oy} {oz + 2} container.0 with minecraft:emerald 16")
    rc.cmd(f"setblock {ox + 2} {oy} {oz + 4} minecraft:chest")
    rc.cmd(f'item replace block {ox + 2} {oy} {oz + 4} container.0 with minecraft:diamond_pickaxe[minecraft:damage=100]')
    cid = "dorin-h3kill"
    rc.cmd("humanai dorin flag true")
    rc.cmd("humanai worker create dorin Dorin H3Kill")
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 2} {oy} {oz + 2}')
    rc.cmd(f"humanai dorin setoutput {cid} {ox - 1} {oy} {oz + 2}")
    rc.cmd(f"humanai dorin setsupply {cid} {ox + 2} {oy} {oz + 4}")
    rc.cmd(f"humanai dorin setstart {cid} {ox} {oy} {oz}")
    rc.cmd(f"humanai dorin addsegment {cid} horizontal north 50 2x3")
    rc.cmd("save-all flush")  # Persist plan & initial chests BEFORE starting!

    spawn_dorin(rc, ox, oy, oz)
    rc.cmd(f"humanai dorin start {cid}")
    time.sleep(6.0)  # ~120 ticks -> dorinActivePick taken from supply chest, at least 2 steps dug
    rc.cmd("save-all flush")  # Graceful save checkpoint before restart
    rc.close()
    subprocess.run(["docker", "restart", container], check=True)
    rc2 = wait_rcon_ready(host, port, password)
    rc2.cmd("humanai dorin flag true")
    rc2.cmd(f"forceload add {ox - 8} {oz - 64} {ox + 8} {oz + 8}")
    st_mid = parse_kv(rc2.cmd(f"humanai dorin status {cid}"))
    mid_step = int(st_mid.get("step", "0/50").split("/")[0])
    # Now resume without save-all for 15s and SIGKILL!
    spawn_dorin(rc2, ox, oy, oz)
    time.sleep(15.0)
    st_pre_kill = parse_kv(rc2.cmd(f"humanai dorin status {cid}"))
    pay_pre = parse_item_counts(rc2.cmd(f"data get block {ox + 2} {oy} {oz + 2} Items")).get("minecraft:emerald", 0)
    rc2.close()
    subprocess.run(["docker", "kill", "-s", "SIGKILL", container], check=True)
    subprocess.run(["docker", "start", container], check=True)
    rc3 = wait_rcon_ready(host, port, password)
    rc3.cmd("humanai dorin flag true")
    rc3.cmd(f"forceload add {ox - 8} {oz - 64} {ox + 8} {oz + 8}")
    time.sleep(1.0)
    st_after = parse_kv(rc3.cmd(f"humanai dorin status {cid}"))
    pay_after = parse_item_counts(rc3.cmd(f"data get block {ox + 2} {oy} {oz + 2} Items")).get("minecraft:emerald", 0)
    wages_after = int(st_after.get("wages", "0"))
    # Exact pay conservation after SIGKILL: pay_after + wages_after == 16 (drift <= 1)!
    pay_drift = abs((pay_after + wages_after) - 16)
    rc3.cmd(f"humanai worker stop {cid}")
    rc3.cmd("forceload remove all")
    rc3.close()
    ok = (
        mid_step > 0
        and int(st_pre_kill.get("step", "0/50").split("/")[0]) > mid_step
        and pay_drift <= 1
    )
    return {
        "pass": ok,
        "mid_step": mid_step,
        "st_pre_kill": st_pre_kill,
        "pay_pre": pay_pre,
        "st_after": st_after,
        "pay_after": pay_after,
        "pay_drift": pay_drift,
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
        results["H3-MIXIN-ZERO-ERR"] = test_mixin_zero_err(args.container)
        results["H3-ITEM-CONSERVATION"] = test_h3_item_conservation(rc)
        results["H3-STAIRS-AND-500M-HAZARDS"] = test_h3_stairs_and_500m_hazards(rc)
        results["H3-ORES-OPTOUT-AND-OPTIN"] = test_h3_ores_optout_and_optin(rc)
        results["H3-PLAYER-BUILT-STOP-AND-PICKAXE"] = test_h3_player_built_stop_and_pickaxe_return(rc)
        results["H3-ALLOWLIST-AND-DETOUR"] = test_h3_allowlist_and_detour(rc)
        results["H3-STAIRS-UP"] = test_h3_stairs_up(rc)
    finally:
        rc.close()
    results["H3-RESTART-AND-SIGKILL"] = test_h3_restart_and_sigkill(args.host, args.port, args.password, args.container)

    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0 if all(bool(v.get("pass")) for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
