"""Caving with Dorin in a real cave of a normal world: follow, light, ore, rare finds, the way up, stop words, death, dimension."""

import re
import time

from worklib import bag, beside, calm, chest, coins, contract, dropped, kv, lines, look_at_chest, rejoin, restart, stand, talk

CID = "dorin-simanna"


def cave(sim):
    return kv(sim.rcon(f"humanai dorin cave status {CID}"))


def surface(sim, x, z):
    sim.rcon(f"forceload add {x - 40} {z - 40} {x + 40} {z + 40}")
    time.sleep(6)
    sim.rcon(f"execute positioned {x} 0 {z} positioned over motion_blocking_no_leaves run summon marker ~ ~ ~ {{Tags:[\"top\"]}}")
    m = re.search(r"\[(-?[\d.]+)d, (-?[\d.]+)d, (-?[\d.]+)d\]", sim.rcon("data get entity @e[tag=top,limit=1] Pos"))
    sim.rcon("kill @e[tag=top]")
    return int(float(m[2])) if m else 80


def find_cave(sim, x0, z0, y_from, y_to):
    """Feet cells with floor, room and darkness, deepest cave cell nearest to the wanted height."""
    for y in range(y_from, y_to, -4):
        for dx in range(-36, 37, 6):
            for dz in range(-36, 37, 6):
                x, z = x0 + dx, z0 + dz
                if "passed" not in sim.rcon(f"execute positioned {x} {y} {z} if block ~ ~ ~ #air if block ~ ~1 ~ #air if block ~2 ~ ~ #air if block ~ ~ ~2 #air"):
                    continue
                for yy in range(y, y - 10, -1):
                    if "passed" in sim.rcon(f"execute positioned {x} {yy} {z} if block ~ ~ ~ #air unless block ~ ~-1 ~ #air unless block ~ ~-1 ~ lava unless block ~ ~-1 ~ water"):
                        return x, yy, z
    return None


def air_path(sim, start, steps):
    """A walk through open cells (breadth first), as a person explores."""
    seen, queue, order = {start: None}, [start], []
    while queue and len(order) < steps:
        cur = queue.pop(0)
        order.append(cur)
        x, y, z = cur
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for dy in (0, 1, -1):
                n = (x + dx, y + dy, z + dz)
                if n in seen:
                    continue
                if "passed" in sim.rcon(f"execute positioned {n[0]} {n[1]} {n[2]} if block ~ ~ ~ #air if block ~ ~1 ~ #air unless block ~ ~-1 ~ #air unless block ~ ~-1 ~ lava unless block ~ ~-1 ~ water"):
                    seen[n] = cur
                    queue.append(n)
                    break
    far = order[-1]
    path = []
    while far:
        path.append(far)
        far = seen[far]
    return path[::-1]


def walk(sim, p, path, pace=0.28):
    far, gaps = 0.0, []
    for i, (x, y, z) in enumerate(path):
        sim.rcon(f"tp SimAnna {x + 0.5} {y} {z + 0.5}")
        time.sleep(pace)
        if i % 6 == 5:
            d = sim.dist(sim.pos("Dorin"), sim.pos("SimAnna"))
            gaps.append(round(d, 1))
            far = max(far, d)
    return far, gaps


