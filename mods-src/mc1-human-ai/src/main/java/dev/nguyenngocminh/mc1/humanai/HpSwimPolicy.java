package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure Java decision rules for HP.1 swimming, air-supply priority, water A* costs,
 * submerged duration limit, and underwater digging ticks.
 */
public final class HpSwimPolicy {

    public enum AirAction {
        NONE,
        SURFACE,
        DIG_FOR_AIR,
        EMERGENCY_BLINK
    }

    public record AirDecision(AirAction action, boolean mustSurface, boolean recoveringAir) {
    }

    public static final float COMBAT_SURFACE_THRESHOLD = 0.40f;
    public static final float COMBAT_RESUME_DIVE_THRESHOLD = 0.80f;
    public static final float COMBAT_DIVE_MIN_AIR = 0.60f;
    // Ice and dirt take 75 ticks to dig under water (25% of a full breath), so start well before the 10% blink.
    public static final float DIG_FOR_AIR_THRESHOLD = 0.40f;
    public static final float EMERGENCY_BLINK_THRESHOLD = 0.10f;
    public static final long WORKER_WALK_WINDOW_TICKS = 40L;   // 2s since the last navigation step
    public static final long WORKER_JOB_WINDOW_TICKS = 200L;   // 10s since the last finished unit (slow digging)
    public static final double BUILD_REACH_HORIZ = 4.6;
    public static final double BUILD_REACH_VERT = 4.2;
    public static final long BOB_TICKS = 20L;                  // a bob above the surface is over well within 1s
    public static final int MAX_SUBMERGED_STEPS = 12; // ~8 seconds of underwater swimming at ~1.5 blocks/s

    private HpSwimPolicy() {
    }

    /** Counts ticks without getting closer to the shore (pool walls, currents). Bobbing on the spot is not progress. */
    public static final class ShoreProgress {
        private double bestDist = Double.MAX_VALUE;
        private int idleTicks = 0;

        public int update(double dist) {
            if (dist < bestDist - 0.25) {
                bestDist = dist;
                idleTicks = 0;
            } else {
                idleTicks++;
            }
            return idleTicks;
        }

        public void reset() {
            bestDist = Double.MAX_VALUE;
            idleTicks = 0;
        }
    }

    /** A companion keeps its goal (and may stay in water) while its owner/post is out of leash range or its owner swims. */
    public static boolean companionKeepsGoal(double distToAnchor, double leash, boolean ownerInWater) {
        return ownerInWater || distToAnchor > leash;
    }

    /** Lifted above the surface for a moment, e.g. at a pool wall: still leaving the water, not out of it. */
    public static boolean isBobbing(long ticksSinceWater, boolean onGround, boolean riding) {
        return ticksSinceWater <= BOB_TICKS && !onGround && !riding;
    }

    /** A hired worker is busy while it walks somewhere or its job advances; a mere contract does not count. */
    public static boolean isWorkerBusy(long ticksSinceWalk, long ticksSinceJobProgress) {
        return ticksSinceWalk < WORKER_WALK_WINDOW_TICKS || ticksSinceJobProgress < WORKER_JOB_WINDOW_TICKS;
    }

    /** Invulnerable workers never lose air, so an idle one counts its time under water like a mortal NPC would. */
    public static float effectiveAirRatio(float airRatio, int idleSubmergedTicks, int maxAirTicks) {
        return Math.min(airRatio, Math.max(0.0f, 1.0f - (float) idleSubmergedTicks / Math.max(1, maxAirTicks)));
    }

    /** Bram at work: float for steps at or above his level, sink for steps clearly below him (flooded sites). */
    public static boolean shouldSwimUpTo(double feetY, double stepY) {
        return stepY >= feetY - 0.75;
    }

    public static boolean isBuildOpInReach(double horizDist, double vertDiff) {
        return horizDist <= BUILD_REACH_HORIZ && Math.abs(vertDiff) <= BUILD_REACH_VERT;
    }

