"""Tick time, memory and network with 0..30 NPCs that idle, walk or fight, and 4 real players walking around."""

import json
import math
import os
import time

from fighter import Fighter
from perf import heap, jfr, tick, usage
from sim import Rcon

STYLES = ("swordsman", "knight", "archer", "rogue", "lancer", "reaver", "cleric", "hexblade", "voidwalker")
GEAR = {"swordsman": "iron_sword", "knight": "diamond_sword", "archer": "bow", "rogue": "iron_sword", "lancer": "iron_spear",
        "reaver": "diamond_axe", "cleric": "iron_sword", "hexblade": "iron_sword", "voidwalker": "diamond_sword"}


def circle(cx, cz, phase):
    def brain(me):
        a = time.time() * 0.25 + phase
        me.look_at(cx + 22 * math.cos(a + .2), me.pos[1] + 1.6, cz + 22 * math.sin(a + .2))
        me.move = (1.0, 0.0, False, False)
    return brain


def run(sim):
    rc = sim.rcon
    for g in ("spawn_mobs false", "advance_time false", "advance_weather false"):
        rc(f"gamerule {g}")
    rc("time set 6000")
    rc("kill @e[type=!player]")
    people = []
    for i in range(4):
        p = Fighter(f"Real{i}", sim.packets).join()
        sim.players.append(p)
        x, z = (i % 2) * 90, (i // 2) * 90
        rc(f"gamemode survival {p.name}")
        rc(f"tp {p.name} {x} -60 {z}")
        rc(f"effect give {p.name} minecraft:resistance infinite 255 true")
        rc(f"effect give {p.name} minecraft:saturation infinite 1 true")
        time.sleep(1)
        p.floor, p.brain = -60, circle(x, z, i)
        people.append((p, x, z))
    time.sleep(40)          # chunks and JIT
    table = []
    names: list[str] = []

    def measure(n, state):
        time.sleep(12)
        got = []
        for _ in range(4):
            time.sleep(5)
            got.append(tick(rc))
        row = {"n": n, "state": state, "avg": round(sum(g["avg"] for g in got) / 4, 2), "p95": max(g.get("p95", 0) for g in got),
               "p99": max(g.get("p99", 0) for g in got), "mc": usage("mc"), "alive": rc("list").count("Np")}
        table.append(row)
        sim.check(f"{n} {state}", None, row)
        (sim.out / "table.json").write_text(json.dumps(table, indent=1))

    measure(0, "players only")
    sim.check("heap 0", None, heap())
    for n in (5, 10, 20, 30):
        while len(names) < n:
            i = len(names)
            name, style = f"Np{i:02d}", STYLES[i % len(STYLES)]
            _, x, z = people[i % 4]
            sim.npc(name, x + (i * 7 % 30) - 15, -60, z + (i * 11 % 30) - 15)
            rc(f"item replace entity {name} hotbar.0 with minecraft:{GEAR[style]}")
            rc(f"item replace entity {name} hotbar.1 with minecraft:bow")
            rc(f"item replace entity {name} inventory.0 with minecraft:arrow 64")
            rc(f"effect give {name} minecraft:resistance infinite 255 true")
            rc(f"humanai attach {name} {style} patrol")
            names.append(name)
        for name in names:
            rc(f"humanai stance {name} patrol")
        measure(n, "idle")
        if n == 30:
            sim.check("jfr idle", None, jfr(sim, "idle"))
        stop = time.time() + 33
        walker = Rcon(os.environ["RCON_PASSWORD"])

        def march():
            while time.time() < stop:
                for i, name in enumerate(names):
                    walker(f"humanai walkto {name} {people[i % 4][0].name}")
                time.sleep(4)
        import threading
        th = threading.Thread(target=march, daemon=True)
        th.start()
        measure(n, "walking")
        th.join()
        for i, name in enumerate(names):
            rc(f"humanai stance {name} hostile {people[i % 4][0].name}")
        measure(n, "fighting")
        if n in (10, 30):
            sim.check(f"jfr fighting {n}", None, jfr(sim, f"fight{n}"))
    sim.check("heap 30", None, heap())
    for name in names:
        rc(f"humanai detach {name}")
        rc(f"player {name} kill")
    measure(0, "after")
    sim.check("heap after", None, heap())
