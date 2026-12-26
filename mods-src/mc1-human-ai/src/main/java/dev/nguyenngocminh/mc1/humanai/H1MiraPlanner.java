package dev.nguyenngocminh.mc1.humanai;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Pure Java planning & categorization engine for H1 Mira Storage Sorter (zero MC dependencies).
 *
 * Implements:
 * - Zone validation (<= 128x64x128)
 * - Bilingual EN/VI sign parsing & vanilla-tag/custom-map categorization
 * - Exact > Category > Misc destination selection (never pulls from unmarked chests)
 * - 4.5-block standpoint clustering
 * - Full-load (up to 36-slot) fewest-standpoint batching + Nearest-Neighbor + 2-Opt routing
 * - Component-safe slot compaction & deterministic sorting
 */
public final class H1MiraPlanner {

    public static final int MAX_ZONE_X = 128;
    public static final int MAX_ZONE_Y = 64;
    public static final int MAX_ZONE_Z = 128;
    public static final int MAX_CARRY_SLOTS = 36;
    public static final double DEFAULT_REACH_BLOCKS = 4.5;

    public record Pos(int x, int y, int z) {
        public double distTo(Pos o) {
            double dx = x - o.x;
            double dy = y - o.y;
            double dz = z - o.z;
            return Math.sqrt(dx * dx + dy * dy + dz * dz);
        }

        public double walkDistTo(Pos o) {
            return Math.abs(x - o.x) + Math.abs(z - o.z) + 2.0 * Math.abs(y - o.y);
        }
    }

    public record ItemEntry(String itemId, String componentKey, int count, int maxStackSize) {
        public String key() {
            return itemId + "|" + (componentKey == null ? "" : componentKey);
        }
    }

    public record SignRule(boolean isDropChest, boolean isMisc, Set<String> categories) {
    }

    public record ChestRecord(
            String id,
            Pos pos,
            boolean isDrop,
            boolean isPayChest,
            boolean isMisc,
            Set<String> exactItems,
            Set<String> categories,
            int maxSlots,
            List<ItemEntry> slots
    ) {
        public boolean isMarkedDestination() {
            return !isDrop && !isPayChest && (isMisc || !exactItems.isEmpty() || !categories.isEmpty());
        }

        public boolean isMarkedNonMiscDestination() {
            return !isDrop && !isPayChest && !isMisc && (!exactItems.isEmpty() || !categories.isEmpty());
        }
    }

    public record Standpoint(Pos pos, List<String> chestIds) {
    }

    public record PickOp(String sourceChestId, int slotIndex, ItemEntry item, String destChestId) {
    }

    public record TripPlan(List<PickOp> picks, List<String> visitChestOrder, double totalWalkDistance) {
    }

    private static final Map<String, String> CATEGORY_ALIASES = buildCategoryAliases();

