package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

/**
 * Pure Java tests for H3 Dorin Tunnel Miner policy rules (zero Minecraft dependencies).
 */
public final class H3DorinPolicyTest {

    private static int passed = 0;

    private static void check(String name, boolean cond) {
        if (!cond) {
            throw new AssertionError("FAIL: " + name);
        }
        passed++;
    }

    private static void checkEq(String name, Object expected, Object actual) {
        if (expected == null ? actual != null : !expected.equals(actual)) {
            throw new AssertionError("FAIL: " + name + " expected=" + expected + " actual=" + actual);
        }
        passed++;
    }

    public static void main(String[] args) {
        // 1. Segment length & pricing
        check("len_1_ok", H3DorinPolicy.isValidSegmentLength(1));
        check("len_1024_ok", H3DorinPolicy.isValidSegmentLength(1024));
        check("len_0_bad", !H3DorinPolicy.isValidSegmentLength(0));
        check("len_1025_bad", !H3DorinPolicy.isValidSegmentLength(1025));
        checkEq("default_bpe_128", 128, H3DorinPolicy.DEFAULT_BLOCKS_PER_EMERALD);
        checkEq("est_128_blocks_1e", 1, H3DorinPolicy.estimateBaseEmeralds(128, 128));
        checkEq("est_129_blocks_2e", 2, H3DorinPolicy.estimateBaseEmeralds(129, 128));
        checkEq("est_0_blocks_0e", 0, H3DorinPolicy.estimateBaseEmeralds(0, 128));

        // 2. Profile parsing & cross-section sizes
        checkEq("prof_1x2", H3DorinPolicy.Profile.P1X2, H3DorinPolicy.parseProfile("1x2"));
        checkEq("prof_2x3", H3DorinPolicy.Profile.P2X3, H3DorinPolicy.parseProfile("2x3"));
        checkEq("prof_3x3", H3DorinPolicy.Profile.P3X3, H3DorinPolicy.parseProfile("3x3"));
        checkEq("prof_1x2_area", 2, H3DorinPolicy.Profile.P1X2.area());
        checkEq("prof_2x3_area", 6, H3DorinPolicy.Profile.P2X3.area());
        checkEq("prof_3x3_area", 9, H3DorinPolicy.Profile.P3X3.area());

        // 3. Chained segments: stairs down Y=64 -> Y=-54 (118 steps), then horizontal north 500 blocks
        List<H3DorinPolicy.TunnelSegment> plan = List.of(
                new H3DorinPolicy.TunnelSegment(
                        H3DorinPolicy.SegmentType.STAIRS_DOWN, H3DorinPolicy.Direction2D.NORTH, 118, H3DorinPolicy.Profile.P2X3
                ),
                new H3DorinPolicy.TunnelSegment(
                        H3DorinPolicy.SegmentType.HORIZONTAL, H3DorinPolicy.Direction2D.NORTH, 500, H3DorinPolicy.Profile.P2X3
                )
        );
        List<H3DorinPolicy.TunnelStep> steps = H3DorinPolicy.generateTunnelSteps(0, 64, 0, plan);
        checkEq("total_steps_618", 618, steps.size());
        checkEq("first_step_y_63", 63, steps.get(0).floorY());
        checkEq("first_step_z_-1", -1, steps.get(0).floorZ());
        check("first_step_is_stair", steps.get(0).isStair());
        checkEq("stair_end_y_-54", -54, steps.get(117).floorY());
        checkEq("stair_end_z_-118", -118, steps.get(117).floorZ());
        checkEq("horiz_start_y_-54", -54, steps.get(118).floorY());
        checkEq("horiz_start_z_-119", -119, steps.get(118).floorZ());
        checkEq("horiz_end_y_-54", -54, steps.get(617).floorY());
        checkEq("horiz_end_z_-618", -618, steps.get(617).floorZ());

        // Excavate boxes include headroom (extra +1 above stair steps so player walks without bumping head!)
        H3DorinPolicy.TunnelStep st0 = steps.get(0);
        List<H3DorinPolicy.Pos> excav0 = H3DorinPolicy.excavationBlocks(st0);
        check("stair_excav_has_headroom", excav0.size() >= st0.profile().area() + st0.profile().width());
        H3DorinPolicy.TunnelStep hz = steps.get(120);
        checkEq("horiz_excav_2x3", 6, H3DorinPolicy.excavationBlocks(hz).size());

        // Floor & railing positions
        checkEq("floor_width_2", 2, H3DorinPolicy.floorBlocks(hz).size());
        checkEq("railing_count_2", 2, H3DorinPolicy.railingBlocks(hz).size());

        // Stairs up chaining
        List<H3DorinPolicy.TunnelStep> up = H3DorinPolicy.generateTunnelSteps(10, 0, 10, List.of(
                new H3DorinPolicy.TunnelSegment(
                        H3DorinPolicy.SegmentType.STAIRS_UP, H3DorinPolicy.Direction2D.EAST, 4, H3DorinPolicy.Profile.P1X2
                )
        ));
        checkEq("up_last_x", 14, up.get(3).floorX());
        checkEq("up_last_y", 4, up.get(3).floorY());

        // 4. Torches every 8 blocks
        check("torch_0", H3DorinPolicy.shouldPlaceTorch(0));
        check("torch_7_no", !H3DorinPolicy.shouldPlaceTorch(7));
        check("torch_8_yes", H3DorinPolicy.shouldPlaceTorch(8));
        check("torch_16_yes", H3DorinPolicy.shouldPlaceTorch(16));

        // 5. Ore classification & integer credit ledger (no rounding loss!)
        checkEq("coal_common", H3DorinPolicy.OreTier.COMMON, H3DorinPolicy.classifyOreTier("minecraft:coal_ore"));
        checkEq("deepslate_lapis_common", H3DorinPolicy.OreTier.COMMON, H3DorinPolicy.classifyOreTier("minecraft:deepslate_lapis_ore"));
        checkEq("copper_common", H3DorinPolicy.OreTier.COMMON, H3DorinPolicy.classifyOreTier("copper_ore"));
        checkEq("redstone_common", H3DorinPolicy.OreTier.COMMON, H3DorinPolicy.classifyOreTier("minecraft:deepslate_redstone_ore"));
        checkEq("iron_mid", H3DorinPolicy.OreTier.MID, H3DorinPolicy.classifyOreTier("minecraft:iron_ore"));
        checkEq("gold_mid", H3DorinPolicy.OreTier.MID, H3DorinPolicy.classifyOreTier("minecraft:deepslate_gold_ore"));
        checkEq("diamond_rare", H3DorinPolicy.OreTier.RARE, H3DorinPolicy.classifyOreTier("minecraft:diamond_ore"));
        checkEq("emerald_rare", H3DorinPolicy.OreTier.RARE, H3DorinPolicy.classifyOreTier("minecraft:deepslate_emerald_ore"));
        checkEq("stone_none", H3DorinPolicy.OreTier.NONE, H3DorinPolicy.classifyOreTier("minecraft:stone"));

        H3DorinPolicy.OreFeeLedger ledger = new H3DorinPolicy.OreFeeLedger(0, 0, 0);
        // 16 common = 1E, 8 mid = 1E, 1 rare = 1E
        checkEq("common_16_charges_1e", 1, ledger.chargeOre(H3DorinPolicy.OreTier.COMMON, 16));
        checkEq("common_15_left", 15, ledger.commonCredits);
        for (int i = 0; i < 15; i++) {
            checkEq("common_free_" + i, 0, ledger.chargeOre(H3DorinPolicy.OreTier.COMMON, 16));
        }
        checkEq("common_17th_charges_1e", 1, ledger.chargeOre(H3DorinPolicy.OreTier.COMMON, 16));
        checkEq("mid_1st_charges_1e", 1, ledger.chargeOre(H3DorinPolicy.OreTier.MID, 16));
        checkEq("mid_7_left", 7, ledger.midCredits);
        checkEq("rare_each_charges_1e", 1, ledger.chargeOre(H3DorinPolicy.OreTier.RARE, 15));
        checkEq("rare_cant_afford", -1, ledger.chargeOre(H3DorinPolicy.OreTier.RARE, 0));

        // 6. Vein touch limit (<= 32 blocks, <= 6 blocks from tunnel)
        check("vein_ok", H3DorinPolicy.canMineVeinBlock(31, 6));
        check("vein_32_reject", !H3DorinPolicy.canMineVeinBlock(32, 2));
        check("vein_dist_7_reject", !H3DorinPolicy.canMineVeinBlock(1, 7));

        // 7. Pickaxe < 5% durability return threshold
        check("pick_100pct_keep", !H3DorinPolicy.shouldReturnPickaxe(0, 1000));
        check("pick_5pct_keep", !H3DorinPolicy.shouldReturnPickaxe(950, 1000));
        check("pick_4_9pct_return", H3DorinPolicy.shouldReturnPickaxe(951, 1000));
        check("pick_unbreakable_keep", !H3DorinPolicy.shouldReturnPickaxe(0, 0));

        // 8. Fluids & falling blocks
        check("fluid_water", H3DorinPolicy.isFluidBlockId("minecraft:water"));
        check("fluid_lava", H3DorinPolicy.isFluidBlockId("minecraft:lava"));
        check("fluid_stone_no", !H3DorinPolicy.isFluidBlockId("minecraft:stone"));
        check("falling_sand", H3DorinPolicy.isFallingBlockId("minecraft:sand"));
        check("falling_gravel", H3DorinPolicy.isFallingBlockId("minecraft:gravel"));
        check("falling_cobble_no", !H3DorinPolicy.isFallingBlockId("minecraft:cobblestone"));

        // 9. Exact ore fee summary calculation
        checkEq("ore_fee_exact_16_8_1", 3, H3DorinPolicy.estimateOreEmeralds(16, 8, 1));
        checkEq("ore_fee_ceil_17_9_2", 6, H3DorinPolicy.estimateOreEmeralds(17, 9, 2));

        // 10. Dig allowlist: natural ground only, everything else is asked about
        for (String id : new String[]{"stone", "deepslate", "dirt", "gravel", "water", "lava", "kelp", "iron_ore", "deepslate_diamond_ore"}) {
            check("natural_" + id, H3DorinPolicy.isNaturalBlock("minecraft:" + id));
        }
        for (String id : new String[]{"hopper", "redstone_wire", "rail", "farmland", "white_concrete", "oak_log", "redstone_lamp",
                "sea_lantern", "chest", "cobblestone", "oak_leaves", "wheat", "obsidian", "suspicious_sand", "raw_iron_block",
                "stone_bricks", "some_new_block", ""}) {
            check("ask_about_" + id, !H3DorinPolicy.isNaturalBlock(id));
        }
        check("own_stairs", H3DorinPolicy.isOwnMaterial("minecraft:cobblestone_stairs"));
        check("own_not_chest", !H3DorinPolicy.isOwnMaterial("minecraft:chest"));

        // 11. Overhead scan stops at the first solid non-falling block
        H3DorinPolicy.OverheadCell air = H3DorinPolicy.OverheadCell.AIR;
        H3DorinPolicy.OverheadCell fluid = H3DorinPolicy.OverheadCell.FLUID;
        H3DorinPolicy.OverheadCell falling = H3DorinPolicy.OverheadCell.FALLING;
        H3DorinPolicy.OverheadCell solid = H3DorinPolicy.OverheadCell.SOLID;
        checkEq("pond_on_rock_untouched", -1, H3DorinPolicy.firstOverheadFluid(List.of(solid, fluid)));
        checkEq("fluid_after_gravel_and_rock_untouched", -1, H3DorinPolicy.firstOverheadFluid(List.of(falling, solid, fluid)));
        checkEq("fluid_through_gravel", 2, H3DorinPolicy.firstOverheadFluid(List.of(falling, falling, fluid)));
        checkEq("fluid_over_cave", 1, H3DorinPolicy.firstOverheadFluid(List.of(air, fluid)));
        checkEq("no_fluid", -1, H3DorinPolicy.firstOverheadFluid(List.of(air, air)));

        // 12. Stairs: the stair cell is dug too, 3 blocks stay free above it, both ways
        H3DorinPolicy.TunnelStep up0 = up.get(0);
        checkEq("up_stair_cell_is_previous_feet_level", 0, up0.baseY());
        checkEq("up_stand_on_stair", 1, up0.standY());
        checkEq("up_floor_below_stair", -1, H3DorinPolicy.floorBlocks(up0).get(0).y());
        check("up_digs_stair_cell", H3DorinPolicy.excavationBlocks(up0).stream().anyMatch(p -> p.y() == 0));
        checkEq("up_1x2_stair_plus_3_free", 4, H3DorinPolicy.excavationBlocks(up0).size());
        checkEq("down_stair_cell_is_feet_cell", 63, st0.baseY());
        checkEq("down_stand_on_stair", 64, st0.standY());
        checkEq("down_2x3_eight_cells", 8, excav0.size());
        List<H3DorinPolicy.TunnelStep> mixed = H3DorinPolicy.generateTunnelSteps(0, 10, 0, List.of(
                new H3DorinPolicy.TunnelSegment(H3DorinPolicy.SegmentType.HORIZONTAL, H3DorinPolicy.Direction2D.EAST, 3, H3DorinPolicy.Profile.P1X2),
                new H3DorinPolicy.TunnelSegment(H3DorinPolicy.SegmentType.STAIRS_UP, H3DorinPolicy.Direction2D.EAST, 2, H3DorinPolicy.Profile.P1X2),
                new H3DorinPolicy.TunnelSegment(H3DorinPolicy.SegmentType.HORIZONTAL, H3DorinPolicy.Direction2D.EAST, 3, H3DorinPolicy.Profile.P1X2)
        ));
        checkEq("flat_far_from_stair_2_high", 2, mixed.get(1).clearCells());
        checkEq("flat_before_stair_3_high", 3, mixed.get(2).clearCells());
        checkEq("flat_after_stair_3_high", 3, mixed.get(5).clearCells());
        checkEq("flat_after_stair_next_2_high", 2, mixed.get(6).clearCells());
        for (int i = 1; i < mixed.size(); i++) {
            check("rise_never_needs_a_jump_" + i, mixed.get(i).standY() - mixed.get(i - 1).standY() <= 1
                    && (mixed.get(i).standY() == mixed.get(i - 1).standY() || mixed.get(i).isStair()));
        }

        // 13. Pickaxe speed, durability and which pickaxe is borrowed
        checkEq("iron_on_stone_ticks", 8, H3DorinPolicy.digTicks(1.5, H3DorinPolicy.digSpeed("minecraft:iron_pickaxe", 0, "minecraft:stone")));
        checkEq("iron_on_deepslate_ticks", 15, H3DorinPolicy.digTicks(3.0, H3DorinPolicy.digSpeed("minecraft:iron_pickaxe", 0, "minecraft:deepslate")));
        checkEq("diamond_eff5_speed", 34.0, H3DorinPolicy.digSpeed("minecraft:diamond_pickaxe", 5, "minecraft:stone"));
        checkEq("netherite_speed", 9.0, H3DorinPolicy.digSpeed("minecraft:netherite_pickaxe", 0, "minecraft:stone"));
        checkEq("pickaxe_no_help_on_dirt", 1.0, H3DorinPolicy.digSpeed("minecraft:netherite_pickaxe", 5, "minecraft:dirt"));
        checkEq("plants_are_instant", 0, H3DorinPolicy.digTicks(0.0, 1.0));
        check("borrow_diamond", H3DorinPolicy.isBetterPickaxe("minecraft:diamond_pickaxe", false));
        check("borrow_enchanted_iron", H3DorinPolicy.isBetterPickaxe("minecraft:iron_pickaxe", true));
        check("leave_plain_iron", !H3DorinPolicy.isBetterPickaxe("minecraft:iron_pickaxe", false));
        check("leave_golden", !H3DorinPolicy.isBetterPickaxe("minecraft:golden_pickaxe", true));
        check("no_unbreaking_always_spends", H3DorinPolicy.spendsDurability(0, 0.999));
        check("unbreaking3_spends_quarter", H3DorinPolicy.spendsDurability(3, 0.249));
        check("unbreaking3_saves_rest", !H3DorinPolicy.spendsDurability(3, 0.25));

        // 14. Ore report: once per vein, not once per block
        check("ore_first_time", H3DorinPolicy.shouldReportOre(null, 5));
        check("ore_same_vein_quiet", !H3DorinPolicy.shouldReportOre(5, 20));
        check("ore_next_vein", H3DorinPolicy.shouldReportOre(5, 21));

        // 14b. Placed blocks that would pop off when the block they sit on is dug: args = id, dy, mountedHere
        for (String id : List.of("rail", "powered_rail", "redstone_wire", "repeater", "white_carpet", "torch", "redstone_torch",
                "oak_sign", "stone_button", "lever", "oak_door", "lantern", "sugar_cane", "oak_sapling", "oak_pressure_plate")) {
            check("pops_above_" + id, H3DorinPolicy.popsOffWhenDug("minecraft:" + id, 1, false));
            check("stays_beside_" + id, !H3DorinPolicy.popsOffWhenDug("minecraft:" + id, 0, false));
        }
        for (String id : List.of("wall_torch", "oak_wall_sign", "ladder", "stone_button", "lever", "tripwire_hook")) {
            check("pops_mounted_" + id, H3DorinPolicy.popsOffWhenDug("minecraft:" + id, 0, true));
            check("other_wall_" + id, !H3DorinPolicy.popsOffWhenDug("minecraft:" + id, 0, false));
        }
        check("wall_torch_above_stays", !H3DorinPolicy.popsOffWhenDug("minecraft:wall_torch", 1, true));
        check("lantern_hangs_below", H3DorinPolicy.popsOffWhenDug("minecraft:soul_lantern", -1, false));
        check("rail_below_stays", !H3DorinPolicy.popsOffWhenDug("minecraft:rail", -1, false));
        for (String id : List.of("chest", "oak_planks", "oak_trapdoor", "cobblestone_wall", "oak_fence", "sea_lantern",
                "jack_o_lantern", "furnace", "moss_carpet", "stone", "air", "water")) {
            check("needs_no_support_" + id, !H3DorinPolicy.popsOffWhenDug("minecraft:" + id, 1, true));
        }

        // 15. Detour within 8 blocks: same start, same end, nothing beyond the limit
        List<H3DorinPolicy.TunnelSegment> flat = List.of(new H3DorinPolicy.TunnelSegment(
                H3DorinPolicy.SegmentType.HORIZONTAL, H3DorinPolicy.Direction2D.NORTH, 20, H3DorinPolicy.Profile.P2X3));
        List<H3DorinPolicy.TunnelStep> plain = H3DorinPolicy.generateTunnelSteps(0, 5, 0, flat);
        List<H3DorinPolicy.Detour> options = H3DorinPolicy.detourOptions(flat, 6);
        checkEq("detour_option_count", 8 * 8 * 2, options.size());
        for (H3DorinPolicy.Detour d : options) {
            check("detour_within_8", d.forward() <= 8 && d.segments().get(0).length() <= 8);
            List<H3DorinPolicy.TunnelStep> around = H3DorinPolicy.generateTunnelSteps(0, 5, 0, H3DorinPolicy.withDetour(flat, 6, d));
            checkEq("detour_keeps_dug_part", plain.subList(0, 6), around.subList(0, 6));
            H3DorinPolicy.TunnelStep endA = plain.get(plain.size() - 1);
            H3DorinPolicy.TunnelStep endB = around.get(around.size() - 1);
            check("detour_same_end", endA.floorX() == endB.floorX() && endA.floorZ() == endB.floorZ() && endA.floorY() == endB.floorY());
            checkEq("detour_extra_length", plain.size() + d.steps() - d.forward(), around.size());
        }
        checkEq("detour_shortest_first", 3, options.get(0).steps());
        checkEq("detour_not_past_segment_end", 2, H3DorinPolicy.detourOptions(flat, 18).stream().mapToInt(H3DorinPolicy.Detour::forward).max().orElse(0));
        checkEq("detour_at_segment_start", 21 + 1, H3DorinPolicy.generateTunnelSteps(0, 5, 0,
                H3DorinPolicy.withDetour(flat, 0, H3DorinPolicy.detourOptions(flat, 0).get(0))).size());
        check("no_detour_on_stairs", H3DorinPolicy.detourOptions(plan, 10).isEmpty());
        check("no_detour_past_end", H3DorinPolicy.detourOptions(flat, 20).isEmpty());

        // 16. Going on from the end of a tunnel
        checkEq("end_level_after_stairs", 54, H3DorinPolicy.endY(64, List.of(
                new H3DorinPolicy.TunnelSegment(H3DorinPolicy.SegmentType.STAIRS_DOWN, H3DorinPolicy.Direction2D.NORTH, 12, H3DorinPolicy.Profile.P2X3),
                new H3DorinPolicy.TunnelSegment(H3DorinPolicy.SegmentType.HORIZONTAL, H3DorinPolicy.Direction2D.NORTH, 40, H3DorinPolicy.Profile.P2X3),
                new H3DorinPolicy.TunnelSegment(H3DorinPolicy.SegmentType.STAIRS_UP, H3DorinPolicy.Direction2D.NORTH, 2, H3DorinPolicy.Profile.P2X3))));
        checkEq("end_level_matches_steps", plain.get(plain.size() - 1).floorY(), H3DorinPolicy.endY(5, flat));
        check("finished_plan_is_forgotten_when_long", H3DorinPolicy.mayForgetDug(8, 16, 300, 300));
        check("short_plan_is_kept", !H3DorinPolicy.mayForgetDug(7, 16, 300, 300));
        check("running_plan_is_kept", !H3DorinPolicy.mayForgetDug(16, 16, 299, 300));

        System.out.println("PASS: H3DorinPolicyTest (" + passed + " assertions)");
    }
}