def run(sim):
    calm(sim)
    x, z = 40, 40
    y = surface(sim, x, z)
    sim.rcon(f"fill {x - 9} {y - 1} {z - 9} {x + 9} {y - 1} {z + 9} stone")
    sim.rcon(f"fill {x - 9} {y} {z - 9} {x + 9} {y + 6} {z + 9} air")
    p = sim.player("SimAnna", x + 0.5, y, z + 1.5)
    op = sim.player("SimOp", x + 0.5, y, z + 0.5)
    time.sleep(3)
    op.say("!npc spawn_traders")
    sim.wait(lambda: "Valen" in sim.rcon("list"), 60, 1)
    time.sleep(3)
    sim.rcon(f"tp SimOp {x + 0.5} {y + 30} {z - 60}")  # with a friend beside, a bare yes is meant for him
    pay = (x + 7, y, z - 7)
    sim.rcon(f"setblock {pay[0]} {pay[1]} {pay[2]} chest[facing=south]")
    stand(sim, p, x + 0.5, y, z + 1.5)
    beside(sim, p, "Orin")
    talk(sim, p, "offer", "@orin I want to go caving, who comes with me?", "Dorin|cav")
    talk(sim, p, "hire", "@orin hire Dorin", "chest")
    look_at_chest(sim, p, pay)
    talk(sim, p, "pay", "@dorin this one", "pay from")
    talk(sim, p, "how", "@dorin how does caving work?", "6 Emeralds", ban="Lead on")
    talk(sim, p, "ask-1h", "@dorin đi hang với ta 1 tiếng", "60 minutes for 18 Emeralds")
    talk(sim, p, "ask-no", "no", "nothing changes")
    talk(sim, p, "no-money", "@dorin come caving with me", "20 minutes for 6")
    talk(sim, p, "no-money-yes", "yes", "costs 6 Emeralds, and neither")
    sim.rcon("give SimAnna emerald 7")
    talk(sim, p, "go", "@dorin come caving with me", "20 minutes for 6")
    talk(sim, p, "go-yes", "@dorin yes", "Lead on")
    sim.check("paid-6", coins(bag(sim, "SimAnna")) == 1, coins(bag(sim, "SimAnna")))

    start = find_cave(sim, x, z, 40, -40)
    sim.check("cave-found", bool(start), start)
    if not start:
        return
    path = air_path(sim, start, 420)
    sim.check("cave-path", len(path) > 12, [len(path), path[0], path[-1]])
    stand(sim, p, start[0] + 0.5, start[1], start[2] + 0.5)
    t = time.time()
    ok = sim.wait(lambda: sim.dist(sim.pos("Dorin"), sim.pos("SimAnna")) < 8, 40, 0.5)
    sim.check("comes-down", bool(ok), [round(time.time() - t, 1), sim.pos("Dorin"), sim.pos("SimAnna")])
    t = time.time()
    far, gaps = walk(sim, p, path)
    sim.check("follows", far < 24, {"max": round(far, 1), "gaps": gaps})
    time.sleep(8)
    sim.check("near-at-end", sim.dist(sim.pos("Dorin"), sim.pos("SimAnna")) < 8, [sim.pos("Dorin"), sim.pos("SimAnna")])
    b = path[-1]
    dark = [c for c in path[::2] if "passed" not in sim.rcon(
        'execute positioned %d %d %d if predicate {type:"minecraft:location_check",predicate:{light:{light:{min:1}}}}' % c)]
    sim.check("lit", len(dark) <= len(path) // 8, {"dark": dark, "of": len(path[::2]), "status": cave(sim),
              "raw": sim.rcon('execute positioned %d %d %d if predicate {type:"minecraft:location_check",predicate:{light:{light:{min:1}}}}' % b)})

    # Ore in the wall, then a rare one
    bx, by, bz = b
    for i in range(4):
        sim.rcon(f"setblock {bx + 2} {by + 1} {bz - 1 + i} coal_ore")
    sim.rcon(f"setblock {bx + 1} {by + 1} {bz} air")
    t = time.time()
    got = sim.wait(lambda: not any(sim.is_block(bx + 2, by + 1, bz - 1 + i, "coal_ore") for i in range(4)), 60, 1)
    sim.check("digs-coal-vein", bool(got), [round(time.time() - t, 1), cave(sim), sim.pos("Dorin"), lines(p, t)])
    t = time.time()
    for i in range(3):
        sim.rcon(f"setblock {bx - 2} {by + 1} {bz + i} deepslate_diamond_ore")
    sim.rcon(f"setblock {bx - 1} {by + 1} {bz} air")
    sim.wait(lambda: any("diamond" in m for m in lines(p, t)), 45, 0.5)
    time.sleep(12)
    told = [m for m in lines(p, t) if "diamond" in m]
    sim.check("rare-ore-told-once", len(told) == 1, lines(p, t))
    sim.check("rare-ore-glows", "diamond" in sim.rcon("data get entity @e[type=block_display,limit=1] block_state"),
              sim.rcon("data get entity @e[type=block_display,limit=1] block_state"))
    sim.check("rare-ore-left-alone", sim.is_block(bx - 2, by + 1, bz, "deepslate_diamond_ore"), told)
    talk(sim, p, "dig-it", "@dorin đào giúp ta", "on it")
    got = sim.wait(lambda: not any(sim.is_block(bx - 2, by + 1, bz + i, "deepslate_diamond_ore") for i in range(3)), 45, 1)
    sim.check("digs-diamonds", bool(got), [lines(p, t)[-3:], cave(sim)])
    before = bag(sim, "SimAnna")
    talk(sim, p, "give", "@dorin give me the ore", "Here,")
    time.sleep(1)
    sim.check("ore-given", (bag(sim, "SimAnna") - before)["diamond"] == 3, dict(bag(sim, "SimAnna") - before))
    talk(sim, p, "how-long", "@dorin how long left?", r"minutes left")
    talk(sim, p, "wait-here", "@dorin wait here", "wait right here")
    d0 = sim.pos("Dorin")
    walk(sim, p, path[::-1][:25])
    sim.check("waits", sim.dist(d0, sim.pos("Dorin")) < 3, [d0, sim.pos("Dorin"), sim.pos("SimAnna")])
    talk(sim, p, "follow", "@dorin đi theo ta", "behind you")
    sim.check("comes-again", bool(sim.wait(lambda: sim.dist(sim.pos("Dorin"), sim.pos("SimAnna")) < 7, 40, 0.5)), [sim.pos("Dorin"), sim.pos("SimAnna")])

    # Up: he leads, she follows him
    stand(sim, p, b[0] + 0.5, b[1], b[2] + 0.5)
    time.sleep(8)
    t = time.time()
    talk(sim, p, "up", "@dorin take me up", "Up we go")
    log = []
    while time.time() - t < 420:
        d, me = sim.pos("Dorin"), sim.pos("SimAnna")
        if log and any("Step back" in m for m in lines(p, time.time() - 1.5)) or (log and len(log) > 12 and log[-1][1] == log[-12][1]):
            stand(sim, p, b[0] + 0.5, b[1], b[2] + 0.5)  # out of his way, as he asked
            time.sleep(8)
        elif d and me and sim.dist(d, me) > 3:
            k = min(1.0, 2.6 / sim.dist(d, me))
            hop = [m + (q - m) * k for m, q in zip(me, d)] if sim.dist(d, me) < 5 else [d[0], d[1], d[2]]
            sim.rcon(f"tp SimAnna {d[0]:.2f} {d[1]:.2f} {d[2] + 0.1:.2f}" if sim.dist(d, me) >= 5 else f"tp SimAnna {hop[0]:.2f} {hop[1]:.2f} {hop[2]:.2f}")
        log.append([round(time.time() - t), d])
        if any(w in m for m in lines(p, t) for w in ("Here we are", "cannot dig on", "no way on foot")):
            break
        time.sleep(1)
    sim.check("way-up", any("Here we are" in m for m in lines(p, t)), {"sec": round(time.time() - t), "said": lines(p, t), "track": log[::12], "me": sim.pos("SimAnna")})

    # Death, then a restart of the server, then the Nether
    stand(sim, p, start[0] + 0.5, start[1], start[2] + 0.5)
    time.sleep(6)
    t = time.time()
    sim.rcon("damage SimAnna 100")
    time.sleep(4)
    stand(sim, p, x + 0.5, y, z + 3.5)
    ok = sim.wait(lambda: sim.dist(sim.pos("Dorin"), sim.pos("SimAnna")) < 10, 45, 0.5)
    sim.check("after-death", bool(ok), [round(time.time() - t, 1), sim.pos("Dorin"), sim.pos("SimAnna"), lines(p, t)])
    m0 = cave(sim)
    restart(sim, "mc")
    rejoin(sim, p)
    ok = sim.wait(lambda: sim.dist(sim.pos("Dorin"), sim.pos("SimAnna")) < 10, 60, 1)
    sim.check("after-restart", bool(ok), [m0, cave(sim), sim.pos("Dorin"), sim.pos("SimAnna")])
    sim.rcon("execute in the_nether run forceload add 0 0 15 15")
    time.sleep(6)
    sim.rcon("execute in the_nether run fill 2 60 2 14 60 14 netherrack")
    sim.rcon("execute in the_nether run fill 2 61 2 14 65 14 air")
    t = time.time()
    sim.rcon("execute in the_nether run tp SimAnna 8.5 61 8.5")
    ok = sim.wait(lambda: "nether" in sim.rcon("data get entity Dorin Dimension"), 45, 1)
    sim.check("nether-follows", bool(ok), [round(time.time() - t, 1), sim.rcon("data get entity Dorin Dimension"), cave(sim), lines(p, t)])
    time.sleep(2)
    sim.rcon(f"execute in overworld run tp SimAnna {x + 0.5} {y} {z + 3.5}")
    sim.wait(lambda: "overworld" in sim.rcon("data get entity Dorin Dimension"), 45, 1)
    talk(sim, p, "enough", "@dorin that's enough", "Enough stone")
    time.sleep(6)
    c = contract(sim, CID)
    sim.check("trip-over", c.get("cave") == "0", {"c": c, "bag": dict(bag(sim, "SimAnna")), "pay": dict(chest(sim, *pay)), "ground": dict(dropped(sim)), "mspt": sim.mspt()})
    talk(sim, p, "after", "@dorin status", r"\w")
    talk(sim, p, "end", "@dorin you're fired", "End our contract")
    talk(sim, p, "end-yes", "@dorin yes", "over")
    sim.check("end-goods", None, [dict(bag(sim, "SimAnna")), dict(chest(sim, *pay))])
