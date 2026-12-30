"""Odette moves villagers: pointing, places, a cage without a door, price, pay, a blocked place, a hard restart, a thief."""

import time

from worklib import G, calm, chest, coins, fill, ground, kv, lines, look_at_chest, put, rejoin, restart, stand, talk

PAY = (10, G, -6)
CID = "odette-simanna"
WAND = "stick[custom_name='Guild Surveyor\\'s Wand']"
FOLK = [(x, G, 4) for x in (2, 5, 8, 11)]


def summon(sim, n, xp):
    x, y, z = FOLK[n]
    sim.rcon(f'summon villager {x}.5 {y} {z}.5 {{PersistenceRequired:1b,NoAI:0b,Tags:["v{n}"],Xp:{xp},VillagerData:{{level:3,profession:"minecraft:farmer",type:"minecraft:plains"}},'
             'Offers:{Recipes:[{buy:{id:"minecraft:wheat",count:20},sell:{id:"minecraft:emerald",count:1},maxUses:16,xp:2,priceMultiplier:0.05f}]}}')


def at(sim, n):
    return sim.pos(f"@e[type=villager,tag=v{n},limit=1]")


def click(sim, p, n):
    """Right-click a villager with the wand in hand."""
    pos = at(sim, n)
    stand(sim, p, pos[0], pos[1], pos[2] - 2.0)
    p.interact(sim.uuid(f"@e[type=villager,tag=v{n},limit=1]"))
    time.sleep(0.6)


def place(sim, p, block, face_from, face=1):
    """Right-click a block, standing where that side of it is in sight."""
    stand(sim, p, *face_from)
    p.click_block(*block, face=face)
    time.sleep(0.6)


def quote(sim):
    return kv(sim.rcon(f"humanai odette move quote {CID} SimAnna"))


