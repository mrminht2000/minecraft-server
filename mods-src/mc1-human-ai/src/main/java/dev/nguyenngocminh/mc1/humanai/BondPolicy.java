package dev.nguyenngocminh.mc1.humanai;

import java.util.Set;

/**
 * How close a hired worker is to an employer: the Emeralds this employer really paid him, all contracts together, and
 * what they bring. No Minecraft types.
 */
public final class BondPolicy {

    /** Odette, Kestrel and the companions grow by rules of their own. */
    public static final Set<String> WORKERS = Set.of("mira", "tomas", "dorin", "bram");

    /** By level: stranger, acquainted, partner, trusted, sworn. */
    private static final int[] FROM = {0, 32, 128, 384, 1024};
    private static final int[] PRICE_OFF = {0, 5, 10, 15, 20};
    private static final int[] FASTER = {0, 10, 20, 30, 40};
    /** Dorin's own pickaxe by level; its Efficiency is that of Bram's tools. */
    private static final String[] PICKAXE = {"iron", "iron", "diamond", "diamond", "netherite"};

    private BondPolicy() {
    }

    public static int level(int emeralds) {
        int level = 0;
        while (level + 1 < FROM.length && emeralds >= FROM[level + 1]) level++;
        return level;
    }

    /** Emeralds at which the next level begins; 0 at the last one. */
    public static int nextAt(int level) {
        return level + 1 < FROM.length ? FROM[level + 1] : 0;
    }

    public static int priceOff(int level) {
        return PRICE_OFF[level];
    }

    public static int faster(int level) {
        return FASTER[level];
    }

    public static int points(int before, int change) {
        return Math.max(0, before + change);
    }

    /** Work for one Emerald. Whole units, rounded down, so nobody gets more than his discount. Same as `_per_emerald` in Python. */
    public static int unitsPerEmerald(int base, double multiplier, int level) {
        long mult = Math.max(100L, Math.round(multiplier * 100.0));
        return (int) Math.max(1L, Math.max(1, base) * 10_000L / (mult * (100 - PRICE_OFF[level])));
    }

    /** What Dorin's own pickaxe does on this block. */
    public static double pickaxeSpeed(int level, String blockId) {
        return H3DorinPolicy.digSpeed("minecraft:" + PICKAXE[level] + "_pickaxe", H6BramPolicy.TOOL_EFFICIENCY[level], blockId);
    }

    /** Time that work of so many ticks takes, not rounded. What takes one tick cannot go faster. */
    public static double workTicks(int ticks, int level) {
        return ticks <= 1 ? ticks : Math.max(1.0, ticks * 100.0 / (100 + FASTER[level]));
    }

    /** Whole ticks for one piece of work after another; what rounding cuts off counts for the next piece. */
    public static final class Pace {
        private double rest;

        public int ticks(int ticks, int level) {
            if (ticks <= 1) return ticks;
            double exact = workTicks(ticks, level) + rest;
            int whole = Math.max(1, (int) Math.floor(exact + 1e-9));
            rest = exact - whole;
            return whole;
        }
    }
}
