"""Live simulation driver: runs one suite against an isolated server in CI (see .github/workflows/live-sim.yml).

Usage: python3 scripts/live-sim/sim.py <suite>     suites live in scripts/live-sim/suite_<suite>.py: def run(sim)
Env:   RCON_PASSWORD, SIM_DATA (server /data directory), SIM_OUT (result directory)
"""

from __future__ import annotations

import importlib
import json
import math
import os
import re
import socket
import struct
import sys
import time
import traceback
import uuid
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mcclient import SimPlayer  # noqa: E402

NUM = r"-?\d+(?:\.\d+)?(?:E-?\d+)?"


class Rcon:
    def __init__(self, password: str, port: int = 25575) -> None:
        self.s = socket.create_connection(("127.0.0.1", port), timeout=60)
        self.n = 0
        if self._call(3, password)[0] == -1:
            raise RuntimeError("RCON login refused")

    def _packet(self) -> tuple[int, str]:
        raw = b""
        while len(raw) < 4:
            raw += self.s.recv(4 - len(raw)) or self._gone()
        size, body = struct.unpack("<i", raw)[0], b""
        while len(body) < size:
            body += self.s.recv(size - len(body)) or self._gone()
        return struct.unpack("<i", body[:4])[0], body[8:-2].decode("utf-8", "replace")

    @staticmethod
    def _gone() -> bytes:
        raise ConnectionError("RCON closed")

    def _call(self, kind: int, text: str) -> tuple[int, str]:
        self.n += 1
        body = struct.pack("<ii", self.n, kind) + text.encode() + b"\0\0"
        self.s.sendall(struct.pack("<i", len(body)) + body)
        rid, out = self._packet()
        last = out
        while kind == 2 and len(last.encode()) >= 4096:  # a full packet means that more follows
            last = self._packet()[1]
            out += last
        return rid, out

    def __call__(self, text: str) -> str:
        return self._call(2, text)[1].strip()