    private static Map<String, String> buildCategoryAliases() {
        Map<String, String> m = new HashMap<>();
        // Wood / logs / planks
        for (String k : List.of("wood", "logs", "log", "planks", "timber", "go", "van")) m.put(k, "wood");
        // Stone / rocks
        for (String k : List.of("stone", "cobble", "cobblestone", "rock", "rocks", "granite", "deepslate", "da")) m.put(k, "stone");
        // Ores / ingots / raw metals
        for (String k : List.of("ore", "ores", "ingot", "ingots", "metal", "metals", "quang", "kim loai")) m.put(k, "ores");
        // Redstone
        for (String k : List.of("redstone", "circuit", "circuits", "mach")) m.put(k, "redstone");
        // Food
        for (String k : List.of("food", "foods", "meal", "meals", "thuc an", "do an")) m.put(k, "food");
        // Crops / farming
        for (String k : List.of("crop", "crops", "farm", "farming", "seed", "seeds", "nong san", "hat", "cay")) m.put(k, "crops");
        // Tools
        for (String k : List.of("tool", "tools", "cong cu", "dung cu")) m.put(k, "tools");
        // Armor
        for (String k : List.of("armor", "armour", "gear", "giap")) m.put(k, "armor");
        // Combat / weapons
        for (String k : List.of("combat", "weapon", "weapons", "sword", "swords", "bow", "vu khi", "chien dau")) m.put(k, "combat");
        // Nether
        for (String k : List.of("nether", "hell", "dia nguc")) m.put(k, "nether");
        // End
        for (String k : List.of("end", "ender", "void")) m.put(k, "end");
        // Brewing / potions
        for (String k : List.of("brewing", "brew", "potion", "potions", "thuoc", "pha che")) m.put(k, "brewing");
        // Dyes / wool / colors
        for (String k : List.of("dye", "dyes", "wool", "color", "colors", "mau", "len", "nhuom")) m.put(k, "dyes");
        // Mob drops
        for (String k : List.of("mob", "mobs", "mob drops", "mob_drops", "drops", "loot", "quai")) m.put(k, "mob_drops");
        // Books / enchanting
        for (String k : List.of("book", "books", "enchant", "enchanting", "library", "sach")) m.put(k, "books");
        // Building blocks
        for (String k : List.of("building", "build", "blocks", "decor", "decoration", "xay dung", "trang tri")) m.put(k, "building");
        // Valuables / gems / treasure
        for (String k : List.of("valuable", "valuables", "gem", "gems", "treasure", "rare", "quy", "kho bau", "chau bau")) m.put(k, "valuables");
        // Plants / flowers / leaves
        for (String k : List.of("plant", "plants", "flower", "flowers", "sapling", "leaves", "hoa", "la")) m.put(k, "plants");
        // Ocean
        for (String k : List.of("ocean", "sea", "water", "fish", "bien", "nuoc", "ca")) m.put(k, "ocean");
        // Transport / rails
        for (String k : List.of("transport", "rail", "rails", "boat", "minecart", "di chuyen", "tau")) m.put(k, "transport");
        return m;
    }

    private static final Set<String> DROP_PHRASES = Set.of(
            "drop", "drop chest", "do chung", "ruong chung", "chung", "inbox", "input", "sort me", "chua phan"
    );
    private static final Set<String> MISC_PHRASES = Set.of(
            "linh tinh", "misc", "miscellaneous", "other", "others", "overflow", "khac", "con lai"
    );

    private H1MiraPlanner() {
    }

    public static boolean isValidMiraZone(int dx, int dy, int dz) {
        return dx >= 1 && dy >= 1 && dz >= 1
                && dx <= MAX_ZONE_X && dy <= MAX_ZONE_Y && dz <= MAX_ZONE_Z;
    }

    public static String normalizeLabel(String raw) {
        if (raw == null) {
            return "";
        }
        String replaced = raw.replace('đ', 'd').replace('Đ', 'D');
        String nfd = Normalizer.normalize(replaced, Normalizer.Form.NFD);
        String stripped = nfd.replaceAll("\\p{M}+", "");
        String cleaned = stripped.toLowerCase(Locale.ROOT)
                .replaceAll("[^a-z0-9\\s,/;:+\\-_]", " ")
                .replaceAll("[,/;:+\\-_]", " ")
                .replaceAll("\\s+", " ")
                .trim();
        return cleaned;
    }

    public static SignRule parseSignLabels(List<String> lines) {
        if (lines == null || lines.isEmpty()) {
            return new SignRule(false, false, Set.of());
        }
        boolean isDrop = false;
        boolean isMisc = false;
        Set<String> cats = new LinkedHashSet<>();

        for (String line : lines) {
            if (line == null || line.isBlank()) {
                continue;
            }
            // Split on explicit delimiters BEFORE normalizing spaces so multi-word Vietnamese phrases stay intact.
            String[] tokens = line.split("[,/;+|\\n]+");
            for (String rawTok : tokens) {
                String tok = normalizeLabel(rawTok);
                if (tok.isEmpty()) {
                    continue;
                }
                if (DROP_PHRASES.contains(tok)) {
                    isDrop = true;
                    continue;
                }
                if (MISC_PHRASES.contains(tok)) {
                    isMisc = true;
                    continue;
                }
                String direct = CATEGORY_ALIASES.get(tok);
                if (direct != null) {
                    cats.add(direct);
                    continue;
                }
                // Check multi-word substring matches like "thuc an" or "do chung" inside free text
                for (String dp : DROP_PHRASES) {
                    if (tok.equals(dp) || tok.contains(" " + dp + " ") || tok.startsWith(dp + " ") || tok.endsWith(" " + dp)) {
                        isDrop = true;
                    }
                }
                for (String mp : MISC_PHRASES) {
                    if (tok.equals(mp) || tok.contains(" " + mp + " ") || tok.startsWith(mp + " ") || tok.endsWith(" " + mp)) {
                        isMisc = true;
                    }
                }
                for (Map.Entry<String, String> e : CATEGORY_ALIASES.entrySet()) {
                    String alias = e.getKey();
                    if (tok.equals(alias) || tok.contains(" " + alias + " ") || tok.startsWith(alias + " ") || tok.endsWith(" " + alias)) {
                        cats.add(e.getValue());
                    }
                }
            }
        }
        return new SignRule(isDrop, isMisc, cats);
    }

