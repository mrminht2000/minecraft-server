"""A fallen companion: ten real minutes of rest by the director's clock, so this one cannot run faster. Run it on demand."""

import time

from worklib import G, bag, beside, calm, coins, ground, lines, merchants, restart, talk


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 40, 40, 2)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    sim.rcon("give SimAnna emerald 64")
    beside(sim, p, "Thorne")
    talk(sim, p, "hire", "@thorne hire Sera", "Sera")
    sim.wait(lambda: sim.pos("Sera"), 15)
    talk(sim, p, "extend", "@sera extend 1 hour", "prepaid")
    sim.rcon("tp SimAnna 0.5 64 1.5")
    t = time.time()
    sim.rcon("damage Sera 1000")
    time.sleep(6)
    sim.check("fell", "Sera" not in sim.rcon("list") and any("ten minutes" in m for m in lines(p, t)), [lines(p, t), sim.rcon("list")])
    talk(sim, p, "resting", "@sera status", "mends|rests|rejoin")
    beside(sim, p, "Thorne")
    talk(sim, p, "other-while-resting", "@thorne hire Finn", r"\w")
    restart(sim, "ai-director")
    talk(sim, p, "resting-after-restart", "@sera status", "mends|rests|rejoin", wait=40)
    ok = sim.wait(lambda: "Sera" in sim.rcon("list"), 640, 3)
    sim.check("returns", bool(ok), {"sec": round(time.time() - t), "said": lines(p, t)[-3:]})
    time.sleep(5)
    talk(sim, p, "status-returned", "@sera status", "Level")
    have = coins(bag(sim, "SimAnna"))
    talk(sim, p, "dismiss", "@sera dismiss", r"\w", wait=20)
    time.sleep(4)
    sim.check("refund", coins(bag(sim, "SimAnna")) - have == 48, coins(bag(sim, "SimAnna")) - have)
