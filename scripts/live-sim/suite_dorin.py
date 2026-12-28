"""Dorin digs a tunnel through everything: ore, gravel, water, lava, a gap, a house; stairs, output per hour, kill -9."""

import time

from worklib import (G, bag, calm, chest, coins, contract, dropped, fill, ground, hire, kv, lines, look_at_chest, merchants, put,
                     rejoin, restart, stand, talk)

PAY, OUT, SUP = (84, G, 6), (86, G, 6), (88, G, 6)
X, Z = 80, 0  # the tunnel starts here and goes north (-z)
CID = "dorin-simanna"


def st(sim):
    return kv(sim.rcon(f"humanai dorin status {CID}"))


def step(sim):
    return int(st(sim).get("step", "0/0").split("/")[0])


def everything(sim):
    return chest(sim, *PAY) + chest(sim, *OUT) + chest(sim, *SUP)


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 110, 40)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for cz in range(-120, 0, 32):
        sim.rcon(f"forceload add 60 {cz} 100 {cz + 31}")
    time.sleep(2)
    fill(sim, 70, 34, -110, 90, 80, -1, "stone")
    for c in (PAY, OUT, SUP):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    sim.rcon(f"fill {X - 1} {G} -4 {X + 1} {G + 1} -4 coal_ore")
    sim.rcon(f"fill {X + 2} {G + 1} -9 {X + 3} {G + 1} -9 iron_ore")
    sim.rcon(f"fill {X - 3} {G + 3} -17 {X + 3} {G + 8} -14 gravel")
    sim.rcon(f"fill {X - 3} {G} -24 {X + 3} {G + 5} -22 water")
    sim.rcon(f"fill {X - 3} {G} -32 {X + 3} {G + 5} -30 lava")
    sim.rcon(f"fill {X - 6} {G - 8} -42 {X + 6} {G + 6} -37 air")
    sim.rcon(f"fill {X - 3} {G} -56 {X + 3} {G + 3} -52 oak_planks hollow")
    sim.rcon(f"setblock {X} {G} -54 crafting_table")

    hire(sim, p, "dorin", "orin", "dorin")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "84, 64, 6")
    look_at_chest(sim, p, OUT)
    talk(sim, p, "out", "@dorin this one", "86, 64, 6")
    look_at_chest(sim, p, SUP)
    talk(sim, p, "supply", "@dorin this is the supply chest", "88, 64, 6")
    put(sim, PAY, ("emerald", 40))
    put(sim, SUP, ("torch", 32), ("cobblestone", 128))
    stand(sim, p, X + 0.5, G, Z + 0.5)
    talk(sim, p, "how", "@dorin how do you dig a tunnel?", ban="did not work")
    talk(sim, p, "plan", "@dorin đào hầm hướng bắc 70 block", r"tunnel north 70 blocks, 2x3.*4 Emeralds")
    t0 = time.time()
    talk(sim, p, "plan-yes", "@dorin yes", "digging")
    stand(sim, p, X + 6.5, G, 8.5)
    start = everything(sim)
    sim.wait(lambda: step(sim) > 0, 60, 0.5)
    sim.check("first-block-sec", step(sim) > 0, round(time.time() - t0, 1))
    talk(sim, p, "mine-ores", "@dorin mine ores", "16 coal|1 Emerald per")
    log, last, stuck = [], (-1, time.time()), []
    g0 = g_last = sim.game_sec()
    end = time.time() + 540
    with sim.fast(4):
        while time.time() < end:
            s, c = st(sim), contract(sim, CID)
            n = int(s.get("step", "0/0").split("/")[0])
            if n != last[0]:
                last, g_last = (n, time.time()), sim.game_sec()
            elif time.time() - last[1] > 40:
                stuck.append([n, sim.pos("Dorin"), s, c.get("reason"), lines(p, last[1])])
                if c.get("paused") == "true":
                    break
                last = (n, time.time())
            log.append((round(sim.game_sec() - g0), n, s.get("phase")))
            if n >= 70:
                break
            time.sleep(1)
    c = contract(sim, CID)
    sim.check("tunnel-steps", None, log[::4])
    sim.check("tunnel-stuck", not [x for x in stuck if x[0] < 45], stuck)
    n = last[0]
    sim.check("output", n > 40, {"steps": n, "game_sec": round(g_last - g0), "blocks": c.get("units"), "blocks_per_hour": round(int(c.get("units", 0)) * 3600 / max(1.0, g_last - g0)),
                                "wages": c.get("wages"), "said": lines(p, t0)})
    sim.check("money", 40 == coins(everything(sim)) + int(c["wages"]) + int(c["credit"]), [coins(start), coins(everything(sim)), c.get("wages"), c.get("credit")])
    sim.check("goods", None, {"start": dict(start), "now": dict(everything(sim)), "ground": dict(dropped(sim))})
    wet = [z for z in range(-34, -1) if any(sim.is_block(X, G + h, z, b) for h in (0, 1, 2) for b in ("water", "lava"))]
    sim.check("no-fluid-in-tunnel", not wet, wet)
    holes = [z for z in range(-min(n, 48), 0) if not sim.is_block(X, G + 1, z, "air")]
    sim.check("tunnel-open", not holes, holes)
    floor = [z for z in range(-min(n, 48), 0) if sim.is_block(X, G - 1, z, "air")]
    sim.check("gap-bridged", not floor, floor)
    torches = [z for z in range(-n, 0) if any(sim.is_block(X + dx, G, z, "torch") for dx in (-1, 0, 1))]
    sim.check("torches", len(torches) >= 3, torches)
    talk(sim, p, "house-status", "@dorin status", "building stands" if n < 60 else "")
    sim.check("house-untouched", sim.is_block(X, G, -54, "crafting_table") and sim.is_block(X, G, -52, "oak_planks"))

    # Stairs down in fresh stone, without and with cobblestone
    talk(sim, p, "bad-depth", "@dorin new tunnel, dig stairs down to y 90", "depth")
    stand(sim, p, 74.5, G + 17, -80.5)
    talk(sim, p, "stairs", "@dorin new tunnel, đào cầu thang xuống 20 block hướng bắc", r"you stand: stairs down north 20")
    t = time.time()
    talk(sim, p, "stairs-yes", "@dorin yes", ".")
    g = sim.game_sec()
    with sim.fast(4):
        sim.wait(lambda: step(sim) >= 20 and st(sim)["step"].endswith("/20") or contract(sim, CID).get("paused") == "true", 200, 2)
    sim.check("stairs", step(sim) >= 20, {"game_sec": round(sim.game_sec() - g), "st": st(sim), "c": contract(sim, CID), "said": lines(p, t), "pos": sim.pos("Dorin")})
    stairs = sum(sim.is_block(74 + dx, G + 17 - i - 1, -82 - i, "cobblestone_stairs") for i in range(20) for dx in (-1, 0))
    sim.check("stairs-built", stairs >= 20, stairs)
    talk(sim, p, "deeper", "@dorin dig down to y 51", "stairs down")
    talk(sim, p, "deeper-no", "@dorin no", "nothing changes")

    # Kill the server in the middle of a dig
    stand(sim, p, 86.5, G, 0.5)
    talk(sim, p, "third", "@dorin new tunnel, dig north 40 blocks", "you stand: tunnel north 40")
    talk(sim, p, "third-yes", "@dorin yes", ".")
    stand(sim, p, 90.5, G, 8.5)
    time.sleep(2)
    sim.rcon("save-all flush")
    before, c0 = everything(sim), contract(sim, CID)
    sim.wait(lambda: step(sim) >= 12, 120, 0.5)
    s0 = st(sim)
    restart(sim, "mc", hard=True)
    rejoin(sim, p)
    time.sleep(5)
    s1 = st(sim)
    with sim.fast(4):
        ok = sim.wait(lambda: step(sim) >= 40, 240, 1)
    sim.check("sigkill-goes-on", bool(ok), [s0, s1, st(sim), contract(sim, CID)])
    time.sleep(5)
    after, c1 = everything(sim), contract(sim, CID)
    dug = sum(sim.is_block(86 + dx, G + h, -z, "air") for z in range(1, 41) for dx in (-1, 0) for h in (0, 1, 2))
    sim.check("sigkill-goods", None, {"open_cells": dug, "cobble": [before["cobblestone"], after["cobblestone"]], "torch": [before["torch"], after["torch"]], "escrow": c1.get("escrow"), "ground": dict(dropped(sim))})
    sim.check("sigkill-money", coins(before) + int(c0["credit"]) == coins(after) + int(c1["credit"]) + int(c1["wages"]) - int(c0["wages"]),
              [coins(before), c0.get("credit"), c0.get("wages"), coins(after), c1.get("credit"), c1.get("wages")])
    talk(sim, p, "done-status", "@dorin status", "finished")
    talk(sim, p, "end", "@dorin end the contract", "End our contract")
    talk(sim, p, "end-yes", "@dorin yes", "over")
    sim.check("end-goods", None, [dict(everything(sim)), dict(bag(sim, "SimAnna")), sim.mspt()])
