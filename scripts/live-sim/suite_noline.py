"""Kaelen stood ten blocks away and saw nobody (TE104). The flat world has a village beside that lane: what does he do behind a wall?"""

import json
import random
import re
import time

from duel import FLOOR, Lane, Sim_uuid, enter, prepare, rcon
from fighter import STYLES, Eyes, LogTail, dress

Y = FLOOR
KINDS = ("#minecraft:logs", "#minecraft:planks", "#minecraft:stairs", "#minecraft:slabs", "#minecraft:fences", "#minecraft:doors", "#minecraft:beds",
         "#minecraft:leaves", "minecraft:cobblestone", "minecraft:hay_block", "minecraft:water", "minecraft:bell", "minecraft:white_terracotta",
         "#minecraft:flowers", "minecraft:short_grass", "minecraft:glass_pane")


def filled(text: str) -> int:
    m = re.search(r"filled (\d+)", text)
    return int(m[1]) if m else 0


def ride(rc, bot):
    return "[" in rc(f"execute as {bot} on vehicle run data get entity @s Pos")


def walls(sim, rc, eyes, log):
    """He is on his horse, ten blocks from a player who stands still, with something in between."""
    shapes = {
        "nothing": lambda x, z: None,
        "wall_9": lambda x, z: rc(f"fill {x + 5} {Y} {z - 4} {x + 5} {Y + 4} {z + 4} minecraft:cobblestone"),
        "wall_25": lambda x, z: rc(f"fill {x + 5} {Y} {z - 12} {x + 5} {Y + 4} {z + 12} minecraft:cobblestone"),
        "house": lambda x, z: rc(f"fill {x + 3} {Y} {z - 4} {x + 9} {Y + 5} {z + 4} minecraft:oak_planks"),
        "yard": lambda x, z: (rc(f"fill {x - 4} {Y} {z - 4} {x + 4} {Y + 3} {z + 4} minecraft:cobblestone hollow"), rc(f"fill {x - 3} {Y + 3} {z - 3} {x + 3} {Y + 3} {z + 3} minecraft:air"),
                              rc(f"fill {x - 3} {Y} {z - 3} {x + 3} {Y + 2} {z + 3} minecraft:air"), rc(f"fill {x - 4} {Y} {z} {x - 4} {Y + 1} {z} minecraft:air")),
    }
    for i, (name, build) in enumerate(list(shapes.items()) + [(k, v) for k, v in shapes.items() if k in ("house", "yard", "wall_9")]):
        lane, me = Lane(i + 2, "overworld"), f"Nl{i}"
        p = enter(sim, rc, lane, me)
        dress(rc, me, "netherite")
        rc(f"attribute {me} minecraft:max_health base set 1000")
        rc(f"effect give {me} minecraft:instant_health 1 9 true")
        p.say("!npc spawn_roaming kaelen")
        t = time.time()
        if not sim.wait(lambda: eyes.seen.get("Kaelen", 0) > t + 0.3, 60):
            sim.check(f"wall:{name}", False, "no spawn")
            continue
        time.sleep(3)
        n = eyes.pos["Kaelen"]
        x, z = round(n[0]) - 11, round(n[2])
        build(x, z)
        rc(f"tp {me} {x + .5} {Y} {z + .5}")
        t0, mount = time.time(), ride(rc, "Kaelen")
        rc(f"humanai stance Kaelen hostile {me}")
        hurt = sim.wait(lambda: p.health < 999 and p.health != 20, 45)
        k = eyes.pos.get("Kaelen")
        sim.check(f"wall:{name}#{i}", bool(hurt), {"mount": mount, "reached_after": round(time.time() - t0, 1), "at": k and [round(k[0] - x, 1), round(k[1] - Y, 1), round(k[2] - z, 1)],
                                               "sees": [s[-60:] for s in log.since(t0, "SEES_THROUGH")], "mount_now": ride(rc, "Kaelen"),
                                               "off_the_horse": len(log.since(t0, "DISMOUNTED Kaelen")), "draw": len(log.since(t0, "MATCH_DRAW"))})
        rc("humanai detach Kaelen")
        rc("player Kaelen kill")
        p.leave()
        time.sleep(5)


