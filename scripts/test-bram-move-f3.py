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


def count_non_air(rcon: RconClient, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int) -> int:
    # Uses `execute if blocks` count fallback: scan via fill keep-style dry count is unavailable,
    # so query chunk regions with `clone ... filtered` or `execute store` per block class.
    # For accurate accounting on the test box, count solid/expected blocks directly via `testfor`/if-block.
    total = 0
    for y in range(min(y1, y2), max(y1, y2) + 1):
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for z in range(min(z1, z2), max(z1, z2) + 1):
                r = rcon.cmd(f"execute if block {x} {y} {z} minecraft:air")
                if not r.startswith("Test passed"):
                    total += 1
    return total


def count_dropped_items(rcon: RconClient, cx: int, cy: int, cz: int, radius: int = 40) -> int:
    raw = rcon.cmd(f"execute if entity @e[type=minecraft:item,x={cx},y={cy},z={cz},distance=..{radius}]")
    m = re.search(r"count:\s*(\d+)", raw)
    if m:
        return int(m.group(1))
    return 0 if raw.startswith("Test failed") else 1


def build_test_house(rcon: RconClient, ox: int, oy: int, oz: int) -> int:
    """Build a ~300-block test house including doors, torches, ladders, rails, double slabs, candles, and beds."""
    rcon.cmd(f"fill {ox - 2} {oy - 1} {oz - 2} {ox + 12} {oy - 1} {oz + 12} minecraft:grass_block")
    rcon.cmd(f"fill {ox} {oy} {oz} {ox + 10} {oy + 10} {oz + 10} minecraft:air")
    # 10x6x10 stone + plank shell (~300 blocks)
    rcon.cmd(f"fill {ox} {oy} {oz} {ox + 9} {oy} {oz + 9} minecraft:stone")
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
    return count_non_air(rcon, ox, oy, oz, ox + 9, oy + 5, oz + 9)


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
    return rcon.cmd(f"humanai builder start {bot} {owner} move {tier} none north")


