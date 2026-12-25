package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;

/**
 * Pure Java RED->GREEN unit tests & 50-warehouse benchmark for H1 Mira Storage Planner (zero MC deps).
 */
public final class H1MiraPlannerTest {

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

    private static H1MiraPlanner.ChestRecord chest(
            String id, int x, int y, int z,
            boolean isDrop, boolean isPay, boolean isMisc,
            Set<String> exact, Set<String> cats, int maxSlots,
            List<H1MiraPlanner.ItemEntry> slots
    ) {
        return new H1MiraPlanner.ChestRecord(
                id, new H1MiraPlanner.Pos(x, y, z), isDrop, isPay, isMisc,
                exact, cats, maxSlots, new ArrayList<>(slots)
        );
    }

    private static void testZoneLimits() {
        check("zone_1x1x1", H1MiraPlanner.isValidMiraZone(1, 1, 1));
        check("zone_max_128x64x128", H1MiraPlanner.isValidMiraZone(128, 64, 128));
        check("zone_zero_reject", !H1MiraPlanner.isValidMiraZone(0, 10, 10));
        check("zone_x_129_reject", !H1MiraPlanner.isValidMiraZone(129, 10, 10));
        check("zone_y_65_reject", !H1MiraPlanner.isValidMiraZone(10, 65, 10));
        check("zone_z_129_reject", !H1MiraPlanner.isValidMiraZone(10, 10, 129));
    }

    private static void testSignParsingAndNormalization() {
        checkEq("norm_vi", "linh tinh", H1MiraPlanner.normalizeLabel("  Linh   Tinh! "));
        H1MiraPlanner.SignRule drop = H1MiraPlanner.parseSignLabels(List.of("[Đồ chung]", ""));
        check("drop_vi_detected", drop.isDropChest());
        check("drop_not_misc", !drop.isMisc());

        H1MiraPlanner.SignRule dropEn = H1MiraPlanner.parseSignLabels(List.of("DROP CHEST"));
        check("drop_en_detected", dropEn.isDropChest());

        H1MiraPlanner.SignRule misc = H1MiraPlanner.parseSignLabels(List.of("Linh tinh"));
        check("misc_vi_detected", misc.isMisc());

        H1MiraPlanner.SignRule multi = H1MiraPlanner.parseSignLabels(List.of("gỗ, đá", "redstone / thức ăn"));
        check("multi_wood", multi.categories().contains("wood"));
        check("multi_stone", multi.categories().contains("stone"));
        check("multi_redstone", multi.categories().contains("redstone"));
        check("multi_food", multi.categories().contains("food"));

        H1MiraPlanner.SignRule val = H1MiraPlanner.parseSignLabels(List.of("quý, kho báu, sách"));
        check("multi_valuables", val.categories().contains("valuables"));
        check("multi_books", val.categories().contains("books"));
    }

    private static void testDestinationPriorityAndUnmarkedSafety() {
        H1MiraPlanner.ItemEntry oak = new H1MiraPlanner.ItemEntry("minecraft:oak_log", "", 16, 64);
        var drop = chest("drop", 0, 64, 0, true, false, false, Set.of(), Set.of(), 27, List.of(oak));
        var pay = chest("pay", 1, 64, 0, false, true, false, Set.of("minecraft:oak_log"), Set.of("wood"), 27, List.of());
        var unmarked = chest("unmarked", 2, 64, 0, false, false, false, Set.of(), Set.of(), 27, List.of(oak));
        var misc = chest("misc", 3, 64, 0, false, false, true, Set.of(), Set.of(), 27, List.of());
        var catChest = chest("cat", 4, 64, 0, false, false, false, Set.of(), Set.of("wood"), 27, List.of());
        var exactChest = chest("exact", 5, 64, 0, false, false, false, Set.of("minecraft:oak_log"), Set.of(), 27, List.of());

        Set<String> woodCats = H1MiraPlanner.resolveItemCategories("minecraft:oak_log", Set.of("minecraft:logs"), Map.of());
        check("oak_has_wood_cat", woodCats.contains("wood"));

        // Exact > Category > Misc; pay/drop/unmarked never selected!
        checkEq("exact_beats_cat", "exact",
                H1MiraPlanner.chooseDestination(oak, "drop", List.of(drop, pay, unmarked, misc, catChest, exactChest), woodCats));
        checkEq("cat_beats_misc", "cat",
                H1MiraPlanner.chooseDestination(oak, "drop", List.of(drop, pay, unmarked, misc, catChest), woodCats));
        checkEq("misc_fallback", "misc",
                H1MiraPlanner.chooseDestination(oak, "drop", List.of(drop, pay, unmarked, misc), woodCats));
        checkEq("no_dest_returns_null", null,
                H1MiraPlanner.chooseDestination(oak, "drop", List.of(drop, pay, unmarked), woodCats));

        // Unmarked chest is NEVER pulled from!
        var trip = H1MiraPlanner.planNextTrip(
                new H1MiraPlanner.Pos(0, 64, 0),
                List.of(unmarked, exactChest),
                36,
                Map.of(),
                Map.of()
        );
        checkEq("unmarked_never_pulled", 0, trip.picks().size());

        // Full destination returns null
        List<H1MiraPlanner.ItemEntry> fullSlots = new ArrayList<>();
        for (int i = 0; i < 27; i++) {
            fullSlots.add(new H1MiraPlanner.ItemEntry("minecraft:oak_log", "", 64, 64));
        }
        var fullExact = chest("exact_full", 5, 64, 0, false, false, false, Set.of("minecraft:oak_log"), Set.of(), 27, fullSlots);
        checkEq("full_exact_falls_to_cat", "cat",
                H1MiraPlanner.chooseDestination(oak, "drop", List.of(drop, fullExact, catChest), woodCats));
    }

