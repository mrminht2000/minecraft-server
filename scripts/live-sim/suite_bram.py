"""Bram: hire, quote, missing materials, build a cottage, pause, cancel with refund, flatten, bridge, big blueprint, hard kill."""

import re
import time

from worklib import (G, bag, beside, calm, chest, coins, contract, corners, dropped, fill, ground, lines, look_at_chest, merchants, put,
                     rejoin, restart, stand, talk)

PAY, STORE, STORE2 = (30, G, 10), (40, G, 12), (42, G, 12)
NAMES = {"oak log": "oak_log"}


def job(sim):
    return sim.rcon("humanai builder status Bram")


def wanted(read):
    """What he says is missing: "12 oak planks, 4 glass pane"."""
    out = []
    for m in read:
        if "missing" in m.lower() or "Materials" in m or re.search(r"\d+ [a-z ]+, \d+ ", m):
            for n, name in re.findall(r"(\d+) ([a-z][a-z ]+?)(?=[,.\n]|$)", m):
                if name.strip() not in ("blocks", "more kinds", "min", "blocks across"):
                    out.append((name.strip().replace(" ", "_"), int(n)))
    return out


def supply(sim, read, *chests):
    goods = wanted(read)
    half = (len(goods) + 1) // 2
    put(sim, chests[0], *goods[:half])
    put(sim, chests[-1], *goods[half:])
    return goods


