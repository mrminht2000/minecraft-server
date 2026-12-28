"""Do NPCs get past everything people build or walk on? Lanes in navlib.py notation."""

import random

from navlib import lane, run_lanes

_r = random.Random(7)
FOREST = [b for x in range(4, 18) for z in range(-3, 12) if _r.random() < .16
          for b in (f"{x} 0 {z} {x} 3 {z} oak_log", f"{max(x - 1, 3)} 2 {max(z - 1, -3)} {x + 1} 4 {min(z + 1, 11)} oak_leaves[persistent=true] keep")]
BUMPS = [f"{x} 0 {z} {x} 0 {z} grass_block" for x in range(4, 18) for z in range(-3, 12) if _r.random() < .3]
HILL = [f"{x} 0 -3 {x} {min(x - 4, 16 - x)} 11 grass_block" for x in range(4, 17)]
MAZE = [f"{x} 0 {-3 if i % 2 else -2} {x} 2 {10 if i % 2 else 11} cobblestone" for i, x in enumerate(range(3, 18, 3))]
HOUSE = ["6 0 -3 14 3 5 oak_planks", "7 0 -2 13 2 4 air", "6 1 2 6 1 3 glass_pane", "6 3 -3 14 3 5 oak_slab"]


def door(x, z, kind="oak_door", facing="east", tail=""):
    return [f"{x} {y} {z} {x} {y} {z} {kind}[half={h},facing={facing}{tail}]" for y, h in ((0, "lower"), (1, "upper"))]


