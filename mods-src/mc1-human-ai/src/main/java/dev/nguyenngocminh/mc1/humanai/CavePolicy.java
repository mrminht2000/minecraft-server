package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/** Rules for Dorin's caving trips with his employer: time and money, light, ore, distance and the way up. No Minecraft types. */
public final class CavePolicy {

    public static final int TICKS_PER_MINUTE = 1_200;
    public static final int PERIOD_MINUTES = 20;
    public static final int MAX_MINUTES = 180;
    public static final int TORCHES_PER_PERIOD = 128;
    public static final int WARN_TICKS = 2 * TICKS_PER_MINUTE;
    /** The employer is offline, dead or out of reach this long: the trip ends and the unused minutes are paid back. */
    public static final int AWAY_LIMIT_TICKS = 5 * TICKS_PER_MINUTE;
    /** Minutes in the caves together, or Emeralds earned in the tunnel, before he brings his Fortune III pickaxe. */
    public static final int FORTUNE_BOND = 60;
    public static final int SIGHT_BLOCKS = 10;
    public static final int HEARING_BLOCKS = 5;
    public static final double WORK_BLOCKS = 16.0;
    public static final int MAX_MARKS = 4;
    public static final int MARK_TICKS = 5 * TICKS_PER_MINUTE;
    public static final int MUCH_ORE = 128;
    public static final int KEPT_STONE = 64;

    public enum Find { NONE, ORE, RARE }

    /** Natural blocks of the Nether; the Overworld has its own list in {@link H3DorinPolicy}. */
    private static final Set<String> NETHER_ROCK = Set.of(
            "minecraft:netherrack", "minecraft:basalt", "minecraft:blackstone", "minecraft:soul_sand", "minecraft:soul_soil",
            "minecraft:crimson_nylium", "minecraft:warped_nylium", "minecraft:crimson_roots", "minecraft:warped_roots",
            "minecraft:nether_sprouts"
    );

    private CavePolicy() {
    }

    // ------------------------------------------------------------------ time and money

    public static boolean validMinutes(int minutes) {
        return minutes >= PERIOD_MINUTES && minutes <= MAX_MINUTES && minutes % PERIOD_MINUTES == 0;
    }

    public static boolean fitsLimit(int ticksLeft, int moreMinutes) {
        return ticksLeft + moreMinutes * TICKS_PER_MINUTE <= MAX_MINUTES * TICKS_PER_MINUTE;
    }

    public static int minutesLeft(int ticksLeft) {
        return (Math.max(0, ticksLeft) + TICKS_PER_MINUTE - 1) / TICKS_PER_MINUTE;
    }

    public static int torchesFor(int minutes) {
        return minutes / PERIOD_MINUTES * TORCHES_PER_PERIOD;
    }

    /** The part of the fee for full minutes that were paid and not used, rounded down. */
    public static int refund(int feePaid, int minutesPaid, int ticksLeft) {
        if (feePaid <= 0 || minutesPaid <= 0 || ticksLeft <= 0) return 0;
        long full = Math.min(minutesPaid, ticksLeft / TICKS_PER_MINUTE);
        return (int) (feePaid * full / minutesPaid);
    }

    public static boolean isCaveWorld(String dimension) {
        return "minecraft:overworld".equals(dimension) || "minecraft:the_nether".equals(dimension);
    }

    // ------------------------------------------------------------------ blocks

    public static Find find(String blockId) {
        String id = H3DorinPolicy.normalizeBlockId(blockId);
        if ("minecraft:ancient_debris".equals(id)) return Find.RARE;
        if ("minecraft:nether_quartz_ore".equals(id) || "minecraft:nether_gold_ore".equals(id)) return Find.ORE;
        return switch (H3DorinPolicy.classifyOreTier(id)) {
            case NONE -> Find.NONE;
            case RARE -> Find.RARE;
            default -> Find.ORE;
        };
    }

    /** Two blocks of one vein: deepslate and stone ores belong together. */
    public static String veinKind(String blockId) {
        return H3DorinPolicy.normalizeBlockId(blockId).replace("deepslate_", "");
    }

