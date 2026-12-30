package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure Java policies for Bram v2 indefinite contracts, flat-fee paybox charges,
 * Navigator ground-approach height, and offline idle logout (H6, BRAM_CONTRACT_V2).
 */
public final class H6BramPolicy {

    /** 2-second grace period after finishing a job when the contract owner is offline. */
    public static final long OFFLINE_IDLE_LOGOUT_TICKS = 40L;
    public static final double SCAFFOLD_MAX_HDIST = 4.5;
    // MOVE keeps the smaller limits its save-and-restore bookkeeping was proven with
    public static final int BUILD_MAX_WIDTH = 96, BUILD_MAX_HEIGHT = 72, BUILD_MAX_OPS = 80_000;
    public static final int MOVE_MAX_WIDTH = 32, MOVE_MAX_HEIGHT = 24, MOVE_MAX_OPS = 6_000;

    /** Both corners at one height mark the ground around a hill: the hill is meant, 8 blocks up as with "flatten 40x40". */
    public static int flattenTop(int floorY, int topY) {
        return topY == floorY ? floorY + 8 : topY;
    }

    /** Name a blueprint is asked for by: "Old Mansion.nbt" is old_mansion. */
    public static String blueprintSlug(String name) {
        if (name == null) return "";
        String n = name.trim().toLowerCase(java.util.Locale.ROOT);
        if (n.endsWith(".nbt")) n = n.substring(0, n.length() - 4);
        return n.trim().replaceAll("\\s+", "_").replaceAll("[^a-z0-9_-]", "");
    }

    public static boolean isRegionTooLarge(boolean move, int dx, int dy, int dz) {
        int width = move ? MOVE_MAX_WIDTH : BUILD_MAX_WIDTH;
        return dx > width || dz > width || dy > (move ? MOVE_MAX_HEIGHT : BUILD_MAX_HEIGHT);
    }

    public static boolean isTooManyOps(boolean move, int ops) {
        return ops > (move ? MOVE_MAX_OPS : BUILD_MAX_OPS);
    }
    public static final double SCAFFOLD_MIN_VDIFF = 3.2;
    public static final int BUILDER_NO_PROGRESS_BLINK_TICKS = 80;

    /** Layers a digger takes along on one walk: from the floor of the cut he reaches the top of it without a scaffold. */
    public static final int DIG_LAYERS_PER_PASS = 3;

    /** Efficiency of his tools, worst to best: iron, iron, diamond, diamond, netherite. */
    public static final int[] TOOL_EFFICIENCY = {0, 3, 3, 5, 5};

    /** Vanilla: after a block that took time to break, the next one starts 5 ticks later. */
    public static final int BREAK_PAUSE_TICKS = 5;

    /** What Bram may do for nothing. Moving a building takes no materials, and its fee stays. */
    public static boolean canBeFree(String mode) {
        return mode != null && switch (mode.toLowerCase(java.util.Locale.ROOT)) {
            case "flatten", "blueprint", "bridge" -> true;
            default -> false;
        };
    }

    /** Three seconds without a block done and the next one close by, but out of reach: he sets himself up somewhere else. */
    public static boolean looksForPerch(long stalledTicks, double hDist) {
        return stalledTicks >= 60L && (hDist <= 8.0 || stalledTicks >= 400L) && stalledTicks % 20L == 0L;
    }

    /** A monster he cannot get at, on a roof or behind bars, does not keep him from work: 20 seconds of fight, 15 of work, and so on. */
    public static boolean fightsNow(long ticksWithThreat) {
        return ticksWithThreat % 700L < 400L;
    }

    /** A minute without a block done. */
    public static boolean reachesOver(long stalledTicks) {
        return stalledTicks >= 1200L;
    }

    /** Between two grumbles, and how long a player must not have stirred before he counts as absent and is moved aside. */
    public static final long GRUMBLE_TICKS = 200L;

