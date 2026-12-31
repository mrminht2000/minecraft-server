"""NPCs keep out of ground their employer may not touch himself. Spawn protection stands in for a claim: Bram refuses it and
pauses at its border, Dorin stops there, Tomas leaves that half of the field, and all three work elsewhere."""

import time

from suite_bram import job, wait_done
from suite_opfree import hired
from worklib import G, calm, contract, fill, ground, hire, kv, look_at_chest, merchants, put, stand, talk

SPAWN = (0, G, 120)  # with a radius of 16: x -16..16, z 104..136 belongs to the operators
FAR = (0, G, -400)
PAY, OUT, STORE = (40, G, 100), (42, G, 100), (30, G, 104)


def protect(sim, at):
    sim.rcon(f"setworldspawn {at[0]} {at[1]} {at[2]}")


def marks(sim, p, a, b, which="floor"):
    """The wand does not click in protected ground, so he stands on both corners. "floor" is the block under his feet; on
    farmland he sinks into the block himself, that is "pos"."""
    for n, (x, z) in ((1, a), (2, b)):
        stand(sim, p, x + 0.5, G, z + 0.5)
        sim.rcon(f"humanai builder marker {p.name} {which}{n}")
    return kv(sim.rcon(f"humanai worker sel {p.name}"))


def dirt(sim, x1, z1, x2, z2):
    return sum(sim.is_block(x, G, z, "dirt") for x in range(x1, x2 + 1) for z in range(z1, z2 + 1))


def bram(sim, p):
    hired(sim, p, "anna")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "bram-pay", "this one", "40, 64, 100")
    fill(sim, 1, G, 121, 3, G, 123, "dirt")
    marks(sim, p, (0, 120), (4, 124))
    talk(sim, p, "bram-refuses", "@bram flatten", "You may not build at")
    sim.check("bram-nothing-touched", dirt(sim, 1, 121, 3, 123) == 9 and "WORKING" not in job(sim), job(sim))
    # beside it he works; the border moves over him in the middle of the job
    fill(sim, 31, G, 110, 38, G, 117, "dirt")
    marks(sim, p, (30, 109), (39, 118))
    talk(sim, p, "bram-elsewhere", "@bram flatten", "Emeralds")
    talk(sim, p, "bram-yes", "@bram yes", r"\d+E")
    sim.wait(lambda: 0 < dirt(sim, 31, 110, 38, 117) < 56, 90, 0.5)
    protect(sim, (34, G, 113))
    paused = sim.wait(lambda: "PAUSED:no_permit" in job(sim), 20, 0.5)
    left = dirt(sim, 31, 110, 38, 117)
    time.sleep(5)
    sim.check("bram-pauses-at-the-border", bool(paused) and left > 0 and dirt(sim, 31, 110, 38, 117) == left, [job(sim), left])
    talk(sim, p, "bram-says-why", "@bram status", "You may not build at")
    lines = len(sim.log_lines("BUILDER_PAUSED"))
    time.sleep(10)
    sim.check("bram-does-not-loop", len(sim.log_lines("BUILDER_PAUSED")) == lines, lines)
    protect(sim, SPAWN)
    talk(sim, p, "bram-resume", "@bram resume")
    sec, seen = wait_done(sim, 200)
    sim.check("bram-finishes", dirt(sim, 31, 110, 38, 117) == 0, {"sec": sec, "track": seen[-3:]})


def dorin(sim, p):
    fill(sim, 5, G - 1, 126, 29, G + 5, 134, "stone")
    hire(sim, p, "dorin", "orin", "dorin")
    for chest, cid, text in ((PAY, "dorin-pay", "this one"), (OUT, "dorin-out", "@dorin this one")):
        look_at_chest(sim, p, chest)
        talk(sim, p, cid, text, f"{chest[0]}, 64, 100")
    stand(sim, p, 30.5, G, 130.5)
    talk(sim, p, "dorin-plan", "@dorin dig a tunnel west 20 blocks", "tunnel west 20")
    talk(sim, p, "dorin-yes", "@dorin yes", "digging")
    cid = "dorin-simanna"
    with sim.fast(4):
        stopped = sim.wait(lambda: contract(sim, cid).get("paused") == "true", 120, 0.5)
    c = contract(sim, cid)
    sim.check("dorin-stops-at-the-border", bool(stopped) and c.get("reason") == "obstacle:no_permit", c)
    sim.check("dorin-dug-up-to-it", sim.is_block(19, G, 130, "air") and all(sim.is_block(x, G + h, 130, "stone") for x in range(8, 17) for h in (0, 1, 2)), sim.pos("Dorin"))
    sim.check("dorin-says-why", any("you may not dig there yourself" in m for _, m in p.heard), [m for _, m in p.heard][-4:])
    fill(sim, 44, G - 1, 126, 64, G + 5, 134, "stone")
    stand(sim, p, 43.5, G, 130.5)
    talk(sim, p, "dorin-elsewhere", "@dorin new tunnel, dig east 12 blocks", "tunnel east 12")
    talk(sim, p, "dorin-elsewhere-yes", "@dorin yes", "digging")
    with sim.fast(4):
        done = sim.wait(lambda: sim.is_block(52, G, 130, "air"), 120, 0.5)
    sim.check("dorin-digs-elsewhere", bool(done), contract(sim, cid))


def tomas(sim, p):
    sim.rcon("gamerule random_tick_speed 0")
    sim.rcon(f"fill 10 {G - 1} 108 24 {G - 1} 112 farmland[moisture=7]")
    sim.rcon(f"fill 10 {G} 108 24 {G} 112 wheat[age=7]")
    hire(sim, p, "tomas", "freya", "tomas")
    sel = marks(sim, p, (10, 108), (24, 112), "pos")
    talk(sim, p, "tomas-start", "@tomas start", "chest")
    for chest, cid in ((PAY, "tomas-pay"), (OUT, "tomas-out")):
        look_at_chest(sim, p, chest)
        talk(sim, p, cid, "@tomas this one", f"{chest[0]}, 64, 100")

    def ripe(x1, x2):
        return sum("passed" in sim.rcon(f"execute if block {x} {G} {z} wheat[age=7]") for x in range(x1, x2 + 1) for z in range(108, 113))
    with sim.fast(4):
        done = sim.wait(lambda: ripe(17, 24) == 0, 120, 1)
    time.sleep(5)
    sim.check("tomas-reaps-his-half", bool(done), {"sel": sel, "ripe": ripe(17, 24), **contract(sim, "tomas-simanna")})
    sim.check("tomas-leaves-the-other", ripe(10, 16) == 35, ripe(10, 16))
    told = [m for _, m in p.heard if "you may not touch that yourself" in m]
    sim.check("tomas-says-why-once", len(told) == 1, told)


def run(sim):
    calm(sim)
    protect(sim, FAR)
    ground(sim, -40, -40, 80, 150, 4)
    merchants(sim)
    sim.rcon("op SimOp")  # without an operator there is no spawn protection
    p = sim.player("SimAnna", 0.5, G, 1.5)
    for c in (PAY, OUT, STORE):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    put(sim, PAY, ("emerald", 192))
    put(sim, OUT, ("cobblestone", 64))
    protect(sim, SPAWN)
    for part in (bram, dorin, tomas):
        sim.case(part, p)
