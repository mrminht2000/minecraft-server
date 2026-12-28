"""Do the fire charges of the NPCs burn a wooden house? A plank yard with wool walls; every fire is counted and put out."""
import re

import gametime as time
from duel import Lane, call_npc, enter, prepare
from fighter import Eyes, Human, dress
from duel import Sim_uuid, rcon
import random


def run(sim):
    prepare(sim)
    rc, eyes, lane = rcon(), Eyes(sim), Lane(0, "overworld")
    eyes.start()
    x, y, z, r = lane.x, lane.y, lane.z, 15
    p = enter(sim, rc, lane, "Db001")
    rc(f"fill {x - r} {y - 1} {z - r} {x + r} {y - 1} {z + r} minecraft:oak_planks")
    for a, b, c, d in ((-r, -r, r, -r), (-r, r, r, r), (-r, -r, -r, r), (r, -r, r, r)):
        rc(f"fill {x + a} {y} {z + b} {x + c} {y + 4} {z + d} minecraft:white_wool")

    def fires() -> int:
        m = re.search(r"(\d+)", rc(f"fill {x - r - 1} {y - 1} {z - r - 1} {x + r + 1} {y + 6} {z + r + 1} minecraft:air replace minecraft:fire"))
        return int(m[1]) if m else 0
    rc(f"summon minecraft:small_fireball {x + 5} {y + 2} {z + 5} {{Motion:[0.0,-0.5,0.0]}}")
    time.sleep(2)
    sim.check("control: a vanilla fireball lights the planks", fires() > 0)
    for npc in ("corvus", "zahir"):
        rc("effect give Db001 minecraft:resistance infinite 4 true")
        dress(rc, "Db001", "diamond")
        bot = call_npc(sim, rc, eyes, p, npc, lane, dist=11.0)
        if not bot:
            sim.check(npc, False, "no spawn")
            continue
        start, found, t = sim.log_mark(), 0, time.time()
        p.brain = Human(eyes, bot, Sim_uuid(rc, bot), 0.6, random.Random(1), 0)
        p.brain.go = False          # stands and is shot at
        rc(f"humanai stance {bot} hostile Db001")
        while time.time() - t < 75:
            time.sleep(1.5)
            found += fires()
            if eyes.pos.get(bot) and sim.dist(eyes.pos[bot], p.pos) < 7:
                rc(f"tp {bot} {x + .5 + 11} {y} {z + .5}")
        shots = len(sim.log_lines(f"PVP_SKILL {bot} FIRE_CHARGE", start))
        sim.check(f"{npc}: fire charges light nothing", shots >= 2 and not found, {"charges": shots, "fires": found})
        p.brain = None
        rc(f"humanai detach {bot}")
        rc(f"player {bot} kill")
        time.sleep(4)