    private static final java.util.List<String> GRUMBLES_PLACE = java.util.List.of(
            "Step aside, please. A block goes where you stand.",
            "Still there? I cannot build through you.",
            "Do you want to be part of this wall? Move, please.",
            "My mortar is drying while you stand there. Off with you!");
    private static final java.util.List<String> GRUMBLES_WAY = java.util.List.of(
            "You are in my way. Let me through, please.",
            "I have to get past you. A step to the side, if you please.",
            "Folk in the way, all day long. Let a builder do his work!");
    private static final java.util.List<String> GRUMBLES_ASIDE = java.util.List.of(
            "Asleep on my building site? Rest over there. I have work to do.",
            "Nobody home? Then stand over here and let me build.");

    public static String grumble(int nth, boolean onTheWay) {
        java.util.List<String> lines = onTheWay ? GRUMBLES_WAY : GRUMBLES_PLACE;
        return lines.get(nth % lines.size());
    }

    public static String asideLine(int nth) {
        return GRUMBLES_ASIDE.get(nth % GRUMBLES_ASIDE.size());
    }

    /** Nobody is moved without having been asked first. */
    public static boolean movesAside(int asked, long stillTicks) {
        return asked > 0 && stillTicks >= GRUMBLE_TICKS;
    }

    /** A block that would stand in a player is put off behind the others. False: only such blocks are left, so he waits. */
    public static boolean putsOff(boolean anyOrder, int putOffInARow, int left) {
        return anyOrder && putOffInARow < left;
    }

    private H6BramPolicy() {}

    public static int toolLevel(String tier) {
        return switch (tier == null ? "" : tier.toLowerCase(java.util.Locale.ROOT)) {
            case "grandmaster", "master", "3" -> 3;
            case "journeyman", "2" -> 1;
            default -> 0;
        };
    }

    /** Vanilla time to break a block. toolSpeed: what the tool does on this block, 1.0 when it is of no use. 1 = at once. */
    public static int digTicks(double hardness, double toolSpeed, int efficiency, boolean rightTool) {
        if (hardness <= 0.0) return 1;
        double speed = toolSpeed > 1.0 && efficiency > 0 ? toolSpeed + efficiency * efficiency + 1.0 : Math.max(1.0, toolSpeed);
        return Math.max(1, (int) Math.ceil(hardness * (rightTool ? 30.0 : 100.0) / speed - 1e-6));
    }

    /** Break time with the pause after it. */
    public static int digCost(int digTicks) {
        return digTicks <= 1 ? 1 : digTicks + BREAK_PAUSE_TICKS;
    }

    /** A scaffold he has left is taken down, the one he stands on or beside is not. */
    public static boolean leftScaffold(double dx, double dz) {
        return Math.max(Math.abs(dx), Math.abs(dz)) > 2.0;
    }

    /**
     * Atomically deduct a flat Emerald quote from credit balance first, then loose Emeralds,
     * then Emerald Blocks (1 block = 9 Emeralds) with exact change credited back to {@code pay.creditBalance}.
     * On insufficient funds, neither {@code snap} nor {@code pay} is modified.
     */
    public static boolean deductFlatFeeFromChest(
            H0WorkerPolicy.ChestInv snap,
            H0WorkerPolicy.PayState pay,
            int fee
    ) {
        if (fee <= 0) {
            return true;
        }
        if (snap == null || pay == null) {
            return false;
        }
        long available = (long) Math.max(0, pay.creditBalance) + (long) snap.totalEmeralds();
        if (available < fee) {
            return false;
        }
        int remaining = fee;
        int usedCredit = Math.min(Math.max(0, pay.creditBalance), remaining);
        pay.creditBalance -= usedCredit;
        remaining -= usedCredit;

        int usedLoose = Math.min(Math.max(0, snap.looseEmeralds), remaining);
        snap.looseEmeralds -= usedLoose;
        remaining -= usedLoose;

        if (remaining > 0) {
            int blocksNeeded = (remaining + 8) / 9;
            snap.emeraldBlocks -= blocksNeeded;
            int change = blocksNeeded * 9 - remaining;
            pay.creditBalance += change;
        }
        pay.wagesPaid += fee;
        return true;
    }