class Sim:
    def __init__(self, suite: str) -> None:
        self.suite, self.out = suite, Path(os.environ["SIM_OUT"])
        self.data = Path(os.environ["SIM_DATA"])
        self.log_path = self.data / "logs" / "latest.log"
        self.rcon = Rcon(os.environ["RCON_PASSWORD"])
        self.packets = json.loads((self.out.parent / "packets.json").read_text())
        self.results: list[dict] = []
        self.players: list[SimPlayer] = []
        self.t0 = time.time()

    # --- results -------------------------------------------------------------------------------------------
    def check(self, cid: str, ok: bool | None, detail: object = "") -> bool:
        """ok=None records a measurement without a verdict."""
        ok = None if ok is None else bool(ok)
        self.results.append({"id": cid, "ok": ok, "detail": detail, "t": round(time.time() - self.t0, 1)})
        print({True: "PASS", False: "FAIL", None: "INFO"}[ok], cid, "|", str(detail)[:600], flush=True)
        self.save()
        return bool(ok)

    def save(self) -> None:
        (self.out / "results.json").write_text(json.dumps(self.results, indent=1, ensure_ascii=False, default=str))

    def case(self, fn, *args) -> None:
        """One broken scenario must not hide the others."""
        try:
            fn(self, *args)
        except Exception as exc:  # noqa: BLE001
            self.check(f"{fn.__name__}{args or ''}", False, "CRASH " + repr(exc) + " " + traceback.format_exc()[-700:])

    # --- world ---------------------------------------------------------------------------------------------
    def pos(self, name: str) -> tuple[float, float, float] | None:
        m = re.search(rf"\[({NUM})d, ({NUM})d, ({NUM})d\]", self.rcon(f"data get entity {name} Pos"))
        return tuple(float(v) for v in m.groups()) if m else None

    def num(self, name: str, path: str) -> float | None:
        m = re.search(rf"data: ({NUM})[a-zA-Z]?$", self.rcon(f"data get entity {name} {path}"))
        return float(m.group(1)) if m else None

    def uuid(self, name: str) -> uuid.UUID | None:
        m = re.search(r"\[I; (-?\d+), (-?\d+), (-?\d+), (-?\d+)\]", self.rcon(f"data get entity {name} UUID"))
        return uuid.UUID(bytes=struct.pack(">4i", *map(int, m.groups()))) if m else None

    def is_block(self, x: int, y: int, z: int, block: str) -> bool:
        return "passed" in self.rcon(f"execute if block {x} {y} {z} {block}")

    def count(self, selector: str) -> int:
        m = re.search(r"Count: (\d+)", self.rcon(f"execute if entity {selector}"))
        return int(m.group(1)) if m else 0

    def mspt(self) -> float | None:
        m = re.search(r"Average time per tick: ([0-9.]+)", self.rcon("tick query"))
        return float(m.group(1)) if m else None

    @contextmanager
    def fast(self, times: int = 4):
        """The world runs faster while only NPCs work. Not for anything timed by the director's clock or by real milliseconds."""
        self.rcon(f"tick rate {20 * times}")
        try:
            yield
        finally:
            self.rcon("tick rate 20")

    def game_sec(self) -> float:
        """World time in seconds at 20 ticks: measures work the same at any speed."""
        m = self.wait(lambda: re.search(r"time is (\d+)", self.rcon("time query gametime")), 5, 0.1)  # replies of two RCON clients mix
        return int(m[1]) / 20.0

    def wait(self, cond, timeout: float, step: float = 0.25):
        end = time.time() + timeout
        while time.time() < end:
            v = cond()
            if v:
                return v
            time.sleep(step)
        return cond()

    def log_lines(self, needle: str = "", start: int = 0) -> list[str]:
        with self.log_path.open("rb") as fh:
            fh.seek(start)
            return [re.sub(r" #[0-9a-f]{32}$", "", ln) for ln in fh.read().decode("utf-8", "replace").splitlines() if needle in ln]  # without the key of the mod

    def log_mark(self) -> int:
        return self.log_path.stat().st_size

    # --- people and NPCs ------------------------------------------------------------------------------------
    def player(self, name: str, x: float | None = None, y: float = 0, z: float = 0) -> SimPlayer:
        p = SimPlayer(name, self.packets).join()
        self.players.append(p)
        self.rcon(f"gamemode survival {name}")
        if x is not None:
            self.rcon(f"tp {name} {x} {y} {z}")
        return p

    def npc(self, name: str, x: float, y: float, z: float, yaw: float = 0) -> bool:
        self.rcon(f"player {name} spawn at {x} {y} {z} facing {yaw} 0 in minecraft:overworld in survival")
        return bool(self.wait(lambda: self.pos(name), 10))

    def ask(self, player: SimPlayer, text: str, wait: float = 12.0, quiet: float = 3.0) -> list[str]:
        """Say something and return what the player then reads (until it has been quiet for a while)."""
        t = time.time()
        player.say(text)
        while time.time() - t < wait:
            got = player.heard_since(t)
            if got and time.time() - player.heard[-1][0] > quiet:
                break
            time.sleep(0.2)
        return [m for m in player.heard_since(t) if m]

    @staticmethod
    def dist(a, b) -> float:
        return math.dist(a, b) if a and b else 999.0


def main() -> None:
    suite = sys.argv[1]
    sim = Sim(suite)
    try:
        importlib.import_module(f"suite_{suite}").run(sim)
    except Exception as exc:  # noqa: BLE001
        sim.check("suite", False, "CRASH " + repr(exc) + " " + traceback.format_exc()[-1500:])
    for p in sim.players:
        if p.unknown or p.why:
            sim.check(f"client:{p.name}", None, {"why": p.why, "unread": sorted(set(p.unknown))[:10], "deaths": p.deaths})
        (sim.out / f"chat-{p.name}.txt").write_text("\n".join(f"{ts - sim.t0:8.1f} {m}" for ts, m in p.heard), encoding="utf-8")
        p.leave()
    bad = [r for r in sim.results if r["ok"] is False]
    print(f"== {suite}: {sum(r['ok'] is True for r in sim.results)} pass, {len(bad)} fail")


if __name__ == "__main__":
    main()
