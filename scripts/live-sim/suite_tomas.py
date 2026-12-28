"""Tomas: several crops, replanting, trampling, bone meal, a second field, animals, output per hour, no seeds, full chest."""

import time

from worklib import (G, bag, calm, chest, coins, contract, corners, dropped, ground, hire, kv, lines, look_at_chest, merchants,
                     put, stand, talk)

PAY, OUT, SUP = (-22, G, 38), (-20, G, 38), (-18, G, 38)
F1, F2, PEN = ((-22, 42), (2, 58)), ((10, 42), (18, 50)), ((24, 42), (34, 52))
KINDS = {"wheat": 7, "carrots": 7, "potatoes": 7, "beetroots": 3}


def cells(sim, block):
    """How many of these blocks stand in the rows of this crop in the first field."""
    (x1, z1), (x2, _) = F1
    a = z1 + list(KINDS).index(block) * 4
    return sum(sim.is_block(x, G, z, block) for x in range(x1, x2 + 1) for z in range(a, a + 3))


def soil(sim):
    (x1, z1), (x2, z2) = F1
    return sum(sim.is_block(x, G - 1, z, "farmland") for x in range(x1, x2 + 1) for z in range(z1, z2 + 1))


def ripen(sim):
    (x1, z1), (x2, z2) = F1
    for i, (crop, age) in enumerate(KINDS.items()):
        a = z1 + i * 4
        for x_from, x_to in ((x1, x1 + 11), (x1 + 13, x2)):
            sim.rcon(f"fill {x_from} {G} {a} {x_to} {G} {a + 2} {crop}[age={age}]")


