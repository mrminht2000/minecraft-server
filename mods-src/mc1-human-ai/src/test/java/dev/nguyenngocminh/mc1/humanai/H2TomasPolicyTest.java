package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

/**
 * Pure Java RED->GREEN tests for H2 Tomas Farmhand & Herd Tender policy rules (zero MC deps).
 */
public final class H2TomasPolicyTest {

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
        // 1. Field dimensions: 16 high, and as wide as the owner's bond allows
        check("field_min_1x1x1", H2TomasPolicy.isValidFieldDims(1, 1, 1, 64));
        check("field_zero_reject", !H2TomasPolicy.isValidFieldDims(0, 8, 8, 64));
        check("field_y_17_reject", !H2TomasPolicy.isValidFieldDims(16, 17, 16, 64));
        int[] sides = {64, 96, 128, 192, 256};
        for (int l = 0; l < sides.length; l++) {
            int side = H2TomasPolicy.fieldSide(l);
            checkEq("side_at_level_" + l, sides[l], side);
            check("full_field_at_" + l, H2TomasPolicy.isValidFieldDims(side, 16, side, side));
            check("wider_reject_at_" + l, !H2TomasPolicy.isValidFieldDims(side + 1, 8, 8, side));
            check("longer_reject_at_" + l, !H2TomasPolicy.isValidFieldDims(8, 8, side + 1, side));
            // wherever it lies: off the chunk grid it touches one row of chunks more
            H2TomasPolicy.FieldBox off = new H2TomasPolicy.FieldBox(-7, 64, -7, side - 8, 64, side - 8);
            check("full_field_fits_the_chunks_at_" + l, H2TomasPolicy.canAddField(0, H2TomasPolicy.countDistinctChunks(List.of(off)), l));
        }

        // 2. Max 8 fields & as many chunks as the level allows
        check("can_add_field_7_chunks_64", H2TomasPolicy.canAddField(7, 64, 0));
        check("reject_field_8", !H2TomasPolicy.canAddField(8, 16, 4));
        check("reject_chunks_65", !H2TomasPolicy.canAddField(2, 65, 0));
        check("chunks_320_for_the_sworn", H2TomasPolicy.canAddField(2, H2TomasPolicy.MAX_FORCED_CHUNKS, 4));
        check("never_more", !H2TomasPolicy.canAddField(2, H2TomasPolicy.MAX_FORCED_CHUNKS + 1, 4));
        H2TomasPolicy.FieldBox old = new H2TomasPolicy.FieldBox(0, 64, 0, 63, 65, 63);
        check("larger_one_covers", new H2TomasPolicy.FieldBox(-10, 63, 0, 80, 65, 63).covers(old));
        check("the_same_covers", old.covers(old));
        check("overlap_is_no_cover", !new H2TomasPolicy.FieldBox(1, 63, 0, 80, 65, 63).covers(old));

        // Distinct chunk union count (overlapping fields do not double-count chunks)
        H2TomasPolicy.FieldBox f1 = new H2TomasPolicy.FieldBox(0, 64, 0, 15, 68, 15);    // (0,0) = 1 chunk
        H2TomasPolicy.FieldBox f2 = new H2TomasPolicy.FieldBox(8, 64, 8, 31, 68, 15);    // (0,0),(1,0) -> union=2 chunks
        H2TomasPolicy.FieldBox f3 = new H2TomasPolicy.FieldBox(96, 64, 0, 127, 68, 31);  // 2x2=4 chunks -> union=6
        checkEq("chunk_union_count_6", 6, H2TomasPolicy.countDistinctChunks(List.of(f1, f2, f3)));

        // Chests are held even when the fields alone use up all chunks
        H2TomasPolicy.FieldBox low = new H2TomasPolicy.FieldBox(0, 64, 0, 63, 64, 63);
        H2TomasPolicy.FieldBox high = new H2TomasPolicy.FieldBox(64, 64, 0, 127, 64, 63);
        List<H2TomasPolicy.FieldBox> full = List.of(low, high, new H2TomasPolicy.FieldBox(0, 64, 64, 63, 64, 127),
                new H2TomasPolicy.FieldBox(64, 64, 64, 127, 64, 127));
        checkEq("four_fields_use_64_chunks", 64, H2TomasPolicy.countDistinctChunks(full));
        long pay = H2TomasPolicy.chunkKey(-3, 9);
        long produce = H2TomasPolicy.chunkKey(20, -2);
        checkEq("fields_and_chests", 66, H2TomasPolicy.chunksToHold(full, List.of(pay, produce)).size());
        List<Long> held = H2TomasPolicy.chunksToHold(
                List.of(new H2TomasPolicy.FieldBox(0, 64, 0, 255, 64, 319)), List.of(pay, produce));
        checkEq("held_chunks_capped", 320, held.size());
        check("chest_chunks_held", held.contains(pay) && held.contains(produce));
        checkEq("chest_in_field_counts_once", 16, H2TomasPolicy.chunksToHold(List.of(low), List.of(H2TomasPolicy.chunkKey(0, 0))).size());
        checkEq("nothing_held_without_field", 0, H2TomasPolicy.chunksToHold(List.of(), List.of(pay)).size());

