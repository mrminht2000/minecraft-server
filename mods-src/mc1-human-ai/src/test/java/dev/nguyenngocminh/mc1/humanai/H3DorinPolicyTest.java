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

        System.out.println("PASS: H3DorinPolicyTest (" + passed + " assertions)");
    }
}
