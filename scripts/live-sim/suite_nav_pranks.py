"""What players do to NPCs: cages, pits, falling sand, poured water and lava, boats, walls put up in front of them."""

import time

from navlib import Run, dismiss, lane, poll, run_lanes, who


def cage(block):
    """1x1x2 cell, closed on every side."""
    return ["-1 -1 -1 1 2 1 " + block, "0 0 0 0 1 0 air"]


def at(x):
    """Runs an action once when the mover gets to x (or is stuck before it for 12 s)."""
    def deco(fn):
        def do(q, t, p):
            if not q.state.get("done") and (p[0] >= x or t > 12):
                q.state["done"] = True
                fn(q, round(p[0] - .5), round(p[1]), round(p[2] - .5))
        return do
    return deco


def box(block):
    @at(7)
    def fn(q, x, y, z):
        q.fill(f"{x - 1} {y - 1} {z - 1} {x + 2} {y + 2} {z + 1} {block}")
        q.fill(f"{x} {y} {z} {x + 1} {y + 1} {z} air")
    return fn


def pour(fluid):
    @at(7)
    def fn(q, x, y, z):
        q.fill(f"{x + 1} {y + 1} {z} {x + 1} {y + 1} {z} {fluid}")
    return fn


def falling(block):
    @at(6)
    def fn(q, x, y, z):
        q.fill(f"{x - 1} {y + 4} {z - 1} {x + 4} {y + 6} {z + 1} {block}")
    return fn


@at(8)
def shove(q, x, y, z):
    q.sim.rcon(f"tp {q.name} {q.xyz(10.5, 0, 5.5)}")


def vehicle(kind):
    @at(7)
    def fn(q, x, y, z):
        q.sim.rcon(f"summon {kind} {q.xyz(x + 1.5, y, z + .5)} {{Tags:[\"trap{q.slot}\"]}}")
        q.sim.rcon(f"ride {q.name} mount @e[tag=trap{q.slot},limit=1,sort=nearest]")
    return fn


def blocker(block):
    """Six times: a 3 wide, 2 high wall right in front of the NPC."""
    def do(q, t, p):
        n = q.state.get("n", 0)
        if n < 6 and 3 < p[0] < 15 and t - q.state.get("t", -9) > 2.0:
            q.state.update(n=n + 1, t=t)
            x, z = round(p[0] - .5) + 2, round(p[2] - .5)
            q.fill(f"{x} 0 {max(-3, z - 1)} {x} 1 {min(11, z + 1)} {block}")
    return do


def person_in_door(q, t, p):
    if not q.state.get("done"):
        q.state["done"] = True
        q.sim.rcon(f"player Dodo{q.slot}_zq7x spawn at {q.xyz(10.5, 0, .5)} facing 90 0 in minecraft:overworld in survival")
        q.sim.rcon(f"attribute Dodo{q.slot}_zq7x minecraft:knockback_resistance base set 1")
    if t > 25 and not q.state.get("left"):
        q.state["left"] = True
        q.sim.rcon(f"player Dodo{q.slot}_zq7x kill")