    public static Set<String> resolveItemCategories(
            String itemId,
            Set<String> vanillaTags,
            Map<String, Set<String>> customMap
    ) {
        Set<String> out = new LinkedHashSet<>();
        String id = itemId == null ? "" : itemId.toLowerCase(Locale.ROOT);
        String shortId = id.startsWith("minecraft:") ? id.substring("minecraft:".length()) : id;

        if (customMap != null) {
            Set<String> c1 = customMap.get(id);
            if (c1 != null) out.addAll(c1);
            Set<String> c2 = customMap.get(shortId);
            if (c2 != null) out.addAll(c2);
        }

        if (vanillaTags != null) {
            for (String rawTag : vanillaTags) {
                String t = rawTag.toLowerCase(Locale.ROOT);
                if (t.contains("logs") || t.contains("planks") || t.contains("wooden_")) out.add("wood");
                if (t.contains("stone_") || t.contains("base_stone") || t.contains("cobble")) out.add("stone");
                if (t.contains("ores") || t.contains("ingots") || t.contains("raw_materials")) out.add("ores");
                if (t.contains("flowers") || t.contains("saplings") || t.contains("leaves") || t.contains("plants")) out.add("plants");
                if (t.contains("wool") || t.contains("terracotta") || t.contains("dyes") || t.contains("carpets")) out.add("dyes");
                if (t.contains("swords") || t.contains("arrows") || t.contains("trident")) out.add("combat");
                if (t.contains("pickaxes") || t.contains("axes") || t.contains("shovels") || t.contains("hoes") || t.contains("tools")) out.add("tools");
                if (t.contains("armors") || t.contains("helmets") || t.contains("chestplates") || t.contains("leggings") || t.contains("boots")) out.add("armor");
                if (t.contains("fishes")) out.add("ocean");
                if (t.contains("rails") || t.contains("boats")) out.add("transport");
                if (t.contains("bookshelf_books") || t.contains("lectern_books")) out.add("books");
                if (t.contains("crops") || t.contains("seeds")) out.add("crops");
            }
        }

        // Built-in heuristic fallback so common vanilla items categorize cleanly even without custom YAML/tags
        if (shortId.endsWith("_log") || shortId.endsWith("_wood") || shortId.endsWith("_planks")
                || shortId.endsWith("_stem") || shortId.equals("stick") || shortId.endsWith("_slab") && shortId.contains("oak")) {
            out.add("wood");
        }
        if (shortId.contains("cobblestone") || shortId.equals("stone") || shortId.equals("andesite")
                || shortId.equals("diorite") || shortId.equals("granite") || shortId.contains("deepslate")
                || shortId.contains("basalt") || shortId.contains("sandstone") || shortId.contains("tuff")) {
            out.add("stone");
        }
        if (shortId.endsWith("_ore") || shortId.endsWith("_ingot") || shortId.startsWith("raw_")
                || shortId.equals("coal") || shortId.equals("charcoal") || shortId.equals("copper_nugget")
                || shortId.equals("iron_nugget") || shortId.equals("gold_nugget")) {
            out.add("ores");
        }
        if (shortId.equals("redstone") || shortId.equals("repeater") || shortId.equals("comparator")
                || shortId.contains("piston") || shortId.equals("observer") || shortId.equals("hopper")
                || shortId.equals("lever") || shortId.equals("redstone_torch") || shortId.equals("redstone_lamp")
                || shortId.equals("dispenser") || shortId.equals("dropper") || shortId.equals("target")) {
            out.add("redstone");
        }
        if (shortId.equals("bread") || shortId.startsWith("cooked_") || shortId.equals("apple")
                || shortId.equals("golden_apple") || shortId.equals("golden_carrot") || shortId.equals("steak")
                || shortId.equals("baked_potato") || shortId.equals("pumpkin_pie") || shortId.equals("cake")
                || shortId.equals("cookie") || shortId.equals("sweet_berries") || shortId.equals("glow_berries")) {
            out.add("food");
        }
        if (shortId.equals("wheat") || shortId.endsWith("_seeds") || shortId.equals("carrot")
                || shortId.equals("potato") || shortId.equals("beetroot") || shortId.equals("sugar_cane")
                || shortId.equals("bamboo") || shortId.equals("cocoa_beans") || shortId.equals("melon_slice")
                || shortId.equals("pumpkin") || shortId.equals("hay_block")) {
            out.add("crops");
        }
        if (shortId.endsWith("_pickaxe") || shortId.endsWith("_axe") || shortId.endsWith("_shovel")
                || shortId.endsWith("_hoe") || shortId.equals("shears") || shortId.equals("flint_and_steel")
                || shortId.equals("fishing_rod") || shortId.equals("brush") || shortId.equals("spyglass")) {
            out.add("tools");
        }
        if (shortId.endsWith("_helmet") || shortId.endsWith("_chestplate") || shortId.endsWith("_leggings")
                || shortId.endsWith("_boots") || shortId.equals("shield") || shortId.equals("elytra")) {
            out.add("armor");
        }
        if (shortId.endsWith("_sword") || shortId.equals("bow") || shortId.equals("crossbow")
                || shortId.equals("arrow") || shortId.equals("trident") || shortId.equals("mace")
                || shortId.equals("spectral_arrow") || shortId.equals("tipped_arrow")) {
            out.add("combat");
        }
        if (shortId.contains("nether") || shortId.equals("blaze_rod") || shortId.equals("blaze_powder")
                || shortId.equals("quartz") || shortId.equals("glowstone_dust") || shortId.equals("magma_cream")
                || shortId.equals("ghast_tear") || shortId.equals("soul_sand") || shortId.equals("soul_soil")
                || shortId.equals("obsidian") || shortId.equals("ancient_debris")) {
            out.add("nether");
        }
        if (shortId.contains("ender") || shortId.contains("end_") || shortId.contains("purpur")
                || shortId.contains("chorus") || shortId.contains("shulker")) {
            out.add("end");
        }
        if (shortId.contains("potion") || shortId.equals("glass_bottle") || shortId.equals("fermented_spider_eye")
                || shortId.equals("glistering_melon_slice") || shortId.equals("brewing_stand")) {
            out.add("brewing");
        }
        if (shortId.endsWith("_wool") || shortId.endsWith("_dye") || shortId.endsWith("_carpet")
                || shortId.endsWith("_banner") || shortId.endsWith("_concrete")) {
            out.add("dyes");
        }
        if (shortId.equals("bone") || shortId.equals("rotten_flesh") || shortId.equals("string")
                || shortId.equals("spider_eye") || shortId.equals("gunpowder") || shortId.equals("slime_ball")
                || shortId.equals("feather") || shortId.equals("leather") || shortId.equals("phantom_membrane")) {
            out.add("mob_drops");
        }
        if (shortId.contains("book") || shortId.equals("paper") || shortId.equals("ink_sac")
                || shortId.equals("lapis_lazuli") || shortId.equals("experience_bottle")) {
            out.add("books");
        }
        if (shortId.equals("diamond") || shortId.equals("emerald") || shortId.equals("diamond_block")
                || shortId.equals("emerald_block") || shortId.equals("gold_block") || shortId.equals("iron_block")
                || shortId.equals("nether_star") || shortId.equals("totem_of_undying") || shortId.equals("heart_of_the_sea")
                || shortId.equals("heavy_core") || shortId.equals("beacon")) {
            out.add("valuables");
        }
        if (shortId.contains("brick") || shortId.contains("glass") || shortId.equals("lantern")
                || shortId.equals("torch") || shortId.equals("terracotta") || shortId.equals("quartz_block")) {
            out.add("building");
        }
        if (shortId.contains("rail") || shortId.contains("boat") || shortId.contains("minecart")
                || shortId.equals("saddle") || shortId.equals("lead")) {
            out.add("transport");
        }
        if (shortId.contains("prismarine") || shortId.equals("kelp") || shortId.equals("sea_lantern")
                || shortId.equals("sponge") || shortId.equals("nautilus_shell") || shortId.contains("cod")
                || shortId.contains("salmon") || shortId.contains("coral")) {
            out.add("ocean");
        }
        return out;
    }

