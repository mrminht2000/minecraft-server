"""A companion follows, and a PvP NPC chases, a real client that keeps moving: hills, river, village, cave, jump gaps, tower, boat, teleports."""

import math
import re
import time

from navlib import HP, POS, dismiss, setup, toughen, who

PITCH, L = 24, 96
STEP = 0.1


def seg(*pts):
    return [tuple(map(float, p)) for p in pts]


def walk(points, speed):
    """Positions every STEP seconds along the polyline."""
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        n = max(1, round(math.dist(a[:3], b[:3]) / (speed * STEP)))
        out += [tuple(a[i] + (b[i] - a[i]) * k / n for i in range(3)) for k in range(1, n + 1)]
    return out


def hop(points, speed, gaps):
    """Like walk, but in the air over the gaps (x from, x to)."""
    return [(x, y + next((1.2 * math.sin(math.pi * (x - a) / (b - a)) for a, b in gaps if a < x < b), 0), z)
            for x, y, z in walk(points, speed)]


HILLS = [f"{x} 0 -4 {x} {round(3 + 3 * math.sin(x / 5))} 8 grass_block" for x in range(8, 80)]
HILL_PATH = seg((0, 0, 0), *[(x + .0, round(3 + 3 * math.sin(x / 5)) + 1, 0) for x in range(8, 80)], (84, 0, 0), (92, 0, 0))
HOUSES = [b for i, x in enumerate((10, 34, 58)) for b in (
    f"{x} 0 -3 {x + 9} 3 5 oak_planks", f"{x + 1} 0 -2 {x + 8} 2 4 air",
    f"{x} 0 0 {x} 0 0 oak_door[half=lower,facing=east]", f"{x} 1 0 {x} 1 0 oak_door[half=upper,facing=east]",
    f"{x + 9} 0 3 {x + 9} 0 3 oak_door[half=lower,facing=east]", f"{x + 9} 1 3 {x + 9} 1 3 oak_door[half=upper,facing=east]",
    f"{x + 13} 0 -4 {x + 13} 0 8 oak_fence[north=true,south=true]", f"{x + 13} 0 1 {x + 13} 0 1 oak_fence_gate[facing=east]")]
VILLAGE = seg((0, 0, 0), *[p for x in (10, 34, 58) for p in ((x - 1, 0, 0), (x + 3, 0, 0), (x + 6, 0, 3), (x + 11, 0, 3), (x + 12, 0, 1), (x + 15, 0, 1))], (88, 0, 0))
CAVE = [*[f"{8 + i} {-1 - i} 0 {8 + i} {2 - i} 1 air" for i in range(12)], "20 -12 -3 60 -9 6 air", "30 -12 -3 31 -12 3 stone", "40 -13 0 44 -13 6 water",
        "50 -12 1 51 -10 6 stone", *[f"{61 + i} {-12 + i} 0 {61 + i} {-9 + i} 1 air" for i in range(12)]]
