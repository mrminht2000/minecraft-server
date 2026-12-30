"""Tomas and every crop besides the four common ones: harvested, left able to grow again, and nothing sown where a melon grows."""

import time

from worklib import G, calm, chest, contract, corners, fill, ground, hire, look_at_chest, merchants, put, talk

PAY, OUT, SUP = (-22, G, 38), (-20, G, 38), (-18, G, 38)
CID = "tomas-simanna"
WANT = ("wheat", "torchflower", "pitcher_plant", "nether_wart", "cocoa_beans", "melon_slice", "pumpkin", "sugar_cane", "bamboo",
        "cactus", "kelp", "sweet_berries", "glow_berries")


def plant(sim):
    def b(x, y, z, block):
        sim.rcon(f"setblock {x} {y} {z} {block}")

    fill(sim, -22, G - 1, 42, -22, G - 1, 60, "farmland[moisture=7]")
    for i, fruit in enumerate(("melon", "pumpkin")):  # stem, fruit, wheat side by side
        for z in range(42 + i * 4, 45 + i * 4):
            b(-21, G - 1, z, "dirt")
            b(-20, G - 1, z, "farmland[moisture=7]")
            b(-20, G, z, "wheat[age=7]")
            b(-21, G, z, fruit)
            b(-22, G, z, f"attached_{fruit}_stem[facing=east]")
    b(-22, G, 51, "torchflower")
    b(-22, G, 53, "pitcher_crop[age=4,half=lower]")
    b(-22, G + 1, 53, "pitcher_crop[age=4,half=upper]")
    b(-16, G - 1, 42, "soul_sand")
    b(-16, G, 42, "nether_wart[age=3]")
    fill(sim, -16, G, 45, -16, G + 2, 45, "jungle_log")
    b(-15, G + 1, 45, "cocoa[age=2,facing=west]")
    b(-16, G - 1, 49, "sand")
    b(-15, G - 1, 49, "water")
    fill(sim, -16, G, 49, -16, G + 2, 49, "sugar_cane")
    fill(sim, -16, G, 52, -16, G + 3, 52, "bamboo")
    b(-16, G - 1, 55, "sand")
    fill(sim, -16, G, 55, -16, G + 2, 55, "cactus")
    fill(sim, -11, G - 4, 41, -9, G - 1, 43, "stone")
    fill(sim, -10, G - 3, 42, -10, G - 1, 42, "water")
    fill(sim, -10, G - 3, 42, -10, G - 2, 42, "kelp_plant")
    b(-10, G - 1, 42, "kelp")
    b(-10, G, 46, "sweet_berry_bush[age=3]")
    b(-10, G + 4, 50, "stone")
    b(-10, G + 3, 50, "cave_vines[berries=true]")
    b(-10, G, 55, "melon")  # part of a building
    b(-10, G, 57, "carved_pumpkin")


def run(sim):
    calm(sim)
    ground(sim, -60, -40, 60, 80, 6)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, OUT, SUP):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    sim.rcon("gamerule random_tick_speed 0")
    plant(sim)
    hire(sim, p, "tomas", "freya", "tomas")
    corners(sim, p, (-22, G - 1, 42), (-8, G - 1, 60))
    talk(sim, p, "start", "@tomas start", "chest")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "@tomas this one", "-22, 64, 38")
    look_at_chest(sim, p, OUT)
    talk(sim, p, "out", "@tomas this one", "-20, 64, 38")
    look_at_chest(sim, p, SUP)
    talk(sim, p, "supply", "@tomas this is the supply chest", "-18, 64, 38")
    put(sim, SUP, ("wheat_seeds", 64))
    r = sim.rcon(f"humanai tomas addfield {CID} -22 {G - 4} 42 -8 {G + 4} 60")
    sim.check("higher-box-replaces-the-field", "fields=1 " in r, r)
    put(sim, PAY, ("emerald", 30))
    with sim.fast(3):
        sim.wait(lambda: set(WANT) <= set(chest(sim, *OUT)), 90, 1)
        time.sleep(3)
    got = chest(sim, *OUT)
    for crop in WANT:
        sim.check(f"harvests-{crop}", got[crop] > 0, got[crop])
    sim.check("all-goods", None, [dict(got), contract(sim, CID), sim.pos("Tomas")])
    sim.check("stems-stay", all(sim.is_block(-22, G, z, "melon_stem") for z in (42, 43, 44)), None)
    sim.check("building-melon-stays", sim.is_block(-10, G, 55, "melon") and sim.is_block(-10, G, 57, "carved_pumpkin"), None)
    talk(sim, p, "again", "@tomas start")  # one more round over the whole field
    with sim.fast(3):
        time.sleep(15)
    sim.check("room-for-the-next-fruit", all(sim.is_block(-21, y, z, b) for z in (42, 43, 44, 46, 47, 48) for y, b in ((G, "air"), (G - 1, "dirt"))),
              [sim.is_block(-21, G, z, "wheat") for z in (42, 43, 44, 46, 47, 48)])
    # Do they really grow again, and does he come back for them by himself?
    sim.rcon("gamerule random_tick_speed 400")
    slices, pumpkins = got["melon_slice"], got["pumpkin"]
    with sim.fast(3):
        sim.wait(lambda: (n := chest(sim, *OUT))["melon_slice"] > slices and n["pumpkin"] > pumpkins, 150, 2)
    now = chest(sim, *OUT)
    sim.check("second-harvest", now["melon_slice"] > slices and now["pumpkin"] > pumpkins, [dict(now), sim.rcon(f"humanai tomas status {CID}")])
