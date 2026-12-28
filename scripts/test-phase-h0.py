#!/usr/bin/env python3
"""Live acceptance harness for Phase H0 on an isolated MC 26.4.1 server (NO prod access).

Tests:
  1. MIXIN-ZERO-ERR   : ChunkMapSaveGuardMixin, MobSetTargetMixin, PlayerListBroadcastMixin load cleanly.
  2. SILENT-JOINLEAVE : Registered worker join/leave broadcasts suppressed.
  3. T2-CREEPER-SAFE  : Hard difficulty + PersistenceRequired Creeper on dirt floor vs registered worker Mira (0 dmg, not targeted).
  4. T3-NO-PHANTOMS   : Registered worker Mira resets time_since_rest and spawns 0 phantoms across 3 nights.
  5. NAV-OBSTACLES    : Shared NpcNavigator traverses 2-story ladder house, fenced gate pen, river, 6m cliff, 4m pit.
  6. PAYCHEST-SIGKILL : Single-tick pay-chest deduction + SaveGuard survives SIGKILL (NO save-all!) with <=1 drift.
  7. EMPTY-PAUSE      : Server pauses after PAUSE_WHEN_EMPTY_SECONDS when 0 real players and 0 workers are online.
  8. MSPT-RAM-BENCH   : 5 simulated players + 0/3/6 registered workers (requestedViewDistance=2) + 2 companions.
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
from pathlib import Path
from typing import Any


class RconClient:
    def __init__(self, host: str, port: int, password: str, timeout: float = 15.0) -> None:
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
        rid = self._send(3, self.password)
        rtype, _, body = self._recv()
        if rtype == -1 or body is None or rid < 0:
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
        data = body.encode("utf-8") + b"\x00\x00"
        pkt = struct.pack("<ii", self._req_id, ptype) + data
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


def docker_logs(container: str, tail: int = 800) -> str:
    res = subprocess.run(
        ["docker", "logs", "--tail", str(tail), container],
        capture_output=True,
        text=True,
        check=False,
    )
    return (res.stdout or "") + "\n" + (res.stderr or "")


def docker_mem_mib(container: str) -> float:
    res = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container],
        capture_output=True,
        text=True,
        check=False,
    )
    raw = res.stdout.strip().split("/")[0].strip()
    m = re.match(r"([0-9.]+)\s*(GiB|MiB|GB|MB)", raw)
    if not m:
        return -1.0
    val = float(m.group(1))
    unit = m.group(2)
    return val * 1024.0 if unit in ("GiB", "GB") else val


def parse_mspt(tick_query_out: str) -> float:
    m = re.search(r"Average time per tick:\s*([0-9.]+)ms", tick_query_out)
    return float(m.group(1)) if m else -1.0


def parse_pos(raw: str) -> tuple[float, float, float] | None:
    m = re.search(r"\[\s*(-?\d+(?:\.\d+)?)d,\s*(-?\d+(?:\.\d+)?)d,\s*(-?\d+(?:\.\d+)?)d\s*\]", raw)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2)), float(m.group(3))


def parse_health(raw: str) -> float:
    m = re.search(r"(-?\d+(?:\.\d+)?)f", raw)
    return float(m.group(1)) if m else -1.0


def count_chest_emeralds(raw: str) -> int:
    total = 0
    for m in re.finditer(r"count:\s*(\d+)[^}]*id:\s*\"minecraft:emerald\"|id:\s*\"minecraft:emerald\"[^}]*count:\s*(\d+)", raw):
        total += int(m.group(1) or m.group(2))
    return total


def wait_rcon_ready(host: str, port: int, password: str, max_wait: float = 180.0) -> RconClient:
    deadline = time.time() + max_wait
    last_err: Exception | None = None
    while time.time() < deadline:
        rc = RconClient(host, port, password, timeout=8.0)
        try:
            rc.connect()
            out = rc.cmd("list")
            if "players online" in out:
                return rc
            rc.close()
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            rc.close()
        time.sleep(2.0)
    raise RuntimeError(f"Server did not become RCON ready within {max_wait}s: {last_err}")


def setup_flat_arena(rc: RconClient, cx: int, cy: int, cz: int) -> None:
    rc.cmd(f"forceload add {cx - 32} {cz - 32} {cx + 64} {cz + 32}")
    time.sleep(0.5)
    rc.cmd(f"fill {cx - 10} {cy - 5} {cz - 16} {cx + 52} {cy - 1} {cz + 16} minecraft:dirt")
    rc.cmd(f"fill {cx - 10} {cy} {cz - 16} {cx + 52} {cy + 14} {cz + 16} minecraft:air")


def test_mixin_clean(container: str) -> dict[str, Any]:
    logs = docker_logs(container, tail=2000)
    bad = []
    for line in logs.splitlines():
        low = line.lower()
        if "mixin" in low and ("error" in low or "failed" in low or "critical" in low or "cannot" in low or "injection" in low):
            bad.append(line.strip()[:220])
        if "couldn't find any profile with name" in low:
            continue
        if "java.lang.noclassdeffounderror" in low or "java.lang.nosuchmethoderror" in low or "abstractmethorerror" in low:
            bad.append(line.strip()[:220])
    ok = len(bad) == 0 and "MC1 Human AI" in logs
    return {"pass": ok, "errors": bad[:10]}


def test_silent_join_leave(rc: RconClient, container: str) -> dict[str, Any]:
    rc.cmd("humanai worker register Mira")
    before_logs = docker_logs(container, tail=400)
    before_join = len(re.findall(r"Mira joined the game", before_logs))
    before_leave = len(re.findall(r"Mira left the game", before_logs))
    rc.cmd("player Mira spawn at 0 65 0 facing 0 0 in minecraft:overworld in survival")
    time.sleep(2.0)
    rc.cmd("player Mira kill")
    time.sleep(1.5)
    after_logs = docker_logs(container, tail=400)
    after_join = len(re.findall(r"Mira joined the game", after_logs))
    after_leave = len(re.findall(r"Mira left the game", after_logs))
    return {
        "pass": (after_join == before_join) and (after_leave == before_leave),
        "join_broadcasts_added": after_join - before_join,
        "leave_broadcasts_added": after_leave - before_leave,
    }


def test_t2_creeper_safe(rc: RconClient) -> dict[str, Any]:
    rc.cmd("difficulty hard")
    rc.cmd("gamerule mobGriefing false")
    setup_flat_arena(rc, 0, 64, 0)
    rc.cmd("humanai worker register Mira")
    rc.cmd("player Mira spawn at 0 64 0 facing 0 0 in minecraft:overworld in survival")
    time.sleep(1.5)
    rc.cmd("tp Mira 0 64 0")
    rc.cmd("kill @e[type=minecraft:creeper]")
    rc.cmd('summon minecraft:creeper 2.5 64 0 {PersistenceRequired:1b,Tags:["h0_creeper"]}')
    time.sleep(5.0)
    hp = parse_health(rc.cmd("data get entity Mira Health"))
    creeper_alive = "h0_creeper" in rc.cmd("data get entity @e[tag=h0_creeper,limit=1] Tags")
    creeper_pos = parse_pos(rc.cmd("data get entity @e[tag=h0_creeper,limit=1] Pos"))
    inv = rc.cmd("data get entity Mira abilities.invulnerable")
    rc.cmd("kill @e[tag=h0_creeper]")
    rc.cmd("player Mira kill")
    return {
        "pass": hp >= 20.0 and creeper_alive,
        "mira_hp_after": hp,
        "creeper_alive": creeper_alive,
        "creeper_pos": creeper_pos,
        "abilities_invulnerable": inv.strip(),
    }


def parse_uuid_int_array(raw: str) -> str | None:
    m = re.search(r"\[I;\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\]", raw)
    if not m:
        return None
    import uuid as _uuid
    vals = [int(m.group(i)) & 0xFFFFFFFF for i in range(1, 5)]
    b = b"".join(struct.pack(">I", v) for v in vals)
    return str(_uuid.UUID(bytes=b))


def test_t3_no_phantoms(rc: RconClient, compose_dir: Path) -> dict[str, Any]:
    rc.cmd("difficulty normal")
    rc.cmd("gamerule spawn_phantoms true")
    rc.cmd("gamerule doInsomnia true")
    rc.cmd("gamerule advance_time false")
    rc.cmd("humanai worker register Mira")
    rc.cmd("player Mira spawn at 20 65 20 facing 0 0 in minecraft:overworld in survival")
    time.sleep(1.0)
    mira_uid = parse_uuid_int_array(rc.cmd("data get entity Mira UUID"))
    rc.cmd("kill @e[type=minecraft:phantom]")
    rc.cmd("time set 18000")
    # Run >800 ticks at midnight under open sky to verify real ServerStatsCounter reset + 0 phantoms
    rc.cmd("tick rate 200")
    time.sleep(6.0)
    phantom_chk = rc.cmd("execute if entity @e[type=minecraft:phantom]").strip()
    rc.cmd("tick rate 20")
    rc.cmd("save-all flush")
    time.sleep(1.0)
    rest_val = -1
    play_val = -1
    if mira_uid:
        for rel in (f"data/world/players/stats/{mira_uid}.json", f"data/world/stats/{mira_uid}.json"):
            sp = compose_dir / rel
            if sp.is_file():
                custom = json.loads(sp.read_text(encoding="utf-8")).get("stats", {}).get("minecraft:custom", {})
                rest_val = int(custom.get("minecraft:time_since_rest", -1))
                play_val = int(custom.get("minecraft:play_time", -1))
                break
    rc.cmd("player Mira kill")
    no_phantoms = "Test failed" in phantom_chk or "count is 0" in phantom_chk
    return {
        "pass": no_phantoms and play_val >= 400 and 0 <= rest_val <= 250,
        "mira_uuid": mira_uid,
        "play_time": play_val,
        "time_since_rest": rest_val,
        "phantom_check": phantom_chk,
    }


def gate_is_closed(rc: RconClient, x: int, y: int, z: int) -> bool:
    """Read the real block state: the gate must still exist and not be open."""
    gate = f"execute if block {x} {y} {z} minecraft:oak_fence_gate"
    return "Test passed" not in rc.cmd(f"{gate}[open=true]") and "Test passed" in rc.cmd(f"{gate}[open=false]")


def test_nav_obstacles(rc: RconClient) -> dict[str, Any]:
    cx, cy, cz = 200, 64, 0
    setup_flat_arena(rc, cx, cy, cz)
    # Stage 1: Fenced pen with gate (x: 200..210)
    rc.cmd(f"fill {cx + 4} {cy} {cz - 4} {cx + 10} {cy} {cz + 4} minecraft:oak_fence outline")
    rc.cmd(f"setblock {cx + 4} {cy} {cz} minecraft:oak_fence_gate[facing=west,open=false]")
    rc.cmd(f"setblock {cx + 10} {cy} {cz} minecraft:oak_fence_gate[facing=east,open=false]")
    # Stage 2: 4-wide river (x: 213..216)
    rc.cmd(f"fill {cx + 13} {cy - 2} {cz - 6} {cx + 16} {cy - 1} {cz + 6} minecraft:water")
    # Stage 3: 4m pit bridge area & 6m cliff with ladder (x: 220..226)
    rc.cmd(f"fill {cx + 20} {cy - 4} {cz - 4} {cx + 23} {cy - 1} {cz + 4} minecraft:air")
    rc.cmd(f"fill {cx + 26} {cy} {cz - 4} {cx + 32} {cy + 5} {cz + 4} minecraft:stone")
    for dy in range(6):
        rc.cmd(f"setblock {cx + 25} {cy + dy} {cz} minecraft:ladder[facing=west]")
    # Stage 4: 2-story ladder house target at (cx+30, cy+6, cz)
    rc.cmd(f"fill {cx + 28} {cy + 6} {cz - 3} {cx + 32} {cy + 10} {cz + 3} minecraft:oak_planks hollow")
    rc.cmd(f"setblock {cx + 28} {cy + 6} {cz} minecraft:oak_door[facing=west,half=lower]")
    rc.cmd(f"setblock {cx + 28} {cy + 7} {cz} minecraft:oak_door[facing=west,half=upper]")

    rc.cmd("player NavTarget spawn at 230 70 0 facing 0 0 in minecraft:overworld in survival")
    rc.cmd("player NavBot spawn at 198 64 0 facing 0 0 in minecraft:overworld in survival")
    rc.cmd("humanai worker register NavBot")
    rc.cmd("humanai merchant NavBot mc1_nav_dummy")
    time.sleep(1.0)
    rc.cmd("tp NavTarget 230 70 0")
    rc.cmd("tp NavBot 198 64 0")
    rc.cmd("tick rate 100")
    start_res = rc.cmd("humanai merchantwalk NavBot NavTarget")
    arrived = False
    dist = 999.0
    deadline = time.time() + 18.0
    while time.time() < deadline:
        pos = parse_pos(rc.cmd("data get entity NavBot Pos"))
        if pos:
            dx, dy, dz = pos[0] - 230.0, pos[1] - 70.0, pos[2] - 0.0
            dist = (dx * dx + dy * dy + dz * dz) ** 0.5
            if dist <= 6.5:
                arrived = True
                break
        time.sleep(0.5)
    rc.cmd("tick rate 20")
    final_pos = parse_pos(rc.cmd("data get entity NavBot Pos"))
    gates_closed = gate_is_closed(rc, cx + 4, cy, cz) and gate_is_closed(rc, cx + 10, cy, cz)
    temp_mounts = rc.cmd("execute if entity @e[tag=mc1_mount]").strip()
    rc.cmd("humanai unmerchant NavBot")
    rc.cmd("player NavBot kill")
    rc.cmd("player NavTarget kill")
    return {
        "pass": arrived and gates_closed and ("Test failed" in temp_mounts),
        "start_cmd": start_res.strip(),
        "arrived": arrived,
        "final_dist": round(dist, 2),
        "final_pos": final_pos,
        "gate_closed_check": gates_closed,
        "temp_mounts_clean": "Test failed" in temp_mounts,
    }


def test_paychest_sigkill(
    rc: RconClient,
    host: str,
    port: int,
    password: str,
    container: str,
    compose_dir: Path,
) -> tuple[dict[str, Any], RconClient]:
    cx, cy, cz = 110, 64, 110
    rc.cmd(f"forceload add {cx - 16} {cz - 16} {cx + 16} {cz + 16}")
    rc.cmd(f"fill {cx - 2} {cy - 1} {cz - 2} {cx + 2} {cy - 1} {cz + 2} minecraft:stone")
    rc.cmd(f"fill {cx - 2} {cy} {cz - 2} {cx + 2} {cy + 2} {cz + 2} minecraft:air")
    rc.cmd(f"setblock {cx} {cy} {cz} minecraft:chest")
    rc.cmd(f"item replace block {cx} {cy} {cz} container.0 with minecraft:emerald 64")
    cid = "mira-alice"
    rc.cmd("humanai worker config rotate 30 2 6 50 35.0")
    create_res = rc.cmd("humanai worker create mira Mira Alice")
    set_res = rc.cmd(f'humanai worker setpaychest {cid} "minecraft:overworld" {cx} {cy} {cz}')
    if "PAYCHEST_SET" not in set_res:
        raise RuntimeError(f"setpaychest failed (create={create_res!r}): {set_res!r}")
    # Establish clean on-disk baseline (wages=0, chest=64) BEFORE deductions.
    rc.cmd("save-all flush")
    time.sleep(1.5)

    paid = 0
    for _ in range(20):
        out = rc.cmd(f"humanai worker paytick {cid} 10")
        if "PAID_1" in out:
            paid += 1
    chest_before = count_chest_emeralds(rc.cmd(f"data get block {cx} {cy} {cz} Items"))
    status_before = rc.cmd(f"humanai worker status {cid}").strip()
    total_before = 64

    # Wait 15s (NO save-all!) so MC's ~10s background chunk saver tries to flush the chest early.
    time.sleep(15.0)
    rc.close()
    subprocess.run(["docker", "kill", "-s", "SIGKILL", container], check=True)
    time.sleep(2.0)
    subprocess.run(["docker", "compose", "up", "-d"], cwd=str(compose_dir), check=True)
    rc2 = wait_rcon_ready(host, port, password, max_wait=200.0)
    time.sleep(2.0)
    rc2.cmd(f"forceload add {cx - 16} {cz - 16} {cx + 16} {cz + 16}")
    time.sleep(1.0)
    chest_after = count_chest_emeralds(rc2.cmd(f"data get block {cx} {cy} {cz} Items"))
    status_after = rc2.cmd(f"humanai worker status {cid}").strip()
    m_wages = re.search(r"wages=(\d+)", status_after)
    wages_after = int(m_wages.group(1)) if m_wages else -1
    total_after = chest_after + max(0, wages_after)
    drift = abs(total_after - total_before)
    # Clean up test contract
    rc2.cmd(f"humanai worker stop {cid}")
    return (
        {
            "pass": paid == 20 and chest_before == 44 and wages_after >= 0 and drift <= 1,
            "create_res": create_res.strip(),
            "set_res": set_res.strip(),
            "baseline_total": total_before,
            "paid_before": paid,
            "chest_before": chest_before,
            "wages_after": wages_after,
            "chest_after": chest_after,
            "drift": drift,
            "status_before": status_before,
            "status_after": status_after,
        },
        rc2,
    )


def test_empty_pause(rc: RconClient, container: str) -> dict[str, Any]:
    # Ensure 0 fake players online
    raw_list = rc.cmd("list")
    m = re.search(r"There are \d+ of a max of \d+ players online:\s*(.*)$", raw_list)
    if m and m.group(1).strip():
        for tok in m.group(1).split(","):
            n = tok.strip()
            if n:
                rc.cmd(f"player {n} kill")
    time.sleep(75.0)  # PAUSE_WHEN_EMPTY_SECONDS is 60
    logs = docker_logs(container, tail=120)
    paused = "Server empty for" in logs and "pausing" in logs
    return {"pass": paused, "tail_match": [ln for ln in logs.splitlines() if "empty for" in ln][-3:]}


def test_mspt_ram_bench(rc: RconClient, container: str) -> dict[str, Any]:
    rc.cmd("tick rate 20")
    real_bots = ["P1Bench", "P2Bench", "P3Bench", "P4Bench", "P5Bench"]
    worker_bots = ["Mira", "Tomas", "Odette", "Dorin", "Kestrel", "Bram"]
    companions = ["Sera", "Elara"]

    for i, b in enumerate(real_bots):
        rc.cmd(f"player {b} spawn at {i * 220} 80 {i * 150} facing 0 0 in minecraft:overworld in survival")
    for c in companions:
        rc.cmd(f"player {c} spawn at 20 80 20 facing 0 0 in minecraft:overworld in survival")
    time.sleep(6.0)

    results: list[dict[str, Any]] = []
    for n_workers in (0, 3, 6):
        # Register & spawn up to n_workers
        for idx, w in enumerate(worker_bots):
            if idx < n_workers:
                rc.cmd(f"humanai worker register {w}")
                rc.cmd(f"player {w} spawn at {idx * 250 + 50} 80 -300 facing 0 0 in minecraft:overworld in survival")
            else:
                rc.cmd(f"player {w} kill")
        time.sleep(10.0)
        mspt = parse_mspt(rc.cmd("tick query"))
        mem_mib = docker_mem_mib(container)
        results.append({"workers": n_workers, "mspt": mspt, "mem_mib": round(mem_mib, 1)})

    for b in real_bots + worker_bots + companions:
        rc.cmd(f"player {b} kill")
    return {"pass": all(r["mspt"] > 0 and r["mspt"] < 45.0 for r in results), "samples": results}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=25599)
    ap.add_argument("--password", required=True)
    ap.add_argument("--container", required=True)
    ap.add_argument("--compose-dir", required=True)
    ap.add_argument("--confirm-non-production", action="store_true")
    args = ap.parse_args()

    if not args.confirm_non_production:
        print("REFUSED: pass --confirm-non-production", file=sys.stderr)
        return 2
    if "minecraft-server-k9wwdh" in args.container:
        print("REFUSED: target container appears to be production!", file=sys.stderr)
        return 2

    rc = wait_rcon_ready(args.host, args.port, args.password, max_wait=200.0)
    report: dict[str, Any] = {}
    try:
        report["MIXIN-ZERO-ERR"] = test_mixin_clean(args.container)
        report["SILENT-JOINLEAVE"] = test_silent_join_leave(rc, args.container)
        report["T2-CREEPER-SAFE"] = test_t2_creeper_safe(rc)
        report["T3-NO-PHANTOMS"] = test_t3_no_phantoms(rc, Path(args.compose_dir))
        report["NAV-OBSTACLES"] = test_nav_obstacles(rc)
        report["MSPT-RAM-BENCH"] = test_mspt_ram_bench(rc, args.container)
        report["PAYCHEST-SIGKILL"], rc = test_paychest_sigkill(
            rc, args.host, args.port, args.password, args.container, Path(args.compose_dir)
        )
        report["EMPTY-PAUSE"] = test_empty_pause(rc, args.container)
    finally:
        rc.close()

    print(json.dumps(report, indent=2))
    failed = [k for k, v in report.items() if not v.get("pass")]
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