    /** Rich stone he notices inside the rock: debris never lies open by itself. */
    public static boolean isHeard(String blockId) {
        String kind = veinKind(blockId);
        return "minecraft:ancient_debris".equals(kind) || "minecraft:diamond_ore".equals(kind);
    }

    public static boolean isNatural(String blockId) {
        return H3DorinPolicy.isNaturalBlock(blockId) || NETHER_ROCK.contains(H3DorinPolicy.normalizeBlockId(blockId))
                || find(blockId) != Find.NONE;
    }

    /** Stone and earth: it stays with him or goes to his chest, only the rest is handed to the employer. */
    public static boolean isRubble(String itemId) {
        String id = H3DorinPolicy.normalizeBlockId(itemId);
        return "minecraft:cobblestone".equals(id) || "minecraft:cobbled_deepslate".equals(id)
                || (isNatural(id) && find(id) == Find.NONE);
    }

    /** What he can plug a leak or a gap with. */
    public static boolean isFill(String itemId) {
        return Set.of("minecraft:cobblestone", "minecraft:cobbled_deepslate", "minecraft:netherrack", "minecraft:blackstone")
                .contains(H3DorinPolicy.normalizeBlockId(itemId));
    }

    /** Rock that leaves such a piece when he digs it. */
    public static boolean givesFill(String blockId) {
        String id = H3DorinPolicy.normalizeBlockId(blockId);
        return "minecraft:stone".equals(id) || "minecraft:deepslate".equals(id) || isFill(id);
    }

    /** Monsters appear only without any light. The gap covers the moment before a new torch lights its surroundings. */
    public static boolean needsTorch(int blockLight, int skyLight, double distToLastTorch) {
        return blockLight == 0 && skyLight == 0 && distToLastTorch >= 7.0;
    }

    /** The block a player stands on, and those around his feet, are never dug. Offsets are block minus feet. */
    public static boolean isAtFeet(int dx, int dy, int dz) {
        return Math.abs(dx) <= 1 && Math.abs(dz) <= 1 && (dy == 0 || dy == -1);
    }

    // ------------------------------------------------------------------ distance

    /** Goes back to the employer beyond the work distance, and until he is close again. */
    public static boolean returns(double dist, boolean alreadyReturning) {
        return dist > WORK_BLOCKS || (alreadyReturning && dist > 5.0);
    }

    public static boolean isLost(double dist) {
        return dist > 32.0;
    }

    public static boolean leaderWaits(double dist, boolean alreadyWaiting) {
        return dist > 8.0 || (alreadyWaiting && dist > 4.0);
    }

    public static String direction(int dx, int dy, int dz) {
        if (Math.abs(dx) <= 1 && Math.abs(dz) <= 1) return dy < 0 ? "below" : "above";
        return H4KestrelPolicy.compassDirection(dx, dz).toLowerCase(java.util.Locale.ROOT);
    }

    // ------------------------------------------------------------------ the way up

    /** Open sky at the bottom of a ravine is not the surface yet. */
    public static boolean isOut(boolean openSky, int y, int seaLevel) {
        return openSky && y >= seaLevel - 3;
    }

    /** Cells of one step up from feet, top first; the last one carries the stair, the others give three blocks of room. */
    public static List<H3DorinPolicy.Pos> stairCells(H3DorinPolicy.Pos feet, H3DorinPolicy.Direction2D dir) {
        List<H3DorinPolicy.Pos> out = new ArrayList<>(4);
        for (int dy = 3; dy >= 0; dy--) {
            out.add(new H3DorinPolicy.Pos(feet.x() + dir.dx(), feet.y() + dy, feet.z() + dir.dz()));
        }
        return out;
    }

    /** Straight on first, then to either side. Never back: that step would fill the headroom of the stairs below. */
    public static List<H3DorinPolicy.Direction2D> stairDirections(H3DorinPolicy.Direction2D current) {
        return current == null
                ? List.of(H3DorinPolicy.Direction2D.values())
                : List.of(current, H3DorinPolicy.turn(current, true), H3DorinPolicy.turn(current, false));
    }
}