    /** Refund a previously charged flat quote back into contract credit balance. */
    public static void refundFlatFee(H0WorkerPolicy.PayState pay, int fee) {
        if (pay == null || fee <= 0) {
            return;
        }
        pay.creditBalance += fee;
        pay.wagesPaid = Math.max(0, pay.wagesPaid - fee);
    }

    /**
     * Bram logs out automatically once idle with no active job while the owner is offline.
     * While ANY job is active (including MOVE), Bram stays online even if the owner disconnects.
     */
    public static boolean shouldLogoutIdleBram(
            boolean bramV2Enabled,
            boolean hasActiveJob,
            boolean ownerOnline,
            long idleTicks
    ) {
        return bramV2Enabled && !hasActiveJob && !ownerOnline && idleTicks >= OFFLINE_IDLE_LOGOUT_TICKS;
    }

    /** Beyond this distance a returning Bram is put back at the building site instead of walking there. */
    public static final double SITE_RETURN_DISTANCE = 48.0;

    /** A price stays good for 20 minutes, long enough to fetch the materials. Same as `_BUILDER_QUOTE_SEC` in Python. */
    public static final long QUOTE_TICKS = 20L * 60L * 20L;

    /** Part of a job that was not done when it was cancelled, in 1/10000: this share of the fee goes back. */
    public static int unbuiltShare(int done, int total) {
        if (total <= 0) return 0;
        return (int) (Math.max(0L, (long) total - Math.max(0, done)) * 10_000L / total);
    }

    /** v2: only a waiting job of an offline owner, already written to disk, makes room for another player. */
    public static boolean canParkJob(
            boolean bramV2Enabled,
            boolean paused,
            boolean unsaved,
            boolean sameOwner,
            boolean ownerOnline
    ) {
        return bramV2Enabled && paused && !unsaved && !sameOwner && !ownerOnline;
    }

    public static boolean isFarFromSite(boolean sameDimension, double distance) {
        return !sameDimension || distance > SITE_RETURN_DISTANCE;
    }

    /**
     * Pick the first walkable Y offset downward from a target block (e.g. a high roof block)
     * so NpcNavigator routes to the ground underneath where scaffolding climbing takes over.
     */
    public static int computeApproachGroundY(int goalY, boolean[] walkableBelow) {
        if (walkableBelow == null || walkableBelow.length == 0) {
            return goalY;
        }
        for (int d = 0; d < walkableBelow.length; d++) {
            if (walkableBelow[d]) {
                return goalY - d;
            }
        }
        return goalY;
    }

    /** How far off a place to dig from is. Another storey counts as a long way round, however near it is through the floor. */
    public static double digStandScore(double dx, double dy, double dz) {
        return Math.hypot(dx, dz) + 4.0 * Math.max(0.0, Math.abs(dy) - 1.0);
    }

    /** Near a block that cannot be dug from any cell: a second to be sure, then he digs it all the same. */
    public static boolean breaksIn(long stalledTicks, double hDist, double vDiff) {
        return stalledTicks >= 20L && hDist <= 8.0 && Math.abs(vDiff) <= 12.0;
    }

    /** Only climb scaffolding once already within op horizontal reach (prevents walk-off loops). */
    public static boolean shouldClimbScaffolding(double hDist, double vDiff) {
        return vDiff > SCAFFOLD_MIN_VDIFF && hDist <= SCAFFOLD_MAX_HDIST;
    }

    /** Trigger shared out-of-combat builder blink when stuck or stalled past threshold and CD ready. */
    public static boolean shouldTriggerBuilderBlink(int stuckTicks, int stuckNoProgressTicks, boolean navCdReady) {
        return navCdReady
                && (stuckTicks >= HpBlinkPolicy.NAV_STUCK_MIN_TICKS
                || stuckNoProgressTicks >= BUILDER_NO_PROGRESS_BLINK_TICKS);
    }
}
