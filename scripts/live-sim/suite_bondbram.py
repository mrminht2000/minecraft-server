"""Bram and a loyal employer: price, pace, tools, refund loops, a second player, a restart. Every point is a real Emerald."""

import re
import time

from suite_bram import wait_done
from suite_bramdig import level
from worklib import G, bag, beside, calm, chest, coins, contract, corners, fill, ground, kv, lines, look_at_chest, merchants, put, rejoin, restart, stand, talk

PAY, STORE = (10, G, 4), (27, G, 10)
A, B = (28, G - 1, 8), (39, G - 1, 19)


def bond(sim, who="SimAnna"):
    return kv(sim.rcon(f"humanai worker bond bram {who}"))


def money(sim):
    return coins(chest(sim, *PAY)) + coins(bag(sim, "SimAnna")) + int(contract(sim, "bram-simanna").get("credit", 0))


def hill(sim, high=3):
    stand(sim, sim.players[0], 24.5, G, 4.5)  # not where the stone appears
    fill(sim, A[0], G, A[2], B[0], G + high - 1, B[2], "stone")
    for c in (A, B):  # room to stand on the corners while marking them
        fill(sim, c[0], G, c[2], c[0], G + high - 1, c[2], "air")


def job(sim, p, cid):
    """Levels the hill; returns (fee, seconds of world time, what he said, tools seen)."""
    hill(sim)
    m0 = money(sim)
    quote = level(sim, p, cid, A, B, STORE)
    sim.wait(lambda: re.search(r"WORKING \S+ \d\d+/", sim.rcon("humanai builder status Bram")), 60, 0.3)
    held = sim.wait(lambda: re.search(r'id: "minecraft:(\w+_pickaxe)"', sim.rcon("data get entity Bram SelectedItem")), 60, 0.3)
    sec, seen = wait_done(sim, 400)
    sim.check(f"{cid}-gone", all(sim.is_block(x, G + y, z, "air") for x in (A[0], 34, B[0]) for y in (0, 2) for z in (A[2] + 1, 14, B[2] - 1)), {"sec": sec, "track": seen[-3:]})
    return m0 - money(sim), sec, quote, held and held[1]


def run(sim):
    calm(sim)
    ground(sim, -20, -20, 90, 60, 5)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    b = sim.player("SimBinh", 2.5, G, 1.5)
    merchants(sim)
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    beside(sim, p, "Cedric")
    talk(sim, p, "ask", "@cedric who can build a house for me?", "Bram")
    talk(sim, p, "hire", "@cedric yes", "Bram|way")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "10, 64, 4")
    put(sim, PAY, ("emerald", 64), ("emerald_block", 256))
    talk(sim, p, "close-0", "@bram how close are we?", "0 Emeralds so far: we are strangers still. 32 more")

    first = job(sim, p, "stranger")
    sim.check("points-are-the-fee", int(bond(sim)["points"]) == first[0] > 0, [first, bond(sim)])

    # Pay, cancel at once, again and again: what goes back counts no more
    p0, m0 = int(bond(sim)["points"]), money(sim)
    for i in range(3):
        hill(sim, 8)
        corners(sim, p, A, B)
        talk(sim, p, f"loop-{i}-quote", "@bram flatten this", "Levelling")
        talk(sim, p, f"loop-{i}-yes", "@bram yes", "Agreed")
        sim.check(f"loop-{i}-counted", int(bond(sim)["points"]) > p0 + 20, bond(sim))
        talk(sim, p, f"loop-{i}-cancel", "@bram cancel", "unfinished")
        talk(sim, p, f"loop-{i}-cancel-yes", "@bram yes", "stands|lay the hammer")
        time.sleep(1)
        sim.check(f"loop-{i}-back", int(bond(sim)["points"]) - p0 == m0 - money(sim) < 10 * (i + 1), {"bond": bond(sim), "before": p0, "money": [m0, money(sim)]})
    fill(sim, A[0], G, A[2], B[0], G + 8, B[2], "air")

    # From his pack instead of the pay chest: the same points
    hidden = chest(sim, *PAY)
    sim.rcon(f"data remove block {PAY[0]} {PAY[1]} {PAY[2]} Items")
    credit = int(contract(sim, "bram-simanna").get("credit", 0))
    if credit:
        sim.rcon(f"humanai worker charge bram-simanna {credit}")
    sim.rcon("give SimAnna emerald 64")
    p1 = int(bond(sim)["points"])
    pack = job(sim, p, "from-the-pack")
    sim.check("pack-counts-too", int(bond(sim)["points"]) - p1 == pack[0] > 0, [pack, p1, bond(sim)])
    put(sim, PAY, *hidden.items())

    # A thousand Emeralds later
    t = time.time()
    sim.check("really-paid", "PAID" in sim.rcon("humanai worker charge bram-simanna 1024"), bond(sim))
    sim.wait(lambda: any("sworn friends" in m for m in lines(p, t)), 10)
    said = " ".join(lines(p, t))
    sim.check("told", "sworn friends now" in said and "netherite with Efficiency V" in said and "40% faster" in said, said)
    talk(sim, p, "close-4", "@bram thân thiết tới đâu rồi?", "sworn friends", ban="more and we are")
    talk(sim, p, "status-4", "@bram status", "sworn friends")
    last = job(sim, p, "sworn")
    sim.check("cheaper", last[0] < first[0], {"stranger": first, "sworn": last})
    sim.check("faster", last[1] < 0.75 * first[1], {"stranger": first[1], "sworn": last[1]})
    sim.check("tools", (first[3], last[3]) == ("iron_pickaxe", "netherite_pickaxe"), [first[3], last[3]])
    said = [re.search(r"about (\d+) min", q or "") for q in (first[2], last[2])]
    sim.check("in-the-time-he-said", all(m and sec < 60 * int(m[1]) * 1.4 + 45 for m, sec in zip(said, (first[1], last[1]))), [first, last])

    # Somebody else is a stranger to him; a restart and the end of the contract change nothing
    sim.check("second-player", bond(sim, "SimBinh")["points"] == "0", bond(sim, "SimBinh"))
    b.leave()
    points = bond(sim)["points"]
    sim.rcon("save-all flush")
    restart(sim, "mc")
    rejoin(sim, p)
    time.sleep(25)
    sim.check("after-restart", bond(sim)["points"] == points, [points, bond(sim)])
    talk(sim, p, "fire", "@bram you can go home, your work is done", r"\w", wait=30)
    sim.check("after-the-contract", bond(sim)["points"] == points and bond(sim)["level"] == "4", [bond(sim), sim.rcon("humanai worker status bram-simanna")])