    private static void testCompactAndSortPreservesComponents() {
        List<H1MiraPlanner.ItemEntry> raw = List.of(
                new H1MiraPlanner.ItemEntry("minecraft:oak_log", "", 20, 64),
                new H1MiraPlanner.ItemEntry("minecraft:diamond_sword", "ench=sharp5", 1, 1),
                new H1MiraPlanner.ItemEntry("minecraft:oak_log", "", 50, 64),
                new H1MiraPlanner.ItemEntry("minecraft:cobblestone", "name=Lucky", 12, 64),
                new H1MiraPlanner.ItemEntry("minecraft:cobblestone", "", 10, 64),
                new H1MiraPlanner.ItemEntry("minecraft:cobblestone", "name=Lucky", 8, 64)
        );
        List<H1MiraPlanner.ItemEntry> out = H1MiraPlanner.compactAndSortSlots(raw);
        checkEq("compact_stack_count", 5, out.size());
        // Sorted by (itemId, componentKey): cobble(""), cobble("name=Lucky"), diamond_sword, oak_log(64), oak_log(6)
        checkEq("cobble_plain_10", 10, out.get(0).count());
        checkEq("cobble_lucky_20", 20, out.get(1).count());
        checkEq("oak_64", 64, out.get(3).count());
        checkEq("oak_6", 6, out.get(4).count());
    }

