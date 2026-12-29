"""Thalassa shows the way to a real shipwreck of a normal world, and waits there with her blade."""

import re
import time

from novicelib import db, heard
from worklib import calm, restart, talk


def run(sim):
    calm(sim)
    db("INSERT OR REPLACE INTO pvp_ranks(player, level, progress, beaten, recent, peace_until) VALUES ('simop', 1, 0, '[\"easy\"]', '[true, true]', 0)")
    restart(sim, "ai-director", hard=True)
    p, joined = sim.player("SimOp"), time.time()
    sim.rcon("effect give SimOp minecraft:water_breathing infinite 0 true")
    sim.rcon("effect give SimOp minecraft:resistance infinite 4 true")
    time.sleep(8)
    p.say("!npc spawn_roaming thalassa")
    sim.check("she-comes", sim.wait(lambda: sim.pos("Thalassa"), 40, 0.5) is not None, sim.pos("Thalassa"))
    time.sleep(4)
    for _ in range(4):  # she swims and drifts
        at = sim.pos("Thalassa") or sim.pos("SimOp")
        sim.rcon(f"tp SimOp {at[0] + 5:.1f} {at[1]:.1f} {at[2]:.1f}")
        time.sleep(1)
        if sim.dist(sim.pos("Thalassa") or at, sim.pos("SimOp") or (0, 0, 0)) < 12:
            break
    said = talk(sim, p, "asks", "@thalassa do you know a shipwreck near here?", r"blocks to the", wait=25)
    told = re.search(r"(\d+) blocks to the (\w+)", " ".join(said))
    raw = sim.rcon("humanai wreck SimOp")       # from the cache: no second search
    m = re.fullmatch(r"WRECK (-?\d+) (-?\d+)", raw.strip())
    sim.check("the-same-answer-from-the-cache", bool(m), raw)
    if not m:
        return
    x, z = int(m[1]), int(m[2])
    here = sim.pos("SimOp")
    far = ((x - here[0]) ** 2 + (z - here[2]) ** 2) ** 0.5
    sim.check("distance-told", bool(told) and abs(int(told[1]) - far) < 40, [told and told[0], round(far)])
    t = time.time()
    time.sleep(8)
    sim.check("the-way-stays-in-sight", any("Shipwreck:" in b for ts, b in p.heard if ts > t), [b for ts, b in p.heard if ts > t][-3:])
    talk(sim, p, "one-at-a-time", "@thalassa another wreck", "One wreck at a time")
    time.sleep(max(0, 200 - (time.time() - joined)))     # nobody is attacked in his first three minutes
    t = time.time()
    sim.rcon(f"tp SimOp {x} 64 {z}")
    time.sleep(3)
    sim.check("a-wreck-is-there", None, sim.rcon("execute at SimOp run locate structure minecraft:shipwreck"))
    ok = sim.wait(lambda: any("wreck lies right here" in b for b in heard(p, t)), 40)
    sim.check("arrival-told", bool(ok), heard(p, t)[-3:])
    ok = sim.wait(lambda: any("So you found her" in b for b in heard(p, t)), 30)
    pos = sim.pos("Thalassa")
    sim.check("the-captain-waits-there", bool(ok) and pos is not None and sim.dist(pos, sim.pos("SimOp")) < 80, [pos, sim.pos("SimOp"), heard(p, t)[-3:]])
