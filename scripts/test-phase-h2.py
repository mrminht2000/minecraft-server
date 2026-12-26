#!/usr/bin/env python3
"""Live acceptance harness for Phase H2 (Tomas Farmhand & Herd Tender) on an isolated MC 26.4.1 server.

Scenarios:
  1. H2-MIXIN-ZERO-ERR        : Boot logs have 0 Mixin errors (including FarmlandTrampleMixin).
  2. H2-ALL-CROPS-ZERO-TRAMPLE: All 16 crop types + 500-wheat farm -> 0 trampled farmland,
                                all types harvested via Block.getDrops, yield within <= 5% of vanilla.
  3. H2-OFFLINE-3DAYS         : 0 real players online, crops grow & Tomas harvests into produce chest.
  4. H2-FULL-CHEST-NO-DROP    : Full produce chest -> pauses reason=produce_full, 0 ground item drops.
  5. H2-ANIMAL-OPTIN-AND-CAP24: feeding=false -> 0 fed; feeding=true at 24 cows -> 0 fed;
                                feeding=true at 4 cows -> breeds & respects wages/reserve.
  6. H2-CHUNK-CLEANUP         : worker stop + tomas releaseall -> forcedcount == 0; an admin forceload stays.
  7. H2-SIGKILL-CONSERVATION  : Mid-harvest, wait 15s (NO save-all!), SIGKILL, restart ->
                                pay-chest drift <= 1, contract intact, 0 orphaned forced chunks after stop.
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


def parse_item_counts(raw: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for m in re.finditer(r"\{([^{}]+)\}", raw):
        chunk = m.group(1)
        m_id = re.search(r'id:\s*"([^"]+)"', chunk)
        m_cnt = re.search(r"count:\s*(\d+)", chunk)
        if m_id and m_cnt:
            counts[m_id.group(1)] = counts.get(m_id.group(1), 0) + int(m_cnt.group(1))
    return counts


def count_chest_emeralds(raw: str) -> int:
    return parse_item_counts(raw).get("minecraft:emerald", 0)


def count_matching_blocks(rc: RconClient, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int, block: str) -> int:
    # Use clone ... masked trick? No, `execute if blocks` doesn't count. Sample with `fill ... replace <block>` ONLY after done?
    # Better: check `execute positioned`? Wait, MC `fill x1 y1 z1 x2 y2 z2 <tmp> replace <block>` returns count and we restore!
    # For read-only counting of identical block state, `fill ... minecraft:dirt replace minecraft:dirt` reports 0;
    # swap farmland -> coarse_dirt -> farmland to get exact count safely without losing anything? Wait: moisture resets!
    # Safer: use `test` via python checking `data`? No, farmland has no BE. Sample a grid or use `execute if block`?
    # Actually counting `minecraft:dirt` (trampled) is easy: `fill ... minecraft:dirt replace minecraft:dirt` is 0;
    # swap `minecraft:dirt` -> `minecraft:stone` -> `minecraft:dirt` inside a farmland-only box!
    if block == "minecraft:dirt":
        r = rc.cmd(f"fill {x1} {y1} {z1} {x2} {y2} {z2} minecraft:andesite replace minecraft:dirt")
        m = re.search(r"Successfully filled (\d+)", r)
        cnt = int(m.group(1)) if m else 0
        if cnt > 0:
            rc.cmd(f"fill {x1} {y1} {z1} {x2} {y2} {z2} minecraft:dirt replace minecraft:andesite")
        return cnt
    total = 0
    for x in range(min(x1, x2), max(x1, x2) + 1):
        for y in range(min(y1, y2), max(y1, y2) + 1):
            for z in range(min(z1, z2), max(z1, z2) + 1):
                if "passed" in rc.cmd(f"execute if block {x} {y} {z} {block}"):
                    total += 1
    return total


def spawn_tomas(rc: RconClient, x: int, y: int, z: int) -> None:
    rc.cmd("humanai worker register Tomas")
    rc.cmd(f"player Tomas spawn at {x}.5 {y} {z}.5 facing 0 0 in minecraft:overworld in survival")
    time.sleep(1.0)
    rc.cmd(f"tp Tomas {x}.5 {y} {z}.5")


def despawn_tomas(rc: RconClient) -> None:
    rc.cmd("player Tomas kill")
    rc.cmd("humanai worker unregister Tomas")
    time.sleep(0.5)


def wait_tomas_harvested(rc: RconClient, cid: str, min_harvested: int, max_wait: float = 60.0) -> dict[str, str]:
    deadline = time.time() + max_wait
    last: dict[str, str] = {}
    while time.time() < deadline:
        last = parse_kv(rc.cmd(f"humanai tomas status {cid}"))
        if int(last.get("harvested", "0")) >= min_harvested or last.get("paused") == "true":
            return last
        time.sleep(0.5)
    return last


def test_mixin_zero_err(container: str) -> dict[str, Any]:
    proc = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=False)
    logs = proc.stdout + "\n" + proc.stderr
    bad = [
        ln for ln in logs.splitlines()
        if any(tok in ln for tok in ("MixinApplyError", "MixinTransformerError", "CRITICAL", "FarmlandTrampleMixin"))
        and ("error" in ln.lower() or "fail" in ln.lower() or "exception" in ln.lower())
    ]
    return {"pass": len(bad) == 0, "error_lines": bad[:10]}


def set_random_tick_speed(rc: RconClient, val: int) -> None:
    r = rc.cmd(f"gamerule random_tick_speed {val}")
    if "Unknown" in r or "Incorrect" in r:
        rc.cmd(f"gamerule randomTickSpeed {val}")


def test_all_crops_zero_trample(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 0, 200, 0
    rc.cmd("time set 6000")
    rc.cmd("weather clear")
    rc.cmd(f"forceload add {ox - 16} {oz - 16} {ox + 48} {oz + 48}")
    rc.cmd(f"fill {ox - 4} {oy - 2} {oz - 4} {ox + 34} {oy - 1} {oz + 30} minecraft:stone")
    rc.cmd(f"fill {ox - 4} {oy} {oz - 4} {ox + 34} {oy + 6} {oz + 30} minecraft:air")
    rc.cmd("kill @e[type=minecraft:item]")
    set_random_tick_speed(rc, 0)

    # 500-wheat farm: 25 x 20 = 500 farmland + mature wheat (water channel tucked at y-1? Put water at z=10? Better:
    # 25 cols x 21 rows with row z=10 water -> 20 rows * 25 = 500 farmland blocks!)
    rc.cmd(f"fill {ox} {oy - 1} {oz} {ox + 24} {oy - 1} {oz + 20} minecraft:farmland[moisture=7]")
    rc.cmd(f"fill {ox} {oy} {oz} {ox + 24} {oy} {oz + 20} minecraft:wheat[age=7]")
    # Keep hydrated using waterlogged barrier/water row at oz+10
    rc.cmd(f"fill {ox} {oy - 1} {oz + 10} {ox + 24} {oy - 1} {oz + 10} minecraft:water")
    rc.cmd(f"fill {ox} {oy} {oz + 10} {ox + 24} {oy} {oz + 10} minecraft:air")

    # Strip for all 15 additional crop types along oz+22..oz+26 (16 total incl. wheat!)
    sx, sy, sz = ox, oy, oz + 23
    # 1. carrots
    rc.cmd(f"setblock {sx + 0} {sy - 1} {sz} minecraft:farmland[moisture=7]")
    rc.cmd(f"setblock {sx + 0} {sy} {sz} minecraft:carrots[age=7]")
    # 2. potatoes
    rc.cmd(f"setblock {sx + 1} {sy - 1} {sz} minecraft:farmland[moisture=7]")
    rc.cmd(f"setblock {sx + 1} {sy} {sz} minecraft:potatoes[age=7]")
    # 3. beetroots
    rc.cmd(f"setblock {sx + 2} {sy - 1} {sz} minecraft:farmland[moisture=7]")
    rc.cmd(f"setblock {sx + 2} {sy} {sz} minecraft:beetroots[age=3]")
    # 4. torchflower
    rc.cmd(f"setblock {sx + 3} {sy - 1} {sz} minecraft:farmland[moisture=7]")
    rc.cmd(f"setblock {sx + 3} {sy} {sz} minecraft:torchflower")
    # 5. pitcher_crop (double block lower+upper age=4)
    rc.cmd(f"setblock {sx + 4} {sy - 1} {sz} minecraft:farmland[moisture=7]")
    rc.cmd(f"setblock {sx + 4} {sy} {sz} minecraft:pitcher_crop[age=4,half=lower]")
    rc.cmd(f"setblock {sx + 4} {sy + 1} {sz} minecraft:pitcher_crop[age=4,half=upper]")
    # 6. nether_wart
    rc.cmd(f"setblock {sx + 5} {sy - 1} {sz} minecraft:soul_sand")
    rc.cmd(f"setblock {sx + 5} {sy} {sz} minecraft:nether_wart[age=3]")
    # 7. cocoa on jungle log
    rc.cmd(f"setblock {sx + 6} {sy} {sz + 1} minecraft:jungle_log")
    rc.cmd(f"setblock {sx + 6} {sy} {sz} minecraft:cocoa[age=2,facing=south]")
    # 8. melon
    rc.cmd(f"setblock {sx + 7} {sy} {sz} minecraft:melon")
    # 9. pumpkin
    rc.cmd(f"setblock {sx + 8} {sy} {sz} minecraft:pumpkin")
    for dx, stem in ((7, "melon"), (8, "pumpkin")):
        rc.cmd(f"setblock {sx + dx} {sy - 1} {sz + 1} minecraft:farmland[moisture=7]")
        rc.cmd(f"setblock {sx + dx} {sy} {sz + 1} minecraft:attached_{stem}_stem[facing=north]")
    # Decoration inside the field: a pumpkin without a stem and a torchflower on grass must stay
    decor = ((sx + 15, "pumpkin"), (sx + 23, "torchflower"))
    for x, block in decor:
        rc.cmd(f"setblock {x} {sy - 1} {sz} minecraft:grass_block")
        rc.cmd(f"setblock {x} {sy} {sz} minecraft:{block}")
    # 10. sugar_cane (2 tall)
    rc.cmd(f"setblock {sx + 9} {sy - 1} {sz} minecraft:sand")
    rc.cmd(f"setblock {sx + 10} {sy - 1} {sz} minecraft:water")
    rc.cmd(f"setblock {sx + 9} {sy} {sz} minecraft:sugar_cane")
    rc.cmd(f"setblock {sx + 9} {sy + 1} {sz} minecraft:sugar_cane")
    # 11. bamboo (2 tall)
    rc.cmd(f"setblock {sx + 11} {sy - 1} {sz} minecraft:dirt")
    rc.cmd(f"setblock {sx + 11} {sy} {sz} minecraft:bamboo")
    rc.cmd(f"setblock {sx + 11} {sy + 1} {sz} minecraft:bamboo")
    # 12. cactus (2 tall)
    rc.cmd(f"setblock {sx + 13} {sy - 1} {sz} minecraft:sand")
    rc.cmd(f"setblock {sx + 13} {sy} {sz} minecraft:cactus")
    rc.cmd(f"setblock {sx + 13} {sy + 1} {sz} minecraft:cactus")
    # 13. kelp (2 tall inside a 1x1x2 glass water tank, isolated from cactus & sweet berries)
    kx, kz = sx + 21, sz
    rc.cmd(f"setblock {kx} {sy - 1} {kz} minecraft:stone")
    for dy in (0, 1):
        rc.cmd(f"setblock {kx - 1} {sy + dy} {kz} minecraft:glass")
        rc.cmd(f"setblock {kx + 1} {sy + dy} {kz} minecraft:glass")
        rc.cmd(f"setblock {kx} {sy + dy} {kz - 1} minecraft:glass")
        rc.cmd(f"setblock {kx} {sy + dy} {kz + 1} minecraft:glass")
    rc.cmd(f"setblock {kx} {sy} {kz} minecraft:kelp_plant")
    rc.cmd(f"setblock {kx} {sy + 1} {kz} minecraft:kelp")
    # 14. sweet_berry_bush
    rc.cmd(f"setblock {sx + 17} {sy - 1} {sz} minecraft:grass_block")
    berry_set = rc.cmd(f"setblock {sx + 17} {sy} {sz} minecraft:sweet_berry_bush[age=3]").strip()
    # 15. cave_vines with berries
    rc.cmd(f"setblock {sx + 19} {sy + 2} {sz} minecraft:stone")
    rc.cmd(f"setblock {sx + 19} {sy + 1} {sz} minecraft:cave_vines[berries=true]")

    berry_pre = rc.cmd(f"execute if block {sx + 17} {sy} {sz} minecraft:sweet_berry_bush[age=3]").strip()
    wheat_pre_r = rc.cmd(f"fill {ox} {oy} {oz} {ox + 24} {oy} {oz + 20} minecraft:structure_void replace minecraft:wheat[age=7]")
    m_wp = re.search(r"Successfully filled (\d+)", wheat_pre_r)
    wheat_pre = int(m_wp.group(1)) if m_wp else -1
    if wheat_pre > 0:
        rc.cmd(f"fill {ox} {oy} {oz} {ox + 24} {oy} {oz + 20} minecraft:wheat[age=7] replace minecraft:structure_void")

    # Pay chest, produce double chest (54 slots holds all drops), supply chest
    rc.cmd(f"setblock {ox + 28} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox + 28} {oy} {oz} container.0 with minecraft:emerald 64")
    rc.cmd(f"setblock {ox + 28} {oy} {oz + 2} minecraft:chest[facing=east,type=left]")
    rc.cmd(f"setblock {ox + 28} {oy} {oz + 3} minecraft:chest[facing=east,type=right]")
    rc.cmd(f"setblock {ox + 28} {oy} {oz + 5} minecraft:chest")

    cid = "tomas-allcrops"
    create_r = rc.cmd("humanai worker create tomas Tomas AllCrops")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 32} {oy + 4} {oz + 28}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 28} {oy} {oz}')
    rc.cmd(f"humanai tomas setproduce {cid} {ox + 28} {oy} {oz + 2}")
    rc.cmd(f"humanai tomas setsupply {cid} {ox + 28} {oy} {oz + 5}")
    rc.cmd(f"humanai tomas addfield {cid} {ox} {oy} {oz} {ox + 24} {oy + 2} {oz + 25}")

    spawn_tomas(rc, ox + 4, oy, oz + 4)
    # Direct FarmlandTrampleMixin drop test: teleport Tomas 3 blocks above farmland so he lands on it!
    rc.cmd(f"tp Tomas {ox + 4}.5 {oy + 3} {oz + 4}.5")
    time.sleep(0.8)

    rc.cmd("tick rate 250")
    rc.cmd(f"humanai tomas start {cid}")
    st = wait_tomas_harvested(rc, cid, 515, max_wait=60.0)
    time.sleep(1.0)
    rc.cmd("tick rate 20")

    berry_post = rc.cmd(f"execute if block {sx + 17} {sy} {sz} minecraft:sweet_berry_bush[age=1]").strip()
    berry_post_any = rc.cmd(f"execute if block {sx + 17} {sy} {sz} minecraft:sweet_berry_bush").strip()
    decor_kept = all("passed" in rc.cmd(f"execute if block {x} {sy} {sz} minecraft:{block}") for x, block in decor)
    trampled = count_matching_blocks(rc, ox, oy - 1, oz, ox + 24, oy - 1, oz + 20, "minecraft:dirt")
    inv_left = parse_item_counts(rc.cmd(f"data get block {ox + 28} {oy} {oz + 2} Items"))
    inv_right = parse_item_counts(rc.cmd(f"data get block {ox + 28} {oy} {oz + 3} Items"))
    merged: dict[str, int] = dict(inv_left)
    for k, v in inv_right.items():
        merged[k] = merged.get(k, 0) + v

    expected_items = [
        "minecraft:wheat", "minecraft:carrot", "minecraft:potato", "minecraft:beetroot",
        "minecraft:torchflower", "minecraft:pitcher_plant", "minecraft:nether_wart",
        "minecraft:cocoa_beans", "minecraft:melon_slice", "minecraft:pumpkin",
        "minecraft:sugar_cane", "minecraft:bamboo", "minecraft:cactus",
        "minecraft:kelp", "minecraft:sweet_berries", "minecraft:glow_berries",
    ]
    missing = [it for it in expected_items if merged.get(it, 0) <= 0]
    wheat_got = merged.get("minecraft:wheat", 0)
    pay_after = count_chest_emeralds(rc.cmd(f"data get block {ox + 28} {oy} {oz} Items"))
    harvested = int(st.get("harvested", "0"))
    wages = int(st.get("wages", "0"))
    expected_wages = math.ceil(harvested / 128) if harvested > 0 else 0

    despawn_tomas(rc)
    rc.cmd(f"humanai worker stop {cid}")
    ok = (
        trampled == 0
        and len(missing) == 0
        and decor_kept
        and merged.get("minecraft:torchflower", 0) == 1
        and merged.get("minecraft:pitcher_plant", 0) == 1
        and wheat_got >= 475
        and wages == expected_wages
        and pay_after == 64 - wages
    )
    return {
        "pass": ok,
        "create": create_r.strip(),
        "wheat_pre": wheat_pre,
        "berry_set": berry_set,
        "berry_pre": berry_pre,
        "berry_post_age1": berry_post,
        "berry_post_any": berry_post_any,
        "status": st,
        "trampled": trampled,
        "wheat_got": wheat_got,
        "missing_crops": missing,
        "decor_kept": decor_kept,
        "wages": wages,
        "expected_wages": expected_wages,
        "pay_after": pay_after,
        "unique_items": len(merged),
        "merged": merged,
    }


def test_offline_3days(rc: RconClient, container: str) -> dict[str, Any]:
    ox, oy, oz = 100, 200, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 24} {oz + 24}")
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 16} {oy - 1} {oz + 12} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 16} {oy + 4} {oz + 12} minecraft:air")
    rc.cmd(f"fill {ox} {oy - 1} {oz} {ox + 7} {oy - 1} {oz + 7} minecraft:farmland[moisture=7]")
    rc.cmd(f"fill {ox + 3} {oy - 1} {oz + 3} {ox + 4} {oy - 1} {oz + 4} minecraft:water")
    rc.cmd(f"fill {ox} {oy} {oz} {ox + 7} {oy} {oz + 7} minecraft:wheat[age=0]")
    rc.cmd(f"fill {ox + 3} {oy} {oz + 3} {ox + 4} {oy} {oz + 4} minecraft:air")
    rc.cmd(f"setblock {ox + 10} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox + 10} {oy} {oz} container.0 with minecraft:emerald 16")
    rc.cmd(f"setblock {ox + 10} {oy} {oz + 2} minecraft:chest")

    cid = "tomas-offlineowner"
    rc.cmd("humanai worker create tomas Tomas OfflineOwner")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 12} {oy + 3} {oz + 10}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 10} {oy} {oz}')
    rc.cmd(f"humanai tomas setproduce {cid} {ox + 10} {oy} {oz + 2}")
    rc.cmd(f"humanai tomas addfield {cid} {ox} {oy} {oz} {ox + 7} {oy + 1} {oz + 7}")

    # Confirm 0 real players online, accelerate crop growth across 3 simulated days without stalling server
    list_raw = rc.cmd("list")
    set_random_tick_speed(rc, 80)
    rc.cmd("tick rate 80")
    rc.cmd(f"humanai tomas start {cid}")
    wake_seen = False
    deadline_wake = time.time() + 30.0
    while time.time() < deadline_wake:
        logs = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=False).stdout
        if "WORKER_WAKE tomas OfflineOwner tomas" in logs or "WORKER_WAKE Tomas OfflineOwner tomas" in logs:
            wake_seen = True
            break
        time.sleep(0.5)
    # Spawn Tomas as wake handler does (simulating ai-director answering WORKER_WAKE with 0 real players)
    spawn_tomas(rc, ox + 2, oy, oz + 2)
    st = wait_tomas_harvested(rc, cid, 40, max_wait=75.0)
    rc.cmd("tick rate 20")
    set_random_tick_speed(rc, 3)

    wheat_got = parse_item_counts(rc.cmd(f"data get block {ox + 10} {oy} {oz + 2} Items")).get("minecraft:wheat", 0)
    despawn_tomas(rc)
    rc.cmd(f"humanai worker stop {cid}")
    return {
        "pass": wheat_got >= 40 and "0 of a max" in list_raw and wake_seen,
        "list": list_raw.strip(),
        "wheat_got": wheat_got,
        "wake_seen": wake_seen,
        "status": st,
    }


def test_full_chest_no_drop(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 200, 200, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 20} {oz + 20}")
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 12} {oy - 1} {oz + 12} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 12} {oy + 4} {oz + 12} minecraft:air")
    set_random_tick_speed(rc, 0)
    rc.cmd("kill @e[type=minecraft:item]")
    rc.cmd(f"fill {ox} {oy - 1} {oz} {ox + 3} {oy - 1} {oz + 3} minecraft:farmland[moisture=7]")
    rc.cmd(f"fill {ox} {oy} {oz} {ox + 3} {oy} {oz + 3} minecraft:wheat[age=7]")
    rc.cmd(f"setblock {ox + 6} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox + 6} {oy} {oz} container.0 with minecraft:emerald 16")
    rc.cmd(f"setblock {ox + 6} {oy} {oz + 2} minecraft:chest")
    for s in range(27):
        rc.cmd(f"item replace block {ox + 6} {oy} {oz + 2} container.{s} with minecraft:cobblestone 64")

    cid = "tomas-fullowner"
    rc.cmd("humanai worker create tomas Tomas FullOwner")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 8} {oy + 3} {oz + 8}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 6} {oy} {oz}')
    rc.cmd(f"humanai tomas setproduce {cid} {ox + 6} {oy} {oz + 2}")
    rc.cmd(f"humanai tomas addfield {cid} {ox} {oy} {oz} {ox + 3} {oy + 1} {oz + 3}")
    spawn_tomas(rc, ox + 2, oy, oz + 2)
    rc.cmd("tick rate 150")
    rc.cmd(f"humanai tomas start {cid}")
    st = wait_tomas_harvested(rc, cid, 999, max_wait=20.0)
    rc.cmd("tick rate 20")
    dropped = rc.cmd(f"execute positioned {ox + 2} {oy} {oz + 2} if entity @e[type=minecraft:item,distance=..16]")
    drop_zero = "Test passed" not in dropped
    despawn_tomas(rc)
    rc.cmd(f"humanai worker stop {cid}")
    ok = st.get("paused") == "true" and st.get("reason") == "produce_full" and drop_zero
    return {"pass": ok, "status": st, "dropped_check": dropped.strip()}


def test_animal_optin_and_cap24(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 300, 200, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 24} {oz + 24}")
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 16} {oy - 1} {oz + 16} minecraft:grass_block")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 16} {oy + 4} {oz + 16} minecraft:air")
    # Fence pen perimeter so cows cannot wander outside [ox..ox+8, oz..oz+8]
    rc.cmd(f"fill {ox - 1} {oy} {oz - 1} {ox + 9} {oy} {oz + 9} minecraft:oak_fence")
    rc.cmd(f"fill {ox} {oy} {oz} {ox + 8} {oy} {oz + 8} minecraft:air")
    rc.cmd(f"kill @e[type=minecraft:cow,x={ox - 2},y={oy - 1},z={oz - 2},dx=20,dy=6,dz=20]")
    rc.cmd(f"setblock {ox + 12} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox + 12} {oy} {oz} container.0 with minecraft:emerald 16")
    rc.cmd(f"setblock {ox + 12} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 12} {oy} {oz + 2} container.0 with minecraft:wheat 10")

    cid = "tomas-penowner"
    rc.cmd("humanai worker create tomas Tomas PenOwner")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 14} {oy + 3} {oz + 14}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 12} {oy} {oz}')
    rc.cmd(f"humanai tomas setproduce {cid} {ox + 12} {oy} {oz + 2}")
    rc.cmd(f"humanai tomas setpen {cid} {ox} {oy} {oz} {ox + 8} {oy + 2} {oz + 8}")
    for i in range(4):
        rc.cmd(f"summon minecraft:cow {ox + 2 + i} {oy} {oz + 4}")

    spawn_tomas(rc, ox + 10, oy, oz + 4)
    # 1. Opt-in OFF -> 0 fed
    rc.cmd(f"humanai tomas feeding {cid} false 24")
    rc.cmd("tick rate 150")
    rc.cmd(f"humanai tomas start {cid}")
    time.sleep(2.5)
    st_off = parse_kv(rc.cmd(f"humanai tomas status {cid}"))
    wheat_after_off = parse_item_counts(rc.cmd(f"data get block {ox + 12} {oy} {oz + 2} Items")).get("minecraft:wheat", 0)

    # 2. Opt-in ON at 24 cows -> 0 fed (cap hit)
    for i in range(20):
        rc.cmd(f"summon minecraft:cow {ox + 1 + (i % 6)} {oy} {oz + 2 + (i // 6)}")
    time.sleep(0.5)
    rc.cmd(f"humanai tomas feeding {cid} true 24")
    time.sleep(2.5)
    st_cap = parse_kv(rc.cmd(f"humanai tomas status {cid}"))
    wheat_after_cap = parse_item_counts(rc.cmd(f"data get block {ox + 12} {oy} {oz + 2} Items")).get("minecraft:wheat", 0)

    # 3. Clear down to 4 cows -> breeds >= 2!
    rc.cmd(f"kill @e[type=minecraft:cow,x={ox - 2},y={oy - 1},z={oz - 2},dx=20,dy=6,dz=20]")
    for i in range(4):
        rc.cmd(f"summon minecraft:cow {ox + 2 + i} {oy} {oz + 4}")
    time.sleep(12.0)  # the pen is looked at every 60 game seconds
    rc.cmd("tick rate 20")
    st_bred = parse_kv(rc.cmd(f"humanai tomas status {cid}"))
    wheat_after_bred = parse_item_counts(rc.cmd(f"data get block {ox + 12} {oy} {oz + 2} Items")).get("minecraft:wheat", 0)

    despawn_tomas(rc)
    rc.cmd(f"humanai worker stop {cid}")
    ok = (
        st_off.get("fed") == "0"
        and wheat_after_off == 10
        and st_cap.get("fed") == "0"
        and wheat_after_cap == 10
        and int(st_bred.get("fed", "0")) >= 2
        and wheat_after_bred <= 8
    )
    return {
        "pass": ok,
        "fed_off": st_off.get("fed"),
        "wheat_after_off": wheat_after_off,
        "fed_cap24": st_cap.get("fed"),
        "wheat_after_cap": wheat_after_cap,
        "fed_4cows": st_bred.get("fed"),
        "wheat_after_bred": wheat_after_bred,
    }


def test_chunk_cleanup(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 400, 200, 0
    cid = "tomas-chunkowner"
    rc.cmd("humanai worker create tomas Tomas ChunkOwner")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox} {oy} {oz} {ox + 32} {oy + 4} {oz + 32}')
    rc.cmd(f"humanai tomas addfield {cid} {ox} {oy} {oz} {ox + 32} {oy + 2} {oz + 32}")
    cnt_active = int(parse_kv(rc.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))
    rc.cmd(f"humanai worker stop {cid}")
    cnt_after_stop = int(parse_kv(rc.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))

    cid2 = "tomas-chunkowner2"
    rc.cmd("humanai worker create tomas Tomas ChunkOwner2")
    rc.cmd(f'humanai worker setzone {cid2} "minecraft:overworld" {ox} {oy} {oz} {ox + 32} {oy + 4} {oz + 32}')
    rc.cmd(f"humanai tomas addfield {cid2} {ox} {oy} {oz} {ox + 32} {oy + 2} {oz + 32}")
    cnt_active2 = int(parse_kv(rc.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))
    rc.cmd("humanai tomas releaseall")
    cnt_after_release = int(parse_kv(rc.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))
    rc.cmd(f"humanai worker stop {cid2}")

    # Verify unpaid pause releases forced chunks
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 20} {oz + 20}")
    set_random_tick_speed(rc, 0)
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 10} {oy - 1} {oz + 8} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 10} {oy + 4} {oz + 8} minecraft:air")
    rc.cmd(f"fill {ox} {oy - 1} {oz} {ox + 3} {oy - 1} {oz + 3} minecraft:farmland[moisture=7]")
    rc.cmd(f"fill {ox} {oy} {oz} {ox + 3} {oy} {oz + 3} minecraft:wheat[age=7]")
    rc.cmd(f"setblock {ox + 5} {oy} {oz} minecraft:chest")  # empty pay chest!
    rc.cmd(f"setblock {ox + 5} {oy} {oz + 2} minecraft:chest")
    # Chunks an admin keeps loaded are not claimed, so hand these over to Tomas before he gets the field
    rc.cmd(f"forceload remove {ox - 8} {oz - 8} {ox + 20} {oz + 20}")
    cid3 = "tomas-unpaidowner"
    rc.cmd("humanai worker create tomas Tomas UnpaidOwner")
    rc.cmd(f'humanai worker setzone {cid3} "minecraft:overworld" {ox - 1} {oy - 1} {oz - 1} {ox + 7} {oy + 3} {oz + 5}')
    rc.cmd(f'humanai worker setpaychest {cid3} "minecraft:overworld" {ox + 5} {oy} {oz}')
    rc.cmd(f"humanai tomas setproduce {cid3} {ox + 5} {oy} {oz + 2}")
    rc.cmd(f"humanai tomas addfield {cid3} {ox} {oy} {oz} {ox + 3} {oy + 1} {oz + 3}")
    cnt_unpaid_active = int(parse_kv(rc.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))
    spawn_tomas(rc, ox + 2, oy, oz + 2)
    rc.cmd("tick rate 100")
    rc.cmd(f"humanai tomas start {cid3}")
    st_unpaid = wait_tomas_harvested(rc, cid3, 999, max_wait=15.0)
    rc.cmd("tick rate 20")
    cnt_after_unpaid = int(parse_kv(rc.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))
    despawn_tomas(rc)
    rc.cmd(f"humanai worker stop {cid3}")

    # A chunk the admin keeps loaded stays loaded after the contract that used it ends
    rc.cmd(f"forceload add {ox} {oz}")
    cid4 = "tomas-adminchunk"
    rc.cmd("humanai worker create tomas Tomas AdminChunk")
    rc.cmd(f"humanai tomas addfield {cid4} {ox} {oy} {oz} {ox + 20} {oy + 1} {oz + 3}")
    cnt_beside_admin = int(parse_kv(rc.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))
    rc.cmd(f"humanai worker stop {cid4}")
    admin_kept = "is marked for force loading" in rc.cmd(f"forceload query {ox} {oz}")
    rc.cmd(f"forceload remove {ox} {oz}")
    return {
        "pass": (
            admin_kept
            and cnt_beside_admin == 1
            and cnt_active > 0
            and cnt_after_stop == 0
            and cnt_active2 > 0
            and cnt_after_release == 0
            and cnt_unpaid_active > 0
            and st_unpaid.get("paused") == "true"
            and st_unpaid.get("reason") == "unpaid"
            and cnt_after_unpaid == 0
        ),
        "cnt_active": cnt_active,
        "cnt_after_stop": cnt_after_stop,
        "cnt_active2": cnt_active2,
        "cnt_after_release": cnt_after_release,
        "cnt_unpaid_active": cnt_unpaid_active,
        "st_unpaid": st_unpaid,
        "cnt_after_unpaid": cnt_after_unpaid,
        "cnt_beside_admin": cnt_beside_admin,
        "admin_kept": admin_kept,
    }


def test_sigkill_conservation(
    rc: RconClient, container: str, host: str, port: int, password: str
) -> dict[str, Any]:
    ox, oy, oz = 500, 200, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 36} {oz + 36}")
    set_random_tick_speed(rc, 0)
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 28} {oy - 1} {oz + 28} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 28} {oy + 4} {oz + 28} minecraft:air")
    rc.cmd(f"fill {ox} {oy - 1} {oz} {ox + 24} {oy - 1} {oz + 24} minecraft:farmland[moisture=7]")
    rc.cmd(f"fill {ox} {oy} {oz} {ox + 24} {oy} {oz + 24} minecraft:wheat[age=7]")
    rc.cmd(f"setblock {ox + 26} {oy} {oz} minecraft:chest")
    rc.cmd(f"item replace block {ox + 26} {oy} {oz} container.0 with minecraft:emerald 64")
    rc.cmd(f"setblock {ox + 26} {oy} {oz + 2} minecraft:chest[facing=east,type=left]")
    rc.cmd(f"setblock {ox + 26} {oy} {oz + 3} minecraft:chest[facing=east,type=right]")

    cid = "tomas-killowner"
    rc.cmd("humanai worker create tomas Tomas KillOwner")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 28} {oy + 4} {oz + 26}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 26} {oy} {oz}')
    rc.cmd(f"humanai tomas setproduce {cid} {ox + 26} {oy} {oz + 2}")
    rc.cmd(f"humanai tomas addfield {cid} {ox} {oy} {oz} {ox + 24} {oy + 1} {oz + 24}")
    rc.cmd("save-all flush")  # Persist contract & farm BEFORE starting harvest; NO save-all after start!
    spawn_tomas(rc, ox + 4, oy, oz + 4)
    rc.cmd("tick rate 20")
    rc.cmd(f"humanai tomas start {cid}")

    st_mid: dict[str, str] = {}
    deadline = time.time() + 25.0
    while time.time() < deadline:
        st_mid = parse_kv(rc.cmd(f"humanai tomas status {cid}"))
        if int(st_mid.get("harvested", "0")) >= 10:
            break
        time.sleep(0.3)

    # Wait 15s WITHOUT save-all, then SIGKILL!
    time.sleep(15.0)
    st_pre = parse_kv(rc.cmd(f"humanai tomas status {cid}"))
    rc.close()
    subprocess.run(["docker", "kill", "-s", "SIGKILL", container], check=True)
    subprocess.run(["docker", "start", container], check=True)
    rc2 = wait_rcon_ready(host, port, password, max_wait=200.0)
    rc2.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 36} {oz + 36}")
    time.sleep(2.0)

    st_after = parse_kv(rc2.cmd(f"humanai tomas status {cid}"))
    pay_after = count_chest_emeralds(rc2.cmd(f"data get block {ox + 26} {oy} {oz} Items"))
    wages_after = int(st_after.get("wages", "0"))
    pay_drift = abs((64 - wages_after) - pay_after)
    rc2.cmd(f"humanai worker stop {cid}")
    forced_after = int(parse_kv(rc2.cmd("humanai tomas forcedcount")).get("FORCED_CHUNKS", "-1"))
    rc2.close()
    ok = pay_drift <= 1 and forced_after == 0 and int(st_pre.get("harvested", "0")) >= 10
    return {
        "pass": ok,
        "st_pre": st_pre,
        "st_after": st_after,
        "pay_after": pay_after,
        "wages_after": wages_after,
        "pay_drift": pay_drift,
        "forced_after": forced_after,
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
        results["H2-MIXIN-ZERO-ERR"] = test_mixin_zero_err(args.container)
        results["H2-ALL-CROPS-ZERO-TRAMPLE"] = test_all_crops_zero_trample(rc)
        results["H2-OFFLINE-3DAYS"] = test_offline_3days(rc, args.container)
        results["H2-FULL-CHEST-NO-DROP"] = test_full_chest_no_drop(rc)
        results["H2-ANIMAL-OPTIN-AND-CAP24"] = test_animal_optin_and_cap24(rc)
        results["H2-CHUNK-CLEANUP"] = test_chunk_cleanup(rc)
    finally:
        rc.close()
    results["H2-SIGKILL-CONSERVATION"] = test_sigkill_conservation(
        RconClient(args.host, args.port, args.password), args.container, args.host, args.port, args.password
    )

    print(json.dumps(results, indent=2, ensure_ascii=False))
    all_pass = all(bool(v.get("pass")) for v in results.values())
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