    private static void testFiftyRandomWarehousesBenchmarkAndConservation() {
        String[] itemPool = {
                "minecraft:oak_log", "minecraft:spruce_log", "minecraft:cobblestone", "minecraft:stone",
                "minecraft:iron_ore", "minecraft:gold_ore", "minecraft:redstone", "minecraft:repeater",
                "minecraft:bread", "minecraft:cooked_beef", "minecraft:wheat", "minecraft:carrot",
                "minecraft:diamond_sword", "minecraft:iron_pickaxe", "minecraft:ender_pearl", "minecraft:netherrack",
                "minecraft:blaze_rod", "minecraft:white_wool", "minecraft:book", "minecraft:bone",
                "minecraft:diamond", "minecraft:emerald", "minecraft:shulker_box", "minecraft:lantern"
        };
        String[] catPool = {"wood", "stone", "ores", "redstone", "food", "crops", "combat", "tools", "end", "nether", "dyes", "books", "mob_drops", "valuables"};
        Map<String, Set<String>> itemTags = new HashMap<>();
        itemTags.put("minecraft:oak_log", Set.of("minecraft:logs"));
        itemTags.put("minecraft:spruce_log", Set.of("minecraft:logs"));
        itemTags.put("minecraft:white_wool", Set.of("minecraft:wool"));

        double totalPlannerDist = 0.0;
        double totalNaiveDist = 0.0;
        int worseCount = 0;

        for (int seed = 1; seed <= 50; seed++) {
            Random rng = new Random(seed * 7919L);
            int numChests = 20 + rng.nextInt(41); // 20..60 chests
            List<H1MiraPlanner.ChestRecord> wh = new ArrayList<>();

            // Place 2 drop chests near origin
            List<H1MiraPlanner.ItemEntry> dropItems1 = new ArrayList<>();
            List<H1MiraPlanner.ItemEntry> dropItems2 = new ArrayList<>();
            int totalStacks = 200 + rng.nextInt(400); // 200..599 stacks (fits comfortably in 20..60 chests)
            for (int s = 0; s < totalStacks; s++) {
                String item = itemPool[rng.nextInt(itemPool.length)];
                String comp = "";
                int maxSt = 64;
                if (item.equals("minecraft:diamond_sword") || item.equals("minecraft:iron_pickaxe")) {
                    maxSt = 1;
                    comp = rng.nextBoolean() ? "ench=sharp" + (1 + rng.nextInt(5)) : "dmg=" + (5 + rng.nextInt(50));
                } else if (item.equals("minecraft:shulker_box")) {
                    maxSt = 1;
                    comp = "shulker_contents=hash" + rng.nextInt(5);
                } else if (rng.nextInt(15) == 0) {
                    comp = "name=Renamed_" + rng.nextInt(4);
                }
                int cnt = maxSt == 1 ? 1 : (1 + rng.nextInt(32));
                H1MiraPlanner.ItemEntry entry = new H1MiraPlanner.ItemEntry(item, comp, cnt, maxSt);
                if (s % 2 == 0) dropItems1.add(entry); else dropItems2.add(entry);
            }
            // Use large drop-chest maxSlots in sim so initial drop chests hold all generated stacks cleanly
            wh.add(chest("drop_0", 0, 64, 0, true, false, false, Set.of(), Set.of(), 600, dropItems1));
            wh.add(chest("drop_1", 1, 64, 0, true, false, false, Set.of(), Set.of(), 600, dropItems2));

            // Place aisles of destination chests clustered along realistic warehouse walls
            int rowLen = Math.max(4, numChests / 4);
            for (int c = 0; c < numChests; c++) {
                int aisle = c / rowLen;
                int offset = c % rowLen;
                int cx = 6 + aisle * 6;
                int cz = offset * 2;
                int cy = 64 + (c % 2);
                boolean isMisc = (c == numChests - 1 || c == numChests - 2);
                Set<String> exact = new HashSet<>();
                Set<String> cats = new HashSet<>();
                if (!isMisc) {
                    if (c % 2 == 0) {
                        exact.add(itemPool[c % itemPool.length]);
                    } else {
                        cats.add(catPool[c % catPool.length]);
                    }
                }
                wh.add(chest("dst_" + c, cx, cy, cz, false, false, isMisc, exact, cats, 54, List.of()));
            }

            Map<String, Integer> before = H1MiraPlanner.conservationCounts(wh, List.of());
            H1MiraPlanner.Pos bot = new H1MiraPlanner.Pos(0, 64, 0);
            double naiveDist = H1MiraPlanner.estimateOneByOneDistance(bot, wh, itemTags, Map.of());
            double plannerDist = 0.0;
            List<H1MiraPlanner.ItemEntry> escrow = new ArrayList<>();

            int trips = 0;
            while (trips < 100) {
                H1MiraPlanner.TripPlan plan = H1MiraPlanner.planNextTrip(bot, wh, 36, itemTags, Map.of());
                if (plan.picks().isEmpty()) {
                    break;
                }
                plannerDist += plan.totalWalkDistance();
                Map<String, H1MiraPlanner.ChestRecord> byId = new HashMap<>();
                for (var cr : wh) byId.put(cr.id(), cr);

                // Execute picks (descending slot indices per chest so shifts don't invalidate indexes)
                Map<String, List<H1MiraPlanner.PickOp>> bySrc = new HashMap<>();
                for (var op : plan.picks()) {
                    bySrc.computeIfAbsent(op.sourceChestId(), k -> new ArrayList<>()).add(op);
                }
                for (var e : bySrc.entrySet()) {
                    var src = byId.get(e.getKey());
                    e.getValue().sort((a, b) -> Integer.compare(b.slotIndex(), a.slotIndex()));
                    for (var op : e.getValue()) {
                        H1MiraPlanner.ItemEntry taken = src.slots().remove(op.slotIndex());
                        escrow.add(taken);
                    }
                }
                // Deposit along visitOrder
                for (String dstId : plan.visitChestOrder()) {
                    var dst = byId.get(dstId);
                    if (dst == null) continue;
                    List<H1MiraPlanner.ItemEntry> nextEscrow = new ArrayList<>();
                    for (var st : escrow) {
                        boolean belongsHere = plan.picks().stream()
                                .anyMatch(p -> p.destChestId().equals(dstId)
                                        && p.item().key().equals(st.key()));
                        if (belongsHere && dst.slots().size() < dst.maxSlots()) {
                            dst.slots().add(st);
                        } else {
                            nextEscrow.add(st);
                        }
                    }
                    escrow = nextEscrow;
                    bot = dst.pos();
                }
                // Return leftover escrow cleanly to drop_0
                if (!escrow.isEmpty()) {
                    byId.get("drop_0").slots().addAll(escrow);
                    escrow.clear();
                }
                trips++;
            }

            Map<String, Integer> after = H1MiraPlanner.conservationCounts(wh, escrow);
            checkEq("conservation_seed_" + seed, before, after);
            check("planner_not_worse_seed_" + seed + " (" + plannerDist + " > " + naiveDist + ")",
                    plannerDist <= naiveDist + 1e-6);
            if (plannerDist > naiveDist + 1e-6) worseCount++;
            totalPlannerDist += plannerDist;
            totalNaiveDist += naiveDist;
        }

        double reductionPct = (1.0 - (totalPlannerDist / Math.max(1.0, totalNaiveDist))) * 100.0;
        check("zero_worse_warehouses", worseCount == 0);
        check("avg_distance_reduction_ge_50pct (got " + String.format("%.1f%%", reductionPct) + ")",
                reductionPct >= 50.0);
        System.out.println(String.format("  [BENCH-50] avg reduction=%.1f%% (planner=%.0f vs naive=%.0f)",
                reductionPct, totalPlannerDist, totalNaiveDist));
    }

    public static void main(String[] args) {
        testZoneLimits();
        testSignParsingAndNormalization();
        testDestinationPriorityAndUnmarkedSafety();
        testCompactAndSortPreservesComponents();
        testFiftyRandomWarehousesBenchmarkAndConservation();
        System.out.println("PASS: H1MiraPlannerTest (" + passed + " assertions)");
    }
}