    public static int estimateFreeCapacity(ChestRecord chest, ItemEntry item) {
        if (chest == null || item == null) {
            return 0;
        }
        int free = 0;
        int emptySlots = Math.max(0, chest.maxSlots() - chest.slots().size());
        for (ItemEntry ex : chest.slots()) {
            if (ex == null || ex.count() <= 0) {
                emptySlots++;
            } else if (ex.key().equals(item.key()) && ex.count() < ex.maxStackSize()) {
                free += (ex.maxStackSize() - ex.count());
            }
        }
        free += emptySlots * Math.max(1, item.maxStackSize());
        return free;
    }

    public static String chooseDestination(
            ItemEntry item,
            String sourceChestId,
            List<ChestRecord> chests,
            Set<String> itemCategories
    ) {
        return chooseDestinationWithPending(item, sourceChestId, chests, itemCategories, Map.of());
    }

    private static String chooseDestinationWithPending(
            ItemEntry item,
            String sourceChestId,
            List<ChestRecord> chests,
            Set<String> itemCategories,
            Map<String, Integer> pendingSlotUse
    ) {
        String itemId = item.itemId().toLowerCase(Locale.ROOT);
        String bestExact = null;
        boolean bestExactPartial = false;
        String bestCat = null;
        boolean bestCatPartial = false;
        String bestMisc = null;
        boolean bestMiscPartial = false;

        for (ChestRecord c : chests) {
            if (c.isDrop() || c.isPayChest() || !c.isMarkedDestination()) {
                continue;
            }
            if (c.id().equals(sourceChestId)) {
                continue;
            }
            int used = c.slots().size() + pendingSlotUse.getOrDefault(c.id(), 0);
            boolean hasPartial = false;
            for (ItemEntry ex : c.slots()) {
                if (ex != null && ex.key().equals(item.key()) && ex.count() < ex.maxStackSize()) {
                    hasPartial = true;
                    break;
                }
            }
            boolean hasCapacity = hasPartial || used < c.maxSlots();
            if (!hasCapacity) {
                continue;
            }

            if (c.exactItems().contains(itemId)) {
                if (bestExact == null || (hasPartial && !bestExactPartial)) {
                    bestExact = c.id();
                    bestExactPartial = hasPartial;
                }
                continue;
            }
            boolean catMatch = false;
            if (itemCategories != null && !itemCategories.isEmpty()) {
                for (String cat : c.categories()) {
                    if (itemCategories.contains(cat)) {
                        catMatch = true;
                        break;
                    }
                }
            }
            if (catMatch) {
                if (bestCat == null || (hasPartial && !bestCatPartial)) {
                    bestCat = c.id();
                    bestCatPartial = hasPartial;
                }
                continue;
            }
            if (c.isMisc()) {
                if (bestMisc == null || (hasPartial && !bestMiscPartial)) {
                    bestMisc = c.id();
                    bestMiscPartial = hasPartial;
                }
            }
        }
        if (bestExact != null) return bestExact;
        if (bestCat != null) return bestCat;
        return bestMisc;
    }