def wait_done(sim, limit):
    t, g = time.time(), sim.game_sec()
    seen = []
    with sim.fast(4):
        while time.time() - t < limit:
            s = job(sim)
            if not seen or seen[-1][1] != s[:160]:
                seen.append([round(sim.game_sec() - g), s[:160]])
            if "IDLE" in s.upper() or "NO_JOB" in s.upper() or "none" in s.lower() or "DONE" in s.upper():
                break
            time.sleep(1)
    return round(sim.game_sec() - g), seen


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 140, 90, 4)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, STORE, STORE2):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    talk(sim, p, "not-hired", "@bram build me a house", "Cedric")
    beside(sim, p, "Cedric")
    talk(sim, p, "who", "@cedric ai có thể xây nhà giúp tôi?", "Bram")
    talk(sim, p, "hire", "@cedric yes", "Bram|service|way")
    time.sleep(4)
    sim.check("here", sim.dist(sim.pos("Bram"), sim.pos("SimAnna")) < 12, [sim.pos("Bram"), sim.rcon("list")])
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "30, 64, 10")
    talk(sim, p, "what-do-you-build", "@bram what can you build?", "blueprints")
    talk(sim, p, "designs", "@bram show me your blueprints", "cottage|watchtower")
    sim.check("blueprint-files", None, [sim.rcon("humanai builder list"), sim.rcon("humanai builder estimate SimAnna blueprint simple_house north")[:300],
              sim.rcon("humanai builder estimate SimAnna blueprint black_pearl_ship north")[:300]])
    stand(sim, p, 44.5, G, 14.5)
    talk(sim, p, "nice", "@bram nice house!", ban="hammer at once")
    got = talk(sim, p, "quote", "@bram build cottage", "Emeralds")
    fee = int((re.search(r"for (\d+) Emeralds", " ".join(got)) or [0, 0])[1])
    sim.check("quote-goods", None, wanted(got))
    talk(sim, p, "yes-no-money", "@bram yes", "takes 8 Emeralds", ban="hammer at once")
    put(sim, PAY, ("emerald", 64), ("emerald_block", 20))
    given = supply(sim, got, STORE, STORE2)
    got = talk(sim, p, "missing", "@bram còn thiếu gì?", "here already|enough")
    if supply(sim, got, STORE, STORE2):
        talk(sim, p, "missing-2", "@bram what is missing?", "here already")
    money = coins(chest(sim, *PAY)) + int(contract(sim, "bram-simanna").get("credit", 0))
    t = time.time()
    talk(sim, p, "start", "@bram đồng ý", "hammer|Agreed|once")
    time.sleep(15)
    talk(sim, p, "status", "@bram status", r"\d")
    talk(sim, p, "pause", "@bram dừng lại", r"\w")
    s1 = job(sim)
    time.sleep(8)
    sim.check("paused", job(sim) == s1, [s1, job(sim)])
    talk(sim, p, "resume", "@bram làm tiếp đi", r"\w")
    sec, seen = wait_done(sim, 700)
    now = coins(chest(sim, *PAY)) + int(contract(sim, "bram-simanna").get("credit", 0))
    sim.check("cottage", sec < 700, {"sec": sec, "fee": fee, "paid": money - now, "track": seen[-6:], "said": lines(p, t)[-6:]})
    sim.check("fee-is-quote", money - now == fee, [money, now, fee])
    sim.check("no-scaffolding", not re.search(r"cloned [1-9]", sim.rcon("clone 30 64 0 62 90 40 30 120 0 filtered scaffolding")), "")
    sim.check("left-goods", None, [given, dict(chest(sim, *STORE)), dict(chest(sim, *STORE2)), dict(dropped(sim))])
    got = talk(sim, p, "again", "@bram build cottage", r"\w")

    # Dorin asks, then Bram names a price: a bare yes is Bram's alone
    beside(sim, p, "Orin")
    talk(sim, p, "dorin-hire", "@orin hire Dorin", "chest")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "dorin-pay", "@dorin this one", "30, 64, 10")
    talk(sim, p, "dorin-out", "@dorin the same chest", "tunnel should begin")
    stand(sim, p, 60.5, G, -20.5)
    talk(sim, p, "dorin-asks", "@dorin dig north 20 blocks", "Say 'yes' and I dig")
    talk(sim, p, "bram-quotes", "@bram build storage_barn", "Shall I start")
    got = talk(sim, p, "bare-yes", "yes", r"\w")
    time.sleep(3)
    c = contract(sim, "dorin-simanna")
    sim.check("yes-is-for-bram", any("Bram" in m for m in got) and "plan" not in c.get("has", "") and c.get("wages") == "0", [got, c])
    talk(sim, p, "bram-cancel-any", "@bram cancel")
    talk(sim, p, "bram-cancel-yes", "@bram yes")
    talk(sim, p, "dorin-fire", "@dorin you're fired", "End our contract")
    talk(sim, p, "dorin-fire-yes", "@dorin yes", "over")

    # Cancel in the middle
    stand(sim, p, 80.5, G, 14.5)
    s3 = (78, G, 12)
    sim.rcon(f"setblock {s3[0]} {s3[1]} {s3[2]} chest")
    got = talk(sim, p, "tower", "@bram build watchtower", "Emeralds")
    fee = int((re.search(r"for (\d+) Emeralds", " ".join(got)) or [0, 0])[1])
    supply(sim, got, s3)
    got = talk(sim, p, "tower-missing", "@bram what is missing?", r"\w")
    supply(sim, got, s3)
    m0 = coins(chest(sim, *PAY)) + coins(bag(sim, "SimAnna")) + int(contract(sim, "bram-simanna").get("credit", 0))
    talk(sim, p, "tower-yes", "@bram yes", "hammer|Agreed")
    with sim.fast(4):
        time.sleep(10)
    talk(sim, p, "cancel", "@bram hủy", "unfinished")
    talk(sim, p, "cancel-yes", "@bram yes", r"stands|lay the hammer")
    time.sleep(2)
    m1 = coins(chest(sim, *PAY)) + coins(bag(sim, "SimAnna")) + int(contract(sim, "bram-simanna").get("credit", 0))
    sim.check("cancel-refund", 0 < m0 - m1 < fee, {"fee": fee, "kept": m0 - m1})

    # Flatten a hill, dirt goes into a chest
    fill(sim, 100, G, 0, 109, G + 3, 9, "dirt")
    s4 = (98, G, 4)
    sim.rcon(f"setblock {s4[0]} {s4[1]} {s4[2]} barrel")
    talk(sim, p, "wand", "@bram I lost my wand", "Wand")
    sim.rcon(f"setblock 110 {G} 10 stone")
    corners(sim, p, (99, G - 1, 0), (110, G, 10))
    talk(sim, p, "flatten-two-high", "@bram san phẳng khu này", "12 by 2 by 11.*up to 1 blocks? above")
    talk(sim, p, "flatten-two-high-no", "@bram no")
    sim.rcon(f"setblock 110 {G} 10 air")
    sim.rcon(f"fill 100 {G + 4} 1 104 {G + 4} 1 oak_planks")  # a wall on the hill
    # what grows on the hill goes with it, only the grass on the ground that stays is work of its own
    plants = [(107, G + 4, 2, "poppy"), (107, G + 4, 4, "short_grass"), (107, G + 4, 6, "snow"), (108, G + 4, 6, "dandelion"), (110, G, 10, "short_grass")]
    for x, y, z, what in plants:
        sim.rcon(f"setblock {x} {y} {z} {what}")
    sim.rcon(f"setblock 108 {G + 4} 3 rose_bush[half=lower]")
    sim.rcon(f"setblock 108 {G + 5} 3 rose_bush[half=upper]")
    corners(sim, p, (99, G - 1, 0), (110, G - 1, 10))
    talk(sim, p, "flatten", "@bram san phẳng khu này", "12 by 9 by 11.*up to 8 blocks above.*5 of the blocks in there look built")
    t = time.time()
    talk(sim, p, "flatten-yes", "@bram yes", r"17E.*\(5[012]\d blocks\)")
    sec, seen = wait_done(sim, 420)
    sim.check("flattened", all(sim.is_block(x, G + h, 5, "air") for x in (100, 104, 109) for h in (0, 3)), {"sec": sec, "track": seen[-4:], "chest": dict(chest(sim, *s4)), "said": lines(p, t)[-4:]})
    sim.check("dirt-kept", chest(sim, *s4)["dirt"] == 400, dict(chest(sim, *s4)))
    left = [what for x, y, z, what in plants if not sim.is_block(x, y, z, "air")]
    got = chest(sim, *s4)
    sim.check("plants-went-along", not left and got["poppy"] == got["dandelion"] == got["rose_bush"] == 1, {"left": left, "chest": dict(got)})

    # A bridge across a pit
    fill(sim, 60, G - 4, 40, 90, G - 1, 52, "air")
    s5 = (57, G, 44)
    sim.rcon(f"setblock {s5[0]} {s5[1]} {s5[2]} chest")
    put(sim, s5, ("oak_planks", 640), ("torch", 16))
    corners(sim, p, (58, G - 1, 46), (92, G - 1, 46))
    stand(sim, p, 57.5, G, 47.5)
    talk(sim, p, "bridge", "@bram xây cầu gỗ sồi", "blocks across")
    t = time.time()
    talk(sim, p, "bridge-yes", "@bram yes", "hammer|Agreed")
    time.sleep(25)
    sim.rcon("save-all flush")
    restart(sim, "mc", hard=True)
    rejoin(sim, p)
    time.sleep(15)
    talk(sim, p, "after-kill", "@bram status", r"\w", wait=30)
    talk(sim, p, "after-kill-resume", "@bram resume", r"\w", wait=20)
    sec, seen = wait_done(sim, 420)
    walkway = [x for x in range(60, 91) if not any(sim.is_block(x, y, 46, f) for y in (G - 1, G, G + 1, G - 2) for f in ("oak_planks", "oak_slab", "oak_slab[type=double]"))]
    sim.check("bridge", not walkway, {"holes": walkway, "sec": sec, "track": seen[-5:], "said": lines(p, t)[-5:]})
    stand(sim, p, 0.5, G, 60.5)
    m = sim.mspt()
    cost = []
    for _ in range(3):
        t = time.time()
        sim.rcon("humanai builder estimate SimAnna blueprint mega_house north")
        cost.append(round(time.time() - t, 2))
    sim.check("design-read-once", cost[1] < cost[0], {"seconds for three estimates": cost})
    t = time.time()
    talk(sim, p, "ship", "@bram build black pearl ship", "Emeralds", wait=30)
    sim.check("ship-lag", None, {"slowest": [ln[-120:] for ln in sim.log_lines("Can't keep up")][-2:], "sec": round(time.time() - t, 1)})
    talk(sim, p, "ship-no", "@bram no")
    stand(sim, p, 120.5, G, 60.5)
    got = talk(sim, p, "house", "@bram build simple house", "Emeralds", wait=30)
    s6 = (118, G, 58)
    sim.rcon(f"setblock {s6[0]} {s6[1]} {s6[2]} barrel")
    sim.rcon(f"setblock {s6[0]} {s6[1]} {s6[2] - 1} barrel")
    supply(sim, got, s6, (s6[0], s6[1], s6[2] - 1))
    talk(sim, p, "house-missing", "@bram what is missing?", r"\w")
    sim.check("ship-mspt", None, [m, sim.mspt()])
    talk(sim, p, "smalltalk", "@bram do you ever get tired?")
    talk(sim, p, "fire", "@bram I don't need you any more, you are dismissed", r"\w")
    talk(sim, p, "fire-yes", "@bram yes")
    sim.check("end", None, [sim.rcon("humanai worker status bram-simanna"), coins(chest(sim, *PAY)), coins(bag(sim, "SimAnna")), sim.rcon("list")])