def run(sim):
    calm(sim)
    ground(sim, -60, -40, 60, 80)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, OUT, SUP):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    sim.rcon(f"fill {F1[0][0] - 2} {G - 2} {F1[0][1] - 2} {F1[1][0] + 2} {G - 2} {F1[1][1] + 2} stone")
    (x1, z1), (x2, z2) = F1
    sim.rcon(f"fill {x1} {G - 1} {z1} {x2} {G - 1} {z2} farmland[moisture=7]")
    sim.rcon(f"fill {x1 + 12} {G - 1} {z1} {x1 + 12} {G - 1} {z2} water")
    sim.rcon(f"fill {F2[0][0]} {G - 1} {F2[0][1]} {F2[1][0]} {G - 1} {F2[1][1]} farmland[moisture=7]")
    sim.rcon(f"setblock 14 {G - 1} 46 water")
    sim.rcon(f"fill {PEN[0][0]} {G} {PEN[0][1]} {PEN[1][0]} {G} {PEN[1][1]} oak_fence outline")
    sim.rcon(f"fill {PEN[0][0] + 1} {G} {PEN[0][1] + 1} {PEN[1][0] - 1} {G} {PEN[1][1] - 1} air")
    sim.rcon("gamerule random_tick_speed 0")  # the crops are ripened by hand, and dry soil far from the water stays soil
    ripen(sim)
    sim.check("start-field", None, {"soil": soil(sim), **{k: cells(sim, k) for k in KINDS}})
    hire(sim, p, "tomas", "freya", "tomas")
    corners(sim, p, (x1, G - 1, z1), (x2, G - 1, z2))
    talk(sim, p, "start", "@tomas start", "chest")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "@tomas this one", "-22, 64, 38")
    look_at_chest(sim, p, OUT)
    talk(sim, p, "out", "@tomas this one", "-20, 64, 38")
    look_at_chest(sim, p, SUP)
    talk(sim, p, "supply", "@tomas this is the supply chest", "-18, 64, 38")
    put(sim, PAY, ("emerald", 30))
    money0 = coins(chest(sim, *PAY))
    t = time.time()
    first = sim.wait(lambda: int(contract(sim, "tomas-simanna").get("units", 0)) > 0, 60, 0.5)
    sim.check("first-crop-sec", bool(first), round(time.time() - t, 1))
    talk(sim, p, "status-busy", "@tomas status", r"\d+ crops harvested")
    # five minutes of full work: the field is ripened again as soon as he is nearly through
    g, u0 = sim.game_sec(), int(contract(sim, "tomas-simanna").get("units", 0))
    with sim.fast(4):
        while sim.game_sec() - g < 300:
            st = kv(sim.rcon("humanai tomas status tomas-simanna"))
            if int(st.get("mature", 0) or 0) < 20:
                ripen(sim)
            time.sleep(1)
    c = contract(sim, "tomas-simanna")
    done = int(c.get("units", 0)) - u0
    sim.check("output", done > 0, {"crops_in_5_min": done, "per_hour": done * 12, "wages": c.get("wages"), "st": st, "pos": sim.pos("Tomas")})
    sim.check("money", money0 == coins(chest(sim, *PAY)) + int(c["wages"]) + int(c["credit"]), [money0, coins(chest(sim, *PAY)), c.get("wages"), c.get("credit")])
    out = chest(sim, *OUT)
    sim.check("harvest", {"wheat", "carrot", "potato", "beetroot"} <= set(out), dict(out))
    sim.rcon(f"data remove block {OUT[0]} {G} {OUT[2]} Items")  # full by now
    with sim.fast(4):
        sim.wait(lambda: int(kv(sim.rcon("humanai tomas status tomas-simanna")).get("mature", 1) or 0) == 0, 60, 1)
        time.sleep(4)
    left = {k: cells(sim, k) for k in KINDS}
    bare = [(x, z) for x in range(x1, x2 + 1) for i in range(4) for z in range(z1 + i * 4, z1 + i * 4 + 3)
            if x != x1 + 12 and not sim.is_block(x, G - 1, z, "farmland")]
    sim.check("soil-not-trampled", len(bare) <= 3, {"under crops": bare, "all": soil(sim)})
    sim.rcon(f"data remove block {OUT[0]} {G} {OUT[2]} Items")
    ripen(sim)
    g, u = sim.game_sec(), int(contract(sim, "tomas-simanna")["units"])
    with sim.fast(4):
        sim.wait(lambda: int(contract(sim, "tomas-simanna")["units"]) >= u + 250, 200, 0.5)
    sim.check("one-harvest", int(contract(sim, "tomas-simanna")["units"]) >= u + 250, {"crops": 288, "sec_from_ripe": round(sim.game_sec() - g, 1)})
    sim.rcon(f"data remove block {OUT[0]} {G} {OUT[2]} Items")
    put(sim, OUT, ("wheat", 128))
    sim.check("replanted", sum(left.values()) >= 24 * 12, left)
    talk(sim, p, "status-idle", "@tomas còn bao nhiêu cây chín?")
    talk(sim, p, "smalltalk", "@tomas do you like rain?")

    # Bone meal, second field, animals
    put(sim, SUP, ("bone_meal", 64), ("wheat_seeds", 64))
    talk(sim, p, "bonemeal", "@tomas dùng bone meal đi", "bone meal")
    corners(sim, p, (F2[0][0], G - 1, F2[0][1]), (F2[1][0], G - 1, F2[1][1]))
    talk(sim, p, "second-field", "@tomas add this field", "this field too")
    t = time.time()
    sim.wait(lambda: chest(sim, *SUP)["wheat_seeds"] < 64, 90, 1)
    time.sleep(45)
    sim.check("sows-bare-field", chest(sim, *SUP)["wheat_seeds"] < 64, [round(time.time() - t), dict(chest(sim, *SUP)), sim.rcon("humanai tomas status tomas-simanna")])
    sim.check("uses-bonemeal", chest(sim, *SUP)["bone_meal"] < 64, dict(chest(sim, *SUP)))
    for i in range(4):
        sim.rcon(f"summon cow {PEN[0][0] + 3 + i} {G} {PEN[0][1] + 4}")
    corners(sim, p, (PEN[0][0], G - 1, PEN[0][1]), (PEN[1][0], G - 1, PEN[1][1]))
    talk(sim, p, "pen", "@tomas this is the pen", "pen now")
    talk(sim, p, "feed", "@tomas feed the animals", "Say 'yes'")
    talk(sim, p, "feed-yes", "@tomas yes", "feed the animals")
    talk(sim, p, "cap", "@tomas cap the pen at 6", "6 animals")
    t = time.time()
    sim.wait(lambda: sim.count("@e[type=cow]") > 4, 150, 2)
    time.sleep(20)
    sim.check("calves", 4 < sim.count("@e[type=cow]") <= 6, [sim.count("@e[type=cow]"), round(time.time() - t), sim.rcon("humanai tomas status tomas-simanna")])
    stand(sim, p, 14.5, G, 48.5)
    talk(sim, p, "drop-field", "@tomas bỏ ruộng này", "no longer work|let go")

    # Walks around his field gate, night, rain, monsters: does he keep on?
    sim.rcon("time set 14000")
    sim.rcon("weather rain")
    ripen(sim)
    u = int(contract(sim, "tomas-simanna")["units"])
    with sim.fast(4):
        time.sleep(18)
    sim.check("works-at-night-in-rain", int(contract(sim, "tomas-simanna")["units"]) > u, contract(sim, "tomas-simanna"))
    sim.rcon(f"summon zombie {x1 + 5} {G} {z1 + 3} {{PersistenceRequired:1b}}")
    time.sleep(20)
    sim.check("zombie-by-the-field", None, [sim.count("@e[type=zombie]"), sim.pos("Tomas"), sim.num("Tomas", "Health"), soil(sim)])
    sim.rcon("time set 2000")
    sim.rcon("weather clear")

    sim.rcon("kill @e[type=zombie]")
    sim.rcon("kill @e[type=item]")
    # Full chest
    for s in range(27):
        sim.rcon(f"item replace block {OUT[0]} {G} {OUT[2]} container.{s} with dirt 64")
    ripen(sim)
    t = time.time()
    with sim.fast(4):
        time.sleep(20)
    sim.check("full-chest-told", any("full" in m for m in lines(p, t)), lines(p, t))
    talk(sim, p, "full-chest-status", "@tomas status", "full")
    sim.check("nothing-on-the-ground", not dropped(sim), dict(dropped(sim)))
    sim.rcon(f"data remove block {OUT[0]} {G} {OUT[2]} Items")
    u = int(contract(sim, "tomas-simanna")["units"])
    sim.wait(lambda: int(contract(sim, "tomas-simanna")["units"]) > u, 90, 1)
    sim.check("goes-on-by-himself", int(contract(sim, "tomas-simanna")["units"]) > u, contract(sim, "tomas-simanna"))
    talk(sim, p, "fire", "@tomas nghỉ việc", "End our contract")
    talk(sim, p, "fire-yes", "@tomas vâng", "over")
    sim.check("end", None, [dict(bag(sim, "SimAnna")), dict(chest(sim, *PAY)), dict(chest(sim, *OUT)), sim.mspt()])
