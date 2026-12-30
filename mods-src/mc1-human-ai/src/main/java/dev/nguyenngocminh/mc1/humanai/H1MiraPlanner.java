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
    private static final int SIGN_LINE_CHARS = 15;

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

    private static final String DROP = "#drop";
    private static final String MISC = "#misc";

    /** Accented labels whose accent-free spelling is an ordinary word or a name, so it is not accepted alone. */
    private static final Set<String> ACCENT_REQUIRED = Set.of("ván", "lá", "cá", "quý", "màu", "hạt", "tàu", "mạch");

    /** Label -> category (or DROP / MISC) for text written with Vietnamese diacritics. */
    private static final Map<String, String> LABELS = new HashMap<>();
    /** The same for text typed without any diacritics. */
    private static final Map<String, String> PLAIN_LABELS = new HashMap<>();

    static {
        label(DROP, List.of("drop", "drop chest", "inbox", "input", "sort me"), List.of("đồ chung", "rương chung", "chưa phân"));
        label(MISC, List.of("misc", "miscellaneous", "other", "others", "overflow", "everything", "everything else", "anything else", "rest"),
                List.of("linh tinh", "khác", "còn lại", "mọi thứ khác", "thứ khác", "đồ khác", "mọi thứ còn lại", "thứ còn lại", "đồ còn lại"));
        label("wood", List.of("wood", "logs", "log", "planks", "timber"), List.of("gỗ", "ván"));
        label("stone", List.of("stone", "cobble", "cobblestone", "rock", "rocks", "granite", "deepslate"), List.of("đá"));
        label("ores", List.of("ore", "ores", "ingot", "ingots", "metal", "metals"), List.of("quặng", "kim loại"));
        label("redstone", List.of("redstone", "circuit", "circuits"), List.of("mạch"));
        label("food", List.of("food", "foods", "meal", "meals"), List.of("thức ăn", "đồ ăn"));
        label("crops", List.of("crop", "crops", "farm", "farming", "seed", "seeds"), List.of("nông sản", "hạt", "hạt giống", "cây"));
        label("tools", List.of("tool", "tools"), List.of("công cụ", "dụng cụ"));
        label("armor", List.of("armor", "armour", "gear"), List.of("giáp"));
        label("combat", List.of("combat", "weapon", "weapons", "sword", "swords", "bow"), List.of("vũ khí", "chiến đấu"));
        label("nether", List.of("nether", "hell"), List.of("địa ngục"));
        label("end", List.of("end", "ender", "void"), List.of());
        label("brewing", List.of("brewing", "brew", "potion", "potions"), List.of("thuốc", "pha chế"));
        label("dyes", List.of("dye", "dyes", "wool", "color", "colors"), List.of("màu", "len", "nhuộm"));
        label("mob_drops", List.of("mob", "mobs", "mob drops", "drops", "loot"), List.of("quái"));
        label("books", List.of("book", "books", "enchant", "enchanting", "library"), List.of("sách"));
        label("building", List.of("building", "build", "blocks", "decor", "decoration"), List.of("xây dựng", "trang trí"));
        label("valuables", List.of("valuable", "valuables", "gem", "gems", "treasure", "rare"), List.of("quý", "kho báu", "châu báu"));
        label("plants", List.of("plant", "plants", "flower", "flowers", "sapling", "leaves"), List.of("hoa", "lá"));
        label("ocean", List.of("ocean", "sea", "water", "fish"), List.of("biển", "nước", "cá"));
        label("transport", List.of("transport", "rail", "rails", "boat", "minecart"), List.of("di chuyển", "tàu"));
    }

    private static void label(String meaning, List<String> english, List<String> vietnamese) {
        for (String e : english) {
            LABELS.put(e, meaning);
            PLAIN_LABELS.put(e, meaning);
        }
        for (String v : vietnamese) {
            LABELS.put(v, meaning);
            if (!ACCENT_REQUIRED.contains(v)) PLAIN_LABELS.put(normalizeLabel(v), meaning);
        }
    }

    private H1MiraPlanner() {
    }

    /** Why goods stay in the shared chest when there is no trip to plan; "" when nothing waits there. */
    public static String idleReason(int markedChests, boolean dropHasItems) {
        if (!dropHasItems) return "";
        return markedChests <= 0 ? "no_labels" : "no_room";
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

    /** Lower-case words with single spaces; Vietnamese diacritics are kept. */
    private static String cleanWords(String raw) {
        return Normalizer.normalize(raw == null ? "" : raw, Normalizer.Form.NFC)
                .toLowerCase(Locale.ROOT)
                .replaceAll("[^\\p{L}\\p{N}]+", " ")
                .trim();
    }

    /** Someone who types diacritics means them: "là" is not "lá", "đã" is not "đá". */
    private static Map<String, String> labelsFor(String text) {
        String words = cleanWords(text);
        return words.equals(normalizeLabel(words)) ? PLAIN_LABELS : LABELS;
    }

    /**
     * A sign is a label only where a whole line, or a whole item of a "gỗ, đá" list, is a known label.
     * Ordinary signs such as "Phòng chung" therefore never turn a chest into a sorting destination.
     */
    public static SignRule parseSignLabels(List<String> lines) {
        if (lines == null || lines.isEmpty()) {
            return new SignRule(false, false, Set.of());
        }
        List<String> written = new ArrayList<>();
        for (String line : lines) {
            if (line != null && !line.isBlank()) written.add(line);
        }
        Map<String, String> labels = labelsFor(String.join(" ", written));
        boolean isDrop = false;
        boolean isMisc = false;
        Set<String> cats = new LinkedHashSet<>();
        for (String line : written) {
            for (String item : line.split("[,/;+|&\\n]+|\\s-\\s|(?i:\\s(?:và|va|and)\\s)")) {
                String words = cleanWords(item);
                String meaning = labels.get(words);
                if (meaning == null) {
                    // "Rương gỗ", "Kho đá", "Wood chest"
                    meaning = labels.get(words.replaceFirst("^(?:rương|kho|thùng|ruong|thung) | (?:chest|box|barrel)$", ""));
                }
                if (meaning == null) continue;
                if (meaning.equals(DROP)) isDrop = true;
                else if (meaning.equals(MISC)) isMisc = true;
                else cats.add(meaning);
            }
        }
        return new SignRule(isDrop, isMisc, cats);
    }

    /** Mira writes only on a blank sign or on one that already is a label, never over a player's own text. */
    public static boolean mayRewriteSign(List<String> lines) {
        SignRule rule = parseSignLabels(lines);
        return rule.isDropChest() || rule.isMisc() || !rule.categories().isEmpty() || lines.stream().allMatch(String::isBlank);
    }

    /** Labels named anywhere in a chat sentence ("rương này để gỗ và đá" -> gỗ, đá), longest phrase first. */
    public static List<String> extractLabels(String text) {
        Map<String, String> labels = labelsFor(text);
        String[] words = cleanWords(text).split(" ");
        Set<String> found = new LinkedHashSet<>();
        for (int i = 0; i < words.length; i++) {
            for (int len = Math.min(3, words.length - i); len >= 1; len--) {
                String phrase = String.join(" ", List.of(words).subList(i, i + len));
                if (labels.containsKey(phrase)) {
                    found.add(phrase);
                    i += len - 1;
                    break;
                }
            }
        }
        return new ArrayList<>(found);
    }

    /** Lays labels out on the four sign lines without cutting or losing any; only a very long list overflows a line. */
    public static List<String> signLines(List<String> labels) {
        List<String> lines = new ArrayList<>();
        for (String label : labels) {
            int last = lines.size() - 1;
            if (last >= 0 && (last == 3 || lines.get(last).length() + 2 + label.length() <= SIGN_LINE_CHARS)) {
                lines.set(last, lines.get(last) + ", " + label);
            } else {
                lines.add(label);
            }
        }
        while (lines.size() < 4) lines.add("");
        return lines;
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

    /** Free space of one chest, counted in items, minus what the current plan already put aside. */
    private static final class Room {
        private final Map<String, Integer> partial = new HashMap<>();
        private int emptySlots;

        Room(ChestRecord chest) {
            int used = 0;
            for (ItemEntry st : chest.slots()) {
                if (st == null || st.count() <= 0) continue;
                used++;
                if (st.count() < st.maxStackSize()) partial.merge(st.key(), st.maxStackSize() - st.count(), Integer::sum);
            }
            emptySlots = Math.max(0, chest.maxSlots() - used);
        }

        boolean hasPartial(String key) {
            return partial.getOrDefault(key, 0) > 0;
        }

        boolean fits(String key, ItemEntry item) {
            int over = item.count() - partial.getOrDefault(key, 0);
            return over <= 0 || slotsFor(over, item) <= emptySlots;
        }

        void reserve(String key, ItemEntry item) {
            int left = partial.getOrDefault(key, 0) - item.count();
            if (left < 0) {
                int slots = slotsFor(-left, item);
                emptySlots -= slots;
                left += slots * Math.max(1, item.maxStackSize());
            }
            partial.put(key, left);
        }

        private static int slotsFor(int count, ItemEntry item) {
            int max = Math.max(1, item.maxStackSize());
            return (count + max - 1) / max;
        }
    }

    /** Marked chests looked up by item, category and "linh tinh". */
    private static final class Destinations {
        private final Map<String, List<String>> byItem = new HashMap<>();
        private final Map<String, List<String>> byCategory = new HashMap<>();
        private final List<String> misc = new ArrayList<>();
        private final Map<String, Room> rooms = new HashMap<>();

        void add(ChestRecord c) {
            if (!c.isMarkedDestination()) return;
            rooms.put(c.id(), new Room(c));
            for (String item : c.exactItems()) byItem.computeIfAbsent(item, k -> new ArrayList<>()).add(c.id());
            for (String cat : c.categories()) byCategory.computeIfAbsent(cat, k -> new ArrayList<>()).add(c.id());
            if (c.isMisc()) misc.add(c.id());
        }

        /**
         * Exact item, then category, then misc. Only a chest with room for the whole stack counts, so nothing is
         * carried (and charged) that has to come back; the space is put aside for the rest of the plan.
         */
        String take(ItemEntry item, String sourceId, Set<String> itemCategories) {
            String key = item.key();
            String dest = best(byItem.get(item.itemId().toLowerCase(Locale.ROOT)), key, item, sourceId);
            if (dest == null && itemCategories != null) {
                for (String cat : itemCategories) {
                    String found = best(byCategory.get(cat), key, item, sourceId);
                    if (found != null && (dest == null || (rooms.get(found).hasPartial(key) && !rooms.get(dest).hasPartial(key)))) {
                        dest = found;
                    }
                }
            }
            if (dest == null) dest = best(misc, key, item, sourceId);
            if (dest != null) rooms.get(dest).reserve(key, item);
            return dest;
        }

        private String best(List<String> chestIds, String key, ItemEntry item, String sourceId) {
            if (chestIds == null) return null;
            String first = null;
            for (String id : chestIds) {
                Room room = rooms.get(id);
                if (id.equals(sourceId) || !room.fits(key, item)) continue;
                if (room.hasPartial(key)) return id;
                if (first == null) first = id;
            }
            return first;
        }
    }

    public static String chooseDestination(
            ItemEntry item,
            String sourceChestId,
            List<ChestRecord> chests,
            Set<String> itemCategories
    ) {
        Destinations dests = new Destinations();
        for (ChestRecord c : chests) dests.add(c);
        return dests.take(item, sourceChestId, itemCategories);
    }

    /** Pay chests, unmarked chests and misc chests are never emptied. */
    private static boolean isSource(ChestRecord chest) {
        return !chest.isPayChest() && (chest.isDrop() || chest.isMarkedNonMiscDestination());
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

    public static TripPlan planNextTrip(
            Pos botPos,
            List<ChestRecord> chests,
            int maxCarrySlots,
            Map<String, Set<String>> itemTags,
            Map<String, Set<String>> customMap
    ) {
        TripPlanner planner = new TripPlanner(botPos, chests, maxCarrySlots, itemTags, customMap);
        while (!planner.advance(System.nanoTime())) {
            // one step per call
        }
        return planner.plan();
    }

    /**
     * Plans one trip in small steps so a 500-chest warehouse can be spread over many server ticks.
     * Works on the snapshot it was given; the caller re-checks live contents when taking items.
     */
    public static final class TripPlanner {
        private enum Stage { INDEX, STANDPOINTS, ASSIGN, ROUTE, DONE }

        private final Pos botPos;
        private final List<ChestRecord> chests;
        private final int cap;
        private final Map<String, Set<String>> itemTags;
        private final Map<String, Set<String>> customMap;

        private Stage stage = Stage.INDEX;
        private int chestIdx = 0;
        private int slotIdx = 0;
        private final Destinations dests = new Destinations();
        private final Map<String, Set<String>> categoriesByItem = new HashMap<>();
        private List<ChestRecord> unclustered;
        private final List<Standpoint> sps = new ArrayList<>();
        private final Map<String, Integer> chestToSp = new HashMap<>();
        private final Map<Integer, List<PickOp>> byDestSp = new HashMap<>();
        private TripPlan plan = new TripPlan(List.of(), List.of(), 0.0);

        public TripPlanner(
                Pos botPos,
                List<ChestRecord> chests,
                int maxCarrySlots,
                Map<String, Set<String>> itemTags,
                Map<String, Set<String>> customMap
        ) {
            this.botPos = botPos;
            this.chests = chests;
            this.cap = maxCarrySlots > 0 ? maxCarrySlots : MAX_CARRY_SLOTS;
            this.itemTags = itemTags != null ? itemTags : Map.of();
            this.customMap = customMap;
        }

        /** Runs at least one step, then more until the {@link System#nanoTime} deadline. True once {@link #plan} is ready. */
        public boolean advance(long deadlineNanos) {
            do {
                switch (stage) {
                    case INDEX -> indexOneChest();
                    case STANDPOINTS -> clusterOneStandpoint();
                    case ASSIGN -> assignOneStack();
                    case ROUTE -> route();
                    default -> {
                    }
                }
            } while (stage != Stage.DONE && System.nanoTime() - deadlineNanos < 0L);
            return stage == Stage.DONE;
        }

        public TripPlan plan() {
            return plan;
        }

        private void indexOneChest() {
            if (chestIdx < chests.size()) {
                dests.add(chests.get(chestIdx++));
                return;
            }
            chestIdx = 0;
            unclustered = new ArrayList<>(chests);
            unclustered.sort(Comparator.comparing(ChestRecord::id));
            stage = Stage.STANDPOINTS;
        }

        /** Groups the chests that can be reached while standing at one spot. */
        private void clusterOneStandpoint() {
            if (unclustered.isEmpty()) {
                stage = Stage.ASSIGN;
                return;
            }
            Pos anchor = unclustered.get(0).pos();
            List<ChestRecord> members = new ArrayList<>();
            List<ChestRecord> rest = new ArrayList<>();
            for (ChestRecord c : unclustered) {
                (c.pos().distTo(anchor) <= DEFAULT_REACH_BLOCKS ? members : rest).add(c);
            }
            unclustered = rest;
            double sx = 0, sy = 0, sz = 0;
            List<String> ids = new ArrayList<>();
            for (ChestRecord c : members) {
                sx += c.pos().x();
                sy += c.pos().y();
                sz += c.pos().z();
                ids.add(c.id());
                chestToSp.put(c.id(), sps.size());
            }
            // Centroid snapped to integer coords; if a member is out of reach from there, stand at the anchor
            int n = members.size();
            Pos center = new Pos((int) Math.round(sx / n), (int) Math.round(sy / n), (int) Math.round(sz / n));
            boolean allOk = members.stream().allMatch(c -> c.pos().distTo(center) <= DEFAULT_REACH_BLOCKS);
            sps.add(new Standpoint(allOk ? center : anchor, ids));
        }

        /** Finds a destination for one stack of a drop chest, or one misplaced stack of a marked chest. */
        private void assignOneStack() {
            if (chestIdx >= chests.size()) {
                stage = byDestSp.isEmpty() ? Stage.DONE : Stage.ROUTE;
                return;
            }
            ChestRecord src = chests.get(chestIdx);
            if (!isSource(src) || slotIdx >= src.slots().size()) {
                chestIdx++;
                slotIdx = 0;
                return;
            }
            int slot = slotIdx++;
            ItemEntry st = src.slots().get(slot);
            if (st == null || st.count() <= 0) return;
            Set<String> cats = categoriesByItem.computeIfAbsent(st.itemId(), id ->
                    resolveItemCategories(id, itemTags.getOrDefault(id, Set.of()), customMap));
            if (!src.isDrop() && matchesExplicitRule(src, st, cats)) {
                return; // Already in a matching marked destination!
            }
            String dstId = dests.take(st, src.id(), cats);
            if (dstId != null) {
                byDestSp.computeIfAbsent(chestToSp.get(dstId), k -> new ArrayList<>()).add(new PickOp(src.id(), slot, st, dstId));
            }
        }

        private void route() {
            // Largest standpoints first: fewest stops for a full 36-slot load
            List<Integer> orderedSps = new ArrayList<>(byDestSp.keySet());
            orderedSps.sort((a, b) -> {
                int cmp = Integer.compare(byDestSp.get(b).size(), byDestSp.get(a).size());
                if (cmp != 0) return cmp;
                return Double.compare(botPos.walkDistTo(sps.get(a).pos()), botPos.walkDistTo(sps.get(b).pos()));
            });
            List<PickOp> chosen = new ArrayList<>();
            Set<Integer> usedDestSps = new LinkedHashSet<>();
            for (int spIdx : orderedSps) {
                if (chosen.size() >= cap) break;
                List<PickOp> ops = byDestSp.get(spIdx);
                chosen.addAll(ops.subList(0, Math.min(ops.size(), cap - chosen.size())));
                usedDestSps.add(spIdx);
            }

            // Nearest-Neighbor + 2-Opt over the selected destination standpoints
            List<Integer> tour = nearestNeighborTour(botPos, sps, new ArrayList<>(usedDestSps));
            twoOptImprove(botPos, sps, tour);

            Set<String> neededChests = new HashSet<>();
            Set<Integer> srcSps = new LinkedHashSet<>();
            for (PickOp op : chosen) {
                neededChests.add(op.destChestId());
                srcSps.add(chestToSp.get(op.sourceChestId()));
            }
            List<String> visitOrder = new ArrayList<>();
            for (int spIdx : tour) {
                sps.get(spIdx).chestIds().stream().filter(neededChests::contains).sorted().forEach(visitOrder::add);
            }

            // Walk distance includes picking up from distinct source standpoints + visiting destination standpoints
            List<Integer> fullTour = nearestNeighborTour(botPos, sps, new ArrayList<>(srcSps));
            fullTour.addAll(tour);
            plan = new TripPlan(chosen, visitOrder, tourCost(botPos, sps, fullTour));
            stage = Stage.DONE;
        }
    }

    /**
     * Slot to take a planned stack from: same item and components, preferably the same count.
     * -1 when it is gone. Empty slots are null in {@code live}.
     */
    public static int findLiveSlot(List<ItemEntry> live, ItemEntry wanted) {
        int sameItem = -1;
        for (int i = 0; i < live.size(); i++) {
            ItemEntry st = live.get(i);
            if (st == null || st.count() <= 0 || !st.key().equals(wanted.key())) continue;
            if (st.count() == wanted.count()) return i;
            if (sameItem < 0) sameItem = i;
        }
        return sameItem;
    }

    /** What is being carried and which chest each stack was planned for, so nothing lands in the wrong chest. */
    public static final class TripLedger {
        private static final class Due {
            final String destId;
            final String key;
            final int size;
            int left;

            Due(String destId, String key, int size) {
                this.destId = destId;
                this.key = key;
                this.size = size;
                this.left = size;
            }
        }

        private final List<Due> dues = new ArrayList<>();

        public void took(String destId, String key, int count) {
            dues.add(new Due(destId, key, count));
        }

        /** Claims up to {@code max} items of this kind for the chest and returns how many belong there. */
        public int claim(String destId, String key, int max) {
            int claimed = 0;
            for (Due d : dues) {
                if (!d.destId.equals(destId) || !d.key.equals(key)) continue;
                int n = Math.min(d.left, max - claimed);
                d.left -= n;
                claimed += n;
            }
            return claimed;
        }

        /** Claimed items the chest had no room for: they are still being carried. */
        public void notDelivered(String destId, String key, int count) {
            for (Due d : dues) {
                if (!d.destId.equals(destId) || !d.key.equals(key)) continue;
                int n = Math.min(d.size - d.left, count);
                d.left += n;
                count -= n;
            }
        }

        public boolean hasDue(String destId) {
            for (Due d : dues) {
                if (d.left > 0 && d.destId.equals(destId)) return true;
            }
            return false;
        }

        /** Stacks not (fully) delivered yet; the owner is not charged for these when they go back. */
        public int openStacks() {
            int open = 0;
            for (Due d : dues) {
                if (d.left > 0) open++;
            }
            return open;
        }

        public boolean isEmpty() {
            return dues.isEmpty();
        }

        public void clear() {
            dues.clear();
        }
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
        boolean improved = true;
        int guard = 0;
        while (improved && guard++ < 64) {
            improved = false;
            for (int i = 0; i < n - 1; i++) {
                for (int k = i + 1; k < n; k++) {
                    // Reversing i..k only changes the two steps at its ends
                    Pos before = i == 0 ? start : sps.get(tour.get(i - 1)).pos();
                    Pos first = sps.get(tour.get(i)).pos();
                    Pos last = sps.get(tour.get(k)).pos();
                    double gain = before.walkDistTo(first) - before.walkDistTo(last);
                    if (k + 1 < n) {
                        Pos after = sps.get(tour.get(k + 1)).pos();
                        gain += last.walkDistTo(after) - first.walkDistTo(after);
                    }
                    if (gain > 1e-6) {
                        reverseSublist(tour, i, k);
                        improved = true;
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
        Destinations dests = new Destinations();
        for (ChestRecord c : chests) dests.add(c);
        double total = 0.0;
        Pos cur = botPos;

        for (ChestRecord src : chests) {
            if (!isSource(src)) continue;
            for (ItemEntry st : src.slots()) {
                if (st == null || st.count() <= 0) continue;
                Set<String> tags = itemTags != null ? itemTags.getOrDefault(st.itemId(), Set.of()) : Set.of();
                Set<String> cats = resolveItemCategories(st.itemId(), tags, customMap);
                if (!src.isDrop() && matchesExplicitRule(src, st, cats)) continue;
                String dstId = dests.take(st, src.id(), cats);
                if (dstId == null) continue;
                ChestRecord dst = byId.get(dstId);
                total += cur.walkDistTo(src.pos()) + src.pos().walkDistTo(dst.pos());
                cur = dst.pos();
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
