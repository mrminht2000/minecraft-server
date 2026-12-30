"""Several chests for one worker: the next one when the first is full, a chest for seeds, letting one go, a hard restart, the glow."""

import time

from worklib import (G, calm, chest, contract, corners, ground, hire, look_at_chest, merchants, put, rejoin, restart, stand, talk)

PAY, OUT, OUT2, SEEDS = (-22, G, 38), (-19, G, 38), (-16, G, 38), (-13, G, 38)
X1, Z1, X2, Z2 = -22, 42, -6, 52
CID = "tomas-simanna"


def ripen(sim):
    for z in range(Z1, Z2 + 1):
        crop = ("wheat[age=7]", "potatoes[age=7]")[z % 2]
        for a, b in ((X1, X1 + 7), (X1 + 9, X2)):
            sim.rcon(f"fill {a} {G} {z} {b} {G} {z} {crop}")


def units(sim):
    return int(contract(sim, CID).get("units", 0))


def reap(sim, n, limit=90):
    """Ripe fields until so many more crops are in."""
    u, end = units(sim), time.time() + limit
    with sim.fast(4):
        while units(sim) < u + n and time.time() < end:
            ripen(sim)
            time.sleep(4)
    time.sleep(6)
    return units(sim) - u


def glow(p, since, *chests):
    """How many of these chests have at least 30 points of light on their edges."""
    seen = p.sparks[since:]
    return sum(30 <= sum(all(-0.05 <= v - c <= 1.05 for v, c in zip(at, pos)) for at in seen) for pos in chests)


def is_seed(item):
    return item.endswith("_seeds") or item == "poisonous_potato"


def run(sim):
    calm(sim)
    ground(sim, -60, -40, 60, 80)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, OUT, OUT2, SEEDS):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    sim.rcon(f"fill {X1} {G - 1} {Z1} {X2} {G - 1} {Z2} farmland[moisture=7]")
    sim.rcon(f"fill {X1 + 8} {G - 1} {Z1} {X1 + 8} {G - 1} {Z2} water")
    sim.rcon("gamerule random_tick_speed 0")
    hire(sim, p, "tomas", "freya", "tomas")
    corners(sim, p, (X1, G - 1, Z1), (X2, G - 1, Z2))
    talk(sim, p, "start", "@tomas start", "chest")
    look_at_chest(sim, p, PAY)
    n = len(p.sparks)
    time.sleep(4)
    sim.check("glows-while-he-asks", glow(p, n, PAY) == 1 and not glow(p, n, OUT, OUT2, SEEDS), [len(p.sparks) - n, p.sparks[-3:]])
    n = len(p.sparks)
    talk(sim, p, "pay", "@tomas this one", "-22, 64, 38")
    time.sleep(3)
    sim.check("chosen-chest-glows", glow(p, n, PAY) == 1, [len(p.sparks) - n, p.sparks[-3:]])
    look_at_chest(sim, p, OUT)
    time.sleep(1)
    talk(sim, p, "out", "@tomas this one", "-19, 64, 38")
    put(sim, PAY, ("emerald", 60))
    reap(sim, 200)
    got = chest(sim, *OUT)
    sim.check("without-a-seed-chest-all-in-one", got["wheat"] > 0 and got["wheat_seeds"] > 0, dict(got))

    # seeds apart
    look_at_chest(sim, p, SEEDS)
    talk(sim, p, "seeds", "@tomas rương này để hạt giống và khoai tây độc", "-13, 64, 38")
    sim.rcon(f"data remove block {OUT[0]} {G} {OUT[2]} Items")
    reap(sim, 600)
    a, b = chest(sim, *OUT), chest(sim, *SEEDS)
    sim.check("seeds-apart", b["wheat_seeds"] > 0 and all(map(is_seed, b)) and a["wheat"] > 0 and not any(map(is_seed, a)), [dict(a), dict(b)])
    sim.check("poison-apart", None, b["poisonous_potato"])

    # full: he says so, and one more chest is enough to go on
    sim.rcon(f"data remove block {OUT[0]} {G} {OUT[2]} Items")
    put(sim, OUT, ("cobblestone", 27 * 64))
    t = time.time()
    ripen(sim)
    sim.wait(lambda: "produce_full" in str(contract(sim, CID)), 60, 1)
    sim.check("full", "produce_full" in str(contract(sim, CID)), contract(sim, CID))
    time.sleep(4)
    said = [m for ts, m in p.heard if ts > t]
    sim.check("says-what-to-do", any("this chest too" in m for m in said), said[-4:])
    look_at_chest(sim, p, OUT2)
    talk(sim, p, "too", "@tomas this chest too", "-16, 64, 38 too")
    reap(sim, 200)
    sim.check("goes-on-with-the-next", chest(sim, *OUT2)["wheat"] > 0, dict(chest(sim, *OUT2)))
    sim.check("first-untouched", chest(sim, *OUT) == {"cobblestone": 27 * 64}, dict(chest(sim, *OUT)))
    sim.rcon(f"item replace block {OUT[0]} {G} {OUT[2]} container.5 with air")
    before = chest(sim, *OUT2)["wheat"]
    reap(sim, 100)
    sim.check("first-again-when-it-has-room", chest(sim, *OUT)["wheat"] + chest(sim, *OUT)["potato"] > 0, [dict(chest(sim, *OUT)), before])

    # remembered over a crash
    sim.rcon("save-all flush")
    time.sleep(2)
    restart(sim, "mc", hard=True)
    rejoin(sim, p)  # his list of sparks starts anew
    time.sleep(12)
    n = len(p.sparks)
    got = " ".join(talk(sim, p, "where", "@tomas which chest do you use?", r"Pay.*Harvest, 1st.*Harvest, 2nd.*Seeds"))
    known = sim.rcon("humanai worker chests SimAnna tomas report")
    sim.check("remembers", all(f"@{c[0]},{c[1]},{c[2]}" in known for c in (PAY, OUT, OUT2, SEEDS)), [known, got])
    stand(sim, p, -17.5, G, 40.5)
    time.sleep(3)
    sim.check("all-glow", glow(p, n, PAY, OUT, OUT2, SEEDS) == 4, [glow(p, n, c) for c in (PAY, OUT, OUT2, SEEDS)])

    # letting the first one go: the next moves up
    look_at_chest(sim, p, OUT)
    talk(sim, p, "forget", "@tomas stop using this chest", r"\w")
    places = sim.rcon(f"humanai worker places {CID} SimAnna")
    sim.check("next-moves-up", "produce@-16,64,38" in places and "-19,64,38" not in places.replace("look=-19,64,38", ""), places)
    talk(sim, p, "two-hands", "@tomas status", r"\w")
