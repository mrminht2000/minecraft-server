"""Bram digs a room right under a building with a ladder shaft at its corner: he stays down there and does not climb up again and again."""

import re

from suite_bram import job
from suite_bramdig import level
from worklib import G, beside, calm, chest, fill, ground, look_at_chest, merchants, put, stand, talk

PAY = (10, G, 4)


def hall(sim, x1, z1, x2, z2, deep):
    """Plank floor in the ground, walls, a roof, and outside the far corner a shaft with a ladder."""
    fill(sim, x1, G - 1, z1, x2, G - 1, z2, "oak_planks")
    fill(sim, x1, G, z1, x2, G + 4, z2, "oak_planks")
    fill(sim, x1 + 1, G, z1 + 1, x2 - 1, G + 3, z2 - 1, "air")
    fill(sim, x1, G, z1 + 4, x1, G + 1, z1 + 4, "air")  # door
    fill(sim, x2 + 1, G - deep, z2 + 1, x2 + 1, G - 1, z2 + 1, "ladder[facing=west]")


def dig(sim, p, cid, x1, z1, x2, z2, deep, crust):
    hall(sim, x1, z1, x2, z2, deep)
    store = [(x2 - dx, G, z2 - dz) for dx in (1, 2) for dz in (1, 2)]  # in the hall, within 12 blocks of the lowest corner
    for at in store[1:]:
        sim.rcon(f"setblock {at[0]} {at[1]} {at[2]} barrel")
    top, blocks = G - 1 - crust, (x2 - x1 + 2) * (z2 - z1 + 2) * (deep - crust)
    quote = level(sim, p, cid, (x2 + 1, G - deep - 1, z2 + 1), (x1, top, z1), store[0])
    stand(sim, p, x1 - 4.5, G, z1 + 4.5)
    mark, t = sim.log_mark(), sim.game_sec()
    up, visits, was_down, track, last = 0.0, 0, False, [], t
    with sim.fast(4):
        while sim.game_sec() - t < 1500:
            at, now = sim.pos("Bram"), sim.game_sec()
            if at:
                high = at[1] > G - 1.5
                visits += high and was_down
                up += now - last if high else 0
                was_down = not high
                track.append([round(now - t), *(round(v, 1) for v in at)])
            last = now
            if "IDLE" in (state := job(sim).upper()) or "PAUSED" in state:
                break
            sim.wait(lambda: False, 0.4, 0.4)
    sec = round(sim.game_sec() - t)
    stone = sum(chest(sim, *c)["cobblestone"] for c in store)
    left = sum(not sim.is_block(x, y, z, "air") for x in (x1, (x1 + x2) // 2, x2) for y in (top, G - deep) for z in (z1, z2))
    jumps = len(sim.log_lines("BUILDER_PERCH", mark)) + len(sim.log_lines("BUILDER_NAV_BLINK", mark))
    sim.check(f"{cid}-done", "IDLE" in job(sim).upper() and left == 0, {"blocks": blocks, "cobble": stone, "sec": sec, "quote": quote, "left": left, "job": job(sim)[:200]})
    sim.check(f"{cid}-stays-down", visits <= 2, {"times up": visits, "sec up": round(up), "teleports": jumps, "track": track[::max(1, len(track) // 60)]})
    sim.check(f"{cid}-few-teleports", jumps <= 6, [m[-90:] for m in sim.log_lines("BUILDER_PERCH", mark)[:25]])
    sim.check(f"{cid}-hall-stands", all(sim.is_block(x, G - 1, z, "oak_planks") for x in (x1, x2) for z in (z1, z2)), None)
    said = re.search(r"([\d.]+) min", quote or "")
    sim.check(f"{cid}-in-time", said is not None and sec < 60 * float(said[1]) * 1.5 + 60, [sec, quote])
    sim.rcon("humanai builder cancel Bram")


def run(sim):
    calm(sim)
    ground(sim, -20, -20, 90, 110, 28)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    sim.rcon("effect give SimAnna minecraft:resistance infinite 4 true")  # he marks corners standing inside the rock
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    beside(sim, p, "Cedric")
    talk(sim, p, "ask", "@cedric ai có thể xây nhà giúp tôi?", "Bram")
    talk(sim, p, "hire", "@cedric yes", "Bram|way")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "10, 64, 4")
    put(sim, PAY, ("emerald", 64), ("emerald_block", 64))
    dig(sim, p, "under-the-floor", 40, 40, 51, 49, 10, 1)
    dig(sim, p, "with-a-crust", 40, 70, 51, 79, 9, 2)
    dig(sim, p, "far-below", 60, 40, 77, 49, 11, 6)