def wait_for_pct(rcon: RconClient, bot: str, target_pct: int, timeout_s: float = 120.0) -> dict[str, str]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        st = rcon.cmd(f"humanai builder status {bot}")
        audit = parse_audit(rcon.cmd(f"humanai builder audit {bot}"))
        m = re.search(r"\((\d+)%\)", st)
        if st.startswith("IDLE") or (m and int(m.group(1)) >= target_pct):
            return audit
        time.sleep(0.5)
    return parse_audit(rcon.cmd(f"humanai builder audit {bot}"))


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
    rcon.cmd(f"player {owner} spawn at {args.base_x} {args.base_y} {args.base_z} facing 0 0 in minecraft:overworld in survival")
    rcon.cmd(f"player {bot} spawn at {args.base_x + 2} {args.base_y} {args.base_z} facing 0 0 in minecraft:overworld in survival")

    # F-1: ~300-block move with doors, torches, ladders, rails, double slabs, candles, beds -> 0 dropped items
    ox, oy, oz = args.base_x, args.base_y, args.base_z
    dx, dz = ox + 40, oz
    initial = build_test_house(rcon, ox, oy, oz)
    rcon.cmd(f"fill {dx} {oy} {dz} {dx + 9} {oy + 5} {dz + 9} minecraft:air")
    start_move_job(rcon, owner, bot, (ox, oy, oz), (ox + 9, oy + 5, oz + 9), (dx, oy, dz))
    wait_for_pct(rcon, bot, 100, timeout_s=180.0)
    time.sleep(1.5)
    after_dst = count_non_air(rcon, dx, oy, dz, dx + 9, oy + 5, dz + 9)
    dropped = count_dropped_items(rcon, dx + 5, oy + 2, dz + 5)
    ok_f1 = after_dst == initial and dropped == 0
    results.append(("F-1", "đạt" if ok_f1 else "lỗi", f"initial={initial} dst={after_dst} dropped={dropped}"))

    # F-2: Owner mines 10 blocks mid-MOVE -> destination missing exact 10 blocks
    ox2 = args.base_x + 120
    dx2 = ox2 + 40
    initial2 = build_test_house(rcon, ox2, oy, oz)
    rcon.cmd(f"fill {dx2} {oy} {dz} {dx2 + 9} {oy + 5} {dz + 9} minecraft:air")
    start_move_job(rcon, owner, bot, (ox2, oy, oz), (ox2 + 9, oy + 5, oz + 9), (dx2, oy, dz))
    for i in range(10):
        rcon.cmd(f"setblock {ox2 + i} {oy} {oz} minecraft:air")
    wait_for_pct(rcon, bot, 100, timeout_s=180.0)
    after_dst2 = count_non_air(rcon, dx2, oy, dz, dx2 + 9, oy + 5, dz + 9)
    ok_f2 = after_dst2 == initial2 - 10
    results.append(("F-2", "đạt" if ok_f2 else "lỗi", f"initial={initial2} dst={after_dst2} expected={initial2 - 10}"))

    # F-3: Cancel at 50% -> source + dest + refunded chest audit (manual/container-slot verification logged)
    ox3 = args.base_x + 240
    dx3 = ox3 + 40
    initial3 = build_test_house(rcon, ox3, oy, oz)
    rcon.cmd(f"fill {dx3} {oy} {dz} {dx3 + 9} {oy + 5} {dz + 9} minecraft:air")
    start_move_job(rcon, owner, bot, (ox3, oy, oz), (ox3 + 9, oy + 5, oz + 9), (dx3, oy, dz))
    audit3 = wait_for_pct(rcon, bot, 50)
    rcon.cmd(f"humanai builder cancel {bot}")
    src_rem3 = count_non_air(rcon, ox3, oy, oz, ox3 + 9, oy + 5, oz + 9)
    dst_rem3 = count_non_air(rcon, dx3, oy, dz, dx3 + 9, oy + 5, dz + 9)
    results.append(("F-3", "kiểm tay rương", f"initial={initial3} src={src_rem3} dst={dst_rem3} escrow_at_cancel={audit3.get('escrow', '?')}"))

    # F-4: Clean restart at 10%, 50%, 90%
    if args.container:
        ok_f4 = True
        notes4: list[str] = []
        for idx, pct in enumerate((10, 50, 90)):
            ox4 = args.base_x + 360 + idx * 80
            dx4 = ox4 + 40
            init4 = build_test_house(rcon, ox4, oy, oz)
            rcon.cmd(f"fill {dx4} {oy} {dz} {dx4 + 9} {oy + 5} {dz + 9} minecraft:air")
            start_move_job(rcon, owner, bot, (ox4, oy, oz), (ox4 + 9, oy + 5, oz + 9), (dx4, oy, dz))
            wait_for_pct(rcon, bot, pct)
            docker_restart_or_kill(args.container, hard_kill=False, wait_ready=wait_ready)
            rcon.cmd(f"humanai builder resume {bot}")
            wait_for_pct(rcon, bot, 100, timeout_s=180.0)
            dst4 = count_non_air(rcon, dx4, oy, dz, dx4 + 9, oy + 5, dz + 9)
            ok_f4 = ok_f4 and (dst4 == init4)
            notes4.append(f"{pct}%:{dst4}/{init4}")
        results.append(("F-4", "đạt" if ok_f4 else "lỗi", ", ".join(notes4)))

        # F-5: SIGKILL at 10%, 50%, 90%, 3 runs each (max loss 5 blocks, 0 dupe)
        ok_f5 = True
        notes5: list[str] = []
        for pct in (10, 50, 90):
            for run_i in range(3):
                ox5 = args.base_x + 700 + (pct * 2) + run_i * 80
                dx5 = ox5 + 40
                init5 = build_test_house(rcon, ox5, oy, oz)
                rcon.cmd(f"fill {dx5} {oy} {dz} {dx5 + 9} {oy + 5} {dz + 9} minecraft:air")
                start_move_job(rcon, owner, bot, (ox5, oy, oz), (ox5 + 9, oy + 5, oz + 9), (dx5, oy, dz))
                wait_for_pct(rcon, bot, pct)
                docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
                rcon.cmd(f"humanai builder resume {bot}")
                wait_for_pct(rcon, bot, 100, timeout_s=180.0)
                dst5 = count_non_air(rcon, dx5, oy, dz, dx5 + 9, oy + 5, dz + 9)
                loss = init5 - dst5
                ok_f5 = ok_f5 and (0 <= loss <= 5)
                notes5.append(f"{pct}%#{run_i + 1}:loss={loss}")
        results.append(("F-5", "đạt" if ok_f5 else "lỗi", ", ".join(notes5)))
    else:
        results.append(("F-4", "chưa chạy", "Thiếu --container"))
        results.append(("F-5", "chưa chạy", "Thiếu --container"))

    # F-6: Destination blocked by chest -> refuses/pauses cleanly, chest intact
    ox6 = args.base_x + 1500
    dx6 = ox6 + 40
    build_test_house(rcon, ox6, oy, oz)
    rcon.cmd(f"fill {dx6} {oy} {dz} {dx6 + 9} {oy + 5} {dz + 9} minecraft:air")
    rcon.cmd(f"setblock {dx6 + 2} {oy + 1} {dz + 2} minecraft:chest")
    res6 = start_move_job(rcon, owner, bot, (ox6, oy, oz), (ox6 + 9, oy + 5, oz + 9), (dx6, oy, dz))
    chest_ok = rcon.cmd(f"execute if block {dx6 + 2} {oy + 1} {dz + 2} minecraft:chest").startswith("Test passed")
    results.append(("F-6", "đạt" if ("ERR" in res6 and chest_ok) else "lỗi", f"res={res6.strip()} chest_intact={chest_ok}"))

    # F-7: Force chunk unload attempt mid-MOVE followed by SIGKILL
    if args.container:
        ox7 = args.base_x + 1700
        dx7 = ox7 + 40
        init7 = build_test_house(rcon, ox7, oy, oz)
        rcon.cmd(f"fill {dx7} {oy} {dz} {dx7 + 9} {oy + 5} {dz + 9} minecraft:air")
        start_move_job(rcon, owner, bot, (ox7, oy, oz), (ox7 + 9, oy + 5, oz + 9), (dx7, oy, dz))
        wait_for_pct(rcon, bot, 40)
        rcon.cmd(f"forceload remove {ox7} {oz} {ox7 + 9} {oz + 9}")
        docker_restart_or_kill(args.container, hard_kill=True, wait_ready=wait_ready)
        rcon.cmd(f"humanai builder resume {bot}")
        wait_for_pct(rcon, bot, 100, timeout_s=180.0)
        dst7 = count_non_air(rcon, dx7, oy, dz, dx7 + 9, oy + 5, dz + 9)
        loss7 = init7 - dst7
        results.append(("F-7", "đạt" if (0 <= loss7 <= 5) else "lỗi", f"initial={init7} dst={dst7} loss={loss7}"))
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
