"""Helpers of the worker and talk suites: ground, chests, money, talking like a person, restarts."""

from __future__ import annotations

import re
import subprocess
import time
from collections import Counter

from mcclient import SimPlayer
from sim import Rcon

G = 64  # feet height on the raised ground: merchants and road NPCs come only to players above y 52
VI = re.compile(r"[ăâđêôơưĂÂĐÊÔƠƯạảãấầẩẫậắằẳẵặẹẻẽếềểễệỉĩịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]")
RAW = re.compile(r"\bERR\b|\b(?:id|phase|escrow|paused|reason)=|Traceback|None\b|\{\w+\}")
RULES = ("advance_time false", "advance_weather false", "spawn_mobs false", "spawn_patrols false",
         "spawn_wandering_traders false", "spawn_phantoms false")


def calm(sim) -> None:
    for rule in RULES:
        sim.rcon(f"gamerule {rule}")
    sim.rcon("time set 2000")
    sim.rcon("weather clear")


def fill(sim, x1, y1, z1, x2, y2, z2, block: str) -> None:
    """/fill in slices below its limit."""
    if (x2 - x1 + 1) * (z2 - z1 + 1) > 32000:
        mid = (x1 + x2) // 2
        fill(sim, x1, y1, z1, mid, y2, z2, block)
        fill(sim, mid + 1, y1, z1, x2, y2, z2, block)
        return
    layer = (x2 - x1 + 1) * (z2 - z1 + 1)
    step = max(1, 32000 // layer)
    for y in range(y1, y2 + 1, step):
        sim.rcon(f"fill {x1} {y} {z1} {x2} {min(y2, y + step - 1)} {z2} {block}")


def ground(sim, x1, z1, x2, z2, depth: int = 3) -> None:
    for cx in range(x1 - 16, x2 + 17, 240):  # one command takes 256 chunks at most
        for cz in range(z1 - 16, z2 + 17, 240):
            sim.rcon(f"forceload add {cx} {cz} {min(x2 + 16, cx + 239)} {min(z2 + 16, cz + 239)}")
    time.sleep(2)
    fill(sim, x1, G - depth, z1, x2, G - 2, z2, "minecraft:stone")
    fill(sim, x1, G - 1, z1, x2, G - 1, z2, "minecraft:grass_block")


def stacks(raw: str) -> Counter:
    """Items of an NBT list: only the outer id and count of each entry."""
    out: Counter = Counter()
    raw = raw[raw.find("["):] if "[" in raw else ""
    depth, start = 0, 0
    for i, ch in enumerate(raw):
        if ch == "{":
            depth += 1
            if depth == 1:
                start = i + 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                flat = re.sub(r"\{.*\}", "", raw[start:i])
                m, n = re.search(r'id: "([^"]+)"', flat), re.search(r"count: (\d+)", flat)
                if m:
                    out[m[1].split(":")[-1]] += int(n[1]) if n else 1
    return out


def chest(sim, x, y, z) -> Counter:
    return stacks(sim.rcon(f"data get block {x} {y} {z} Items"))


def bag(sim, name) -> Counter:
    return stacks(sim.rcon(f"data get entity {name} Inventory"))


def coins(c: Counter) -> int:
    return c["emerald"] + 9 * c["emerald_block"]


def dropped(sim) -> Counter:
    out: Counter = Counter()
    sim.rcon("tag @e[type=item] remove cnt")
    for _ in range(60):
        got = stacks("[" + sim.rcon("data get entity @e[type=item,tag=!cnt,limit=1,sort=arbitrary] Item").partition("data: ")[2] + "]")
        if not got:
            break
        out += got
        sim.rcon("tag @e[type=item,tag=!cnt,limit=1,sort=arbitrary] add cnt")
    return out


def put(sim, pos, *goods) -> None:
    """Things into a chest, slot by slot from the first free one: ("emerald", 5), ("oak_log", 64)."""
    x, y, z = pos
    used = {int(s) for s in re.findall(r"Slot: (\d+)b", sim.rcon(f"data get block {x} {y} {z} Items"))}
    slot = 0
    for item, n in goods:
        while n > 0:
            while slot in used:
                slot += 1
            sim.rcon(f"item replace block {x} {y} {z} container.{slot} with minecraft:{item} {min(64, n)}")
            used.add(slot)
            n -= 64


def kv(raw: str) -> dict[str, str]:
    return dict(t.split("=", 1) for t in raw.split() if "=" in t)


def contract(sim, cid: str) -> dict[str, str]:
    return kv(sim.rcon(f"humanai worker status {cid}"))


def stand(sim, p, x, y, z, look=None) -> None:
    """Put the player somewhere and let him look at the middle of a block (or a point)."""
    sim.rcon(f"tp {p.name} {x} {y} {z}")
    time.sleep(0.4)
    if look:
        p.look_at(*(v + 0.5 if isinstance(v, int) else v for v in look))
        time.sleep(0.4)


def look_at_chest(sim, p, pos) -> None:
    stand(sim, p, pos[0] + 0.5, pos[1], pos[2] + 2.5, tuple(pos))


def lines(p, t: float) -> list[str]:
    return [m for m in p.heard_since(t) if m and not m.startswith("[bar]")]


def talk(sim, p, cid: str, text: str, want: str = "", *, wait: float = 15, quiet: float = 2.0, ban: str = "") -> list[str]:
    """Say something, read the answer, note how long it took. want/ban: what has to be (must not be) in it."""
    t = time.time()
    p.say(text)
    first = 0.0
    while time.time() - t < wait:
        got = [(ts, m) for ts, m in list(p.heard) if ts >= t and m and not m.startswith("[bar]")]
        if got:
            first = first or got[0][0] - t
            if time.time() - got[-1][0] > quiet:
                break
        time.sleep(0.15)
    got = lines(p, t)
    joined = " ".join(got)
    ok: bool | None = None
    if want or ban:
        ok = bool((not want or re.search(want, joined, re.I)) and (not ban or not re.search(ban, joined, re.I)))
    sim.check(cid, ok, {"say": text, "read": got, "sec": round(first, 1)})
    if VI.search(joined) or RAW.search(joined):
        sim.check(cid + ":clean", False, "Vietnamese or raw text in the answer")
    time.sleep(0.5)
    return got


def beside(sim, p, who: str) -> None:
    pos = sim.pos(who)
    if pos:
        stand(sim, p, pos[0] + 1.5, pos[1], pos[2])


def merchants(sim, x=0, z=0) -> SimPlayer:
    """An operator calls every Overworld merchant to one spot."""
    op = sim.player("SimOp", x + 0.5, G, z + 0.5)
    time.sleep(3)
    op.say("!npc spawn_traders")
    sim.wait(lambda: "Valen" in sim.rcon("list"), 60, 1)
    time.sleep(3)
    sim.rcon(f"tp SimOp {x + 0.5} {G} {z - 30.5}")
    return op


def corners(sim, p, a, b) -> dict[str, str]:
    """Mark two corners with the Surveyor's Wand the player was given."""
    for slot in range(9):
        if "urveyor" in sim.rcon(f"data get entity {p.name} Inventory[{{Slot:{slot}b}}]"):
            p.hotbar(slot)
            break
    for c in (a, b):
        stand(sim, p, c[0] + 0.5, c[1] + 1, c[2] + 0.5)
        p.click_block(*c)
        time.sleep(0.8)
    return kv(sim.rcon(f"humanai worker sel {p.name}"))


def container(service: str) -> str:
    out = subprocess.run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.service={service}"],
                         capture_output=True, text=True, check=True).stdout.split()
    return out[0]


