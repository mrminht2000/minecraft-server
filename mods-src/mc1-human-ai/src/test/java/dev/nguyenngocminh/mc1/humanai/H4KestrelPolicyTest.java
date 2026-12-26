package dev.nguyenngocminh.mc1.humanai;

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

        System.out.println("PASS: H4KestrelPolicyTest (" + passed + " assertions)");
    }
}
