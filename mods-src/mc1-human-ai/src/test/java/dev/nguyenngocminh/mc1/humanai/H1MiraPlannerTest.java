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
        for (String rest : List.of("everything else", "Everything", "rest", "mọi thứ khác", "thứ còn lại", "do con lai")) {
            if (!H1MiraPlanner.parseSignLabels(List.of(rest, "", "", "")).isMisc()) throw new AssertionError("not misc: " + rest);
        }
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

    private static void testOrdinarySignsAreNotLabels() {
        H1MiraPlanner.SignRule none = new H1MiraPlanner.SignRule(false, false, Set.of());
        for (String sign : List.of(
                "Đây là kho Minh", "Đồ đã xong", "Phòng chung", "Nhà của Lan", "Cửa hàng ca đêm", "là", "đã", "cà",
                "Kho Minh", "Rương của Vân", "Van", "Private", "Keep out", "Not the end yet", "Do not go here"
        )) {
            checkEq("ordinary_sign <" + sign + ">", none, H1MiraPlanner.parseSignLabels(List.of(sign, "", "", "")));
        }
        for (List<String> own : List.of(List.of("Phòng chung", "", "", ""), List.of("", "Keep out", "", ""))) {
            check("own_text_is_kept " + own, !H1MiraPlanner.mayRewriteSign(own));
        }
        for (List<String> free : List.of(List.of("", " ", "", ""), List.of("gỗ, đá", "", "", ""), List.of("Drop", "", "", ""), List.of("misc", "", "", ""))) {
            check("sign_may_be_rewritten " + free, H1MiraPlanner.mayRewriteSign(free));
        }
        checkEq("ordinary_two_lines", none, H1MiraPlanner.parseSignLabels(List.of("Phòng", "chung", "của làng", "")));
        // Accents decide: with accents on the sign "da" is leather, without any accents it is how people type "đá"
        checkEq("da_is_leather", Set.of("wood"), H1MiraPlanner.parseSignLabels(List.of("gỗ, da")).categories());
        checkEq("plain_typing", Set.of("wood", "stone"), H1MiraPlanner.parseSignLabels(List.of("go, da")).categories());
        checkEq("decomposed_accents", Set.of("stone"), H1MiraPlanner.parseSignLabels(List.of("đa\u0301")).categories());
        checkEq("list_words", Set.of("wood", "stone"), H1MiraPlanner.parseSignLabels(List.of("Wood and stone")).categories());
        checkEq("chest_prefix", Set.of("wood"), H1MiraPlanner.parseSignLabels(List.of("Rương gỗ")).categories());
        checkEq("treasure_not_prefix", Set.of("valuables"), H1MiraPlanner.parseSignLabels(List.of("Kho báu")).categories());
    }

    private static void testLabelsFromChat() {
        checkEq("chat_vi", List.of("gỗ", "đá"), H1MiraPlanner.extractLabels("@mira rương này để gỗ và đá nhé"));
        checkEq("chat_vi_phrase", List.of("thức ăn", "linh tinh"), H1MiraPlanner.extractLabels("để thức ăn, linh tinh"));
        checkEq("chat_en", List.of("wood", "mob drops"), H1MiraPlanner.extractLabels("This chest is for wood and mob drops"));
        checkEq("chat_nothing", List.of(), H1MiraPlanner.extractLabels("đây là nhà của Minh"));
        List<String> drop = H1MiraPlanner.signLines(H1MiraPlanner.extractLabels("Đồ chung|Drop Chest"));
        check("chat_drop", H1MiraPlanner.parseSignLabels(drop).isDropChest());
        // Whatever Mira writes must read back as the same labels, with no line longer than a sign
        for (String cat : List.of("wood", "stone", "ores", "redstone", "food", "crops", "tools", "armor", "combat", "nether",
                "end", "brewing", "dyes", "mob_drops", "books", "building", "valuables", "plants", "ocean", "transport")) {
            List<String> lines = H1MiraPlanner.signLines(H1MiraPlanner.extractLabels(cat));
            check("line_fits <" + lines.get(0) + ">", lines.get(0).length() <= 15);
            checkEq("roundtrip_" + cat, Set.of(cat), H1MiraPlanner.parseSignLabels(lines).categories());
        }
        List<String> many = H1MiraPlanner.signLines(H1MiraPlanner.extractLabels("gỗ, đá, redstone, thức ăn, nông sản, công cụ"));
        checkEq("four_lines", 4, many.size());
        checkEq("six_labels_kept", 6, H1MiraPlanner.parseSignLabels(many).categories().size());
    }

    /** Runs whole trips the way MiraStorageManager does, on plain slot arrays. */
    private static final class Warehouse {
        final Map<String, H1MiraPlanner.ChestRecord> layout = new java.util.LinkedHashMap<>();
        final Map<String, H1MiraPlanner.ItemEntry[]> slots = new HashMap<>();
        final List<H1MiraPlanner.ItemEntry> escrow = new ArrayList<>();
        final H1MiraPlanner.TripLedger ledger = new H1MiraPlanner.TripLedger();
        /** chest id + item key of every delivery. */
        final Set<String> delivered = new HashSet<>();
        int charged = 0;
        int stacksReturned = 0;
        Runnable afterPlan = () -> { };
        Runnable afterTake = () -> { };

        void add(String id, int x, boolean drop, boolean misc, Set<String> exact, Set<String> cats, int size, H1MiraPlanner.ItemEntry... items) {
            layout.put(id, chest(id, x, 64, 0, drop, false, misc, exact, cats, size, List.of()));
            H1MiraPlanner.ItemEntry[] arr = new H1MiraPlanner.ItemEntry[size];
            System.arraycopy(items, 0, arr, 0, items.length);
            slots.put(id, arr);
        }

        List<H1MiraPlanner.ChestRecord> scan() {
            List<H1MiraPlanner.ChestRecord> out = new ArrayList<>();
            for (var c : layout.values()) {
                List<H1MiraPlanner.ItemEntry> filled = new ArrayList<>();
                for (var st : slots.get(c.id())) if (st != null) filled.add(st);
                out.add(new H1MiraPlanner.ChestRecord(c.id(), c.pos(), c.isDrop(), false, c.isMisc(), c.exactItems(), c.categories(), c.maxSlots(), filled));
            }
            return out;
        }

        Map<String, Integer> counts() {
            return H1MiraPlanner.conservationCounts(scan(), escrow);
        }

        int count(String chestId, String itemId) {
            int n = 0;
            for (var st : slots.get(chestId)) if (st != null && st.itemId().equals(itemId)) n += st.count();
            return n;
        }

        /** Same rules as a vanilla container: top up partial stacks, then use empty slots. Returns what is left. */
        int put(String chestId, H1MiraPlanner.ItemEntry item, int count) {
            H1MiraPlanner.ItemEntry[] arr = slots.get(chestId);
            for (int pass = 0; pass < 2; pass++) {
                for (int i = 0; i < arr.length && count > 0; i++) {
                    boolean usable = pass == 0 ? arr[i] != null && arr[i].key().equals(item.key()) : arr[i] == null;
                    if (!usable) continue;
                    int have = arr[i] == null ? 0 : arr[i].count();
                    int n = Math.min(item.maxStackSize() - have, count);
                    if (n <= 0) continue;
                    arr[i] = new H1MiraPlanner.ItemEntry(item.itemId(), item.componentKey(), have + n, item.maxStackSize());
                    count -= n;
                }
            }
            return count;
        }

        /** Returns false when there was nothing to do. */
        boolean trip() {
            H1MiraPlanner.TripPlan plan = H1MiraPlanner.planNextTrip(new H1MiraPlanner.Pos(0, 64, 0), scan(), 36, Map.of(), Map.of());
            if (plan.picks().isEmpty()) return false;
            afterPlan.run();
            for (var op : plan.picks()) {
                H1MiraPlanner.ItemEntry[] src = slots.get(op.sourceChestId());
                int slot = H1MiraPlanner.findLiveSlot(java.util.Arrays.asList(src), op.item());
                if (slot < 0) continue;
                H1MiraPlanner.ItemEntry st = src[slot];
                int take = Math.min(st.count(), op.item().count());
                escrow.add(new H1MiraPlanner.ItemEntry(st.itemId(), st.componentKey(), take, st.maxStackSize()));
                src[slot] = take == st.count() ? null
                        : new H1MiraPlanner.ItemEntry(st.itemId(), st.componentKey(), st.count() - take, st.maxStackSize());
                ledger.took(op.destChestId(), op.item().key(), take);
                charged++;
            }
            afterTake.run();
            for (String dst : plan.visitChestOrder()) {
                List<H1MiraPlanner.ItemEntry> carried = new ArrayList<>(escrow);
                escrow.clear();
                for (var st : carried) {
                    int here = ledger.claim(dst, st.key(), st.count());
                    int over = here == 0 ? 0 : put(dst, st, here);
                    if (here > 0) delivered.add(dst + " " + st.itemId());
                    if (over > 0) ledger.notDelivered(dst, st.key(), over);
                    int keep = st.count() - here + over;
                    if (keep > 0) escrow.add(new H1MiraPlanner.ItemEntry(st.itemId(), st.componentKey(), keep, st.maxStackSize()));
                }
            }
            charged -= ledger.openStacks();
            stacksReturned += ledger.openStacks();
            ledger.clear();
            for (var c : layout.values()) {
                if (!c.isDrop()) continue;
                List<H1MiraPlanner.ItemEntry> carried = new ArrayList<>(escrow);
                escrow.clear();
                for (var st : carried) {
                    int over = put(c.id(), st, st.count());
                    if (over > 0) escrow.add(new H1MiraPlanner.ItemEntry(st.itemId(), st.componentKey(), over, st.maxStackSize()));
                }
            }
            return true;
        }
    }

    private static H1MiraPlanner.ItemEntry item(String id, int count) {
        return new H1MiraPlanner.ItemEntry("minecraft:" + id, "", count, 64);
    }

    private static void testDeliveredToThePlannedChest() {
        // The misc chest stands right next to the drop chest, so it is on the way to everything else
        Warehouse w = new Warehouse();
        w.add("drop", 0, true, false, Set.of(), Set.of(), 27, item("oak_log", 16), item("cobblestone", 32), item("slime_ball", 5), item("diamond", 3));
        w.add("misc", 1, false, true, Set.of(), Set.of(), 27);
        w.add("wood", 2, false, false, Set.of(), Set.of("wood"), 27);
        w.add("stone", 3, false, false, Set.of(), Set.of("stone"), 27);
        w.add("dia", 20, false, false, Set.of("minecraft:diamond"), Set.of(), 27);
        check("trip", w.trip());
        checkEq("log_in_wood", 16, w.count("wood", "minecraft:oak_log"));
        checkEq("cobble_in_stone", 32, w.count("stone", "minecraft:cobblestone"));
        checkEq("diamond_in_exact", 3, w.count("dia", "minecraft:diamond"));
        checkEq("rest_in_misc", 5, w.count("misc", "minecraft:slime_ball"));
        checkEq("misc_only_slime", Set.of("minecraft:slime_ball|"), H1MiraPlanner.conservationCounts(
                w.scan().stream().filter(c -> c.id().equals("misc")).toList(), List.of()).keySet());
        checkEq("four_stacks_charged", 4, w.charged);
        check("nothing_left_to_do", !w.trip());
    }

    private static void testNearlyFullDestination() {
        // Room is counted in items: 4 free places do not take a stack of 64
        Warehouse w = new Warehouse();
        w.add("drop", 0, true, false, Set.of(), Set.of(), 27, item("cobblestone", 64));
        w.add("stone", 3, false, false, Set.of(), Set.of("stone"), 2, item("cobblestone", 60), item("stone", 64));
        check("no_trip_when_it_does_not_fit", !w.trip());
        checkEq("no_charge_when_nothing_fits", 0, w.charged);

        w.add("misc", 6, false, true, Set.of(), Set.of(), 27);
        check("overflow_goes_to_misc", w.trip());
        checkEq("misc_has_it_all", 64, w.count("misc", "minecraft:cobblestone"));
        checkEq("one_stack_charged", 1, w.charged);

        // Three stacks of 30 fit where two of them share one free slot plus the 34 places left in a partial stack
        Warehouse p = new Warehouse();
        p.add("drop", 0, true, false, Set.of(), Set.of(), 27, item("cobblestone", 30), item("cobblestone", 30), item("cobblestone", 30), item("cobblestone", 30));
        p.add("stone", 3, false, false, Set.of(), Set.of("stone"), 2, item("cobblestone", 30));
        check("partial_trip", p.trip());
        checkEq("filled_to_120", 120, p.count("stone", "minecraft:cobblestone"));
        checkEq("three_charged", 3, p.charged);
        checkEq("none_returned", 0, p.stacksReturned);
        check("last_one_stays", !p.trip());
        checkEq("left_in_drop", 30, p.count("drop", "minecraft:cobblestone"));
    }

    private static void testChestFilledWhileCarrying() {
        Warehouse w = new Warehouse();
        w.add("drop", 0, true, false, Set.of(), Set.of(), 27, item("cobblestone", 40), item("cobblestone", 40), item("oak_log", 8));
        w.add("stone", 3, false, false, Set.of(), Set.of("stone"), 2);
        w.add("wood", 9, false, false, Set.of(), Set.of("wood"), 2);
        // A player drops 64 dirt and 10 cobblestone into the chest after the stacks were taken
        w.afterTake = () -> {
            w.put("stone", item("dirt", 64), 64);
            w.put("stone", item("cobblestone", 10), 10);
            w.afterTake = () -> { };
        };
        Map<String, Integer> before = w.counts();
        before.merge("minecraft:dirt|", 64, Integer::sum);
        before.merge("minecraft:cobblestone|", 10, Integer::sum);
        check("trip", w.trip());
        checkEq("conserved", before, w.counts());
        checkEq("stone_full", 64, w.count("stone", "minecraft:cobblestone"));
        checkEq("rest_back_in_drop", 26, w.count("drop", "minecraft:cobblestone"));
        // 40 + 14 went in, 26 came back: that stack is not charged; the log and the first stack are
        checkEq("returned_not_charged", 2, w.charged);
        check("no_second_attempt", !w.trip());
        checkEq("still_not_charged", 2, w.charged);
    }

    private static void testVanishedAndChangedSource() {
        Warehouse gone = new Warehouse();
        gone.add("drop", 0, true, false, Set.of(), Set.of(), 27, item("cobblestone", 40));
        gone.add("stone", 3, false, false, Set.of(), Set.of("stone"), 27);
        gone.afterPlan = () -> gone.slots.get("drop")[0] = null;
        check("trip", gone.trip());
        checkEq("nothing_charged", 0, gone.charged);
        checkEq("nothing_appears", Map.of(), gone.counts());
        check("rescan_stops_the_loop", !gone.trip());

        // The stack grew from 10 to 64 while there is room for 12 only: take what was planned, not more
        Warehouse grew = new Warehouse();
        grew.add("drop", 0, true, false, Set.of(), Set.of(), 27, item("cobblestone", 10));
        grew.add("stone", 3, false, false, Set.of(), Set.of("stone"), 1, item("cobblestone", 52));
        grew.afterPlan = () -> {
            grew.slots.get("drop")[0] = item("cobblestone", 64);
            grew.afterPlan = () -> { };
        };
        check("trip", grew.trip());
        checkEq("took_only_planned", 62, grew.count("stone", "minecraft:cobblestone"));
        checkEq("rest_untouched", 54, grew.count("drop", "minecraft:cobblestone"));
        checkEq("no_return", 0, grew.stacksReturned);

        // Same item with other components is a different item
        checkEq("components_differ", -1, H1MiraPlanner.findLiveSlot(
                List.of(new H1MiraPlanner.ItemEntry("minecraft:stone", "name=A", 5, 64)), item("stone", 5)));
        checkEq("same_count_first", 1, H1MiraPlanner.findLiveSlot(List.of(item("stone", 9), item("stone", 5)), item("stone", 5)));
    }

    private static void testRandomWarehousesNeverLoseMisplaceOrOvercharge() {
        String[] ids = {"oak_log", "cobblestone", "redstone", "bread", "diamond", "slime_ball"};
        String[] cats = {"wood", "stone", "redstone", "food", "valuables"};
        for (int seed = 1; seed <= 300; seed++) {
            Random rng = new Random(seed);
            Warehouse w = new Warehouse();
            H1MiraPlanner.ItemEntry[] stock = new H1MiraPlanner.ItemEntry[27];
            for (int i = 0; i < stock.length; i++) {
                String id = "minecraft:" + ids[rng.nextInt(ids.length)];
                stock[i] = new H1MiraPlanner.ItemEntry(id, rng.nextInt(6) == 0 ? "name=x" : "", 1 + rng.nextInt(64), 64);
            }
            w.add("drop", 0, true, false, Set.of(), Set.of(), 27, stock);
            for (int c = 0; c < 6; c++) {
                boolean misc = c == 0 && rng.nextBoolean();
                Set<String> cat = misc ? Set.of() : Set.of(cats[rng.nextInt(cats.length)]);
                w.add("c" + c, 1 + rng.nextInt(30), false, misc, Set.of(), cat, 1 + rng.nextInt(6),
                        item(ids[rng.nextInt(ids.length)], 1 + rng.nextInt(64)));
            }
            boolean interfere = seed % 2 == 0;
            Map<String, Integer> expected = w.counts();
            if (interfere) {
                w.afterPlan = () -> {
                    int slot = rng.nextInt(27);
                    H1MiraPlanner.ItemEntry st = w.slots.get("drop")[slot];
                    if (st != null) {
                        expected.merge(st.key(), -st.count(), Integer::sum);
                        w.slots.get("drop")[slot] = null;
                    }
                };
                w.afterTake = () -> {
                    int over = w.put("c" + rng.nextInt(6), item("dirt", 64), 64);
                    if (over < 64) expected.merge("minecraft:dirt|", 64 - over, Integer::sum);
                };
            }
            int trips = 0;
            while (w.trip()) check("ends_seed_" + seed, ++trips < 60);
            expected.values().removeIf(n -> n == 0);
            checkEq("conserved_seed_" + seed, expected, w.counts());
            if (!interfere) checkEq("plan_always_fits_seed_" + seed, 0, w.stacksReturned);
            for (String d : w.delivered) {
                H1MiraPlanner.ChestRecord dst = w.layout.get(d.substring(0, d.indexOf(' ')));
                Set<String> itemCats = H1MiraPlanner.resolveItemCategories(d.substring(d.indexOf(' ') + 1), Set.of(), Map.of());
                check("right_chest_seed_" + seed + " " + d,
                        dst.isMisc() || dst.categories().stream().anyMatch(itemCats::contains));
            }
        }
    }

    private static void testFiveHundredChestsPlannedInSlices() {
        String[] ids = {"oak_log", "cobblestone", "redstone", "bread", "diamond", "slime_ball", "iron_ore", "book", "bone", "wheat"};
        String[] cats = {"wood", "stone", "redstone", "food", "valuables", "ores", "books", "mob_drops", "crops"};
        Random rng = new Random(5);
        List<H1MiraPlanner.ChestRecord> wh = new ArrayList<>();
        for (int c = 0; c < 500; c++) {
            List<H1MiraPlanner.ItemEntry> stock = new ArrayList<>();
            for (int i = 0; i < 40; i++) stock.add(item(ids[rng.nextInt(ids.length)], 1 + rng.nextInt(64)));
            wh.add(chest("c" + c, (c % 25) * 2, 64 + c / 250, (c / 25 % 10) * 3, c < 20, false, c >= 450, Set.of(),
                    c < 20 || c >= 450 ? Set.of() : Set.of(cats[c % cats.length]), 54, stock));
        }
        H1MiraPlanner.Pos bot = new H1MiraPlanner.Pos(0, 64, 0);
        H1MiraPlanner.TripPlan whole = H1MiraPlanner.planNextTrip(bot, wh, 36, Map.of(), Map.of());
        checkEq("full_load", 36, whole.picks().size());
        // Best of several runs, so a pause of the test machine does not count as a slow slice
        double bestWorstMs = Double.MAX_VALUE;
        int slices = 0;
        for (int run = 0; run < 12; run++) {
            H1MiraPlanner.TripPlanner planner = new H1MiraPlanner.TripPlanner(bot, wh, 36, Map.of(), Map.of());
            double worstMs = 0;
            boolean done = false;
            slices = 0;
            while (!done) {
                long t0 = System.nanoTime();
                done = planner.advance(t0 + 2_500_000L);
                worstMs = Math.max(worstMs, (System.nanoTime() - t0) / 1e6);
                slices++;
            }
            checkEq("slices_give_the_same_plan", whole, planner.plan());
            bestWorstMs = Math.min(bestWorstMs, worstMs);
        }
        check("slice_under_5ms (" + bestWorstMs + ")", bestWorstMs < 5.0);
        System.out.println(String.format("  [BENCH-500] worst slice %.2f ms, %d slices", bestWorstMs, slices));
    }

    private static void testIdleReason() {
        checkEq("idle_nothing_waits", "", H1MiraPlanner.idleReason(0, false));
        checkEq("idle_no_labels", "no_labels", H1MiraPlanner.idleReason(0, true));
        checkEq("idle_no_room", "no_room", H1MiraPlanner.idleReason(3, true));
    }

    public static void main(String[] args) {
        testIdleReason();
        testOrdinarySignsAreNotLabels();
        testLabelsFromChat();
        testDeliveredToThePlannedChest();
        testNearlyFullDestination();
        testChestFilledWhileCarrying();
        testVanishedAndChangedSource();
        testRandomWarehousesNeverLoseMisplaceOrOvercharge();
        testFiveHundredChestsPlannedInSlices();
        testZoneLimits();
        testSignParsingAndNormalization();
        testDestinationPriorityAndUnmarkedSafety();
        testCompactAndSortPreservesComponents();
        testFiftyRandomWarehousesBenchmarkAndConservation();
        System.out.println("PASS: H1MiraPlannerTest (" + passed + " assertions)");
    }
}
