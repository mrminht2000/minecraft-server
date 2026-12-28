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

    /** Name a blueprint is asked for by: "Old Mansion.nbt" is old_mansion. */
    /** Both corners clicked on the ground around a hill: the hill between them is meant, 8 blocks up as with "flatten 40x40". */
    public static int flattenTop(int floorY, int topY) {
        return topY - floorY <= 1 ? floorY + 8 : topY;
    }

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

    private H6BramPolicy() {}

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
