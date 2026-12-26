#!/usr/bin/env python3
"""Live acceptance harness for Phase H5 (Combat Companions v2) on an isolated MC 26.4.1 server.

Scenarios:
  1. H5-MIXIN-ZERO-ERR            : 0 Mixin errors; companionv2 flag toggles cleanly.
  2. H5-ZERO-FRIENDLY-FIRE-ARROWS : Owner stands directly between Finn (Bow) and stationary Zombie -> 0 damage.
  3. H5-TACTICAL-ROLES-AND-HEAL   : Elara heals owner (<62% HP) from behind; Garrick intercepts toward threat.
  4. H5-GEAR-UPGRADE-AND-CAP      : Sera upgrades iron->diamond on renewal; Elite@tier6 caps at Netherite + Prot IV.
  5. H5-NO-LOOT-BOOST-AND-NO-DROP : Companion-majority kill on hostile Riven -> NOT LOOT=FULL; killing Sera drops 0 items.
  6. H5-FOUR-CONCURRENT-COMPANIONS: Sera, Finn, Elara, Garrick active simultaneously for 4 distinct owners.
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


def parse_hp(raw: str) -> float:
    m = re.search(r"(-?\d+(?:\.\d+)?)f", raw or "")
    return float(m.group(1)) if m else -1.0


def parse_pos(raw: str) -> tuple[float, float, float] | None:
    m = re.search(r"\[\s*(-?\d+(?:\.\d+)?)d,\s*(-?\d+(?:\.\d+)?)d,\s*(-?\d+(?:\.\d+)?)d\s*\]", raw)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2)), float(m.group(3))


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


def require_companion_config(rc: RconClient, bot: str, owner: str, role: str, tier: str, gear: int, stance: str) -> str:
    resp = rc.cmd(f"humanai companionv2 config {bot} {owner} {role} {tier} {gear} {stance}")
    if not (resp or "").startswith("COMPANIONV2_OK"):
        listing = rc.cmd("list")
        raise AssertionError(f"companionv2 config failed for {bot} (owner={owner}): {resp!r} | list={listing!r}")
    return resp


def test_mixin_and_flag(rc: RconClient, container: str) -> dict[str, Any]:
    logs = docker_logs(container)
    bad = [
        ln for ln in logs.splitlines()
        if ("MixinApplyError" in ln or "MixinTransformerError" in ln)
        and ("error" in ln.lower() or "fail" in ln.lower())
    ]
    f_off = rc.cmd("humanai companionv2 flag false")
    f_on = rc.cmd("humanai companionv2 flag true")
    ok = len(bad) == 0 and "false" in f_off and "true" in f_on
    return {"pass": ok, "error_lines": bad[:10], "flag_off": f_off, "flag_on": f_on}


def test_zero_friendly_fire_arrows(rc: RconClient) -> dict[str, Any]:
    rc.cmd("forceload add -16 -16 16 16")
    rc.cmd("kill @e[tag=h5_ff_mob]")
    spawn_bot(rc, "OwnerH5", 0.5, -60, 0.5, -90)
    rc.cmd("tick sprint 70")
    time.sleep(0.5)
    rc.cmd("effect give OwnerH5 minecraft:saturation infinite 0 true")
    spawn_bot(rc, "Finn", -6.5, -60, 0.5, -90)
    cfg_res = require_companion_config(rc, "Finn", "OwnerH5", "finn", "veteran", 3, "guard")
    rc.cmd('summon minecraft:zombie 6.5 -60 0.5 {Tags:["h5_ff_mob"],PersistenceRequired:1b,Health:40.0f,attributes:[{id:"minecraft:movement_speed",base:0.0d},{id:"minecraft:max_health",base:40.0d}],equipment:{head:{id:"minecraft:iron_helmet",count:1}},Silent:1b}')
    rc.cmd("effect give @e[tag=h5_ff_mob] minecraft:fire_resistance infinite 0 true")
    time.sleep(0.3)
    hp_before = parse_hp(rc.cmd("data get entity OwnerH5 Health"))
    rc.cmd("tick sprint 160")
    time.sleep(1.5)
    hp_after = parse_hp(rc.cmd("data get entity OwnerH5 Health"))
    rc.cmd("kill @e[tag=h5_ff_mob]")
    kill_bot(rc, "Finn")
    kill_bot(rc, "OwnerH5")
    ok = hp_before > 0 and hp_after == hp_before
    return {"pass": ok, "cfg": cfg_res, "hp_before": hp_before, "hp_after": hp_after}


def test_tactical_roles_and_heal(rc: RconClient) -> dict[str, Any]:
    rc.cmd("gamerule naturalRegeneration false")
    rc.cmd("gamerule natural_health_regeneration false")
    rc.cmd("kill @e[tag=h5_role_mob]")
    spawn_bot(rc, "OwnerH5", 20.5, -60, 0.5, -90)
    rc.cmd("tick sprint 70")
    time.sleep(0.5)
    rc.cmd('summon minecraft:zombie 30.5 -60 0.5 {Tags:["h5_role_mob"],PersistenceRequired:1b,Health:40.0f,attributes:[{id:"minecraft:movement_speed",base:0.0d},{id:"minecraft:max_health",base:40.0d}],equipment:{head:{id:"minecraft:iron_helmet",count:1}}}')
    rc.cmd("effect give @e[tag=h5_role_mob] minecraft:fire_resistance infinite 0 true")
    rc.cmd("damage OwnerH5 10")
    hp_low = parse_hp(rc.cmd("data get entity OwnerH5 Health"))
    if hp_low > 10.5:
        raise AssertionError(f"Expected OwnerH5 hp_low <= 10.5 after damage, got {hp_low}")
    spawn_bot(rc, "Elara", 18.5, -60, 0.5, -90)
    elara_cfg = require_companion_config(rc, "Elara", "OwnerH5", "elara", "elite", 3, "follow")
    rc.cmd("tick sprint 60")
    time.sleep(1.0)
    hp_healed = parse_hp(rc.cmd("data get entity OwnerH5 Health"))
    elara_pos = parse_pos(rc.cmd("data get entity Elara Pos")) or (0.0, 0.0, 0.0)
    kill_bot(rc, "Elara")

    spawn_bot(rc, "Garrick", 18.5, -60, 0.5, -90)
    garrick_cfg = require_companion_config(rc, "Garrick", "OwnerH5", "garrick", "veteran", 3, "follow")
    rc.cmd("tick sprint 80")
    time.sleep(1.0)
    garrick_pos = parse_pos(rc.cmd("data get entity Garrick Pos")) or (0.0, 0.0, 0.0)
    kill_bot(rc, "Garrick")
    rc.cmd("kill @e[tag=h5_role_mob]")
    kill_bot(rc, "OwnerH5")

    ok = hp_low < 15.0 and hp_healed > hp_low and elara_pos[0] <= 24.0 and garrick_pos[0] > 20.0
    return {
        "pass": ok,
        "elara_cfg": elara_cfg,
        "garrick_cfg": garrick_cfg,
        "hp_low": hp_low,
        "hp_healed": hp_healed,
        "elara_pos": [round(v, 1) for v in elara_pos],
        "garrick_pos": [round(v, 1) for v in garrick_pos],
    }


def test_gear_upgrade_and_cap(rc: RconClient) -> dict[str, Any]:
    spawn_bot(rc, "OwnerH5", 0.5, -60, 0.5)
    spawn_bot(rc, "Sera", 2.5, -60, 0.5)
    cfg2 = require_companion_config(rc, "Sera", "OwnerH5", "sera", "veteran", 2, "follow")
    eq2 = rc.cmd("data get entity Sera equipment")
    rc.cmd("humanai companionv2 gear Sera veteran 4")
    eq4 = rc.cmd("data get entity Sera equipment")
    cfg6 = require_companion_config(rc, "Sera", "OwnerH5", "sera", "elite", 6, "follow")
    st6 = rc.cmd("humanai companionv2 status Sera")
    eq6 = rc.cmd("data get entity Sera equipment")
    kill_bot(rc, "Sera")
    kill_bot(rc, "OwnerH5")
    has_prot4 = bool(re.search(r'protection"?\s*:\s*4', eq6))
    ok = (
        "iron_chestplate" in eq2
        and "diamond_chestplate" in eq4
        and "gear=5" in st6
        and "netherite_chestplate" in eq6
        and has_prot4
    )
    return {
        "pass": ok,
        "cfg2": cfg2,
        "cfg6": cfg6,
        "has_iron": "iron_chestplate" in eq2,
        "has_diamond": "diamond_chestplate" in eq4,
        "st6": st6,
        "has_neth": "netherite_chestplate" in eq6,
        "has_prot4": has_prot4,
    }


def test_no_loot_boost_and_no_drop(rc: RconClient, container: str) -> dict[str, Any]:
    log_start = len(docker_logs(container))
    spawn_bot(rc, "OwnerH5", 0.5, -60, 0.5)
    spawn_bot(rc, "Riven", 4.5, -60, 0.5)
    rc.cmd("humanai attach Riven swordsman hostile")
    rc.cmd("humanai stance Riven hostile OwnerH5")
    rc.cmd("effect give OwnerH5 minecraft:resistance infinite 4 true")
    spawn_bot(rc, "Sera", 3.0, -60, 0.5)
    sera_cfg = require_companion_config(rc, "Sera", "OwnerH5", "sera", "elite", 5, "follow")
    # Wait for Sera to defeat Riven
    deadline = time.time() + 25.0
    loot_line = ""
    while time.time() < deadline:
        rc.cmd("tick sprint 40")
        time.sleep(0.5)
        new_logs = docker_logs(container)[log_start:]
        m = re.findall(r"\[MC1-HUMAN-AI\] KILLED Riven .*MODE (\S+)", new_logs)
        if m:
            loot_line = m[-1]
            break
    # Verify killing Sera leaves 0 dropped items
    spos = parse_pos(rc.cmd("data get entity Sera Pos")) or (3.0, -60.0, 0.5)
    rc.cmd(f"kill @e[type=minecraft:item,x={spos[0]:.1f},y={spos[1]:.1f},z={spos[2]:.1f},distance=..10]")
    rc.cmd("kill Sera")
    rc.cmd("tick sprint 20")
    time.sleep(0.4)
    drops = rc.cmd(f"execute if entity @e[type=minecraft:item,x={spos[0]:.1f},y={spos[1]:.1f},z={spos[2]:.1f},distance=..8]")
    kill_bot(rc, "Riven")
    kill_bot(rc, "Sera")
    kill_bot(rc, "OwnerH5")
    ok = loot_line in {"NONE", "BASIC_ONLY"} and ("Test failed" in drops)
    return {"pass": ok, "sera_cfg": sera_cfg, "loot_mode": loot_line, "drops_after_kill": drops}


def test_four_concurrent_companions(rc: RconClient) -> dict[str, Any]:
    pairs = [("O1", "Sera", "sera"), ("O2", "Finn", "finn"), ("O3", "Elara", "elara"), ("O4", "Garrick", "garrick")]
    statuses: list[str] = []
    for i, (owner, bot, role) in enumerate(pairs):
        ox = i * 24.0
        spawn_bot(rc, owner, ox, -60, 10.5)
        spawn_bot(rc, bot, ox + 2.0, -60, 10.5)
        require_companion_config(rc, bot, owner, role, "veteran", 3, "follow")
    for _, bot, _ in pairs:
        statuses.append(rc.cmd(f"humanai companionv2 status {bot}"))
    for owner, bot, _ in pairs:
        kill_bot(rc, bot)
        kill_bot(rc, owner)
    rc.cmd("forceload remove all")
    ok = all(s.startswith("COMPANIONV2 ") for s in statuses) and len(statuses) == 4
    return {"pass": ok, "statuses": statuses}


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
        results["H5-MIXIN-ZERO-ERR"] = test_mixin_and_flag(rc, args.container)
        results["H5-ZERO-FRIENDLY-FIRE-ARROWS"] = test_zero_friendly_fire_arrows(rc)
        results["H5-TACTICAL-ROLES-AND-HEAL"] = test_tactical_roles_and_heal(rc)
        results["H5-GEAR-UPGRADE-AND-CAP"] = test_gear_upgrade_and_cap(rc)
        results["H5-NO-LOOT-BOOST-AND-NO-DROP"] = test_no_loot_boost_and_no_drop(rc, args.container)
        results["H5-FOUR-CONCURRENT-COMPANIONS"] = test_four_concurrent_companions(rc)
    finally:
        rc.close()

    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0 if all(bool(v.get("pass")) for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
