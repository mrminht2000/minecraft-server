"""Mira carries goods over natural land to four chests about 300 blocks from her store, while nobody else is there."""

import time

from worklib import G, bag, calm, chest, contract, corners, dropped, ground, hire, look_at_chest, merchants, put, stand, talk

PAY, DROP = (0, G, 40), (3, G, 40)
LEN = 300
GOODS = {"wood": ("oak_log", 128), "stone": ("cobblestone", 192), "ores": ("raw_iron", 64), "food": ("bread", 64)}
DIRS = {"wood": (1, 0), "stone": (-1, 0), "ores": (0, 1), "food": (0, -1)}


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 40, 60)
    for x in range(-40, 41, 27):
        for y in range(G, G + 60, 10):
            sim.rcon(f"fill {x} {y} -40 {min(40, x + 26)} {y + 9} 60 air")
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    r = sim.rcon
    for c in (PAY, DROP):
        r(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    r("summon marker 0 100 0 {Tags:[\"probe\"]}")
    spots = {}
    for what, (dx, dz) in DIRS.items():
        x, z = dx * LEN, dz * LEN
        r(f"forceload add {x - 8} {z - 8} {x + 8} {z + 8}")
        sim.wait(lambda: "passed" in r(f"execute if loaded {x} 70 {z}"), 60, 0.5)
        r(f"execute positioned {x} 0 {z} positioned over motion_blocking_no_leaves run tp @e[tag=probe,limit=1] ~ ~ ~")
        y = int(sim.pos("@e[tag=probe,limit=1]")[1])
        r(f"fill {x - 2} {y - 1} {z - 2} {x + 2} {y - 1} {z + 4} stone")
        r(f"fill {x - 2} {y} {z - 2} {x + 2} {y + 3} {z + 4} air")
        r(f"setblock {x} {y} {z} chest[facing=south]")
        spots[what] = (x, y, z)
    sim.check("spots", None, spots)
    hire(sim, p, "mira", "barnaby", "mira")
    corners(sim, p, (-2, G - 1, 38), (8, G - 1, 46))
    talk(sim, p, "start", "@mira start", "chest")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "@mira this one", "0, 64, 40")
    look_at_chest(sim, p, DROP)
    talk(sim, p, "drop", "@mira this one", "3, 64, 40")
    for what, at in spots.items():
        got = r(f"humanai mira labelpos mira-simanna {at[0]} {at[1]} {at[2]} {what}")
        sim.check(f"label-{what}", got.startswith("LABELED"), got)
    r("forceload remove all")
    put(sim, PAY, ("emerald", 8))
    put(sim, DROP, *GOODS.values())
    stand(sim, p, 0.5, G, 30.5)
    mark, g, trail, done = sim.log_mark(), sim.game_sec(), [], {}

    def there(what):
        x, y, z = spots[what]
        if "passed" not in r(f"execute if loaded {x} {y} {z}"):
            return False
        return chest(sim, *spots[what])[GOODS[what][0]] >= GOODS[what][1]

    with sim.fast(4):
        end = time.time() + 420
        while time.time() < end and len(done) < 4:
            at = sim.pos("Mira")
            trail.append(at and [round(v) for v in at])
            for what in spots:
                if what not in done and there(what):
                    done[what] = round(sim.game_sec() - g)
            time.sleep(2)
    sim.check("all-four-served", len(done) == 4, {"game_sec": done, "trail": trail[::5], "contract": contract(sim, "mira-simanna")})
    left = sum((chest(sim, *DROP) + bag(sim, "Mira") + dropped(sim))[i] for i, _ in GOODS.values())
    sim.check("nothing-left-behind", len(done) < 4 or left == 0, left)
    sim.check("walked-in-one-go", not sim.log_lines("WORKER_IDLE_LOGOUT mira", mark), sim.log_lines("WORKER_", mark)[-8:])
