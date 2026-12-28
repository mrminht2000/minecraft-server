"""Water, lava and everything else that hurts or slows."""

from navlib import lane, run_lanes


def pool(x1, x2, depth):
    return f"{x1} {-depth} -3 {x2} -1 11 water"


def strip(x1, x2, block, y1=0, y2=0):
    """Across the whole lane except one free cell at z=8."""
    return [f"{x1} {y1} -3 {x2} {y2} 7 {block}", f"{x1} {y1} 9 {x2} {y2} 11 {block}"]


LANES = [
    lane("water3x1", pool(8, 10, 1)),
    lane("water3x3", pool(8, 10, 3)),
    lane("water8x1", pool(6, 13, 1)),
    lane("water8x3", pool(6, 13, 3)),
    lane("water8x3_bridge8", pool(6, 13, 3), "6 -1 8 13 -1 8 oak_planks"),
    lane("water20x3", pool(6, 25, 3), goal=(32, 0, 0), limit=45),
    lane("water20x6", pool(6, 25, 6), goal=(32, 0, 0), limit=45),
    lane("water_low_bank", "6 -4 -3 13 -1 11 air", "6 -4 -3 13 -3 11 water", limit=45, note="the far bank is 2 above the water"),
    lane("water_low_bank_exit8", "6 -4 -3 13 -1 11 air", "6 -4 -3 13 -3 11 water", "13 -2 8 13 -2 8 stone", limit=45),
    lane("waterfall", "10 -4 -3 10 -1 11 air", "10 8 -3 10 8 11 water", note="falling curtain into a drain"),
    lane("current", "6 -1 -3 14 -1 11 air", "6 -1 11 14 -1 11 water", note="flows across the way"),
    lane("under_ice", "4 -4 -3 16 -1 11 water", "4 -1 -3 16 -1 11 ice", "16 -1 0 16 -1 0 water", start=(5, -4, 0), limit=45),
    lane("ice_top", "4 -1 -3 16 -1 11 packed_ice"),
    lane("bubble_down", pool(8, 11, 4), "8 -5 -3 11 -5 11 magma_block"),
    lane("bubble_up", pool(8, 11, 4), "8 -5 -3 11 -5 11 soul_sand"),
    lane("lava_way8", "8 -2 -3 12 -1 11 lava", "8 -1 8 12 -1 8 stone"),
    lane("lava_path1", "6 -2 -3 15 -1 11 lava", "6 -1 0 15 -1 0 stone"),
    lane("lava_path_corner", "6 -2 -3 15 -1 11 lava", "6 -1 0 10 -1 0 stone", "10 -1 0 10 -1 6 stone", "10 -1 6 15 -1 6 stone"),
    lane("lava_diag", "6 -2 -3 15 -1 11 lava", *[f"{6 + i} -1 {i} {6 + i} -1 {i + 1} stone" for i in range(10)]),
    lane("lava_trench_drop", "8 -3 -3 9 -1 11 air", "10 -3 -3 10 -3 11 lava", "10 -2 -3 10 -1 11 air", "8 -3 -3 9 -3 11 stone", note="step down, then lava"),
    lane("magma_way8", *strip(8, 12, "magma_block", -1, -1)),
    lane("magma_full", "8 -1 -3 11 -1 11 magma_block"),
    lane("magma_crust", "7 -4 -3 13 -2 11 air", "7 -1 -3 13 -1 7 magma_block", note="magma over a cave, stone at z>7"),
    lane("cactus", "8 -1 -3 12 -1 11 sand", *[f"{x} 0 {z} {x} 1 {z} cactus" for x in (8, 10, 12) for z in range(-3 + (x // 2) % 2, 12, 2)]),
    lane("berries_gap8", "8 -1 -3 10 -1 11 grass_block", *strip(8, 10, "sweet_berry_bush[age=3]")),
    lane("campfires_gap8", *strip(10, 10, "campfire[lit=true]")),
    lane("fire_gap8", "10 -1 -3 11 -1 11 netherrack", *strip(10, 11, "fire")),
    lane("powder_gap8", *strip(8, 11, "powder_snow", -2, -1)),
    lane("powder_deep_gap8", *strip(8, 11, "powder_snow", -5, -1)),
    lane("powder_wall", "9 0 -3 10 2 11 powder_snow"),
    lane("cobweb_gap8", *strip(9, 11, "cobweb", 0, 1)),
    lane("cobweb_full", "10 0 -3 10 1 11 cobweb"),
    lane("soul_sand", "6 -1 -3 13 -1 11 soul_sand"),
    lane("honey", "7 -1 -3 12 -1 11 honey_block"),
    lane("dripstone_gap8", *strip(8, 11, "pointed_dripstone")),
    lane("dripstone_pit_gap8", *strip(9, 11, "air", -3, -1), *strip(9, 11, "pointed_dripstone", -3, -3)),
    lane("lava_gap1", "10 -2 -3 10 -1 11 lava"),
    lane("lava_gap2", "10 -2 -3 11 -1 11 lava", limit=45),
    lane("ravine20_gap2", "10 -20 -3 11 -1 11 air", limit=45),
    lane("ravine20_gap3", "10 -20 -3 12 -1 11 air", limit=45),
    lane("ravine4", "9 -4 -3 13 -1 11 air", limit=45),
    lane("ravine4_bridge8", *strip(9, 13, "air", -4, -1)),
    lane("ravine8_bridge8", *strip(9, 13, "air", -8, -1)),
    lane("ravine20_bridge8", *strip(9, 13, "air", -20, -1)),
    lane("ravine20", "9 -20 -3 13 -1 11 air", limit=45),
    lane("drop3", "10 -3 -3 25 -1 11 air", goal=(20, -3, 0)),
    lane("drop5", "10 -5 -3 25 -1 11 air", goal=(20, -5, 0)),
    lane("drop5_stairs8", "10 -5 -3 25 -1 11 air", *[f"{10 + i} -5 8 {10 + i} {-2 - i} 8 stone" for i in range(4)], goal=(20, -5, 0)),
    lane("bamboo", "8 -1 -3 10 -1 11 grass_block", *[f"{x} 0 {z} {x} 4 {z} bamboo" for x in (8, 10) for z in range(-3, 12) if z != 7]),
    lane("wither_rose_gap8", "8 -1 -3 10 -1 11 grass_block", *strip(8, 10, "wither_rose")),
]


def run(sim):
    run_lanes(sim, LANES)