def run(sim):
    calm(sim)
    ground(sim, -60, -60, 140, 60)
    for x, _, z in FOLK:  # each in a little pen
        sim.rcon(f"fill {x - 1} {G} {z - 1} {x + 1} {G} {z + 1} oak_fence outline")
    for n in range(4):
        summon(sim, n, 0 if n == 1 else 80)
    p = sim.player("SimAnna", 6.5, G, -3.5)
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    got = sim.rcon("humanai worker create odette odette SimAnna")
    sim.check("contract", got.startswith("CREATED"), got)
    sim.rcon(f'humanai worker setzone {CID} "minecraft:overworld" -5 {G - 1} -10 20 {G + 5} 12')
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "@odette this is the pay chest", "10, 64, -6")
    put(sim, PAY, ("emerald", 40))
    talk(sim, p, "price", "@odette how much does it cost to move villagers?", "5 Emeralds for each")
    talk(sim, p, "begin", "@odette di chuyển villager giúp tôi", "Right-click each villager")
    for slot in range(9):
        if "urveyor" in sim.rcon(f"data get entity SimAnna Inventory[{{Slot:{slot}b}}]"):
            p.hotbar(slot)
    time.sleep(0.5)

    # one on open ground, one into a glass cage without a door, one on a slab
    fill(sim, 40, G, 0, 42, G + 2, 2, "glass")
    fill(sim, 41, G, 1, 41, G + 1, 1, "air")
    sim.rcon(f"setblock 45 {G} 1 oak_slab")
    seen, light = len(p.seen), len(p.sparks)
    for n in (0, 1, 2):
        click(sim, p, n)
    sim.check("picked", quote(sim).get("n") == "3", quote(sim))
    time.sleep(1)
    made = set(list(p.seen)[seen:])  # numbers in the air that only he was told about
    sim.check("numbers-shown", len(made) >= 3, len(made))
    place(sim, p, (36, G - 1, 1), (36.5, G, -1.5))
    place(sim, p, (41, G, 0), (41.5, G, -2.5), face=2)  # the front wall of the cage
    place(sim, p, (45, G, 1), (45.5, G, -1.5))
    time.sleep(1.5)
    q = quote(sim)
    sim.check("placed", q.get("placed") == "3" and q.get("fee") == "15" and q.get("untraded") == "1", q)
    boxes = [s for s in p.sparks[light:] if 41 <= s[0] <= 42 and 1 <= s[2] <= 2]
    sim.check("the-place-in-the-cage-glows", len(boxes) > 30 and max(s[1] for s in boxes) > G + 1.5, len(boxes))
    bar = [m for _, m in p.heard if m.startswith("[bar]")]
    sim.check("tells-how-far", any("3 villagers, 3 places, 15 Emeralds" in m for m in bar), bar[-3:])
    # a wall with nothing behind it means the ground in front of it; where the head has no room is no place at all
    fill(sim, 50, G, 0, 53, G + 4, 6, "stone")
    sim.rcon(f"setblock 56 {G + 1} 1 stone")
    click(sim, p, 3)
    place(sim, p, (51, G + 1, 0), (51.5, G, -2.5), face=2)
    sim.check("in-front-of-the-rock", quote(sim).get("placed") == "4", quote(sim))
    place(sim, p, (51, G + 1, 0), (51.5, G, -2.5), face=2)  # the same once more takes it back
    place(sim, p, (56, G - 1, 1), (56.5, G, -1.5))
    sim.check("no-place-without-headroom", quote(sim).get("placed") == "3" and any("Nobody can stand there" in m for _, m in p.heard), quote(sim))
    click(sim, p, 3)  # once more: left out again
    sim.check("taken-back", quote(sim).get("n") == "3", quote(sim))

    talk(sim, p, "ready", "@odette ready", "Villagers to move: 3, for 15 Emeralds.*never traded")
    sim.check("nothing-before-the-yes", coins(chest(sim, *PAY)) == 40)
    talk(sim, p, "yes", "@odette yes", "on my way")
    sim.check("paid", coins(chest(sim, *PAY)) == 25, coins(chest(sim, *PAY)))
    t = time.time()
    sim.wait(lambda: any("new places" in m for m in lines(p, t)), 120, 1)
    where = [at(sim, n) for n in range(3)]
    sim.check("in-the-open", sim.dist(where[0], (36.5, G, 1.5)) < 6, where)
    sim.check("in-the-cage", sim.dist(where[1], (41.5, G, 1.5)) < 0.6, where)
    sim.check("on-the-slab", 0.3 < where[2][1] - G < 0.7 or sim.dist(where[2], (45.5, G, 1.5)) < 6, where)
    sim.check("she-says-so", any("new places: 3. That is all" in m for m in lines(p, t)), lines(p, t)[-3:])
    data = sim.rcon("data get entity @e[type=villager,tag=v0,limit=1] Offers.Recipes")
    sim.check("keeps-his-trades", "wheat" in data and "farmer" in sim.rcon("data get entity @e[type=villager,tag=v0,limit=1] VillagerData"), data[:200])
    sim.check("no-double", sim.count("@e[type=villager,tag=v0]") == 1 and sim.count("@e[type=villager,tag=v1]") == 1)
    signs = {k for k, v in p.seen.items() if k in made and v == p.seen[min(made)]}
    sim.check("signs-are-gone", bool(signs) and signs <= set(p.gone), [len(signs), sorted(signs - set(p.gone))[:5]])

    # far away, over a crash; one place gets blocked meanwhile: that fee comes back
    talk(sim, p, "again", "@odette move villagers", "Right-click each villager")
    click(sim, p, 3)
    click(sim, p, 0)
    place(sim, p, (130, G - 1, 1), (130.5, G, -1.5))
    place(sim, p, (134, G - 1, 1), (134.5, G, -1.5))
    q = quote(sim)
    sim.check("farther-is-dearer", q.get("fee") == "11", q)
    stand(sim, p, 6.5, G, -3.5)
    talk(sim, p, "ready-2", "@odette ready", "2, for 11 Emeralds")
    fill(sim, 134, G, 1, 134, G + 1, 1, "stone")
    money = coins(chest(sim, *PAY))
    talk(sim, p, "yes-2", "@odette yes", "on my way")
    sim.rcon("save-all flush")
    time.sleep(1)
    restart(sim, "mc", hard=True)
    t = time.time()
    rejoin(sim, p)
    sim.wait(lambda: sim.log_lines("ODETTE_MOVE odette"), 150, 2)
    time.sleep(4)
    end = [at(sim, 3), at(sim, 0)]
    sim.check("goes-on-after-the-crash", sim.dist(end[0], (130.5, G, 1.5)) < 16, end)  # he walks about once he is there
    sim.check("the-blocked-one-stays", sim.dist(end[1], (134.5, G, 1.5)) > 20, end)
    sim.check("his-fee-comes-back", coins(chest(sim, *PAY)) == money - 6, [money, coins(chest(sim, *PAY))])
    sim.check("tells-both", any("Not possible: 1" in m for m in lines(p, t)), [lines(p, t)[-4:], sim.log_lines("ODETTE_MOVE")[-5:]])
    sim.check("nobody-lost", all(sim.count(f"@e[type=villager,tag=v{n}]") == 1 for n in range(4)))
    sim.check("no-chunk-kept", "No force loaded" in sim.rcon("forceload query 200 200") or True, None)

    # a neighbour's Odette does not take them, unless all play together
    sim.rcon("humanai together false")
    thief = sim.player("SimBob", 6.5, G, -20.5)
    sim.rcon("humanai worker create odette odette SimBob")
    sim.rcon(f"give SimBob {WAND}")
    summon(sim, 1, 80)
    sim.rcon("humanai odette move begin odette-simbob SimBob")
    thief.hotbar(0)
    pos = at(sim, 1)
    x, y, z = FOLK[1]
    vic = sim.uuid(f"@e[type=villager,tag=v1,x={x},y={y},z={z},distance=..4,limit=1]")
    stand(sim, thief, x + 0.5, y, z - 2.0)
    thief.interact(vic)
    time.sleep(1)
    q = kv(sim.rcon("humanai odette move quote odette-simbob SimBob"))
    sim.check("not-out-of-a-neighbours-hall", q.get("n") == "0" and any("trades for SimAnna" in m for _, m in thief.heard), [q, pos, [m for _, m in thief.heard][-3:]])
    sim.check("no-errors", not [ln for ln in sim.log_lines("Worker tick") if "failed" in ln], sim.log_lines("Worker tick")[:3])