    public static boolean matchesExplicitRule(ChestRecord chest, ItemEntry item, Set<String> itemCategories) {
        if (chest.exactItems().contains(item.itemId().toLowerCase(Locale.ROOT))) {
            return true;
        }
        if (itemCategories != null) {
            for (String cat : chest.categories()) {
                if (itemCategories.contains(cat)) {
                    return true;
                }
            }
        }
        return false;
    }

    public static List<Standpoint> buildStandpoints(List<ChestRecord> chests, double reachBlocks) {
        double reach = reachBlocks > 0 ? reachBlocks : DEFAULT_REACH_BLOCKS;
        List<ChestRecord> remaining = new ArrayList<>(chests);
        remaining.sort(Comparator.comparing(ChestRecord::id));
        List<Standpoint> out = new ArrayList<>();

        while (!remaining.isEmpty()) {
            ChestRecord anchor = remaining.remove(0);
            List<String> ids = new ArrayList<>();
            ids.add(anchor.id());
            double sx = anchor.pos().x(), sy = anchor.pos().y(), sz = anchor.pos().z();
            List<ChestRecord> stillLeft = new ArrayList<>();
            for (ChestRecord c : remaining) {
                if (c.pos().distTo(anchor.pos()) <= reach) {
                    ids.add(c.id());
                    sx += c.pos().x();
                    sy += c.pos().y();
                    sz += c.pos().z();
                } else {
                    stillLeft.add(c);
                }
            }
            // Centroid snapped to integer coords (verify every member stays within reach, else keep anchor pos)
            int n = ids.size();
            Pos center = new Pos((int) Math.round(sx / n), (int) Math.round(sy / n), (int) Math.round(sz / n));
            boolean allOk = true;
            for (ChestRecord c : chests) {
                if (ids.contains(c.id()) && c.pos().distTo(center) > reach) {
                    allOk = false;
                    break;
                }
            }
            out.add(new Standpoint(allOk ? center : anchor.pos(), ids));
            remaining = stillLeft;
        }
        return out;
    }