FENCE = "oak_fence[north=true,south=true]"
PANE = "glass_pane[north=true,south=true]"
LANES = [
    lane("flat"),
    lane("fence_gate", f"10 0 -3 10 0 11 {FENCE}", "10 0 0 10 0 0 oak_fence_gate[facing=east]"),
    lane("fence_gap8", f"10 0 -3 10 0 11 {FENCE}", "10 0 8 10 0 8 air"),
    lane("fence_full", f"10 0 -3 10 0 11 {FENCE}", note="only a jump boost or a blink gets over"),
    lane("cobble_wall_gap8", "10 0 -3 10 0 11 cobblestone_wall[north=low,south=low,up=true]", "10 0 8 10 0 8 air"),
    lane("fence_corral", f"8 0 -2 8 0 2 {FENCE}", "3 0 2 7 0 2 oak_fence[east=true,west=true]", "3 0 -2 7 0 -2 oak_fence[east=true,west=true]",
         start=(5, 0, 0), note="U open at the back"),
    lane("wall1", "10 0 -3 10 0 11 cobblestone"),
    lane("wall2", "10 0 -3 10 1 11 cobblestone"),
    lane("wall3", "10 0 -3 10 2 11 cobblestone"),
    lane("wall2_gap8", "10 0 -3 10 1 11 cobblestone", "10 0 8 10 1 8 air"),
    lane("u_trap", "10 0 -2 10 2 6 cobblestone", "4 0 -2 10 2 -2 cobblestone", "4 0 6 10 2 6 cobblestone"),
    lane("door", "10 0 -3 10 2 11 oak_planks", *door(10, 0)),
    lane("door_open", "10 0 -3 10 2 11 oak_planks", *door(10, 0, tail=",open=true")),
    lane("door_sideways", "10 0 -3 10 2 11 oak_planks", *door(10, 0, facing="south"), note="a closed door that stands along the way"),
    lane("iron_door_gap8", "10 0 -3 10 2 11 stone_bricks", *door(10, 0, "iron_door"), "10 0 8 10 1 8 air"),
    lane("trapdoor_open_trench", "10 -4 -3 10 -1 11 air", "10 -1 -3 10 -1 11 oak_trapdoor[half=top,open=true]"),
    lane("trapdoor_ladder", "8 -6 -1 18 -4 1 air", "8 -6 0 8 -2 0 ladder[facing=east]", "8 -1 0 8 -1 0 oak_trapdoor[half=top,facing=east]", goal=(17, -6, 0)),
    lane("panes_gap8", f"10 0 -3 10 1 11 {PANE}", "10 0 8 10 1 8 air"),
    lane("stairs", *[f"{8 + i} {i} -3 {8 + i} {i} 11 oak_stairs[facing=east]" for i in range(3)], "11 0 -3 13 2 11 oak_planks",
         *[f"{14 + i} {2 - i} -3 {14 + i} {2 - i} 11 oak_stairs[facing=west]" for i in range(3)]),
    lane("slabs", "6 0 -3 6 0 11 oak_slab", "7 0 -3 8 0 11 oak_planks", "8 1 -3 8 1 11 oak_slab", "9 0 -3 12 1 11 oak_planks",
         "13 0 -3 13 0 11 oak_planks", "14 0 -3 14 0 11 oak_slab"),
    lane("carpet_snow", "3 0 -3 5 0 11 red_carpet", "6 0 -3 8 0 11 snow[layers=3]", "9 0 -3 11 0 11 snow[layers=6]",
         "12 0 -3 14 0 11 snow[layers=8]", "15 0 -3 15 0 11 snow[layers=2]"),
    lane("farm_path", "4 -1 -3 7 -1 11 farmland", "8 -1 -3 12 -1 11 dirt_path", "4 0 -3 6 0 11 wheat[age=7]"),
    lane("bridge1", "7 -6 -3 15 -1 11 air", "7 -1 0 15 -1 0 oak_planks"),
    lane("bridge1_diag", "7 -6 -3 15 -1 11 air", *[f"{7 + i} -1 {i} {7 + i} -1 {i + 1} oak_planks" for i in range(9)]),
    lane("gap1", "10 -6 -3 10 -1 11 air"),
    lane("gap2", "10 -6 -3 11 -1 11 air"),
    lane("gap3", "10 -6 -3 12 -1 11 air"),
    lane("gap2_bridge8", "10 -6 -3 11 -1 11 air", "10 -1 8 11 -1 8 oak_planks"),
    lane("ladder_up", "10 0 -3 25 4 11 stone", "9 0 0 9 4 0 ladder[facing=west]", goal=(20, 5, 0)),
    lane("ladder_down", "8 -6 -1 18 -4 1 air", "8 -6 0 8 -1 0 ladder[facing=east]", goal=(17, -6, 0)),
    lane("ladder_shaft_up", "2 0 -3 23 5 11 stone", "3 0 0 3 5 0 ladder[facing=west]", "2 0 0 2 1 0 air", goal=(18, 6, 0), note="1x1 shaft"),
    lane("vines_up", "10 0 -3 25 4 11 stone", "9 0 0 9 4 0 vine[east=true]", goal=(20, 5, 0)),
    lane("scaffold_up", "10 0 -3 25 4 11 stone", "9 0 0 9 4 0 scaffolding[distance=0]", goal=(20, 5, 0)),
    lane("corridor2", "4 0 -3 16 3 11 stone", "4 0 0 16 1 0 air"),
    lane("corridor2_step", "4 0 -3 16 4 11 stone", "4 0 0 9 2 0 air", "10 1 0 16 2 0 air", "17 0 -3 25 0 11 stone", goal=(21, 1, 0)),
    lane("ceiling15_gap8", "8 0 -3 12 3 11 stone", "8 0 0 12 1 0 air", "8 1 0 12 1 0 oak_slab[type=top]", "8 0 8 12 1 8 air"),
    lane("forest", *FOREST, "-1 0 -1 1 4 1 air", "19 0 -1 21 4 1 air"),
    lane("bumps", *BUMPS),
    lane("hill6", *HILL),
    lane("house_enter", *HOUSE, *door(6, 0), goal=(12, 0, 1)),
    lane("house_enter_back", *HOUSE, *door(14, 3, facing="west"), goal=(10, 0, 0)),
    lane("house_leave", *HOUSE, *door(6, 0), start=(11, 0, 2), goal=(22, 0, 0)),
    lane("maze", *MAZE, limit=45),
    lane("clutter", "6 0 -3 6 0 11 chest", "9 0 -3 9 0 11 enchanting_table", "12 0 -3 12 0 11 cauldron", "14 0 -3 14 0 11 lantern",
         "6 0 5 6 0 5 air", "12 0 3 12 0 3 air"),
]


def run(sim):
    run_lanes(sim, LANES)
