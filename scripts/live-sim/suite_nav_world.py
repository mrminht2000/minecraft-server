"""Natural terrain (normal world, fixed seed): companions follow real clients over whatever comes, then a PvP NPC hunts them.
The clients never slow down, not even through trees and up cliffs, so a sprinting one is out of reach by design: the companion
must stay alive and close enough (it teleports at 32). The hunter gives up beyond 42 blocks: measured only."""

import math
import re
import time

from navlib import HP, POS, dismiss, setup, toughen, who
from suite_nav_follow import walk


LEN = 300
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def survey(sim):
    """A walkable line over the terrain in each direction: ground height every block, without tree trunks, swimming at the surface."""
    for dx, dz in DIRS:
        a, b = sorted((dx * 16, dx * (LEN + 40))), sorted((dz * 16, dz * (LEN + 40)))
        x1, x2, z1, z2 = (a[0], a[1], -24, 24) if dx else (-24, 24, b[0], b[1])
        for lo in range(x1 if dx else z1, x2 if dx else z2, 64):
            sim.rcon(f"forceload add {lo} {z1} {min(lo + 63, x2)} {z2}" if dx else f"forceload add {x1} {lo} {x2} {min(lo + 63, z2)}")
    r, routes = sim.rcon, []
    r("summon marker 0 100 0 {Tags:[\"probe\"]}")
    for dx, dz in DIRS:
        ok = sim.wait(lambda: all("passed" in r(f"execute if loaded {dx * s} 70 {dz * s}") for s in range(24, LEN + 30, 16)), 120, 1)
        raw = []
        for s in range(24, LEN + 24):
            side = 9 * math.sin(s / 14)
            x, z = dx * s + dz * side + .5, dz * s + dx * side + .5
            r(f"execute positioned {x:.2f} 0 {z:.2f} positioned over motion_blocking_no_leaves run tp @e[tag=probe,limit=1] ~ ~ ~")
            y = sim.pos("@e[tag=probe,limit=1]")[1]
            raw.append((x, y - .6 if "passed" in r(f"execute positioned {x:.2f} {y} {z:.2f} if block ~ ~-1 ~ water") else y, z))
        pts = [(x, sorted(p[1] for p in raw[max(0, k - 2):k + 3])[len(raw[max(0, k - 2):k + 3]) // 2], z) for k, (x, _, z) in enumerate(raw)]
        routes.append(pts)
        sim.check(f"route {dx},{dz}", ok, [round(p[1]) for p in pts[::6]])
    return routes


def trek(sim, mover, speed, tag, routes, seconds=75):
    team = []
    for i, (dx, dz) in enumerate(DIRS):
        p = sim.players[i]
        path = walk(routes[i], speed)
        sim.rcon(f"tp {p.name} {path[0][0]:.2f} {path[0][1]:.2f} {path[0][2]:.2f}")
        team.append(dict(p=p, n=who(f"{mover}{tag}{i}"), dx=dx, dz=dz, path=path, d=[], hops=0, hp=0.0, h=None, last=None, dead=None, trail=[]))
    time.sleep(4)
    for c in team:
        sim.rcon(f"execute at {c['p'].name} run player {c['n']} spawn at ~1 ~ ~1 facing 0 0 in minecraft:overworld in survival")
    sim.wait(lambda: all(c["n"] in sim.rcon("list") for c in team), 15)
    time.sleep(1)
    mark = sim.log_mark()
    for c in team:
        sim.rcon(f"tag {c['n']} add mv")
        if mover == "H":
            sim.rcon(f"item replace entity {c['n']} hotbar.0 with iron_sword")
            sim.rcon(f"humanai attach {c['n']} KNIGHT HOSTILE")
            sim.rcon(f"humanai stance {c['n']} HOSTILE {c['p'].name}")
        else:
            sim.rcon(f"humanai attach {c['n']} KNIGHT COMPANION_FOLLOW")
            sim.rcon(f"humanai companion {c['n']} {c['p'].name} follow")
    t0, k, step = time.time(), 0, 0.1
    while time.time() - t0 < seconds:
        now = time.time() - t0
        for c in team:
            x, y, z = c["path"][min(k, len(c["path"]) - 1)]
            yaw = math.degrees(math.atan2(-c["dx"], c["dz"]))
            sim.rcon(f"tp {c['p'].name} {x:.2f} {y:.2f} {z:.2f} {yaw:.0f} 0")
            c["p"].on_ground = True
        if k % 3 == 0:
            pos = {m[0]: tuple(map(float, m[1:])) for m in POS.findall(sim.rcon("execute as @a run data get entity @s Pos"))}
            hp = {m[0]: float(m[1]) for m in HP.findall(sim.rcon("execute as @a[tag=mv] run data get entity @s Health"))}
            for c in team:
                q, o = pos.get(c["n"]), pos.get(c["p"].name)
                if q is None:
                    c["dead"] = c["dead"] or round(now, 1)
                    continue
                d = math.dist(q, o)
                c["d"].append(d)
                if c["last"] and math.dist(q, c["last"][1]) > 3 + 9 * (now - c["last"][0]):
                    c["hops"] += 1
                c["last"] = (now, q)
                h = hp.get(c["n"], c["h"])
                if h is not None:
                    c["hp"] += max(0, (c["h"] or h) - h)
                    c["h"] = h
                if k % 30 == 0:
                    c["trail"].append((round(now), *(round(v) for v in o), *(round(v) for v in q), round(d)))
        k += 1
        time.sleep(max(0, t0 + k * step - time.time()))
    log = sim.log_lines("[MC1-HUMAN-AI]", mark)
    for c in team:
        d = sorted(c["d"]) or [999]
        tp = [m.group(1) for m in (re.search(rf"TELEPORT {c['n']} move=(\w+)", ln) for ln in log) if m] + ["RESCUE" for ln in log if f"NAV_RESCUE {c['n']} " in ln]
        sim.check(f"{mover}:{speed}:dir{c['dx']},{c['dz']}", None if mover == "H" else c["dead"] is None and d[len(d) // 2] < (14 if speed < 5 else 22),
                  dict(mean=round(sum(d) / len(d), 1), p50=round(d[len(d) // 2], 1), p90=round(d[int(len(d) * .9)], 1), max=round(d[-1], 1),
                       hops=c["hops"], tp=tp, hp=round(c["hp"], 1), dead=c["dead"], trail=c["trail"]))
        dismiss(sim, c["n"], mover)
    sim.check(f"mspt:{mover}:{speed}", None, sim.mspt())
    time.sleep(1)


def run(sim):
    setup(sim, ((-32, 32, -32, 32),))
    for i in range(4):
        sim.player(f"Hiker{i}", 0.5, 120, i * 3 + .5)
        toughen(sim, f"Hiker{i}")
    routes = survey(sim)
    sim.case(trek, "C2", 4.3, "a", routes)
    sim.case(trek, "C2", 5.6, "b", routes)
    sim.rcon("humanai companionv2 flag false")
    sim.case(trek, "C1", 5.6, "c", routes)
    sim.rcon("humanai companionv2 flag true")
    sim.case(trek, "H", 5.0, "d", routes)