    public static TripPlan planNextTrip(
            Pos botPos,
            List<ChestRecord> chests,
            int maxCarrySlots,
            Map<String, Set<String>> itemTags,
            Map<String, Set<String>> customMap
    ) {
        int cap = maxCarrySlots > 0 ? maxCarrySlots : MAX_CARRY_SLOTS;
        Map<String, ChestRecord> byId = new HashMap<>();
        for (ChestRecord c : chests) byId.put(c.id(), c);

        // 1. Gather all movable candidate picks (from drop chests OR misplaced items in marked non-misc chests).
        List<PickOp> candidates = new ArrayList<>();
        Map<String, Integer> pendingUse = new HashMap<>();

        for (ChestRecord src : chests) {
            if (src.isPayChest()) continue;
            // NEVER pull items out of unmarked chests or misc chests!
            if (!src.isDrop() && !src.isMarkedNonMiscDestination()) {
                continue;
            }
            List<ItemEntry> slots = src.slots();
            for (int i = 0; i < slots.size(); i++) {
                ItemEntry st = slots.get(i);
                if (st == null || st.count() <= 0) continue;
                Set<String> tags = itemTags != null ? itemTags.getOrDefault(st.itemId(), Set.of()) : Set.of();
                Set<String> cats = resolveItemCategories(st.itemId(), tags, customMap);
                if (!src.isDrop() && matchesExplicitRule(src, st, cats)) {
                    continue; // Already in a matching marked destination!
                }
                String dstId = chooseDestinationWithPending(st, src.id(), chests, cats, pendingUse);
                if (dstId == null) {
                    continue;
                }
                candidates.add(new PickOp(src.id(), i, st, dstId));
                pendingUse.put(dstId, pendingUse.getOrDefault(dstId, 0) + 1);
            }
        }
        if (candidates.isEmpty()) {
            return new TripPlan(List.of(), List.of(), 0.0);
        }

        // 2. Map destination chests to standpoints so batching minimizes standpoints visited per 36-slot trip!
        List<Standpoint> sps = buildStandpoints(chests, DEFAULT_REACH_BLOCKS);
        Map<String, Integer> chestToSp = new HashMap<>();
        for (int i = 0; i < sps.size(); i++) {
            for (String cid : sps.get(i).chestIds()) {
                chestToSp.put(cid, i);
            }
        }

        // Group candidates by destination standpoint; prioritize largest standpoints (fewest stops for full 36 slots!)
        Map<Integer, List<PickOp>> byDestSp = new HashMap<>();
        for (PickOp op : candidates) {
            int spIdx = chestToSp.getOrDefault(op.destChestId(), 0);
            byDestSp.computeIfAbsent(spIdx, k -> new ArrayList<>()).add(op);
        }
        List<Integer> orderedSps = new ArrayList<>(byDestSp.keySet());
        orderedSps.sort((a, b) -> {
            int cmp = Integer.compare(byDestSp.get(b).size(), byDestSp.get(a).size());
            if (cmp != 0) return cmp;
            double da = botPos.walkDistTo(sps.get(a).pos());
            double db = botPos.walkDistTo(sps.get(b).pos());
            return Double.compare(da, db);
        });

        List<PickOp> chosen = new ArrayList<>();
        Set<Integer> usedDestSps = new LinkedHashSet<>();
        for (int spIdx : orderedSps) {
            for (PickOp op : byDestSp.get(spIdx)) {
                if (chosen.size() >= cap) break;
                chosen.add(op);
                usedDestSps.add(spIdx);
            }
            if (chosen.size() >= cap) break;
        }

        // 3. Nearest-Neighbor + 2-Opt over the selected destination standpoints
        List<Integer> tour = nearestNeighborTour(botPos, sps, new ArrayList<>(usedDestSps));
        twoOptImprove(botPos, sps, tour);

        // Flatten visit chest order per standpoint tour (grouped by chest id inside each standpoint)
        Set<String> neededChests = new HashSet<>();
        for (PickOp op : chosen) neededChests.add(op.destChestId());

        List<String> visitOrder = new ArrayList<>();
        for (int spIdx : tour) {
            List<String> local = new ArrayList<>();
            for (String cid : sps.get(spIdx).chestIds()) {
                if (neededChests.contains(cid)) {
                    local.add(cid);
                }
            }
            local.sort(Comparator.naturalOrder());
            visitOrder.addAll(local);
        }

        // Walk distance includes picking up from distinct source standpoints + visiting destination standpoints
        double dist = 0.0;
        Pos cur = botPos;
        Set<Integer> srcSps = new LinkedHashSet<>();
        for (PickOp op : chosen) {
            srcSps.add(chestToSp.getOrDefault(op.sourceChestId(), 0));
        }
        List<Integer> srcTour = nearestNeighborTour(cur, sps, new ArrayList<>(srcSps));
        for (int spIdx : srcTour) {
            Pos p = sps.get(spIdx).pos();
            dist += cur.walkDistTo(p);
            cur = p;
        }
        for (int spIdx : tour) {
            Pos p = sps.get(spIdx).pos();
            dist += cur.walkDistTo(p);
            cur = p;
        }
        return new TripPlan(chosen, visitOrder, dist);
    }

