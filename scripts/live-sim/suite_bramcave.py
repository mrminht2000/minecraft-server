"""Bram levels a hill with a cave right under it: he must not work from the cave floor, and he comes out when he falls in."""

import time

from suite_bram import job
from suite_bramdig import level
from worklib import G, beside, calm, chest, fill, ground, look_at_chest, merchants, put, stand, talk

PAY = (10, G, 4)


def cave(sim, z0, deep):
    """Solid ground, a hall under the hill, a ramp down to it from the side he comes from, an open hole on his way."""
    floor = G - deep  # feet level in the cave
    fill(sim, 12, floor - 3, z0 - 12, 66, G - 1, z0 + 22, "stone")
    fill(sim, 34, floor, z0 - 4, 60, floor + 4, z0 + 14, "air")
    for i in range(deep):  # stairs down to the hall
        x = 33 - deep + i
        fill(sim, x, G - 1 - i, z0 + 3, x, G + 2 - i, z0 + 5, "air")
    fill(sim, 33, floor, z0 + 3, 34, floor + 3, z0 + 5, "air")
    fill(sim, 36, floor + 5, z0 + 3, 38, G - 1, z0 + 6, "air")  # the hole, straight into the hall
    fill(sim, 43, G, z0, 52, G + 2, z0 + 9, "dirt")


def works(sim, p, cid, z0, deep, *, dropped=False):
    cave(sim, z0, deep)
    sim.rcon(f"fill 41 {G} {z0 + 8} 41 {G} {z0 + 8} air")
    quote = level(sim, p, cid, (42, G - 1, z0 - 1), (53, G - 1, z0 + 10), (41, G, z0 + 8))
    stand(sim, p, 47.5, G, z0 + 16.5)
    if dropped:
        time.sleep(3)
        sim.rcon(f"tp Bram 37.5 {G - deep + 1} {z0 + 4.5}")
    t, below, visits, down, track = sim.game_sec(), 0.0, 0, False, []
    last = t
    while sim.game_sec() - t < 240:
        at, now = sim.pos("Bram"), sim.game_sec()
        if at:
            if at[1] < G - 4:
                below += now - last
                visits += not down
            down = at[1] < G - 4
            track.append([round(now - t), *(round(v) for v in at)])
        last = now
        if "IDLE" in job(sim).upper():
            break
        time.sleep(0.4)
    sec = round(sim.game_sec() - t)
    dirt = chest(sim, 41, G, z0 + 8)["dirt"]
    sim.check(f"{cid}-done", dirt == 300, {"dirt": dirt, "sec": sec, "said": quote, "in the cave": round(below), "times down": visits, "track": track[::12][:40]})
    sim.check(f"{cid}-stays-out", visits <= (1 if dropped else 0), {"times down": visits, "seconds": round(below)})
    sim.rcon("humanai builder cancel Bram")


def run(sim):
    calm(sim)
    ground(sim, -20, -20, 90, 190, 28)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    beside(sim, p, "Cedric")
    talk(sim, p, "ask", "@cedric ai có thể xây nhà giúp tôi?", "Bram")
    talk(sim, p, "hire", "@cedric yes", "Bram|way")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "10, 64, 4")
    put(sim, PAY, ("emerald", 64), ("emerald_block", 32))
    for i, deep in enumerate((12, 22)):
        works(sim, p, f"cave-below-{deep}", 90 * i, deep)
        works(sim, p, f"fell-in-{deep}", 90 * i + 45, deep, dropped=True)