        // 3. Wake threshold (>= 64 mature OR >= 30% of planted)
        check("wake_64_mature_small_pct", H2TomasPolicy.shouldWakeForHarvest(64, 500));
        check("wake_30pct_small_field", H2TomasPolicy.shouldWakeForHarvest(3, 10));
        check("no_wake_29pct_and_lt64", !H2TomasPolicy.shouldWakeForHarvest(29, 100));
        check("no_wake_zero_planted", !H2TomasPolicy.shouldWakeForHarvest(0, 0));

        // 3b. What a field count decides: args = mature, planted, anyRipe, upkeep, justStarted, online
        check("needed_at_threshold_offline", H2TomasPolicy.hasWork(64, 500, true, false, false, false));
        check("below_threshold_sleeps", !H2TomasPolicy.hasWork(5, 500, true, false, false, false));
        check("below_threshold_rests_when_online", !H2TomasPolicy.hasWork(5, 500, true, false, false, true));
        check("start_takes_the_few_ripe_ones", H2TomasPolicy.hasWork(5, 500, true, false, true, false));
        check("start_with_nothing_to_do", !H2TomasPolicy.hasWork(0, 500, false, false, true, true));
        check("upkeep_never_wakes_him", !H2TomasPolicy.hasWork(0, 500, false, true, false, false));
        check("upkeep_done_while_there", H2TomasPolicy.hasWork(0, 500, false, true, false, true));

        // 3c. He must stand near the crop: feet at (0.5, 64, 0.5), eyes 1.62 above
        check("reach_next_to_him", H2TomasPolicy.inReach(0.5, 65.62, 0.5, 1, 64, 0));
        check("reach_4_blocks", H2TomasPolicy.inReach(0.5, 65.62, 0.5, 4, 64, 0));
        check("reach_not_5_blocks", !H2TomasPolicy.inReach(0.5, 65.62, 0.5, 5, 64, 0));
        check("reach_not_across_field", !H2TomasPolicy.inReach(0.5, 65.62, 0.5, 0, 64, -20));
        check("reach_cocoa_up_the_trunk", H2TomasPolicy.inReach(0.5, 65.62, 0.5, 1, 69, 0));
        check("reach_not_treetop", !H2TomasPolicy.inReach(0.5, 65.62, 0.5, 1, 72, 0));

        // 3d. Chunks kept loaded by an admin or by Bram are never claimed, so never released
        check("claim_free_chunk", H2TomasPolicy.mayClaimChunk(false, false));
        check("claim_not_admin_chunk", !H2TomasPolicy.mayClaimChunk(true, false));
        check("claim_shared_with_other_contract", H2TomasPolicy.mayClaimChunk(true, true));

        check("box_contains_corner", new H2TomasPolicy.FieldBox(4, 68, 4, 0, 64, 0).contains(4, 64, 0));
        check("box_not_beside", !new H2TomasPolicy.FieldBox(4, 68, 4, 0, 64, 0).contains(5, 64, 0));

        // 4. Logout vs lone-server resting (spec H0.3 / H2)
        check("stay_online_when_no_players_and_growing", !H2TomasPolicy.shouldLogoutWhenWaiting(0, true));
        check("logout_when_real_players_online", H2TomasPolicy.shouldLogoutWhenWaiting(1, true));
        check("logout_when_no_growing_crops", H2TomasPolicy.shouldLogoutWhenWaiting(0, false));

        // 5. Pen cap (clamped 1..24) & opt-in feeding
        checkEq("cap_clamp_low", 1, H2TomasPolicy.clampPenCap(0));
        checkEq("cap_clamp_ok", 12, H2TomasPolicy.clampPenCap(12));
        checkEq("cap_clamp_high", 24, H2TomasPolicy.clampPenCap(99));
        check("feed_denied_when_opt_in_false", !H2TomasPolicy.canFeedSpecies(false, 2, 0, 24));
        check("feed_denied_at_cap_24", !H2TomasPolicy.canFeedSpecies(true, 24, 0, 24));
        check("feed_denied_at_custom_cap_12", !H2TomasPolicy.canFeedSpecies(true, 12, 0, 12));
        check("feed_allowed_below_cap", H2TomasPolicy.canFeedSpecies(true, 10, 0, 12));
        // Fed again and again before the first young are born: never more than the cap in the end
        for (int start = 2; start <= 24; start++) {
            int inLove = 0;
            while (start - inLove >= 2 && H2TomasPolicy.canFeedSpecies(true, start, inLove, 24)) inLove += 2;
            check("herd_of_" + start + "_stays_within_cap", start + inLove / 2 <= 24);
        }
        check("feed_last_free_place", H2TomasPolicy.canFeedSpecies(true, 22, 2, 24));
        check("feed_denied_when_young_fill_the_pen", !H2TomasPolicy.canFeedSpecies(true, 23, 2, 24));
        check("feed_counts_a_single_one_in_love", !H2TomasPolicy.canFeedSpecies(true, 23, 1, 24));

