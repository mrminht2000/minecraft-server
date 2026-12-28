"""25 minutes of an ordinary evening: 4 people, the director as in production. Leaks, log size, RCON traffic, tick time."""

import json
import math
import time

from fighter import Fighter
from perf import box, heap, sh, tick, usage


def wander(cx, cz, phase):
    def brain(me):
        a = time.time() * 0.08 + phase
        me.look_at(cx + 60 * math.cos(a), me.pos[1] + 1.6, cz + 60 * math.sin(a))
        me.move = (1.0, 0.0, False, False)
    return brain


def run(sim):
    rc = sim.rcon
    for i in range(4):
        p = Fighter(f"Real{i}", sim.packets).join()
        sim.players.append(p)
        x, z = (i % 2) * 400, (i // 2) * 60
        rc(f"tp {p.name} {x} 62 {z}")
        rc(f"effect give {p.name} minecraft:resistance infinite 255 true")
        rc(f"effect give {p.name} minecraft:saturation infinite 1 true")
        time.sleep(1.5)
        p.floor, p.brain = 62, wander(x, z, i)
    rows, t0 = [], time.time()
    talk = ("@god hello", "@god who is around?", "hello there", "!quests")
    log0 = sim.log_mark()
    while time.time() - t0 < 26 * 60:
        for k, p in enumerate(sim.players):
            p.say(talk[(len(rows) + k) % 4])
        time.sleep(60)
        row = {"min": round((time.time() - t0) / 60, 1), **tick(rc), "online": rc("list").split("online:")[-1][:300], "entities": sim.count("@e"),
               "director": usage("ai-director"), "mc": usage("mc"), "log_kb": (sim.log_mark() - log0) // 1024}
        if len(rows) % 6 == 0:
            row["heap"] = heap()
        rows.append(row)
        (sim.out / "rows.json").write_text(json.dumps(rows, indent=1))
        print(row, flush=True)
    sim.check("first and last", None, [rows[0], rows[-1]])
    sim.check("rcon threads", None, sh(f"docker logs --since 26m {box('mc')} 2>&1 | grep -c 'RCON'"))
    sim.check("metrics", None, sh(f"docker logs --since 26m {box('ai-director')} 2>&1 | grep -i metric | tail -4"))
