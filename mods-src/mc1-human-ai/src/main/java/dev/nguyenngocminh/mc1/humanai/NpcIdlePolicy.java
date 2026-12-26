package dev.nguyenngocminh.mc1.humanai;

import java.util.EnumMap;
import java.util.Map;

/**
 * Pure Java rules for idle NPC life (zero Minecraft dependencies): when an idle merchant or friendly patrol NPC may
 * act, what it does next, for how long, and what interrupts it.
 */
public final class NpcIdlePolicy {

    /** NPCs only act while a real player is this close; otherwise they stand still. */
    public static final double PLAYER_RANGE = 24.0;
    /** A player this close may want to trade or chat: the NPC stops walking. */
    public static final double STOP_RANGE = 4.0;
    public static final double HOME_RADIUS = 8.0;
    /** Farther than this the NPC was moved by something else (walk request, rescue): its new spot becomes home. */
    public static final double REHOME_DISTANCE = 16.0;
    public static final double AT_HOME_DISTANCE = 2.0;
    public static final double STROLL_MIN = 3.0;
    public static final double STROLL_MAX = 6.0;

    public static final int DECISION_TICKS = 20;
    public static final int SCAN_COOLDOWN_TICKS = 100;
    public static final int SCAN_RADIUS_XZ = 4;
    public static final int SCAN_RADIUS_Y = 1;
    public static final int TALK_HOLD_TICKS = 100;
    public static final int QUIET_AFTER_DANGER_TICKS = 200;
    /** Upper bound for the walking part of an activity. */
    public static final int WALK_TIMEOUT_TICKS = 200;

    public enum Activity {
        NONE(0, 0, 0, 0),
        GLANCE(30, 60, 40, 80),
        LOOK_PLAYER(15, 200, 40, 80),
        GESTURE(15, 240, 24, 24),
        STROLL(20, 500, WALK_TIMEOUT_TICKS, WALK_TIMEOUT_TICKS),
        RETURN_HOME(40, 100, WALK_TIMEOUT_TICKS, WALK_TIMEOUT_TICKS),
        INTERACT(15, 500, 50, 70),
        SIT(10, 2400, 400, 1200);

        final int weight;
        final int cooldownTicks;
        final int minTicks;
        final int maxTicks;

        Activity(int weight, int cooldownTicks, int minTicks, int maxTicks) {
            this.weight = weight;
            this.cooldownTicks = cooldownTicks;
            this.minTicks = minTicks;
            this.maxTicks = maxTicks;
        }
    }

    /**
     * @param playerDist nearest real player in the same level ({@link Double#POSITIVE_INFINITY} when none)
     * @param homeDist   distance from the NPC to its home spot
     * @param strolls    merchants stroll around their home; patrol NPCs already wander on their own
     * @param mounted    riding a themed steed: only head movement is possible
     */
    public record Situation(
            double playerDist, double homeDist, boolean talking, boolean busy, boolean strolls, boolean mounted
    ) {
    }

    /** Per-NPC cooldown book. */
    public static final class Cooldowns {
        private final Map<Activity, Long> readyAt = new EnumMap<>(Activity.class);

        public boolean isReady(Activity a, long tick) {
            return tick >= readyAt.getOrDefault(a, Long.MIN_VALUE);
        }

        public void start(Activity a, long tick) {
            readyAt.put(a, tick + a.cooldownTicks);
        }
    }

    private NpcIdlePolicy() {
    }

    static boolean parseEnabled(String raw) {
        return raw == null || raw.isBlank() || !"false".equalsIgnoreCase(raw.trim());
    }

    public static boolean isPlayerNear(double playerDist) {
        return playerDist <= PLAYER_RANGE;
    }

    /** Picks the next activity; {@code roll} is uniform in [0, 1). */
    public static Activity choose(Situation s, Cooldowns cooldowns, long tick, double roll) {
        if (mustStop(false, s)) {
            return Activity.NONE;
        }
        int total = 0;
        for (Activity a : Activity.values()) {
            total += weightOf(a, s, cooldowns, tick);
        }
        double left = roll * total;
        for (Activity a : Activity.values()) {
            left -= weightOf(a, s, cooldowns, tick);
            if (left < 0.0) {
                return a;
            }
        }
        return Activity.NONE;
    }

    private static int weightOf(Activity a, Situation s, Cooldowns cooldowns, long tick) {
        boolean close = s.playerDist() <= STOP_RANGE;
        boolean allowed = switch (a) {
            case NONE -> false;
            case LOOK_PLAYER -> true;
            case GLANCE -> !close;
            case GESTURE -> !s.mounted();
            case INTERACT, SIT -> !close && !s.mounted();
            case STROLL -> !close && !s.mounted() && s.strolls() && s.homeDist() <= AT_HOME_DISTANCE;
            case RETURN_HOME -> !close && !s.mounted() && s.strolls() && s.homeDist() > AT_HOME_DISTANCE;
        };
        return allowed && cooldowns.isReady(a, tick) ? a.weight : 0;
    }

    /** Talking, danger or work, no player around, or a player walking up to a moving NPC ends the activity. */
    public static boolean mustStop(boolean walking, Situation s) {
        return s.talking() || s.busy() || !isPlayerNear(s.playerDist())
                || (walking && s.playerDist() <= STOP_RANGE);
    }

    public static int durationTicks(Activity a, double roll) {
        return a.minTicks + (int) (roll * (a.maxTicks - a.minTicks + 1));
    }

    /** Pause before the next activity; patrol NPCs get longer gaps so they keep wandering in between. */
    public static int pauseTicks(boolean strolls, double roll) {
        return strolls ? 60 + (int) (roll * 121) : 200 + (int) (roll * 301);
    }

    /** Destination offset {dx, dz} from home for a stroll of 3-6 blocks. */
    public static double[] strollOffset(double angleRoll, double distRoll) {
        double angle = angleRoll * Math.PI * 2.0;
        double dist = STROLL_MIN + distRoll * (STROLL_MAX - STROLL_MIN);
        return new double[]{Math.cos(angle) * dist, Math.sin(angle) * dist};
    }

    /** No step may lie outside the home radius, except on the way back from outside it. */
    public static boolean isWithinHome(double dxHome, double dzHome, double startDist) {
        return Math.hypot(dxHome, dzHome) <= Math.max(HOME_RADIUS, startDist);
    }

    /** Blocks that react when an NPC walks through them. */
    public static boolean isTriggerBlock(String blockPath) {
        return blockPath.endsWith("pressure_plate")
                || blockPath.startsWith("tripwire")
                || blockPath.endsWith("_portal")
                || blockPath.equals("end_gateway")
                || blockPath.equals("cobweb")
                || blockPath.equals("powder_snow");
    }

    /** Blocks an NPC likes to stop at and tap. */
    public static boolean isInteresting(String blockPath) {
        return switch (blockPath) {
            case "chest", "trapped_chest", "barrel", "crafting_table", "anvil", "chipped_anvil", "damaged_anvil",
                 "bell", "campfire", "soul_campfire", "lectern", "dandelion", "poppy", "blue_orchid", "allium",
                 "azure_bluet", "red_tulip", "orange_tulip", "white_tulip", "pink_tulip", "oxeye_daisy",
                 "cornflower", "lily_of_the_valley", "sunflower", "lilac", "rose_bush", "peony" -> true;
            default -> false;
        };
    }
}