    public static AirDecision evaluateAir(
            float airRatio,
            boolean inWater,
            boolean inCombat,
            boolean upwardBlocked,
            boolean hasWaterBreathing,
            boolean wasRecoveringAir
    ) {
        if (!inWater || hasWaterBreathing) {
            return new AirDecision(AirAction.NONE, false, false);
        }
        float ratio = Math.max(0.0f, Math.min(1.0f, airRatio));

        if (ratio <= EMERGENCY_BLINK_THRESHOLD) {
            return new AirDecision(AirAction.EMERGENCY_BLINK, true, true);
        }
        if (ratio <= DIG_FOR_AIR_THRESHOLD && upwardBlocked) {
            return new AirDecision(AirAction.DIG_FOR_AIR, true, true);
        }
        if (!inCombat) {
            // Non-combat NPCs in water surface immediately and head to dry shore (do not wait for 40% air).
            return new AirDecision(AirAction.SURFACE, true, ratio < COMBAT_RESUME_DIVE_THRESHOLD);
        }
        boolean recovering = wasRecoveringAir
                ? (ratio < COMBAT_RESUME_DIVE_THRESHOLD)
                : (ratio <= COMBAT_SURFACE_THRESHOLD);
        if (recovering) {
            return new AirDecision(AirAction.SURFACE, true, true);
        }
        return new AirDecision(AirAction.NONE, false, false);
    }

    public static boolean canDiveInCombat(float airRatio, boolean hasWaterBreathing) {
        if (hasWaterBreathing) {
            return true;
        }
        return airRatio > COMBAT_DIVE_MIN_AIR;
    }

    /**
     * Extra A* step cost for stepping into a water cell.
     * - Dry ground / bridge: 0.0
     * - Shallow water (feet only, depth == 0): 1.2
     * - Surface swim (depth >= 1, head in air): 4.5 (so a 44-tile dry bridge detour beats swimming a 10-block river)
     * - Head submerged: 6.0 + depthBelowSurface * 3.5 (strongly avoids diving under deep water)
     * - Water Breathing (Thalassa): 0.0
     */
    public static double computeWaterStepCost(
            boolean feetWater,
            boolean headWater,
            int depthBelowSurface,
            boolean hasWaterBreathing
    ) {
        if (hasWaterBreathing || (!feetWater && !headWater)) {
            return 0.0;
        }
        int depth = Math.max(0, depthBelowSurface);
        if (headWater) {
            return 6.0 + Math.max(1, depth) * 3.5;
        }
        if (depth >= 1) {
            return 4.5;
        }
        return 1.2;
    }

    public static boolean isSubmergedTooLong(int submergedSteps, boolean hasWaterBreathing) {
        if (hasWaterBreathing) {
            return false;
        }
        return submergedSteps > MAX_SUBMERGED_STEPS;
    }

    /** Webs are cut with the blade, not dug by hand (6s): they slow an NPC down without freezing it. */
    public static final int COBWEB_CUT_TICKS = 20;

    /**
     * Approximate vanilla player hand-dig ticks (20 TPS) for breaking a block.
     * Underwater without Aqua Affinity is ~5x slower than on land.
     * Returns -1 for unbreakable or obsidian-class blocks.
     */
    public static int computeDigTicks(float destroySpeed, boolean eyeInWater, boolean hasAquaAffinity) {
        if (destroySpeed < 0.0f || destroySpeed >= 50.0f) {
            return -1;
        }
        if (destroySpeed == 0.0f) {
            return 1;
        }
        // Vanilla base hand-digging time is roughly 1.5s * hardness = 30 * hardness ticks (capped nicely for responsiveness on dirt/sand/ice/stone).
        double baseTicks = Math.max(4.0, destroySpeed * 30.0);
        if (eyeInWater && !hasAquaAffinity) {
            baseTicks *= 5.0;
        }
        return (int) Math.ceil(baseTicks);
    }
}