        // 6. Seed reserve: never consume food needed to replant existing crops
        checkEq("reserve_zero_if_stock_le_planted", 0, H2TomasPolicy.feedableFoodAvailable(20, 20));
        checkEq("reserve_zero_if_stock_lt_planted", 0, H2TomasPolicy.feedableFoodAvailable(10, 30));
        checkEq("reserve_excess_available", 15, H2TomasPolicy.feedableFoodAvailable(35, 20));

        // 7. Bone meal eligibility (exact vanilla rules)
        check("bm_wheat", H2TomasPolicy.isBonemealEligibleCrop("minecraft:wheat"));
        check("bm_carrots", H2TomasPolicy.isBonemealEligibleCrop("minecraft:carrots"));
        check("bm_potatoes", H2TomasPolicy.isBonemealEligibleCrop("minecraft:potatoes"));
        check("bm_beetroots", H2TomasPolicy.isBonemealEligibleCrop("minecraft:beetroots"));
        check("bm_cocoa", H2TomasPolicy.isBonemealEligibleCrop("minecraft:cocoa"));
        check("bm_torchflower_crop", H2TomasPolicy.isBonemealEligibleCrop("minecraft:torchflower_crop"));
        check("bm_pitcher_crop", H2TomasPolicy.isBonemealEligibleCrop("minecraft:pitcher_crop"));
        check("bm_sweet_berry", H2TomasPolicy.isBonemealEligibleCrop("minecraft:sweet_berry_bush"));
        check("bm_cave_vines", H2TomasPolicy.isBonemealEligibleCrop("minecraft:cave_vines"));
        check("bm_bamboo", H2TomasPolicy.isBonemealEligibleCrop("minecraft:bamboo"));
        check("bm_kelp", H2TomasPolicy.isBonemealEligibleCrop("minecraft:kelp"));
        check("bm_reject_nether_wart", !H2TomasPolicy.isBonemealEligibleCrop("minecraft:nether_wart"));
        check("bm_reject_sugar_cane", !H2TomasPolicy.isBonemealEligibleCrop("minecraft:sugar_cane"));
        check("bm_reject_cactus", !H2TomasPolicy.isBonemealEligibleCrop("minecraft:cactus"));
        check("bm_reject_melon", !H2TomasPolicy.isBonemealEligibleCrop("minecraft:melon"));
        check("bm_reject_pumpkin", !H2TomasPolicy.isBonemealEligibleCrop("minecraft:pumpkin"));

        // 8. ETA estimate clamp [1, 120]
        checkEq("eta_min_1", 1, H2TomasPolicy.estimateNextWakeMinutes(1000L));
        checkEq("eta_mid_15", 15, H2TomasPolicy.estimateNextWakeMinutes(15L * 60_000L));
        checkEq("eta_max_120", 120, H2TomasPolicy.estimateNextWakeMinutes(500L * 60_000L));

        // 9. Sowing a bare field
        for (String seed : List.of("wheat_seeds", "carrot", "potato", "beetroot_seeds")) {
            check("sow_" + seed, H2TomasPolicy.isSowable("minecraft:" + seed));
        }
        for (String other : List.of("bone_meal", "wheat", "melon_seeds", "torchflower_seeds")) {
            check("not_sown_" + other, !H2TomasPolicy.isSowable("minecraft:" + other));
        }

        // 10. What goes into the chest for seeds
        for (String seed : List.of("wheat_seeds", "beetroot_seeds", "melon_seeds", "torchflower_seeds", "poisonous_potato")) {
            check("apart_" + seed, H2TomasPolicy.goesWithSeeds("minecraft:" + seed));
        }
        for (String crop : List.of("wheat", "potato", "carrot", "pitcher_plant", "nether_wart")) {
            check("harvest_" + crop, !H2TomasPolicy.goesWithSeeds("minecraft:" + crop));
        }

        System.out.println("PASS: H2TomasPolicyTest (" + passed + " assertions)");
    }
}