    private static List<Integer> nearestNeighborTour(Pos start, List<Standpoint> sps, List<Integer> nodes) {
        List<Integer> left = new ArrayList<>(nodes);
        List<Integer> tour = new ArrayList<>(nodes.size());
        Pos cur = start;
        while (!left.isEmpty()) {
            int bestIdx = 0;
            double bestDist = Double.MAX_VALUE;
            for (int i = 0; i < left.size(); i++) {
                double d = cur.walkDistTo(sps.get(left.get(i)).pos());
                if (d < bestDist) {
                    bestDist = d;
                    bestIdx = i;
                }
            }
            int picked = left.remove(bestIdx);
            tour.add(picked);
            cur = sps.get(picked).pos();
        }
        return tour;
    }

    private static double tourCost(Pos start, List<Standpoint> sps, List<Integer> tour) {
        double cost = 0.0;
        Pos cur = start;
        for (int spIdx : tour) {
            Pos next = sps.get(spIdx).pos();
            cost += cur.walkDistTo(next);
            cur = next;
        }
        return cost;
    }

    private static void twoOptImprove(Pos start, List<Standpoint> sps, List<Integer> tour) {
        int n = tour.size();
        if (n < 3) return;
        boolean improved = true;
        int guard = 0;
        while (improved && guard++ < 64) {
            improved = false;
            double base = tourCost(start, sps, tour);
            for (int i = 0; i < n - 1; i++) {
                for (int k = i + 1; k < n; k++) {
                    reverseSublist(tour, i, k);
                    double cand = tourCost(start, sps, tour);
                    if (cand + 1e-6 < base) {
                        base = cand;
                        improved = true;
                    } else {
                        reverseSublist(tour, i, k);
                    }
                }
            }
        }
    }

    private static void reverseSublist(List<Integer> list, int i, int k) {
        while (i < k) {
            int tmp = list.get(i);
            list.set(i, list.get(k));
            list.set(k, tmp);
            i++;
            k--;
        }
    }

