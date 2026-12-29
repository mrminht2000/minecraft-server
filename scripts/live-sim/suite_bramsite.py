"""Bram on his site: he builds into nobody, takes NPC camps down, turns grass into dirt, uses two material chests, and an
operator's free job brings him closer."""

import re
import time

from suite_bram import job, wait_done, wanted
from suite_opfree import finished, hired
from worklib import G, bag, calm, chest, coins, corners, fill, ground, look_at_chest, merchants, put, stand, talk

PAY, ONE, TWO = (30, G, 10), (40, G, 40), (44, G, 40)


def points(sim, who):
    return int((re.search(r"points=(\d+)", sim.rcon(f"humanai worker bond bram {who}")) or [0, -1])[1])


def grass(sim, x1, z1, x2, z2, block="grass_block"):
    return sum(sim.is_block(x, G - 1, z, block) for x in range(x1, x2 + 1) for z in range(z1, z2 + 1))


def health(sim, who):
    return float((re.search(r"([\d.]+)f", sim.rcon(f"data get entity {who} Health")) or [0, 0])[1])


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 140, 90, 4)
    op = merchants(sim)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    for c in (PAY, ONE, TWO):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    hired(sim, p, "anna")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "30, 64, 10")
    put(sim, PAY, ("emerald", 256))

    # two chests for the materials, half of the goods in each; both are far from the house
    look_at_chest(sim, p, ONE)
    talk(sim, p, "one", "@bram this is the material chest", "40, 64, 40")
    look_at_chest(sim, p, TWO)
    talk(sim, p, "two", "@bram dùng thêm rương này", "44, 64, 40 too")
    stand(sim, p, 64.5, G, 14.5)
    got = talk(sim, p, "quote", "@bram build cottage here", "Emeralds")
    for _ in range(4):
        goods = wanted([m for m in got if "Still missing" in m])
        if not goods:
            break
        half = (len(goods) + 1) // 2
        put(sim, ONE, *goods[:half])
        put(sim, TWO, *goods[half:])
        got = talk(sim, p, "missing", "@bram how much is still missing?", r"\w")
    sim.check("all-there", any("here already" in m for m in got), got)
    before = [sum(chest(sim, *c).values()) for c in (ONE, TWO)]

    # he starts on the very corner of the house, stays there and looks about: Bram grumbles, builds the rest and waits
    stand(sim, p, 64.5, G, 14.5)
    talk(sim, p, "yes", "@bram yes", "hammer|Agreed")
    sim.rcon("gamemode survival SimAnna")
    end, turn = time.time() + 100, 0
    with sim.fast(4):
        while time.time() < end:
            turn += 1
            p.look_at(64.5 + (-1) ** turn, G + 1, 20.5)
            time.sleep(0.7)
    track = [job(sim)]
    sim.check("waits-for-me", "WORKING" in track[0] and sim.dist(sim.pos("SimAnna"), (64.5, G, 14.5)) < 1, [track, sim.pos("SimAnna")])
    sim.check("the-rest-stands", int((re.search(r" (\d+)/", track[0]) or [0, 0])[1]) > 100, track)
    sim.check("not-walled-in", health(sim, "SimAnna") == 20 and sim.is_block(64, G, 14, "air") and sim.is_block(64, G + 1, 14, "air"), health(sim, "SimAnna"))
    said = [m for _, m in p.heard if "Bram:" in m]
    sim.check("grumbles", len(set(said)) >= 3 and not any("Asleep" in m or "Nobody home" in m for m in said), [len(said), sorted(set(said))])

    # now he is away from the keyboard: moved to safe ground, and the house gets done
    sec, seen = wait_done(sim, 120)
    at = sim.pos("SimAnna")
    sim.check("moved-aside", 1.5 < sim.dist(at, (64.5, G, 14.5)) < 15 and abs(at[1] - G) < 1.1 and health(sim, "SimAnna") == 20, [at, health(sim, "SimAnna")])
    sim.check("says-so", any("Asleep" in m or "Nobody home" in m for _, m in p.heard), [m for _, m in p.heard if "Bram:" in m][-2:])
    sim.check("done-once-i-am-gone", finished(sim, "SimAnna", "cottage"), {"sec": sec, "track": seen[-3:]})
    after = [sum(chest(sim, *c).values()) for c in (ONE, TWO)]
    sim.check("took-from-both", all(a < b for a, b in zip(after, before)), [before, after])

    # a lawn with a stall on it, and one that nobody remembers
    fill(sim, 90, G - 1, 0, 105, G - 1, 9, "grass_block")
    sim.npc("Tester", 94.5, G, 2.5)
    built = sim.rcon("humanai camp Tester merchant")
    sim.check("stall-up", "Built" in built, built)
    x, z = 101, 5  # the same stall, left over from a crash
    for dx, dy, dz, block in ((0, 0, -1, "barrel"), (1, 0, -1, "crafting_table"), (-1, 0, -1, "oak_fence"), (-1, 1, -1, "oak_fence"),
                              (2, 0, -1, "oak_fence"), (2, 1, -1, "oak_fence"), (-1, 2, -1, "spruce_planks"), (0, 2, -1, "oak_planks"),
                              (1, 2, -1, "spruce_planks"), (2, 2, -1, "oak_planks"), (-1, 2, 0, "oak_planks"), (0, 2, 0, "spruce_planks"),
                              (1, 2, 0, "oak_planks"), (2, 2, 0, "spruce_planks"), (0, 3, -1, "lantern")):
        sim.rcon(f"setblock {x + dx} {G + dy} {z + dz} {block}")
    sim.rcon(f"setblock 98 {G} 8 oak_planks")  # what a player set stays his business: dug and stored
    corners(sim, p, (90, G - 1, 0), (105, G - 1, 9))
    talk(sim, p, "flatten", "@bram flatten", "took down the camp.*|plain dirt")
    sim.check("stalls-gone", all(sim.is_block(*at, "air") for at in ((x, G, z - 1), (x, G + 2, z), (x, G + 3, z - 1)))
              and not sim.log_lines("CAMP_CLEARED 0"), sim.log_lines("CAMP_CLEARED")[-3:])
    sim.check("both-stalls", any("CAMP_CLEARED 2" in ln for ln in sim.log_lines("CAMP_CLEARED")), sim.log_lines("CAMP_CLEARED"))
    money = coins(chest(sim, *PAY))
    talk(sim, p, "flatten-yes", "@bram yes", r"\d+E")
    sim.check("price", None, money - coins(chest(sim, *PAY)))
    built = sim.rcon("humanai camp Tester merchant")
    sim.check("no-stall-on-the-site", "Skipped" in built, built)
    sec, seen = wait_done(sim, 300)
    sim.check("grass-is-dirt", grass(sim, 90, 0, 105, 9, "dirt") >= 157, {"dirt": grass(sim, 90, 0, 105, 9, "dirt"), "sec": sec, "track": seen[-3:]})
    sim.check("grass-beside-it-stays", grass(sim, 90, 11, 105, 11) == 16)
    talk(sim, p, "once-more", "@bram flatten", "already|nothing|: 0 Emeralds")  # some grass may have crept in again
    talk(sim, p, "once-more-no", "@bram no")

    # somebody stands on his scaffold: he cannot get up and grumbles
    fill(sim, 120, G, 20, 120, G + 11, 20, "dirt")
    sim.rcon(f"setblock 118 {G} 17 barrel")
    corners(sim, p, (119, G - 1, 19), (121, G - 1, 21))
    sim.rcon(f"tp SimAnna 120.5 {G + 12} 20.5")
    time.sleep(1)
    sim.rcon("humanai builder marker SimAnna pos2")
    stand(sim, p, 114.5, G, 14.5)
    talk(sim, p, "pillar", "@bram flatten", "Emeralds")
    talk(sim, p, "pillar-yes", "@bram yes", r"\d+E")
    end = time.time() + 90
    while time.time() < end and not sim.log_lines("why=way"):
        at = sim.pos("Bram")
        if at and at[1] > G + 0.9:
            sim.rcon(f"tp SimOp {at[0]} {at[1] + 1.2} {at[2]}")
        time.sleep(0.05)
    sim.check("grumbles-on-the-scaffold", bool(sim.log_lines("why=way")), [sim.log_lines("BUILDER_GRUMBLE")[-3:], sim.pos("Bram"), sim.pos("SimOp")])
    sim.rcon(f"tp SimOp 0.5 {G} -30.5")
    sec, seen = wait_done(sim, 120)
    sim.check("pillar-gone", sim.is_block(120, G, 20, "air") and sim.is_block(120, G + 10, 20, "air"), {"sec": sec, "track": seen[-3:]})

    # called off when only the free grass is left: nothing comes back for work that is done
    fill(sim, 100, G - 1, 60, 115, G - 1, 69, "grass_block")
    fill(sim, 100, G, 60, 103, G, 61, "dirt")
    sim.rcon(f"setblock 98 {G} 60 barrel")
    corners(sim, p, (100, G - 1, 60), (115, G - 1, 69))
    talk(sim, p, "late", "@bram flatten", "Emeralds")
    talk(sim, p, "late-yes", "@bram yes", r"-?\d+E")
    sim.wait(lambda: int((re.search(r" (\d+)/", job(sim)) or [0, 0])[1]) >= 12, 60, 0.2)
    talk(sim, p, "late-cancel", "@bram cancel", "Shall I")
    talk(sim, p, "late-cancel-yes", "@bram yes", r"\w", ban=r"\+\d+E|part that was not built")

    # on request, without any job
    sim.rcon("tp Tester 70.5 64 50.5")
    time.sleep(1)
    sim.check("stall-again", "Built" in sim.rcon("humanai camp Tester bandit"))
    stand(sim, p, 66.5, G, 50.5)
    talk(sim, p, "tear-down", "@bram dọn trại này đi", "took down the camp")
    talk(sim, p, "tear-down-none", "@bram tear down the camp", "no camp or stall")
    talk(sim, p, "fire", "@bram you are dismissed", r"\w")

    # an operator pays nothing and still gets closer to Bram; what is called off counts no more
    op.say("!npc spawn_traders")
    sim.wait(lambda: sim.pos("Cedric"), 60, 1)
    time.sleep(3)
    hired(sim, op, "op")
    stand(sim, op, 20.5, G, 60.5)
    start = points(sim, "SimOp")
    got = talk(sim, op, "op-quote", "@bram build cottage here", "You are an operator")
    fee = int((re.search(r"for (\d+) Emeralds", " ".join(got)) or [0, 0])[1])
    talk(sim, op, "op-yes", "@bram yes", "No charge")
    sim.check("op-bond", fee > 0 and points(sim, "SimOp") == start + fee, [start, fee, points(sim, "SimOp")])
    sim.check("op-paid-nothing", coins(bag(sim, "SimOp")) == 0, dict(bag(sim, "SimOp")))
    talk(sim, op, "op-cancel", "@bram cancel", "Shall I")
    talk(sim, op, "op-cancel-yes", "@bram yes", r"\w")
    sim.check("op-bond-back", points(sim, "SimOp") < start + fee, [start, fee, points(sim, "SimOp")])
    sim.check("op-got-no-emeralds", coins(bag(sim, "SimOp")) == 0, dict(bag(sim, "SimOp")))
