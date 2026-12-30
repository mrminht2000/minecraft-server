"""Mira: labels by chat, sorting, item frame, output per hour, a full store, forget, conservation with a hard kill."""

import time
from collections import Counter

from worklib import (G, bag, calm, chest, coins, contract, corners, dropped, fill, ground, hire, lines, look_at_chest, merchants,
                     put, rejoin, restart, stand, talk)

PAY, DROP = (0, G, 40), (3, G, 40)
STORE = {"wood": (0, G, 52), "stone": (4, G, 52), "ores": (8, G, 52), "food": (12, G, 52), "misc": (16, G, 52)}
FRAME = (20, G, 52)
GOODS = [("oak_log", 320), ("spruce_planks", 192), ("cobblestone", 384), ("granite", 128), ("raw_iron", 96), ("coal", 192),
         ("bread", 64), ("carrot", 128), ("feather", 64), ("string", 48), ("diamond", 5)]


def held(sim):
    total = Counter()
    for c in (PAY, DROP, FRAME, *STORE.values()):
        total += chest(sim, *c)
    total += bag(sim, "Mira") + dropped(sim)
    return total


def goods(c):
    return {k: v for k, v in sorted(c.items()) if k not in ("emerald", "emerald_block", "bundle", "lantern", "stick")}


def idle(sim, limit=240):
    with sim.fast(4):
        return sim.wait(lambda: "phase=IDLE" in sim.rcon("humanai mira status mira-simanna") and not chest(sim, *DROP), limit, 1)


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 60, 80)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, DROP, FRAME, *STORE.values()):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    sim.rcon(f'summon item_frame {FRAME[0]} {FRAME[1]} {FRAME[2] + 1} {{Facing:3b,Item:{{id:"minecraft:diamond",count:1}}}}')
    hire(sim, p, "mira", "barnaby", "mira")
    corners(sim, p, (-2, G - 1, 38), (24, G + 2, 56)) if sim.rcon(f"setblock 24 {G + 2} 56 stone") else None
    talk(sim, p, "start", "@mira start", "chest")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "0, 64, 40")
    look_at_chest(sim, p, DROP)
    talk(sim, p, "drop", "@mira this one", "3, 64, 40")
    talk(sim, p, "no-label-status", "@mira status", "Put Emeralds")
    for i, (label, c) in enumerate(STORE.items()):
        look_at_chest(sim, p, c)
        talk(sim, p, f"label-{label}", f"@mira {'rương này để ' + {'wood': 'gỗ', 'stone': 'đá'}[label] if i < 2 else 'this chest is for ' + label}", "now holds")
    put(sim, PAY, ("emerald", 8))
    put(sim, DROP, *GOODS)
    before, n = held(sim), sum(-(-c // 64) for _, c in GOODS)
    t = time.time()
    talk(sim, p, "status-working", "@mira status")
    sim.wait(lambda: sum(chest(sim, *DROP).values()) < sum(x for _, x in GOODS), 60, 0.5)
    first = time.time() - t
    g = sim.game_sec()
    ok = idle(sim)
    took = first + sim.game_sec() - g
    c = contract(sim, "mira-simanna")
    after = held(sim)
    sim.check("sorted", bool(ok), {"first_move_sec": round(first, 1), "all_sec": round(took), "stacks": n, "per_hour": round(n * 3600 / took), "contract": c})
    sim.check("conserved", goods(before) == goods(after), [goods(before), goods(after)])
    sim.check("wages", coins(before) - coins(after) == int(c.get("wages", -1)) + int(c.get("credit", 0)), [coins(before), coins(after), c.get("wages"), c.get("credit")])
    sim.check("right-chests", chest(sim, *STORE["wood"])["oak_log"] == 320 and chest(sim, *STORE["stone"])["cobblestone"] == 384
              and chest(sim, *FRAME)["diamond"] == 5 and chest(sim, *STORE["food"])["bread"] == 64 and chest(sim, *STORE["misc"])["feather"] == 64,
              {k: dict(chest(sim, *v)) for k, v in {**STORE, "frame": FRAME}.items()})
    talk(sim, p, "status-done", "@mira status", rf"{n} stacks|stacks sorted")
    talk(sim, p, "chat", "@mira do you like your work?")
    talk(sim, p, "who-is-tomas", "@mira what can Tomas do?")
    talk(sim, p, "price", "@mira giá bao nhiêu?", "54")
    talk(sim, p, "propose", "@mira propose a layout", "purpose|sort it so")
    talk(sim, p, "list", "@mira list my chests", "1 . Pay")

    # Walk through the store while she works, and take things out of her chests
    put(sim, DROP, *GOODS[:6])
    before = held(sim) + bag(sim, "SimAnna")
    for i in range(12):
        stand(sim, p, 2.5 + i, G, 46.5)
        if i == 5:
            sim.rcon(f"item replace block {STORE['wood'][0]} {G} {STORE['wood'][2]} container.0 with air")
    idle(sim)
    after = held(sim) + bag(sim, "SimAnna")
    diff = {k: before[k] - after[k] for k in set(before) | set(after) if before[k] != after[k] and k not in ("emerald", "bundle", "lantern")}
    sim.check("player-takes-a-stack", set(diff) <= {"oak_log", "spruce_planks"} and sum(diff.values()) <= 64, diff)

    # No room
    for s in range(27):
        sim.rcon(f"item replace block {STORE['food'][0]} {G} {STORE['food'][2]} container.{s} with cooked_beef 64")
        sim.rcon(f"item replace block {STORE['misc'][0]} {G} {STORE['misc'][2]} container.{s} with feather 64")
    put(sim, DROP, ("bread", 64))
    t = time.time()
    with sim.fast(4):
        time.sleep(14)
    sim.check("no-room-told", None, lines(p, t))
    talk(sim, p, "no-room-status", "@mira status", "room|fits")
    sim.rcon(f"data remove block {STORE['food'][0]} {G} {STORE['food'][2]} Items")
    sim.check("goes-on-with-room", bool(idle(sim, 120)), dict(chest(sim, *STORE["food"])))

    # Pay chest empty in the middle
    sim.rcon(f"data remove block {PAY[0]} {PAY[1]} {PAY[2]} Items")
    sim.rcon(f"data remove block {STORE['stone'][0]} {G} {STORE['stone'][2]} Items")
    put(sim, DROP, ("cobblestone", 1700))
    t = time.time()
    with sim.fast(4):
        time.sleep(18)
    sim.check("empty-pay", None, [lines(p, t), contract(sim, "mira-simanna"), dict(chest(sim, *DROP)), dict(chest(sim, *STORE["stone"])), sim.rcon("humanai mira status mira-simanna")])
    talk(sim, p, "empty-pay-status", "@mira status")

    # SIGKILL in the middle of the work
    put(sim, PAY, ("emerald", 20))
    idle(sim, 200)
    sim.rcon(f"data remove block {STORE['stone'][0]} {G} {STORE['stone'][2]} Items")
    put(sim, DROP, ("cobblestone", 1700))
    sim.rcon("save-all flush")
    before = held(sim)
    before["cobblestone"] = 1700
    sim.rcon("tick rate 6")
    credit = int(contract(sim, "mira-simanna").get("credit", 0))
    ok = sim.wait(lambda: " escrow=0 " not in sim.rcon("humanai mira status mira-simanna") + " ", 60, 0.1)
    sim.check("killed-in-the-middle", bool(ok), [dict(chest(sim, *DROP)), dict(chest(sim, *STORE["stone"])), sim.rcon("humanai mira status mira-simanna")])
    restart(sim, "mc", hard=True)
    rejoin(sim, p)
    time.sleep(10)
    idle(sim, 200)
    after = held(sim)
    c = contract(sim, "mira-simanna")
    sim.check("sigkill-conserved", before["cobblestone"] == after["cobblestone"], [before["cobblestone"], after["cobblestone"], c])
    sim.check("sigkill-money", None, [coins(before), credit, coins(after), c.get("credit"), c.get("wages")])
    talk(sim, p, "end", "@mira end the contract", "End our contract")
    talk(sim, p, "end-yes", "@mira yes", "over")
    sim.check("end-money", None, coins(held(sim) + bag(sim, "SimAnna")))
    sim.check("mspt", None, sim.mspt())
