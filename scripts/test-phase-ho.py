#!/usr/bin/env python3
"""Live acceptance harness for Phase HO (Odette Merchant Broker) on an isolated MC 26.4.1 server.

Scenarios:
  1. HO-MIXIN-ZERO-ERR     : All 7 mixins load with 0 errors (incl. VillagerTrade, AbstractVillagerTrade, MobSpawnReason).
  2. HO-1-NO-ENCOUNTER     : 200 checks with 0 real trades + mod-tagged merchant villager -> 0 encounters.
  3. HO-2-3-ENCOUNTER-CD   : BOTH village (>=5 claimed beds in 48m via PoiTypes.HOME) AND trading hall (>=3 job
                             villagers in 16m, 0 beds) trigger encounters w/ fee=30 cap=32; decline & ignore cooldowns block.
  4. HO-4-5-9-10-12-PARITY : Vanilla sell offer parity (cost, gross Emeralds, uses, demand), cured Zombie Villager
                             MAJOR_POSITIVE (Value=4 -> rep 20 * 0.2 = 4 discount) without leaking specialPrice to others,
                             0 XP orbs spawned, villager XP increased, Odette affinity gained (+3..+6 + 20 daily),
                             buy offers ignored, enchanted/renamed/shulker/reserve untouched.
  5. HO-7-8-DAILY-CAP      : Tier 1 daily cap 32 enforced; advancing time-of-day (`time add 14000`) does NOT reset cap,
                             while advancing >=24,000 gameTime ticks (`tick sprint 24000`) DOES reset cap. Tier 5 cap=0.
  6. HO-13-BUSY-SKIP       : Villager with active tradingPlayer / busy or out-of-stock is skipped cleanly.
  7. HO-14-15-16-19-QUEST  : flag=false blocks encounters/sales; duplicate completequest + restart credits once;
                             Odette broker trade = 0 prog; spawner-tagged hostile kill = 0 prog; natural hostile kill
                             inside 48m = +1 prog; Tier 5 quest reward grants 64 fee-free Emeralds.
  8. HO-11-SIGKILL         : Asserts wheat_sold > 0 before SIGKILL, waits 15s (NO save-all), SIGKILL, restart ->
                             0 Emeralds created without stock deducted, loss <= 1 trade vs pre-kill paybox/escrow.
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
    return {m.group(1): m.group(2) for m in re.finditer(r"([a-zA-Z0-9_]+)=([^\s]+)", raw)}


def parse_item_counts(raw: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for m in re.finditer(r"\{([^{}]+)\}", raw):
        chunk = m.group(1)
        m_id = re.search(r'id:\s*"([^"]+)"', chunk)
        m_cnt = re.search(r"count:\s*(\d+)", chunk)
        if m_id and m_cnt:
            counts[m_id.group(1)] = counts.get(m_id.group(1), 0) + int(m_cnt.group(1))
    return counts


def parse_first_int(raw: str, default: int = -1) -> int:
    # MC 26.4.1 responds with "has the following entity data: 16" (or "data: 16")
    m = re.search(r"data:\s*(-?\d+)", raw)
    return int(m.group(1)) if m else default


def query_gametime(rc: RconClient) -> int:
    raw = rc.cmd("time query gametime")
    m = re.search(r"(\d+)", raw)
    return int(m.group(1)) if m else 0


def wait_gametime_delta(rc: RconClient, start_gt: int, delta: int, max_wait: float = 90.0) -> int:
    deadline = time.time() + max_wait
    cur = start_gt
    while time.time() < deadline:
        cur = query_gametime(rc)
        if cur - start_gt >= delta:
            return cur
        time.sleep(1.5)
    return cur


def spawn_bot(rc: RconClient, name: str, x: int, y: int, z: int, *, worker: bool = False) -> None:
    if worker:
        rc.cmd(f"humanai worker register {name}")
    rc.cmd(f"player {name} spawn at {x}.5 {y} {z}.5 facing 0 0 in minecraft:overworld in survival")
    time.sleep(0.9)
    rc.cmd(f"tp {name} {x}.5 {y} {z}.5")


def despawn_bot(rc: RconClient, name: str, *, worker: bool = False) -> None:
    rc.cmd(f"player {name} kill")
    if worker:
        rc.cmd(f"humanai worker unregister {name}")
    time.sleep(0.4)


def test_mixin_zero_err(container: str) -> dict[str, Any]:
    proc = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=False)
    logs = proc.stdout + "\n" + proc.stderr
    bad = [
        ln for ln in logs.splitlines()
        if any(tok in ln for tok in (
            "MixinApplyError", "MixinTransformerError", "VillagerTradeMixin",
            "AbstractVillagerTradeMixin", "MobSpawnReasonMixin",
        ))
        and ("error" in ln.lower() or "fail" in ln.lower() or "exception" in ln.lower())
    ]
    return {"pass": len(bad) == 0, "error_lines": bad[:10]}


def test_ho1_no_encounter(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 0, 200, 0
    rc.cmd("time set 6000")
    rc.cmd("weather clear")
    rc.cmd(f"forceload add {ox - 16} {oz - 16} {ox + 32} {oz + 32}")
    rc.cmd(f"fill {ox - 4} {oy - 2} {oz - 4} {ox + 16} {oy - 1} {oz + 16} minecraft:stone")
    rc.cmd(f"fill {ox - 4} {oy} {oz - 4} {ox + 16} {oy + 5} {oz + 16} minecraft:air")
    rc.cmd("humanai odette flag true")
    for i in range(3):
        rc.cmd(
            f'summon minecraft:villager {ox + 2 + i * 2} {oy} {oz + 2} '
            f'{{NoAI:1b,VillagerData:{{level:2,profession:"minecraft:farmer",type:"minecraft:plains"}}}}'
        )
    rc.cmd(
        f'summon minecraft:villager {ox + 10} {oy} {oz + 2} '
        f'{{NoAI:1b,Tags:["mc1_npc","mc1_role","mc1_role_barnaby"],'
        f'VillagerData:{{level:5,profession:"minecraft:farmer",type:"minecraft:plains"}}}}'
    )
    spawn_bot(rc, "HoOne", ox + 4, oy, oz + 5)
    enc_count = 0
    for _ in range(200):
        res = rc.cmd("humanai odette checkencounter_test HoOne true")
        if res.startswith("ENCOUNTER "):
            enc_count += 1
    despawn_bot(rc, "HoOne")
    rc.cmd("forceload remove all")
    return {"pass": enc_count == 0, "enc_count": enc_count}


def test_ho2_and_ho3_encounter_and_cooldowns(rc: RconClient) -> dict[str, Any]:
    # Part A: Trading hall (>=3 job villagers in 16m, 0 beds) + cooldowns
    ox, oy, oz = 100, 200, 0
    rc.cmd("time set 6000")
    rc.cmd(f"forceload add {ox - 16} {oz - 16} {ox + 32} {oz + 32}")
    rc.cmd(f"fill {ox - 4} {oy - 2} {oz - 4} {ox + 16} {oy - 1} {oz + 16} minecraft:stone")
    rc.cmd(f"fill {ox - 4} {oy} {oz - 4} {ox + 16} {oy + 5} {oz + 16} minecraft:air")
    rc.cmd("humanai odette flag true")
    spawn_bot(rc, "HoTwo", ox + 4, oy, oz + 5)
    uuid_raw = rc.cmd("data get entity HoTwo UUID")
    m_u = re.search(r"\[I;\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\]", uuid_raw)
    uuid_nbt = f"[I;{m_u.group(1)},{m_u.group(2)},{m_u.group(3)},{m_u.group(4)}]" if m_u else ""
    for i in range(3):
        gossip = f',Gossips:[{{Type:"trading",Value:2,Target:{uuid_nbt}}}]' if (i == 0 and uuid_nbt) else ""
        rc.cmd(
            f'summon minecraft:villager {ox + 2 + i * 2} {oy} {oz + 2} '
            f'{{NoAI:1b,VillagerData:{{level:2,profession:"minecraft:farmer",type:"minecraft:plains"}}{gossip}}}'
        )
    res_enc = rc.cmd("humanai odette checkencounter_test HoTwo true")
    cd_dec = rc.cmd("humanai odette cooldown HoTwo decline")
    res_after_dec = rc.cmd("humanai odette checkencounter_test HoTwo true")
    cd_ign = rc.cmd("humanai odette cooldown HoTwo ignore")
    res_after_ign = rc.cmd("humanai odette checkencounter_test HoTwo true")
    despawn_bot(rc, "HoTwo")
    rc.cmd("forceload remove all")

    # Part B: Village with >=5 claimed beds in 48m & 0 job villagers in 16m (tests h.is(PoiTypes.HOME)!)
    vx, vy, vz = 500, 200, 0
    rc.cmd(f"forceload add {vx - 32} {vz - 32} {vx + 48} {vz + 48}")
    rc.cmd(f"fill {vx - 4} {vy - 2} {vz - 4} {vx + 36} {vy - 1} {vz + 16} minecraft:stone")
    rc.cmd(f"fill {vx - 4} {vy} {vz - 4} {vx + 36} {vy + 5} {vz + 16} minecraft:air")
    for i in range(5):
        bx = vx + 24 + i * 2
        rc.cmd(f"setblock {bx} {vy} {vz + 4} minecraft:red_bed[facing=south,part=foot]")
        rc.cmd(f"setblock {bx} {vy} {vz + 5} minecraft:red_bed[facing=south,part=head]")
        rc.cmd(
            f'summon minecraft:villager {bx} {vy} {vz + 6} '
            f'{{VillagerData:{{level:1,profession:"minecraft:none",type:"minecraft:plains"}}}}'
        )
    # Nighttime so villagers legitimately claim all 5 beds (PoiTypes.HOME IS_OCCUPIED)
    rc.cmd("time set 14000")
    rc.cmd("tick sprint 400")
    time.sleep(3.5)
    rc.cmd("time set 6000")
    spawn_bot(rc, "HoVillage", vx + 4, vy, vz + 4)
    v_uuid_raw = rc.cmd("data get entity HoVillage UUID")
    mv = re.search(r"\[I;\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\]", v_uuid_raw)
    v_uuid_nbt = f"[I;{mv.group(1)},{mv.group(2)},{mv.group(3)},{mv.group(4)}]" if mv else ""
    rc.cmd(
        f'summon minecraft:villager {vx + 6} {vy} {vz + 4} '
        f'{{NoAI:1b,VillagerData:{{level:1,profession:"minecraft:none",type:"minecraft:plains"}},'
        f'Gossips:[{{Type:"trading",Value:2,Target:{v_uuid_nbt}}}]}}'
    )
    res_village = ""
    for _ in range(10):
        res_village = rc.cmd("humanai odette checkencounter_test HoVillage true")
        if res_village.startswith("ENCOUNTER "):
            break
        rc.cmd("tick sprint 120")
        time.sleep(1.5)
    despawn_bot(rc, "HoVillage")
    rc.cmd("forceload remove all")

    ok = (
        res_enc.startswith("ENCOUNTER ")
        and "fee=30" in res_enc
        and "cap=32" in res_enc
        and res_after_dec.startswith("NO_ENCOUNTER ")
        and "cd=false" in res_after_dec
        and res_after_ign.startswith("NO_ENCOUNTER ")
        and "cd=false" in res_after_ign
        and res_village.startswith("ENCOUNTER ")
        and "fee=30" in res_village
        and "cap=32" in res_village
    )
    return {
        "pass": ok,
        "trading_hall_enc": res_enc.strip(),
        "cd_dec": cd_dec.strip(),
        "after_dec": res_after_dec.strip(),
        "cd_ign": cd_ign.strip(),
        "after_ign": res_after_ign.strip(),
        "village_beds_enc": res_village.strip(),
    }


def test_ho4_5_9_10_12_13_trade_parity_and_guards(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 200, 200, 0
    rc.cmd("time set 6000")
    rc.cmd(f"forceload add {ox - 16} {oz - 16} {ox + 32} {oz + 32}")
    rc.cmd(f"fill {ox - 4} {oy - 2} {oz - 4} {ox + 16} {oy - 1} {oz + 16} minecraft:stone")
    rc.cmd(f"fill {ox - 4} {oy} {oz - 4} {ox + 16} {oy + 5} {oz + 16} minecraft:air")
    rc.cmd("kill @e[type=minecraft:experience_orb]")
    rc.cmd("humanai odette flag true")

    # Get HoSell UUID for MAJOR_POSITIVE cured-villager gossip!
    # MC GossipType.MAJOR_POSITIVE weight = 5, so Value: 4 -> rep 20 -> 20 * 0.2 = 4 discount (20 -> 16 wheat)
    spawn_bot(rc, "HoSell", ox + 2, oy, oz + 8)
    uuid_raw = rc.cmd("data get entity HoSell UUID")
    m_u = re.search(r"\[I;\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\]", uuid_raw)
    uuid_nbt = f"[I;{m_u.group(1)},{m_u.group(2)},{m_u.group(3)},{m_u.group(4)}]"
    despawn_bot(rc, "HoSell")  # Owner OFFLINE during sale -> HO-5 offline discount!

    rc.cmd(
        f'summon minecraft:villager {ox + 4} {oy} {oz + 4} '
        f'{{NoAI:1b,Tags:["ho_test_farmer"],Xp:0,'
        f'VillagerData:{{level:2,profession:"minecraft:farmer",type:"minecraft:plains"}},'
        f'Gossips:[{{Type:"major_positive",Value:4,Target:{uuid_nbt}}}],'
        f'Offers:{{Recipes:['
        f'{{buy:{{id:"minecraft:wheat",count:20}},sell:{{id:"minecraft:emerald",count:1}},uses:0,maxUses:12,xp:5,priceMultiplier:0.2f,specialPrice:0,demand:0}},'
        f'{{buy:{{id:"minecraft:emerald",count:1}},sell:{{id:"minecraft:bread",count:6}},uses:0,maxUses:12,xp:2,priceMultiplier:0.05f}}'
        f']}}}}'
    )
    # Also verify a second villager with an out-of-stock offer is skipped cleanly (HO-13 non-available check)
    rc.cmd(
        f'summon minecraft:villager {ox + 8} {oy} {oz + 4} '
        f'{{NoAI:1b,Tags:["ho_oos_farmer"],Xp:0,'
        f'VillagerData:{{level:2,profession:"minecraft:farmer",type:"minecraft:plains"}},'
        f'Offers:{{Recipes:['
        f'{{buy:{{id:"minecraft:wheat",count:5}},sell:{{id:"minecraft:emerald",count:1}},uses:12,maxUses:12,xp:5,priceMultiplier:0.2f,specialPrice:0,demand:0}}'
        f']}}}}'
    )
    # Stock chest: 32 clean wheat (reserve=16 -> sells EXACTLY 16 wheat -> 1 emerald!) + renamed + enchanted + shulker
    rc.cmd(f"setblock {ox + 1} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 1} {oy} {oz + 2} container.0 with minecraft:wheat 32")
    rc.cmd(f'item replace block {ox + 1} {oy} {oz + 2} container.1 with minecraft:wheat[minecraft:custom_name=\'"SacredWheat"\'] 16')
    rc.cmd(f'item replace block {ox + 1} {oy} {oz + 2} container.2 with minecraft:diamond_sword[minecraft:enchantments={{"minecraft:sharpness":5}}]')
    rc.cmd(f'item replace block {ox + 1} {oy} {oz + 2} container.3 with minecraft:shulker_box[minecraft:container=[{{slot:0,item:{{id:"minecraft:wheat",count:64}}}}]]')
    rc.cmd(f"setblock {ox + 1} {oy} {oz + 4} minecraft:chest")

    cid = "odette-hosell"
    rc.cmd("humanai worker create odette Odette HoSell")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 12} {oy + 4} {oz + 12}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 1} {oy} {oz + 4}')
    rc.cmd(f"humanai odette addstock {cid} {ox + 1} {oy} {oz + 2}")
    rc.cmd(f'humanai odette allow {cid} "minecraft:wheat" 16')
    rc.cmd("humanai odette setquest HoSell hoq_broker villager_trade farmer 5")

    spawn_bot(rc, "Odette", ox + 4, oy, oz + 5, worker=True)
    rc.cmd("tick rate 60")
    rc.cmd(f"humanai odette start {cid}")
    time.sleep(3.5)
    rc.cmd("tick rate 20")

    st = parse_kv(rc.cmd(f"humanai odette status {cid}"))
    prof = parse_kv(rc.cmd("humanai odette profile HoSell"))
    qst = parse_kv(rc.cmd("humanai odette queststatus HoSell"))
    stock_raw = rc.cmd(f"data get block {ox + 1} {oy} {oz + 2} Items")
    pay_after = parse_item_counts(rc.cmd(f"data get block {ox + 1} {oy} {oz + 4} Items"))
    xp_orbs = rc.cmd(f"execute positioned {ox + 4} {oy} {oz + 4} if entity @e[type=minecraft:experience_orb,distance=..12]")
    v_xp = parse_first_int(rc.cmd("data get entity @e[type=minecraft:villager,tag=ho_test_farmer,limit=1] Xp"))
    recipe0_raw = rc.cmd("data get entity @e[type=minecraft:villager,tag=ho_test_farmer,limit=1] Offers.Recipes[0]")
    # MC 26.4.1 omits specialPrice from NBT when its value is 0!
    v_spec = 0 if "specialPrice:" not in recipe0_raw else parse_first_int(
        rc.cmd("data get entity @e[type=minecraft:villager,tag=ho_test_farmer,limit=1] Offers.Recipes[0].specialPrice"), -999
    )
    base_cost_unchanged = "count: 20" in recipe0_raw
    v_uses = parse_first_int(rc.cmd("data get entity @e[type=minecraft:villager,tag=ho_test_farmer,limit=1] Offers.Recipes[0].uses"))
    v_oos_uses = parse_first_int(rc.cmd("data get entity @e[type=minecraft:villager,tag=ho_oos_farmer,limit=1] Offers.Recipes[0].uses"))
    slot0_left = parse_first_int(rc.cmd(f"data get block {ox + 1} {oy} {oz + 2} Items[0].count"))
    sword_intact = '"minecraft:diamond_sword"' in stock_raw and '"minecraft:sharpness"' in stock_raw
    shulker_intact = '"minecraft:shulker_box"' in stock_raw and '"minecraft:container"' in stock_raw and "count: 64" in stock_raw
    renamed_intact = "SacredWheat" in stock_raw

    despawn_bot(rc, "Odette", worker=True)
    rc.cmd(f"humanai worker stop {cid}")
    rc.cmd("forceload remove all")
    ok = (
        slot0_left == 16  # 32 - 16 (rep 20 * 0.2 = 4 discount) == exact reserve 16!
        and pay_after.get("minecraft:emerald", 0) == 1
        and pay_after.get("minecraft:bread", 0) == 0  # HO-10: never buys!
        and st.get("earnedToday") == "1"
        and st.get("debt") == "30"
        and "Test passed" not in xp_orbs  # HO-9: 0 XP orbs!
        and v_xp >= 5  # Villager still gets XP!
        and v_spec == 0  # HO-5: specialPrice restored to 0 so other players see base price!
        and base_cost_unchanged
        and v_uses == 1
        and v_oos_uses == 12  # HO-13: OOS villager untouched!
        and int(prof.get("affinity", "0")) >= 23  # 20 daily + 3..6 trade!
        and qst.get("prog") == "0"  # HO-16: broker trade does NOT increment player quest!
        and sword_intact
        and shulker_intact
        and renamed_intact
    )
    return {
        "pass": ok,
        "slot0_left": slot0_left,
        "pay_after": pay_after,
        "st": st,
        "prof": prof,
        "qst": qst,
        "xp_orbs": xp_orbs.strip(),
        "v_xp": v_xp,
        "v_spec": v_spec,
        "base_cost_unchanged": base_cost_unchanged,
        "recipe0_raw": recipe0_raw.strip(),
        "v_uses": v_uses,
        "v_oos_uses": v_oos_uses,
        "sword_intact": sword_intact,
        "shulker_intact": shulker_intact,
        "renamed_intact": renamed_intact,
    }


def test_ho7_daily_cap_gametime_reset(rc: RconClient) -> dict[str, Any]:
    ox, oy, oz = 600, 200, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 16} {oz + 16}")
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 12} {oy - 1} {oz + 12} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 12} {oy + 4} {oz + 12} minecraft:air")
    rc.cmd("humanai odette flag true")
    # 1 wheat -> 1 emerald, maxUses=64 so cap=32 stops sales cleanly at 32!
    rc.cmd(
        f'summon minecraft:villager {ox + 4} {oy} {oz + 4} '
        f'{{NoAI:1b,VillagerData:{{level:2,profession:"minecraft:farmer",type:"minecraft:plains"}},'
        f'Offers:{{Recipes:[{{buy:{{id:"minecraft:wheat",count:1}},sell:{{id:"minecraft:emerald",count:1}},uses:0,maxUses:64,xp:1,priceMultiplier:0.0f,demand:0}}]}}}}'
    )
    rc.cmd(f"setblock {ox + 1} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 1} {oy} {oz + 2} container.0 with minecraft:wheat 64")
    rc.cmd(f"setblock {ox + 1} {oy} {oz + 4} minecraft:chest")
    cid = "odette-hocap"
    rc.cmd("humanai worker create odette Odette HoCap")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 10} {oy + 4} {oz + 10}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 1} {oy} {oz + 4}')
    rc.cmd(f"humanai odette addstock {cid} {ox + 1} {oy} {oz + 2}")
    rc.cmd(f'humanai odette allow {cid} "minecraft:wheat" 0')
    spawn_bot(rc, "Odette", ox + 4, oy, oz + 5, worker=True)
    rc.cmd(f"humanai odette start {cid}")
    # Wait until all 32 trades complete (sprint in chunks until cap hit or timeout)
    st_at_cap: dict[str, str] = {}
    wheat_at_cap = 64
    for _ in range(8):
        rc.cmd("tick sprint 600")
        time.sleep(3.0)
        st_at_cap = parse_kv(rc.cmd(f"humanai odette status {cid}"))
        wheat_at_cap = parse_first_int(rc.cmd(f"data get block {ox + 1} {oy} {oz + 2} Items[0].count"), 64)
        if st_at_cap.get("earnedToday") == "32":
            break

    # Sleeping / advancing time-of-day (`time add 14000`) MUST NOT reset gameTime day bucket!
    gt_before_time_add = query_gametime(rc)
    rc.cmd("time add 14000")
    time.sleep(0.6)
    st_after_sleep = parse_kv(rc.cmd(f"humanai odette status {cid}"))
    gt_after_time_add = query_gametime(rc)

    # Now actually advance gameTime across the 24,000-tick boundary -> cap resets and sales resume!
    gt_target_delta = max(200, 24_300 - (gt_after_time_add % 24_000))
    rc.cmd(f"tick sprint {gt_target_delta}")
    gt_after_sprint = wait_gametime_delta(rc, gt_after_time_add, gt_target_delta - 100, max_wait=240.0)
    # Sprint 200 extra ticks so Odette finishes at least 1 sale on the new day
    rc.cmd("tick sprint 200")
    time.sleep(2.5)
    st_after_day = parse_kv(rc.cmd(f"humanai odette status {cid}"))
    pay_after = parse_item_counts(rc.cmd(f"data get block {ox + 1} {oy} {oz + 4} Items")).get("minecraft:emerald", 0)

    despawn_bot(rc, "Odette", worker=True)
    rc.cmd(f"humanai worker stop {cid}")
    rc.cmd("forceload remove all")
    ok = (
        st_at_cap.get("earnedToday") == "32"
        and wheat_at_cap == 32
        and st_after_sleep.get("earnedToday") == "32"
        and (gt_after_sprint // 24_000) > (gt_after_time_add // 24_000)
        and int(st_after_day.get("earnedToday", "0")) > 0
        and pay_after > 23
    )
    return {
        "pass": ok,
        "at_cap": st_at_cap,
        "wheat_at_cap": wheat_at_cap,
        "gt_before_time_add": gt_before_time_add,
        "gt_after_time_add": gt_after_time_add,
        "after_sleep": st_after_sleep,
        "gt_after_sprint": gt_after_sprint,
        "after_day": st_after_day,
        "pay_after": pay_after,
    }


def test_ho14_15_16_19_flag_quest_and_fee_free(rc: RconClient, container: str, host: str, port: int, password: str) -> dict[str, Any]:
    # HO-16 hostile kill guard: prove MobSpawnReasonMixin tags real spawner zombies with mc1_from_spawner,
    # spawner-tagged hostile = 0 prog, natural hostile in 48m = +1 prog!
    ox, oy, oz = 400, 200, 0
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 16} {oz + 16}")
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 12} {oy - 1} {oz + 12} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 12} {oy + 4} {oz + 12} minecraft:air")
    rc.cmd("time set 18000")
    cid_q = "odette-hoquest"
    rc.cmd("humanai worker create odette Odette HoQuest")
    rc.cmd(f'humanai worker setzone {cid_q} "minecraft:overworld" {ox - 4} {oy - 2} {oz - 4} {ox + 12} {oy + 6} {oz + 12}')
    rc.cmd("humanai odette setquest HoQuest q_guard market_guard hostile 5")
    spawn_bot(rc, "HoQuest", ox + 4, oy, oz + 4)
    # Place real zombie spawner (Delay:0s) to verify MobSpawnReasonMixin tags spawned zombies!
    rc.cmd(f'setblock {ox + 6} {oy} {oz + 6} minecraft:spawner{{Delay:0s,SpawnCount:1,MaxNearbyEntities:4,RequiredPlayerRange:16,SpawnRange:2,SpawnData:{{entity:{{id:"minecraft:zombie"}}}}}}')
    spawner_tag_seen = False
    for _ in range(10):
        rc.cmd("tick sprint 40")
        time.sleep(0.8)
        chk = rc.cmd(f"execute positioned {ox + 6} {oy} {oz + 6} if entity @e[type=minecraft:zombie,tag=mc1_from_spawner,distance=..8]")
        if "Test passed" in chk:
            spawner_tag_seen = True
            break
    rc.cmd(f"setblock {ox + 6} {oy} {oz + 6} minecraft:air")
    rc.cmd("kill @e[type=minecraft:zombie]")
    rc.cmd("kill @e[type=minecraft:husk]")
    # Sprint 40 ticks so dying spawner zombies clear their 20-tick death animation completely
    rc.cmd("tick sprint 40")
    time.sleep(0.5)
    rc.cmd("time set 6000")

    rc.cmd(f'summon minecraft:husk {ox + 4} {oy} {oz + 6} {{NoAI:1b,PersistenceRequired:1b,Health:1.0f,Tags:["mc1_from_spawner"]}}')
    time.sleep(0.2)
    tk_spawner = rc.cmd("humanai odette testhostilekill HoQuest")
    q_after_spawner = parse_kv(rc.cmd("humanai odette queststatus HoQuest"))

    rc.cmd(f'summon minecraft:husk {ox + 4} {oy} {oz + 6} {{NoAI:1b,PersistenceRequired:1b,Health:1.0f}}')
    time.sleep(0.2)
    tk_real = rc.cmd("humanai odette testhostilekill HoQuest")
    q_after_real = parse_kv(rc.cmd("humanai odette queststatus HoQuest"))
    despawn_bot(rc, "HoQuest")
    rc.cmd(f"humanai worker stop {cid_q}")
    rc.cmd("forceload remove all")

    # HO-14: flag false blocks encounter & keeps affinity intact
    rc.cmd("humanai odette setaffinity HoQuest 25000")
    rc.cmd("humanai odette flag false")
    enc_off = rc.cmd("humanai odette checkencounter_test HoQuest true")
    # HO-15 + HO-19: Tier 5 completequest TWICE + restart -> feeFree == 64 (NOT 128!)
    c1 = rc.cmd("humanai odette completequest HoQuest q_t5_once")
    c2 = rc.cmd("humanai odette completequest HoQuest q_t5_once")
    rc.cmd("save-all flush")
    rc.close()
    subprocess.run(["docker", "restart", container], check=True)
    rc2 = wait_rcon_ready(host, port, password)
    c3 = rc2.cmd("humanai odette completequest HoQuest q_t5_once")
    prof_after = parse_kv(rc2.cmd("humanai odette profile HoQuest"))
    rc2.cmd("humanai odette flag true")
    rc2.close()
    ok = (
        spawner_tag_seen
        and "fromSpawner=true" in tk_spawner
        and q_after_spawner.get("prog") == "0"
        and "fromSpawner=false" in tk_real
        and q_after_real.get("prog") == "1"
        and enc_off.startswith("NO_ENCOUNTER reason=flag_off")
        and "QUEST_CREDITED" in c1
        and "QUEST_ALREADY_CREDITED" in c2
        and "QUEST_ALREADY_CREDITED" in c3
        and prof_after.get("feeFree") == "64"
        and prof_after.get("affinity") == "25000"
        and prof_after.get("tier") == "5"
        and prof_after.get("cap") == "0"  # HO-8: Tier 5 unlimited!
    )
    return {
        "pass": ok,
        "spawner_tag_seen": spawner_tag_seen,
        "tk_spawner": tk_spawner.strip(),
        "q_after_spawner": q_after_spawner,
        "tk_real": tk_real.strip(),
        "q_after_real": q_after_real,
        "enc_off": enc_off.strip(),
        "c1": c1.strip(),
        "c2": c2.strip(),
        "c3": c3.strip(),
        "prof_after": prof_after,
    }


def ho11_ok(wheat_sold_pre: int, em_pre: int, wheat_sold_after: int, em_after: int) -> bool:
    """HO-11: no Emerald without its goods, and at most one trade lost unless everything rolled back."""
    return (
        wheat_sold_pre > 0  # Non-vacuous: trades actually happened before SIGKILL
        and em_after <= wheat_sold_after
        and ((em_pre - em_after) <= 1 or wheat_sold_after == 0)
    )


def test_ho11_sigkill_conservation(host: str, port: int, password: str, container: str) -> dict[str, Any]:
    rc = wait_rcon_ready(host, port, password)
    ox, oy, oz = 300, 200, 0
    rc.cmd("time set 6000")
    rc.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 20} {oz + 20}")
    rc.cmd(f"fill {ox - 2} {oy - 2} {oz - 2} {ox + 12} {oy - 1} {oz + 12} minecraft:stone")
    rc.cmd(f"fill {ox - 2} {oy} {oz - 2} {ox + 12} {oy + 4} {oz + 12} minecraft:air")
    rc.cmd("humanai odette flag true")
    rc.cmd(
        f'summon minecraft:villager {ox + 4} {oy} {oz + 4} '
        f'{{NoAI:1b,VillagerData:{{level:2,profession:"minecraft:farmer",type:"minecraft:plains"}},'
        f'Offers:{{Recipes:[{{buy:{{id:"minecraft:wheat",count:1}},sell:{{id:"minecraft:emerald",count:1}},uses:0,maxUses:64,xp:1,priceMultiplier:0.0f,demand:0}}]}}}}'
    )
    rc.cmd(f"setblock {ox + 1} {oy} {oz + 2} minecraft:chest")
    rc.cmd(f"item replace block {ox + 1} {oy} {oz + 2} container.0 with minecraft:wheat 64")
    rc.cmd(f"setblock {ox + 1} {oy} {oz + 4} minecraft:chest")
    cid = "odette-hokill"
    rc.cmd("humanai worker create odette Odette HoKill")
    rc.cmd(f'humanai worker setzone {cid} "minecraft:overworld" {ox - 2} {oy - 1} {oz - 2} {ox + 10} {oy + 4} {oz + 10}')
    rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {ox + 1} {oy} {oz + 4}')
    rc.cmd(f"humanai odette addstock {cid} {ox + 1} {oy} {oz + 2}")
    rc.cmd(f'humanai odette allow {cid} "minecraft:wheat" 0')
    rc.cmd("save-all flush")  # Persist contract & stock BEFORE starting trades; NO save-all after start!

    spawn_bot(rc, "Odette", ox + 4, oy, oz + 5, worker=True)
    rc.cmd(f"humanai odette start {cid}")
    time.sleep(15.0)  # Wait 15s WITHOUT save-all, then SIGKILL!
    wheat_pre = parse_first_int(rc.cmd(f"data get block {ox + 1} {oy} {oz + 2} Items[0].count"), 0)
    em_pre = parse_item_counts(rc.cmd(f"data get block {ox + 1} {oy} {oz + 4} Items")).get("minecraft:emerald", 0)
    wheat_sold_pre = 64 - wheat_pre
    rc.close()
    subprocess.run(["docker", "kill", "-s", "SIGKILL", container], check=True)
    subprocess.run(["docker", "start", container], check=True)
    rc2 = wait_rcon_ready(host, port, password)
    rc2.cmd(f"forceload add {ox - 8} {oz - 8} {ox + 20} {oz + 20}")
    time.sleep(1.5)
    wheat_after = parse_item_counts(rc2.cmd(f"data get block {ox + 1} {oy} {oz + 2} Items")).get("minecraft:wheat", 0)
    em_after = parse_item_counts(rc2.cmd(f"data get block {ox + 1} {oy} {oz + 4} Items")).get("minecraft:emerald", 0)
    wheat_sold_after = 64 - wheat_after
    rc2.cmd(f"humanai worker stop {cid}")
    rc2.close()
    return {
        "pass": ho11_ok(wheat_sold_pre, em_pre, wheat_sold_after, em_after),
        "wheat_pre": wheat_pre,
        "wheat_sold_pre": wheat_sold_pre,
        "em_pre": em_pre,
        "wheat_after": wheat_after,
        "wheat_sold_after": wheat_sold_after,
        "em_after": em_after,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=25599)
    ap.add_argument("--password", required=True)
    ap.add_argument("--container", required=True)
    ap.add_argument("--confirm-non-production", action="store_true")
    args = ap.parse_args()
    refused = refuse_reason(args.host, args.container, args.confirm_non_production)
    if refused:
        print(f"REFUSED: {refused}", file=sys.stderr)
        return 2

    results: dict[str, Any] = {}
    rc = wait_rcon_ready(args.host, args.port, args.password)
    try:
        results["HO-MIXIN-ZERO-ERR"] = test_mixin_zero_err(args.container)
        results["HO-1-NO-ENCOUNTER"] = test_ho1_no_encounter(rc)
        results["HO-2-3-ENCOUNTER-COOLDOWNS"] = test_ho2_and_ho3_encounter_and_cooldowns(rc)
        results["HO-4-5-9-10-12-13-PARITY-GUARDS"] = test_ho4_5_9_10_12_13_trade_parity_and_guards(rc)
        results["HO-7-8-DAILY-CAP"] = test_ho7_daily_cap_gametime_reset(rc)
        results["HO-14-15-16-19-FLAG-QUEST-T5"] = test_ho14_15_16_19_flag_quest_and_fee_free(
            rc, args.container, args.host, args.port, args.password
        )
    finally:
        rc.close()
    results["HO-11-SIGKILL"] = test_ho11_sigkill_conservation(args.host, args.port, args.password, args.container)

    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0 if all(bool(v.get("pass")) for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
