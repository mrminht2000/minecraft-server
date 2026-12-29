package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** What Bram's catalogue says about a design, without Minecraft types: price, time, names and what goes on a page. */
public final class CatalogPolicy {

    /** Index in every array of three: apprentice, journeyman, grandmaster. */
    public static final String[] TIERS = {"apprentice", "journeyman", "grandmaster"};
    private static final int[] BLOCKS_PER_EMERALD = {40, 25, 14};
    private static final int[] MIN_FEE = {4, 8, 14};
    /** Cedric's friendship and Bram's own together, as in the director. */
    public static final int MAX_DISCOUNT = 40;
    public static final int NAMES_PER_PAGE = 11;
    public static final int GOODS_PER_PAGE = 10;

    private CatalogPolicy() {
    }

    /** Emeralds for a job of so many blocks. Same as `_compute_builder_fee` in Python: the catalogue and Bram say one price. */
    public static int fee(int blocks, int tier, int discountPercent) {
        int per = BLOCKS_PER_EMERALD[tier];
        int base = Math.max(MIN_FEE[tier], (Math.max(1, blocks) + per - 1) / per);
        int off = Math.max(0, Math.min(MAX_DISCOUNT, discountPercent));
        return Math.max(2, (base * (100 - off) + 99) / 100);
    }

    /** Seconds it takes: placing at the pace of the tier, faster for a friend, and walking five blocks a second. */
    public static int seconds(int blocks, int walk, int ticksPerBlock, int fasterPercent) {
        return (int) Math.round(blocks * (double) ticksPerBlock * 100.0 / (100 + fasterPercent) / 20.0 + walk / 5.0);
    }

    public static String span(int seconds) {
        return seconds < 5400 ? Math.max(1, Math.round(seconds / 60.0)) + " min" : String.format(Locale.ROOT, "%.1f hours", seconds / 3600.0);
    }

    /** "old_trading_hall" is Old Trading Hall. */
    public static String title(String slug) {
        StringBuilder out = new StringBuilder();
        for (String word : slug.replace('-', '_').split("_")) {
            if (word.isEmpty()) continue;
            if (!out.isEmpty()) out.append(' ');
            out.append(Character.toUpperCase(word.charAt(0))).append(word.substring(1));
        }
        return out.toString();
    }

    /** Every word of the filter is somewhere in the name; no filter takes all. */
    public static boolean matches(String filter, String slug) {
        for (String word : (filter == null ? "" : filter.toLowerCase(Locale.ROOT)).split("[^a-z0-9]+")) {
            if (!slug.contains(word)) return false;
        }
        return true;
    }

    public static <T> List<List<T>> pages(List<T> all, int perPage) {
        List<List<T>> out = new ArrayList<>();
        for (int i = 0; i < all.size(); i += perPage) out.add(all.subList(i, Math.min(all.size(), i + perPage)));
        return out;
    }

    /** The most needed first, names in order among equals. */
    public static List<Map.Entry<String, Integer>> byNeed(Map<String, Integer> goods) {
        List<Map.Entry<String, Integer>> out = new ArrayList<>(goods.entrySet());
        out.sort(Map.Entry.<String, Integer>comparingByValue().reversed().thenComparing(Map.Entry.comparingByKey()));
        return out;
    }
}