def restart(sim, service: str = "mc", hard: bool = False) -> None:
    """Restart one side. The players of a restarted server log in again under the same name."""
    import os
    cid = container(service)
    if hard:
        subprocess.run(["docker", "kill", "-s", "SIGKILL", cid], check=True, capture_output=True)
        subprocess.run(["docker", "start", cid], check=True, capture_output=True)
    else:
        subprocess.run(["docker", "restart", "-t", "60", cid], check=True, capture_output=True)
    if service != "mc":
        time.sleep(15)
        return
    end = time.time() + 240
    while time.time() < end:
        time.sleep(3)
        try:
            sim.rcon = Rcon(os.environ["RCON_PASSWORD"])
            if "players online" in sim.rcon("list"):
                break
        except (OSError, RuntimeError):
            continue
    subprocess.run(["sudo", "chmod", "-R", "a+rwX", str(sim.data)], check=False, capture_output=True)


def rejoin(sim, p) -> None:
    """The same person logs in again and keeps on writing the same chat file."""
    p.leave()
    time.sleep(1)
    heard = p.heard
    p.__init__(p.name, sim.packets)
    p.heard = heard
    p.join()
    time.sleep(1)


def hire(sim, p, cid: str, merchant: str, name: str, at=(0.5, G, 1.5)) -> list[str]:
    """Walk up to the merchant, ask, hear the price, say yes."""
    pos = sim.pos(merchant.capitalize())
    stand(sim, p, *((pos[0] + 1.5, G, pos[2]) if pos else at))
    talk(sim, p, f"{cid}-offer", f"@{merchant} I would like to hire {name.capitalize()}, what does it cost?", r"Emerald")
    return talk(sim, p, f"{cid}-yes", f"@{merchant} yes", r"chest|wand|at your service|Name a place|Go there")
