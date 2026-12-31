"""Every NPC answers a monster, the Ranger looks for them, and no door stays open behind an NPC."""

import time

F = 62
HELM = 'equipment:{head:{id:"minecraft:iron_helmet",count:1}}'


def lane(sim, x):
    sim.rcon(f"forceload add {x - 30} -30 {x + 30} 30")


def gone(sim, tag):
    return "Count" not in sim.rcon(f"execute if entity @e[tag={tag}]")


def merchant(sim):
    """A Skeleton shoots at Valen from fifteen blocks away: he used to look on."""
    rc = sim.rcon
    lane(sim, 0)
    sim.npc("Valen", 0.5, F, 0.5)
    rc("humanai merchant Valen mc1_role_valen")
    for n, (x, hits) in enumerate(((15, True), (13, False))):
        rc(f'summon minecraft:skeleton {x}.5 {F} 0.5 {{Tags:["sk{n}"],PersistenceRequired:1b,equipment:{{head:{{id:"minecraft:iron_helmet",count:1}},mainhand:{{id:"minecraft:bow",count:1}}}}}}')
        time.sleep(0.5)
        if hits:
            rc(f"damage Valen 1 minecraft:arrow by @e[tag=sk{n},limit=1]")
        ok = sim.wait(lambda: gone(sim, f"sk{n}"), 15)
        sim.check("valen-answers-a-skeleton" if hits else "valen-by-himself", bool(ok) or (None if not hits else False), f"{x} blocks")
        rc(f"kill @e[tag=sk{n}]")


def fighter(sim):
    rc = sim.rcon
    lane(sim, 100)
    sim.npc("Riven", 100.5, F, 0.5)
    rc("item replace entity Riven hotbar.0 with minecraft:iron_sword")
    rc(f"humanai attach Riven swordsman warning 100.5 {F} 0.5")
    rc(f'summon minecraft:skeleton 112.5 {F} 0.5 {{Tags:["sk5"],PersistenceRequired:1b,equipment:{{head:{{id:"minecraft:iron_helmet",count:1}},mainhand:{{id:"minecraft:bow",count:1}}}}}}')
    time.sleep(0.5)
    rc("damage Riven 1 minecraft:arrow by @e[tag=sk5,limit=1]")
    sim.check("an-outlaw-answers-a-skeleton", bool(sim.wait(lambda: gone(sim, "sk5"), 40)), sim.pos("Riven"))
    rc("humanai detach Riven")
    rc("player Riven kill")


def ranger(sim):
    rc = sim.rcon
    lane(sim, 200)
    sim.npc("Rowan", 200.5, F, 0.5)
    for slot, what in (("hotbar.0", "iron_sword"), ("hotbar.1", "bow"), ("inventory.0", "arrow 64")):
        rc(f"item replace entity Rowan {slot} with minecraft:{what}")
    rc(f"humanai attach Rowan archer patrol 200.5 {F} 0.5")
    for n, (kind, x, z) in enumerate((("zombie", 222, 3), ("zombie", 180, 8), ("slime", 205, 21), ("spider", 200, -20))):
        size = ",Size:1" if kind == "slime" else ""
        rc(f'summon minecraft:{kind} {x} {F} {z} {{Tags:["hunt"],PersistenceRequired:1b{size},{HELM}}}')
    t0 = time.time()
    ok = sim.wait(lambda: gone(sim, "hunt"), 110)
    sim.check("the-ranger-hunts", bool(ok), f"{time.time() - t0:.0f} s, left: {sim.rcon('execute if entity @e[tag=hunt]')}, at {sim.pos('Rowan')}")


def is_open(sim, x):
    return "passed" in sim.rcon(f"execute if block {x} {F} 0 minecraft:oak_door[open=true]")


def doors(sim):
    rc = sim.rcon
    lane(sim, 300)
    rc(f"fill 300 {F} -5 300 {F + 2} 5 minecraft:oak_planks")
    rc(f"setblock 300 {F} 0 minecraft:oak_door[facing=east,half=lower]")
    rc(f"setblock 300 {F + 1} 0 minecraft:oak_door[facing=east,half=upper]")
    for z in (-6, 6):
        rc(f"fill 285 {F} {z} 315 {F + 2} {z} minecraft:barrier")
        rc(f"fill 300 {F} {min(z, 5)} 300 {F + 2} {max(z, -5)} minecraft:barrier keep")
    sim.npc("Goal_zq7x", 308.5, F, 0.5)
    sim.npc("Garrett", 293.5, F, 0.5)
    rc(f"humanai attach Garrett rogue patrol 293.5 {F} 0.5")
    rc("humanai walkto Garrett Goal_zq7x")
    opened = through = shut = None
    t0 = time.time()
    while time.time() - t0 < 30:
        time.sleep(0.1)
        now, x = time.time(), (sim.pos("Garrett") or (0,))[0]
        if is_open(sim, 300):
            opened = opened or now
        elif through and not shut:
            shut = now
        if opened and not through and x > 301.3:
            through = now
        if shut:
            break
    sim.check("door-closed-behind-him", bool(shut) and shut - through < 1.5, {"opened": opened and round(opened - t0, 1), "through": through and round(through - t0, 1), "shut": shut and round(shut - t0, 1)})
    rc("humanai detach Garrett")
    rc("player Garrett kill")
    # He only stands in front of it and looks at it
    sim.npc("Sera", 298.9, F, 0.5, -90)
    rc(f"humanai attach Sera swordsman patrol 298.9 {F} 0.5")
    seen = 0
    for _ in range(40):
        time.sleep(0.25)
        x = (sim.pos("Sera") or (0,))[0]
        seen += is_open(sim, 300) and x < 299.6
    sim.check("nobody-holds-it-open", seen <= 8, f"open in {seen} of 40 looks")


def run(sim):
    rc = sim.rcon
    for c in ("time set 18000", "gamerule advance_time false", "gamerule spawn_mobs false", "gamerule doDaylightCycle false", "gamerule doMobSpawning false", "difficulty normal"):
        rc(c)
    for part in (merchant, fighter, ranger, doors):
        sim.case(part)