BELL = "4 0 6 4 0 6 bell[attachment=floor]"
SIDES = ((1, 0, 0), (1, 1, 0), (0, 2, 0), (-1, 0, 0))
LANES = [
    *[lane("cage_" + b, *cage(b), cells=[(*c, b) for c in SIDES]) for b in ("dirt", "cobblestone", "obsidian", "bedrock", "glass", "oak_planks")],
    lane("cage_iron_bars", "-1 0 0 -1 1 0 iron_bars[north=true,south=true]", "1 0 0 1 1 0 iron_bars[north=true,south=true]",
         "0 0 -1 0 1 -1 iron_bars[east=true,west=true]", "0 0 1 0 1 1 iron_bars[east=true,west=true]", "0 2 0 0 2 0 stone_slab"),
    lane("cage_dirt_bell", *cage("dirt"), BELL, cells=[(*c, "dirt") for c in SIDES]),
    lane("cage_mixed", *cage("oak_planks"), "1 0 0 1 1 0 dirt", cells=((1, 0, 0, "dirt"), (0, 2, 0, "oak_planks"), (-1, 0, 0, "oak_planks"))),
    lane("plank_room", "-3 0 -3 3 3 3 oak_planks", "-2 0 -2 2 2 2 air", "2 0 2 2 0 2 chest",
         cells=((3, 0, 0, "oak_planks"), (3, 1, 0, "oak_planks"), (0, 3, 0, "oak_planks"), (2, 0, 2, "chest"))),
    lane("pit2", "0 -2 0 0 -1 0 air", start=(0, -2, 0)),
    lane("pit3", "0 -3 0 0 -1 0 air", start=(0, -3, 0)),
    lane("pit5", "0 -5 0 0 -1 0 air", start=(0, -5, 0)),
    lane("pit3_wide", "-1 -3 -1 1 -1 1 air", start=(0, -3, 0)),
    lane("pit3_bell", "0 -3 0 0 -1 0 air", BELL, start=(0, -3, 0)),
    lane("pit3_cobble_lid", "0 -3 0 0 -1 0 air", "0 0 0 0 0 0 cobblestone", start=(0, -3, 0), cells=((0, 0, 0, "cobblestone"),)),
    lane("pit_water3", "-1 -3 -1 1 -1 1 water", start=(0, -3, 0)),
    lane("pit_water_low", "-1 -4 -1 1 -1 1 air", "-1 -4 -1 1 -3 1 water", start=(0, -4, 0), note="water surface 2 below the rim"),
    lane("cage_water", "-1 -1 -1 1 3 1 cobblestone", "0 0 0 0 2 0 water", limit=40, note="flooded cell"),
    lane("box_dirt_walking", do=box("dirt")),
    lane("box_cobble_walking", do=box("cobblestone")),
    lane("water_poured", do=pour("water")),
    lane("lava_poured", do=pour("lava")),
    lane("sand_dropped", do=falling("sand")),
    lane("gravel_dropped", do=falling("gravel")),
    lane("sand_buried1", "-1 0 -1 1 0 1 sand"),
    lane("sand_buried3", "-1 0 -1 1 2 1 sand"),
    lane("gravel_cobble3", "-1 0 -1 1 2 1 cobblestone", "0 0 0 0 2 0 gravel"),
    lane("sand_buried3_bell", "-1 0 -1 1 2 1 sand", BELL),
    lane("pushed_in_hole", "10 -4 5 10 -1 5 air", do=shove),
    lane("boat_trap", do=vehicle("oak_boat")),
    lane("minecart_trap", do=vehicle("minecart")),
    lane("person_in_door", "10 0 -3 10 2 11 oak_planks", "10 0 0 10 1 0 air", do=person_in_door, limit=40),
    lane("blocks_in_front", do=blocker("dirt"), limit=40),
    lane("blocks_front_cobble", do=blocker("cobblestone"), limit=40),
    lane("blocks_front_bell", "8 0 10 8 0 10 bell[attachment=floor]", do=blocker("dirt"), limit=40),
]


CORRIDOR = ["4 0 -3 16 3 11 stone", "4 0 0 16 1 0 air"]
DOORWAY = ["10 0 -3 10 2 11 oak_planks", "10 0 0 10 0 0 oak_door[half=lower,facing=east]", "10 1 0 10 1 0 oak_door[half=upper,facing=east]"]
GROUPS = [   # one lane, several NPCs: (name, blocks, [(start, goal), ...])
    ("crowd_door", DOORWAY, [((0, 0, z), (20, 0, 0)) for z in range(5)]),
    ("tunnel_head_on", CORRIDOR, [((0, 0, 0), (24, 0, 0)), ((24, 0, 0), (0, 0, 0))]),
    ("tunnel_row", CORRIDOR, [((x, 0, 0), (24, 0, 0)) for x in range(4)]),
]


def groups(sim, mover, serial):
    sim.rcon(f"humanai companionv2 flag {'false' if mover == 'C1' else 'true'}")
    runs = []
    for g, (name, blocks, members) in enumerate(GROUPS):
        for k, (start, goal) in enumerate(members):
            q = Run(sim, 2 * g, lane(f"{name}#{k}", *blocks, start=start, goal=goal), mover, serial)
            q.length = 30
            serial += 1
            if goal[0] == 0:
                q.goal_name = who(f"Goal{2 * g + 1}")
            if k == 0:
                q.build()
            sim.rcon(f"tp {q.goal_name} {q.xyz(goal[0] + .5, goal[1], goal[2] + .5)}")
            runs.append(q)
    for q in runs:
        q.spawn()
    time.sleep(2)
    mark = sim.log_mark()
    for q in runs:
        q.enlist()
    t0 = time.time()
    while poll(sim, runs, t0) < 30 and any(q.arrived is None and q.gone is None for q in runs):
        time.sleep(0.12)
    log = sim.log_lines("[MC1-HUMAN-AI]", mark)
    for q in runs:
        res = q.result(log)
        sim.check(f"{mover}:{q.ln['name']}{'(weak)' if res['tp'] or res['hops'] else ''}", res["t"] is not None, res)
        dismiss(sim, q.name, mover)
    time.sleep(1)
    return serial


def run(sim):
    run_lanes(sim, LANES)
    serial = 900
    for mover in ("W", "C2", "C1", "H"):
        serial = groups(sim, mover, serial)