    /** Naive baseline: one stack per trip, walking source -> destination every single time. */
    public static double estimateOneByOneDistance(
            Pos botPos,
            List<ChestRecord> chests,
            Map<String, Set<String>> itemTags,
            Map<String, Set<String>> customMap
    ) {
        Map<String, ChestRecord> byId = new HashMap<>();
        for (ChestRecord c : chests) byId.put(c.id(), c);
        Map<String, Integer> pendingUse = new HashMap<>();
        double total = 0.0;
        Pos cur = botPos;

        for (ChestRecord src : chests) {
            if (src.isPayChest() || (!src.isDrop() && !src.isMarkedNonMiscDestination())) continue;
            for (ItemEntry st : src.slots()) {
                if (st == null || st.count() <= 0) continue;
                Set<String> tags = itemTags != null ? itemTags.getOrDefault(st.itemId(), Set.of()) : Set.of();
                Set<String> cats = resolveItemCategories(st.itemId(), tags, customMap);
                if (!src.isDrop() && matchesExplicitRule(src, st, cats)) continue;
                String dstId = chooseDestinationWithPending(st, src.id(), chests, cats, pendingUse);
                if (dstId == null) continue;
                ChestRecord dst = byId.get(dstId);
                total += cur.walkDistTo(src.pos()) + src.pos().walkDistTo(dst.pos());
                cur = dst.pos();
                pendingUse.put(dstId, pendingUse.getOrDefault(dstId, 0) + 1);
            }
        }
        return total;
    }

    /** Compacts matching `(itemId, componentKey)` partial stacks up to `maxStackSize` and sorts deterministically. */
    public static List<ItemEntry> compactAndSortSlots(List<ItemEntry> slots) {
        if (slots == null || slots.isEmpty()) {
            return List.of();
        }
        Map<String, List<ItemEntry>> grouped = new LinkedHashMap<>();
        for (ItemEntry st : slots) {
            if (st == null || st.count() <= 0) continue;
            grouped.computeIfAbsent(st.key(), k -> new ArrayList<>()).add(st);
        }
        List<ItemEntry> out = new ArrayList<>();
        for (List<ItemEntry> list : grouped.values()) {
            ItemEntry sample = list.get(0);
            int maxSt = Math.max(1, sample.maxStackSize());
            int total = 0;
            for (ItemEntry it : list) total += it.count();
            while (total > 0) {
                int take = Math.min(maxSt, total);
                out.add(new ItemEntry(sample.itemId(), sample.componentKey(), take, maxSt));
                total -= take;
            }
        }
        out.sort(Comparator.comparing(ItemEntry::itemId).thenComparing(ItemEntry::componentKey));
        return out;
    }

    public static String suggestCategoryForChest(
            ChestRecord chest,
            Map<String, Set<String>> itemTags,
            Map<String, Set<String>> customMap
    ) {
        if (chest == null || chest.slots().isEmpty()) {
            return "linh tinh";
        }
        Map<String, Integer> freq = new HashMap<>();
        for (ItemEntry st : chest.slots()) {
            if (st == null || st.count() <= 0) continue;
            Set<String> tags = itemTags != null ? itemTags.getOrDefault(st.itemId(), Set.of()) : Set.of();
            for (String cat : resolveItemCategories(st.itemId(), tags, customMap)) {
                freq.put(cat, freq.getOrDefault(cat, 0) + st.count());
            }
        }
        return freq.entrySet().stream()
                .max(Map.Entry.comparingByValue())
                .map(Map.Entry::getKey)
                .orElse("linh tinh");
    }

    public static Map<String, Integer> conservationCounts(List<ChestRecord> chests, List<ItemEntry> escrow) {
        Map<String, Integer> counts = new HashMap<>();
        if (chests != null) {
            for (ChestRecord c : chests) {
                for (ItemEntry st : c.slots()) {
                    if (st != null && st.count() > 0) {
                        counts.put(st.key(), counts.getOrDefault(st.key(), 0) + st.count());
                    }
                }
            }
        }
        if (escrow != null) {
            for (ItemEntry st : escrow) {
                if (st != null && st.count() > 0) {
                    counts.put(st.key(), counts.getOrDefault(st.key(), 0) + st.count());
                }
            }
        }
        return counts;
    }
}