def village(sim, rc, eyes, log, until):
    """Ordinary fights between the houses, where the player's own client knows no houses."""
    out = (sim.out / "village.jsonl").open("w", encoding="utf-8")
    for k in range(1, 30):
        if time.time() > until:
            return
        me, lane = f"Nv{k:02d}", Lane(0, "overworld")
        lane.x, lane.z = -832, 112
        p = enter(sim, rc, lane, me)
        gaps = dress(rc, me, "diamond")
        rc(f"effect give {me} minecraft:instant_health 1 5 true")
        t = time.time()
        p.say("!npc spawn_roaming kaelen")
        if not sim.wait(lambda: eyes.seen.get("Kaelen", 0) > t + 0.3, 60):
            sim.check(f"village:{me}", None, "no spawn")
            p.leave()
            continue
        time.sleep(3)
        p.floor = None
        for _ in range(40):         # between the houses, and near enough to be seen by him
            rc(f"spreadplayers -832 112 3 35 false {me}")
            time.sleep(0.3)
            n = eyes.pos["Kaelen"]
            if p.pos[1] < Y + 1.5 and abs(n[0] - p.pos[0]) + abs(n[2] - p.pos[2]) < 38:
                break
        p.floor = Y
        rc(f"humanai stance Kaelen hostile {me}")
        t0, trace, end = time.time(), [], "timeout"
        p.brain = STYLES["melee"](eyes, "Kaelen", Sim_uuid(rc, "Kaelen"), 0.6, random.Random(k), gaps)
        while time.time() - t0 < 200:
            time.sleep(0.25)
            b = eyes.pos.get("Kaelen")
            if b:       # the server puts the player back when he runs into a wall, so his own place is the true one
                trace.append([round(time.time() - t0, 1), *(round(v, 1) for v in (*p.pos, *b))])
            if p.deaths or log.since(t0, "KILLED Kaelen") or log.since(t0, "DISENGAGE_NEUTRAL Kaelen"):
                end = "npc_wins" if p.deaths else "player_wins" if log.since(t0, "KILLED Kaelen") else "left"
                break
        time.sleep(0.5)
        rep = [json.loads("{" + ln.split("{", 1)[1]) for ln in log.since(t0, '"bot":"Kaelen"') if "MATCH_" in ln]
        row = {"player": me, "end": end, "secs": round(time.time() - t0, 1), "states": rep[-1].get("states") if rep else None, "mount": ride(rc, "Kaelen"),
               "sees": [s[-40:] for s in log.since(t0, "SEES_THROUGH")], "off_the_horse": len(log.since(t0, "DISMOUNTED Kaelen"))}
        sim.check(f"village:{me}", None, row)
        out.write(json.dumps({**row, "trace": trace[::2]}) + "\n")
        out.flush()
        p.brain = None
        rc("humanai detach Kaelen")
        rc("player Kaelen kill")
        p.leave()
        time.sleep(4)


def scan(sim, rc):
    """What stands on the ground, and where; at the very end, it clears the place."""
    x0, z0 = -896, 0
    rc(f"forceload add {x0} {z0} {x0 + 239} {z0 + 191}")
    time.sleep(15)
    found = {}
    for x in range(x0, x0 + 240, 48):
        for z in range(z0, z0 + 192, 48):
            area = f"{x} {Y} {z} {x + 47} {Y + 11} {z + 47}"
            here = {kind.split(":")[-1]: n for kind in KINDS if (n := filled(rc(f"fill {area} minecraft:air replace {kind}")))}
            here["other"] = filled(rc(f"fill {area} minecraft:air"))
            if any(here.values()):
                found[f"{x},{z}"] = here
    sim.check("flat ground is empty", not found, found)


def run(sim):
    start = time.time()
    prepare(sim)
    rc, eyes, log = rcon(), Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    sim.case(lambda s, *a: walls(s, *a), rc, eyes, log)
    sim.case(lambda s, *a: village(s, *a), rc, eyes, log, start + 800)
    sim.case(lambda s, *a: scan(s, *a), rc)
