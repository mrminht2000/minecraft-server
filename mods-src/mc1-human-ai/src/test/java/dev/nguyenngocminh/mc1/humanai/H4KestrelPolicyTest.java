package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

/**
 * Pure Java tests for H4 Kestrel Cartographer & Scout policy rules (zero Minecraft dependencies).
 */
public final class H4KestrelPolicyTest {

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
        // 1. Service pricing & empty map requirement
        checkEq("price_scout", 4, H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.SCOUT_HINT, 0));
        checkEq("price_explorer", 10, H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.EXPLORER_MAP, 0));
        checkEq("price_treasure", 12, H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.TREASURE_MAP, 0));
        checkEq("price_mapfill", 8, H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.MAP_FILL, 0));
        checkEq("price_guide_500", 1, H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.GUIDE, 500));
        checkEq("price_guide_501", 2, H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.GUIDE, 501));
        checkEq("price_guide_2000", 4, H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.GUIDE, 2000));
        check("needs_map_explorer", H4KestrelPolicy.requiresEmptyMap(H4KestrelPolicy.ServiceType.EXPLORER_MAP));
        check("needs_map_treasure", H4KestrelPolicy.requiresEmptyMap(H4KestrelPolicy.ServiceType.TREASURE_MAP));
        check("needs_map_fill", H4KestrelPolicy.requiresEmptyMap(H4KestrelPolicy.ServiceType.MAP_FILL));
        check("no_map_scout", !H4KestrelPolicy.requiresEmptyMap(H4KestrelPolicy.ServiceType.SCOUT_HINT));
        check("no_map_guide", !H4KestrelPolicy.requiresEmptyMap(H4KestrelPolicy.ServiceType.GUIDE));

        // 2. Unlock rules (advancement OR affinity)
        check("village_free", H4KestrelPolicy.isTargetUnlocked("minecraft:village_plains", false, 0));
        check("biome_free", H4KestrelPolicy.isTargetUnlocked("biome:minecraft:desert", false, 0));
        check("treasure_free", H4KestrelPolicy.isTargetUnlocked("minecraft:buried_treasure", false, 0));
        check("monument_locked", !H4KestrelPolicy.isTargetUnlocked("minecraft:monument", false, 29));
        check("monument_by_adv", H4KestrelPolicy.isTargetUnlocked("minecraft:monument", true, 0));
        check("monument_by_aff", H4KestrelPolicy.isTargetUnlocked("minecraft:monument", false, 30));
        check("fortress_locked", !H4KestrelPolicy.isTargetUnlocked("minecraft:fortress", false, 39));
        check("fortress_by_aff", H4KestrelPolicy.isTargetUnlocked("minecraft:fortress", false, 40));
        check("stronghold_locked", !H4KestrelPolicy.isTargetUnlocked("minecraft:stronghold", false, 59));
        check("stronghold_by_aff", H4KestrelPolicy.isTargetUnlocked("minecraft:stronghold", false, 60));
        check("endcity_locked", !H4KestrelPolicy.isTargetUnlocked("minecraft:end_city", false, 79));
        check("endcity_by_adv", H4KestrelPolicy.isTargetUnlocked("minecraft:end_city", true, 0));
        check("endcity_by_aff", H4KestrelPolicy.isTargetUnlocked("minecraft:end_city", false, 80));

        // Required advancements & dimensions
        checkEq("adv_monument", "minecraft:story/mine_diamond", H4KestrelPolicy.requiredAdvancement("minecraft:monument"));
        checkEq("adv_bastion", "minecraft:story/enter_the_nether", H4KestrelPolicy.requiredAdvancement("minecraft:bastion_remnant"));
        checkEq("adv_stronghold", "minecraft:nether/obtain_blaze_rod", H4KestrelPolicy.requiredAdvancement("minecraft:stronghold"));
        checkEq("adv_endcity", "minecraft:end/kill_dragon", H4KestrelPolicy.requiredAdvancement("minecraft:end_city"));
        checkEq("dim_fortress", "minecraft:the_nether", H4KestrelPolicy.dimensionForTarget("minecraft:fortress"));
        checkEq("dim_endcity", "minecraft:the_end", H4KestrelPolicy.dimensionForTarget("minecraft:end_city"));
        checkEq("dim_mansion", "minecraft:overworld", H4KestrelPolicy.dimensionForTarget("minecraft:mansion"));

        // 3. Travel modes & clamped duration [180s, 1200s]
        checkEq("mode_foot", H4KestrelPolicy.TravelMode.FOOT_BOAT, H4KestrelPolicy.selectTravelMode(0, false));
        checkEq("mode_horse", H4KestrelPolicy.TravelMode.HORSE, H4KestrelPolicy.selectTravelMode(15, false));
        checkEq("mode_elytra_adv", H4KestrelPolicy.TravelMode.ELYTRA, H4KestrelPolicy.selectTravelMode(0, true));
        checkEq("mode_elytra_aff", H4KestrelPolicy.TravelMode.ELYTRA, H4KestrelPolicy.selectTravelMode(80, false));
        checkEq("dur_min_180", 180, H4KestrelPolicy.tripDurationSeconds(100, H4KestrelPolicy.TravelMode.ELYTRA));
        checkEq("dur_max_1200", 1200, H4KestrelPolicy.tripDurationSeconds(10_000, H4KestrelPolicy.TravelMode.FOOT_BOAT));
        checkEq("dur_mid_horse", 400, H4KestrelPolicy.tripDurationSeconds(1800, H4KestrelPolicy.TravelMode.HORSE));

        // 4. Deterministic ±150m offset rounded to 100m (10 identical calls -> same result!)
        int d0 = H4KestrelPolicy.fuzzyRoundedDistance("Alice", "minecraft:monument", 1234);
        check("fuzzy_in_range", d0 >= 1000 && d0 <= 1500 && (d0 % 100 == 0));
        for (int i = 0; i < 10; i++) {
            checkEq("fuzzy_det_" + i, d0, H4KestrelPolicy.fuzzyRoundedDistance("Alice", "minecraft:monument", 1234));
        }
        checkEq("fuzzy_case_insensitive", d0, H4KestrelPolicy.fuzzyRoundedDistance("alice", "monument", 1234));

        // 5. Compass direction, refund, throttles, guide wait, God restriction
        checkEq("dir_north", "North", H4KestrelPolicy.compassDirection(0, -100));
        checkEq("dir_east", "East", H4KestrelPolicy.compassDirection(100, 0));
        checkEq("dir_se", "Southeast", H4KestrelPolicy.compassDirection(100, 100));
        checkEq("refund_10_to_9", 9, H4KestrelPolicy.refundIfNotFound(10));
        checkEq("refund_4_to_3", 3, H4KestrelPolicy.refundIfNotFound(4));
        checkEq("refund_1_to_0", 0, H4KestrelPolicy.refundIfNotFound(1));
        check("locate_throttle_block", !H4KestrelPolicy.canRunLocate(10_000L, 69_999L));
        check("locate_throttle_ok", H4KestrelPolicy.canRunLocate(10_000L, 70_000L));
        check("mapfill_pause_high_mspt", !H4KestrelPolicy.canFillMapChunk(40.1));
        check("mapfill_ok", H4KestrelPolicy.canFillMapChunk(39.5));
        // Three maps at once: 2 chunks per second together, shared evenly
        java.util.Map<String, Long> lastFill = new java.util.HashMap<>(java.util.Map.of("a", 0L, "b", 0L, "c", 0L));
        java.util.Map<String, Integer> filled = new java.util.HashMap<>();
        long lastAny = 0L;
        for (long tick = 1L; tick <= 600L; tick++) {
            String id = H4KestrelPolicy.nextMapFill(lastFill, tick - lastAny);
            if (id == null) continue;
            lastAny = tick;
            lastFill.put(id, tick);
            filled.merge(id, 1, Integer::sum);
        }
        checkEq("mapfill_2_per_second_shared", java.util.Map.of("a", 20, "b", 20, "c", 20), filled);
        checkEq("mapfill_none_open", null, H4KestrelPolicy.nextMapFill(java.util.Map.of(), 1_000L));
        check("items_alive", H4KestrelPolicy.canTakeItems(true, false, false));
        check("items_dead", !H4KestrelPolicy.canTakeItems(false, false, false));
        check("items_creative", !H4KestrelPolicy.canTakeItems(true, true, false));
        check("items_spectator", !H4KestrelPolicy.canTakeItems(true, false, true));
        check("guide_wait_25m", H4KestrelPolicy.shouldGuideWait(25.0));
        check("guide_move_24m", !H4KestrelPolicy.shouldGuideWait(24.0));
        check("guide_noprog_119", !H4KestrelPolicy.shouldGuideProgressBlink(119));
        check("guide_noprog_120", H4KestrelPolicy.shouldGuideProgressBlink(120));
        check("guide_net_prog_init", H4KestrelPolicy.hasGuideNetProgress(Double.POSITIVE_INFINITY, 2000.0));
        check("guide_net_prog_yes", H4KestrelPolicy.hasGuideNetProgress(100.0, 98.0));
        check("guide_net_prog_no", !H4KestrelPolicy.hasGuideNetProgress(100.0, 98.1));
        check("god_allowed_biome", H4KestrelPolicy.isAllowedForGodWhenKestrelOn("biome", "minecraft:desert"));
        check("god_allowed_village", H4KestrelPolicy.isAllowedForGodWhenKestrelOn("structure", "minecraft:village_plains"));
        check("god_blocked_endcity", !H4KestrelPolicy.isAllowedForGodWhenKestrelOn("structure", "minecraft:end_city"));
        check("god_blocked_monument", !H4KestrelPolicy.isAllowedForGodWhenKestrelOn("structure", "minecraft:monument"));

        // 6. Dimension scaling 1:8, floor on negatives, no link with the End
        String ow = "minecraft:overworld";
        String nether = "minecraft:the_nether";
        String end = "minecraft:the_end";
        checkEq("scale_same", 803, H4KestrelPolicy.scaleCoord(803, ow, ow));
        checkEq("scale_to_nether", 100, H4KestrelPolicy.scaleCoord(803, ow, nether));
        checkEq("scale_to_nether_negative", -101, H4KestrelPolicy.scaleCoord(-803, ow, nether));
        checkEq("scale_from_nether", -800, H4KestrelPolicy.scaleCoord(-100, nether, ow));
        checkEq("scale_end", 0, H4KestrelPolicy.scaleCoord(5000, ow, end));
        checkEq("scale_inside_end", 5000, H4KestrelPolicy.scaleCoord(5000, end, end));

        // 7. Refund debt: a full inventory in the middle never pays twice or loses coins
        checkEq("owed_all_taken", 0, H4KestrelPolicy.stillOwed(9, 9, 0));
        checkEq("owed_part_taken", 4, H4KestrelPolicy.stillOwed(9, 9, 4));
        checkEq("owed_none_taken", 9, H4KestrelPolicy.stillOwed(9, 9, 9));
        checkEq("owed_second_stack", 30, H4KestrelPolicy.stillOwed(94, 64, 0));
        checkEq("owed_bad_leftover", 9, H4KestrelPolicy.stillOwed(9, 9, 50));
        int owed = 11;
        int given = 0;
        for (int room : new int[]{0, 3, 0, 0, 5, 64}) {
            int took = Math.min(room, owed);
            given += took;
            owed = H4KestrelPolicy.stillOwed(owed, owed, owed - took);
        }
        checkEq("owed_total_given", 11, given);
        checkEq("owed_nothing_left", 0, owed);
        checkEq("prop_full", 4, H4KestrelPolicy.proportionalRefund(4, 2000, 2000));
        checkEq("prop_half", 2, H4KestrelPolicy.proportionalRefund(4, 1000, 2000));
        checkEq("prop_rounds_for_player", 1, H4KestrelPolicy.proportionalRefund(1, 1, 500));
        checkEq("prop_done", 0, H4KestrelPolicy.proportionalRefund(4, 0, 2000));
        checkEq("prop_never_more_than_paid", 4, H4KestrelPolicy.proportionalRefund(4, 9000, 2000));

        // 8. Guide queue: offline owners are skipped, a running guide is not interrupted
        H4KestrelPolicy.GuideSlot oldOffline = new H4KestrelPolicy.GuideSlot("a", false, 1L);
        H4KestrelPolicy.GuideSlot oldOnline = new H4KestrelPolicy.GuideSlot("a", true, 1L);
        H4KestrelPolicy.GuideSlot second = new H4KestrelPolicy.GuideSlot("b", true, 2L);
        H4KestrelPolicy.GuideSlot third = new H4KestrelPolicy.GuideSlot("c", true, 3L);
        checkEq("guide_skips_offline", "b", H4KestrelPolicy.nextGuide(List.of(third, oldOffline, second), null));
        checkEq("guide_leaves_offline_current", "b", H4KestrelPolicy.nextGuide(List.of(oldOffline, second), "a"));
        checkEq("guide_keeps_current", "b", H4KestrelPolicy.nextGuide(List.of(oldOnline, second), "b"));
        checkEq("guide_fifo", "a", H4KestrelPolicy.nextGuide(List.of(second, oldOnline), null));
        checkEq("guide_none", null, H4KestrelPolicy.nextGuide(List.of(oldOffline), "a"));
        checkEq("guide_limit_2000", 30_000L, H4KestrelPolicy.guideTimeLimitTicks(2000));
        checkEq("guide_limit_min", 6_000L, H4KestrelPolicy.guideTimeLimitTicks(0));
        checkEq("guide_cost_config", 3, H4KestrelPolicy.guideCost(501, 250));

        // 9. Idle logout, pruning, slow search
        check("idle_no_trip_waits_a_game_day", !H4KestrelPolicy.shouldIdleLogout(23_999, false, true));
        check("idle_no_trip_then_leaves", H4KestrelPolicy.shouldIdleLogout(24_000, false, false));
        check("idle_trip_near_399_stays", !H4KestrelPolicy.shouldIdleLogout(399, true, false));
        check("idle_trip_near_400_leaves", H4KestrelPolicy.shouldIdleLogout(400, true, false));
        check("idle_trip_far_100_leaves", H4KestrelPolicy.shouldIdleLogout(100, true, true));
        check("prune_open_never", !H4KestrelPolicy.canPrune(false, 0L, Long.MAX_VALUE));
        check("prune_59m_keep", !H4KestrelPolicy.canPrune(true, 0L, 3_599_999L));
        check("prune_1h", H4KestrelPolicy.canPrune(true, 0L, 3_600_000L));
        check("locate_4999_ok", !H4KestrelPolicy.isLocateTooSlow(4_999L));
        check("locate_5000_slow", H4KestrelPolicy.isLocateTooSlow(5_000L));

        // 10. Player lines in both languages, never a raw id
        for (boolean vi : new boolean[]{false, true}) {
            for (String target : H4KestrelPolicy.KESTREL_STRUCTURES) {
                String name = H4KestrelPolicy.placeName(vi, target);
                check("place_not_raw_" + target, !name.contains(":") && !name.contains("_"));
                if (vi) check("place_translated_" + target, !name.equals(H4KestrelPolicy.placeName(false, target)));
            }
            check("biome_not_raw", !H4KestrelPolicy.placeName(vi, "biome:minecraft:dark_forest").contains(":"));
        }
        checkEq("hint_en", "Kestrel: fortress lies roughly 300 blocks to the East in the Nether.", H4KestrelPolicy.text(false, "hint",
                H4KestrelPolicy.placeName(false, "minecraft:fortress"), 300, "East", H4KestrelPolicy.dimensionSuffix(false, nether)));
        checkEq("hint_vi", "Kestrel: sa mạc nằm cách chừng 300 khối về hướng Đông Bắc.", H4KestrelPolicy.text(true, "hint",
                H4KestrelPolicy.placeName(true, "biome:minecraft:desert"), 300, H4KestrelPolicy.directionName(true, "Northeast"),
                H4KestrelPolicy.dimensionSuffix(true, ow)));
        checkEq("refund_text_en", "9 Emeralds and the empty map", H4KestrelPolicy.refundText(false, 9, true));
        checkEq("refund_text_one", "1 Emerald", H4KestrelPolicy.refundText(false, 1, false));
        for (String key : new String[]{"map", "arrived", "guide_wait", "not_found_none"}) {
            check("text_one_arg_" + key, H4KestrelPolicy.text(true, key, "X").contains("X"));
        }
        for (String key : new String[]{"not_found", "guide_timeout", "cancelled", "guide_dimension"}) {
            String line = H4KestrelPolicy.text(true, key, "X", "Y");
            check("text_two_args_" + key, line.contains("X") && line.contains("Y"));
        }

        System.out.println("PASS: H4KestrelPolicyTest (" + passed + " assertions)");
    }
}
