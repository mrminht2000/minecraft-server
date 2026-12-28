"""Bram digs with the right tool at its real speed, in one walk for three layers, and leaves no scaffold behind."""

import re
import time

from suite_bram import wait_done
from worklib import G, beside, calm, chest, corners, fill, ground, look_at_chest, merchants, put, rejoin, restart, stand, talk

PAY = (10, G, 4)
SCAFFOLD_ITEM = '@e[type=item,nbt={Item:{id:"minecraft:scaffolding"}}]'


def scaffolds(sim, x1, z1, x2, z2) -> bool:
    """True when a scaffold stood there (it is gone afterwards)."""
    return "Success" in sim.rcon(f"fill {x1} {G} {z1} {x2} {G + 12} {z2} air replace scaffolding")


def level(sim, p, cid, a, b, barrel):
    """Marks, price, yes; returns the seconds it took and the minutes he said."""
    sim.rcon(f"setblock {barrel[0]} {barrel[1]} {barrel[2]} barrel")
    corners(sim, p, a, b)
    got = " ".join(talk(sim, p, f"{cid}-quote", "@bram san phẳng khu này", "Levelling"))
    said = re.search(r"about (\S+) (min|hours)", got)
    talk(sim, p, f"{cid}-yes", "@bram yes", "Agreed")
    return said and said[0]


def run(sim):
    calm(sim)
    ground(sim, -20, -20, 90, 60, 5)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    beside(sim, p, "Cedric")
    talk(sim, p, "ask", "@cedric ai có thể xây nhà giúp tôi?", "Bram")
    talk(sim, p, "hire", "@cedric yes", "Bram|way")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "10, 64, 4")
    put(sim, PAY, ("emerald", 64), ("emerald_block", 32))

    # Two thin towers 14 apart: he has to climb for both
    for x in (30, 44):
        fill(sim, x, G, 10, x, G + 7, 10, "dirt")
    mark = sim.log_mark()
    quote = level(sim, p, "towers", (28, G - 1, 8), (46, G - 1, 12), (27, G, 10))
    stand(sim, p, 37.5, G, 4.5)
    first, t = None, time.time()
    while time.time() - t < 120 and first is None:
        at = sim.pos("Bram")
        if at and at[0] > 38 and sim.is_block(30, G + 6, 10, "air"):
            first = scaffolds(sim, 26, 6, 34, 14)
        time.sleep(0.3)
    sec, seen = wait_done(sim, 180)
    sim.check("towers-gone", all(sim.is_block(x, G + h, 10, "air") for x in (30, 44) for h in (0, 5, 7)), {"sec": sec, "quote": quote, "track": seen[-3:]})
    climbed = len(sim.log_lines("BUILDER_SCAFFOLD", mark))
    sim.check("scaffold-taken-along", first is False and climbed > 0, {"left at the first tower": first, "steps climbed": climbed})
    sim.check("no-scaffold-left", not scaffolds(sim, 24, 4, 50, 16) and "passed" not in sim.rcon(f"execute if entity {SCAFFOLD_ITEM}"), "")
    sim.check("dirt-once", chest(sim, 27, G, 10)["dirt"] == 16, dict(chest(sim, 27, G, 10)))

    # A hill of dirt on stone with a tree
    fill(sim, 52, G, 22, 71, G + 1, 41, "stone")
    fill(sim, 54, G + 2, 24, 69, G + 3, 39, "dirt")
    fill(sim, 60, G + 4, 30, 60, G + 5, 30, "oak_log")
    quote = level(sim, p, "hill", (51, G - 1, 21), (72, G - 1, 42), (50, G, 30))
    held, t = set(), time.time()
    while time.time() - t < 900 and "IDLE" not in sim.rcon("humanai builder status Bram"):
        m = re.search(r'id: "minecraft:(\w+)"', sim.rcon("data get entity Bram SelectedItem"))
        held.add(m and m[1])
        time.sleep(0.5)
    sec = round(time.time() - t)
    left = [c for c in ((52, G, 22), (71, G + 1, 41), (60, G + 3, 30), (60, G + 5, 30), (62, G + 1, 33)) if not sim.is_block(*c, "air")]
    got = chest(sim, 50, G, 30)
    sim.check("hill-gone", not left, {"left": left, "sec": sec, "quote": quote, "chest": dict(got)})
    sim.check("each-block-once", (got["cobblestone"], got["dirt"], got["oak_log"]) == (800, 512, 2), dict(got))
    sim.check("right-tools", {"iron_pickaxe", "iron_shovel"} <= held, sorted(map(str, held)))
    sim.check("in-the-time-he-said", quote is not None and sec < 60 * float(re.search(r"[\d.]+", quote)[0]) * 1.4 + 30, {"sec": sec, "quote": quote})

    # Both the realm and the director restart: the corners, the price he named and the job under way are not forgotten
    fill(sim, 20, G, 44, 29, G + 2, 51, "dirt")
    sim.rcon(f"setblock 18 {G} 47 barrel")
    marks = corners(sim, p, (19, G - 1, 43), (30, G - 1, 52))
    talk(sim, p, "before-restart", "@bram san phẳng khu này", "Levelling 12 by 9 by 10")
    sim.rcon("save-all flush")
    restart(sim, "ai-director")
    restart(sim, "mc")
    rejoin(sim, p)
    time.sleep(15)
    sim.check("corners-kept", marks.get("pos1", "?") in sim.rcon("humanai worker sel SimAnna"), [marks, sim.rcon("humanai worker sel SimAnna")])
    talk(sim, p, "yes-after-restart", "@bram yes", "Agreed", wait=40)
    time.sleep(6)
    sim.rcon("save-all flush")
    restart(sim, "mc")
    rejoin(sim, p)
    sec, seen = wait_done(sim, 240)
    sim.check("goes-on-unasked", chest(sim, 18, G, 47)["dirt"] == 240, {"sec": sec, "track": seen[:3] + seen[-3:], "chest": dict(chest(sim, 18, G, 47))})