CAVE_PATH = seg((0, 0, 0), (7, 0, 0), (19, -12, 0), (28, -12, 0), (29, -12, 5), (33, -12, 5), (38, -12, 0), (47, -12, 0), (52, -12, -1), (60, -12, 0), (72, 0, 0), (90, 0, 0))
GAPS = [f"{x} -4 -4 {x + 1} -1 8 air" for x in (12, 20, 28, 36, 44)]
RIVER = ["10 -5 -4 24 -1 8 water", "40 -3 -4 70 -1 8 water"]
RIVER_PATH = seg((0, 0, 0), (9, 0, 0), (10.5, -.6, 0), (24.5, -.6, 0), (26, 0, 0), (39, 0, 0), (40.5, -.6, 0), (70.5, -.6, 0), (72, 0, 0), (90, 0, 0))
TOWER = seg((0, 0, 0), (12, 0, 0))
COURSES = {   # name: (blocks, path of the player by speed, seconds to stand still at the end)
    "flat": ([], lambda v: walk(seg((0, 0, 0), (90, 0, 0)), v)),
    "zigzag": ([], lambda v: walk(seg((0, 0, 0), *[(x, 0, 6 if (x // 8) % 2 else -2) for x in range(8, 92, 8)]), v)),
    "hills": (HILLS, lambda v: walk(HILL_PATH, v)),
    "village": (HOUSES, lambda v: walk(VILLAGE, v)),
    "cave": (CAVE, lambda v: walk(CAVE_PATH, v)),
    "gaps": (GAPS, lambda v: hop(seg((0, 0, 0), (90, 0, 0)), v, [(x - .3, x + 2.3) for x in (12, 20, 28, 36, 44)])),
    "river": (RIVER, lambda v: walk(RIVER_PATH, min(v, 4.3))),
    "tower": ([], lambda v: walk(TOWER, v) + [(12, y, 0) for y in range(1, 9) for _ in range(6)] + [(12, 8, 0)] * 120 + walk(seg((12, 8, 0), (14, 0, 0), (60, 0, 0)), v)),
}


def course_world(sim, i, blocks):
    z0 = i * PITCH
    def f(line):
        p = line.split(" ", 6)
        out = sim.rcon(f"fill {p[0]} {p[1]} {int(p[2]) + z0} {p[3]} {p[4]} {int(p[5]) + z0} minecraft:{p[6]}")
        if "Successfully" not in out and "No blocks" not in out:
            sim.check("build", False, line + " -> " + out)
    for y in (-16, 0):
        f(f"-6 {y} -6 {L + 4} {y + 15} 10 air")
    f(f"-6 -16 -6 {L + 4} -1 10 stone")
    f(f"-6 -1 -6 {L + 4} -1 10 grass_block")
    for z in (-7, 11):
        f(f"-6 -16 {z} {L + 4} 14 {z} barrier")
    for b in blocks:
        f(b)


def chase(sim, names, mover, speed, serial):
    clients = {}
    for i, name in enumerate(names):
        blocks, path = COURSES[name]
        course_world(sim, i, blocks)
        clients[name] = dict(i=i, p=sim.players[i], path=path(speed), npc=who(f"{mover}f{serial + i}"), d=[], hops=0, hp=0.0, last=None, h=None, late=None, dead=None, trail=[])
    for c in clients.values():
        z0 = c["i"] * PITCH
        sim.rcon(f"tp {c['p'].name} 0.5 0 {z0 + .5}")
        sim.rcon(f"player {c['npc']} spawn at -2.5 0 {z0 + .5} facing -90 0 in minecraft:overworld in survival")
    sim.wait(lambda: all(c["npc"] in sim.rcon("list") for c in clients.values()), 10)
    time.sleep(1)
    mark = sim.log_mark()
    for c in clients.values():
        n = c["npc"]
        sim.rcon(f"tag {n} add mv")
        if mover == "H":
            sim.rcon(f"item replace entity {n} hotbar.0 with iron_sword")
            sim.rcon(f"humanai attach {n} KNIGHT HOSTILE")
            sim.rcon(f"humanai stance {n} HOSTILE {c['p'].name}")
        else:
            sim.rcon(f"humanai attach {n} KNIGHT COMPANION_FOLLOW")
            sim.rcon(f"humanai companion {n} {c['p'].name} follow")
    n_steps = max(len(c["path"]) for c in clients.values())
    t0 = time.time()
    for k in range(n_steps + int(12 / STEP)):
        for name, c in clients.items():
            if k < len(c["path"]):
                x, y, z = c["path"][k]
                a = c["path"][min(k + 1, len(c["path"]) - 1)]
                yaw = math.degrees(math.atan2(-(a[0] - x), a[2] - z)) if a != (x, y, z) else -90
                c["p"].on_ground = y == int(y)
                if name == "tower" and x == 12 and y > 0 and y == int(y):
                    sim.rcon(f"setblock 12 {int(y) - 1} {c['i'] * PITCH} dirt")
                sim.rcon(f"tp {c['p'].name} {x + .5:.2f} {y:.2f} {z + c['i'] * PITCH + .5:.2f} {yaw:.0f} 0")
            elif k == len(c["path"]):
                c["p"].on_ground = True
        if k % 3 == 0:
            now = time.time() - t0
            pos = {m[0]: tuple(map(float, m[1:])) for m in POS.findall(sim.rcon("execute as @a[tag=mv] run data get entity @s Pos"))}
            hp = {m[0]: float(m[1]) for m in HP.findall(sim.rcon("execute as @a[tag=mv] run data get entity @s Health"))}
            for c in clients.values():
                q = pos.get(c["npc"])
                if q is None:
                    c["dead"] = c["dead"] or round(now, 1)
                    continue
                x, y, z = c["path"][min(k, len(c["path"]) - 1)]
                d = math.dist(q, (x + .5, y, z + c["i"] * PITCH + .5))
                moving = k < len(c["path"])
                if moving:
                    c["d"].append(d)
                elif c["late"] is None and d < 5:
                    c["late"] = round((k - len(c["path"])) * STEP, 1)
                if c["last"] and math.dist(q, c["last"][1]) > 2.5 + 9 * (now - c["last"][0]):
                    c["hops"] += 1
                c["last"] = (now, q)
                h = hp.get(c["npc"])
                if h is not None:
                    c["hp"] += max(0, (c["h"] or h) - h)
                    c["h"] = h
                if k % 15 == 0:
                    c["trail"].append((round(x), round(y), round(q[0]), round(q[1]), round(q[2] - c["i"] * PITCH), round(d)))
        wait = t0 + (k + 1) * STEP - time.time()
        if wait > 0:
            time.sleep(wait)
    log = sim.log_lines("[MC1-HUMAN-AI]", mark)
    for name, c in clients.items():
        d = sorted(c["d"]) or [999]
        res = dict(mean=round(sum(d) / len(d), 1), p90=round(d[int(len(d) * .9)], 1), max=round(d[-1], 1), caught_up_after=c["late"],
                   hops=c["hops"], tp=[m.group(1) for m in (re.search(rf"(?:TELEPORT|(NAV_RESCUE)) {c['npc']} (?:move=)?(\S+)", ln) for ln in log) if m and m.group(1)] +
                   [m.group(1) for m in (re.search(rf"TELEPORT {c['npc']} move=(\w+)", ln) for ln in log) if m], hp=round(c["hp"], 1), dead=c["dead"])
        res["let_go"] = mover == "H" and any(f"DISENGAGE_NEUTRAL {c['npc']} " in ln and "got_away" in ln for ln in log)  # who outruns him is free
        ok = c["dead"] is None and (c["late"] is not None or res["let_go"] or mover == "H" and c["d"] and d[len(d) // 2] < 12)
        if not ok or c["hops"] or res["tp"] or d[-1] > 12:
            res["trail"] = c["trail"]
        sim.check(f"{mover}:{name}:{speed}{'(weak)' if ok and (c['hops'] or res['tp']) else ''}", ok, res)
        dismiss(sim, c["npc"], mover)
    sim.check(f"mspt:{mover}:{speed}", None, sim.mspt())
    time.sleep(1)


def special(sim):
    """Boat, owner teleports 50 / 500 away. Another dimension is the director's job (it calls the companion over)."""
    p = sim.players[0]
    n = who("C2special")
    course_world(sim, 0, ["10 -4 -4 80 -1 8 water"])
    sim.rcon(f"tp {p.name} 0.5 0 0.5")
    sim.rcon(f"player {n} spawn at -2.5 0 0.5 facing -90 0 in minecraft:overworld in survival")
    sim.wait(lambda: sim.pos(n), 10)
    sim.rcon(f"humanai attach {n} KNIGHT COMPANION_FOLLOW")
    sim.rcon(f"humanai companion {n} {p.name} follow")
    time.sleep(2)
    sim.rcon("summon oak_boat 11.5 0 0.5 {Tags:[\"ferry\"]}")
    sim.rcon(f"ride {p.name} mount @e[tag=ferry,limit=1]")
    worst, trail = 0, []
    for k in range(130):
        x = 11.5 + k * .5
        sim.rcon(f"tp @e[tag=ferry,limit=1] {x:.1f} -0.4 0.5 -90 0")
        if k % 10 == 0:
            a, b = sim.pos(n), sim.pos(p.name)
            d = sim.dist(a, b)
            worst = max(worst, d)
            trail.append((round(x), a and round(a[0]), a and round(a[1]), round(d), sim.num(n, "Health")))
        time.sleep(0.1)
    time.sleep(10)
    near = sim.dist(sim.pos(n), sim.pos(p.name))
    sim.check("boat-ride", near < 8, dict(worst=round(worst, 1), after10s=round(near, 1), trail=trail))
    sim.rcon(f"ride {p.name} dismount")
    sim.rcon("kill @e[tag=ferry]")

    def after(tag, tp, wait=12, want=8):
        before = sim.pos(n)
        sim.rcon(tp)
        t = time.time()
        ok = sim.wait(lambda: sim.dist(sim.pos(n), sim.pos(p.name)) < want, wait)
        sim.check(tag, ok, dict(took=round(time.time() - t, 1), before=before, npc=sim.pos(n), owner=sim.pos(p.name), dim=sim.rcon(f"data get entity {n} Dimension")[-24:]))
    sim.rcon(f"tp {p.name} 90.5 0 0.5")
    time.sleep(6)
    after("owner-teleports-50", f"tp {p.name} 40.5 0 {PITCH + .5}")
    after("owner-teleports-500", f"tp {p.name} 540.5 -60 40.5", 20)
    dismiss(sim, n, "C2")


def run(sim):
    setup(sim, ((-16, 110, -16, 8 * PITCH),))
    for i in range(4):
        sim.player(f"Walker{i}", 0.5, -60, i * PITCH + .5)
        toughen(sim, f"Walker{i}")
    names, serial = list(COURSES), 0
    for mover, speeds in (("C2", (4.3, 5.6)), ("C1", (5.6,)), ("H", (5.6,))):
        sim.rcon(f"humanai companionv2 flag {'false' if mover == 'C1' else 'true'}")
        for v in speeds:
            for i in range(0, len(names), 4):
                sim.case(chase, names[i:i + 4], mover, v, serial)
                serial += 4
    sim.rcon("humanai companionv2 flag true")
    sim.case(special)
