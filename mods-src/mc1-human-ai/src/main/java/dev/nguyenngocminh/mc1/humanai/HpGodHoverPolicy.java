package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure Java decision rules for HP.5 celestial God hover:
 * - 3 modes: HOVER (stationary at summon anchor), TALKING (face speaker 10s), FOLLOW (behind-offset)
 * - Horizontal drift strictly capped <= 0.02 blocks/tick (0.4 m/s) so vanilla client NEVER animates legs
 * - Light-vanish teleport in FOLLOW mode (>16m, or >8m while player slowed; >=3s cooldown)
 * - Ceiling-safe hover Y & 24m re-summon rule
 */
public final class HpGodHoverPolicy {

    public enum GodMode {
        HOVER,
        TALKING,
        FOLLOW;

        public static GodMode parse(String raw) {
            if (raw == null || raw.isBlank()) {
                return HOVER;
            }
            return switch (raw.trim().toLowerCase(java.util.Locale.ROOT)) {
                case "follow" -> FOLLOW;
                case "talking", "talk" -> TALKING;
                default -> HOVER;
            };
        }
    }

    public static final double MAX_HORIZ_SPEED_PER_TICK = 0.02; // 0.4 blocks/s at 20 TPS
    public static final double HOVER_DRIFT_RADIUS = 4.0;
    public static final double FOLLOW_BEHIND_DIST = 3.5;
    public static final double FOLLOW_HEIGHT_OFFSET = 2.0;
    public static final double DEFAULT_HOVER_HEIGHT = 2.4;
    public static final double MIN_PLAYER_CLEARANCE = 2.0;
    public static final double RESUMMON_MOVE_DIST = 24.0;
    public static final double VANISH_FAR_DIST = 16.0;
    public static final double VANISH_SLOW_DIST = 8.0;
    public static final double PLAYER_SLOW_SPEED_THRESHOLD = 0.08;
    public static final long VANISH_COOLDOWN_TICKS = 60L;       // 3s
    public static final int VANISH_HIDE_TICKS = 4;              // brief invisibility around TP
    public static final int TALKING_DURATION_TICKS = 200;       // 10s
    public static final int FOLLOW_BLOCKED_TICKS = 60;          // 3s against a wall or floor

    private HpGodHoverPolicy() {
    }

    /**
     * Smoothly accelerates/decelerates horizontal velocity toward `(goalX, goalZ)`
     * strictly clamped to `<= MAX_HORIZ_SPEED_PER_TICK` (0.4 m/s).
     */
    public static double[] stepHorizontalVelocity(
            double curVx,
            double curVz,
            double goalX,
            double goalZ,
            double curX,
            double curZ
    ) {
        double dx = goalX - curX;
        double dz = goalZ - curZ;
        double dist = Math.hypot(dx, dz);
        double desiredVx = 0.0;
        double desiredVz = 0.0;
        if (dist > 0.05) {
            double targetSpd = Math.min(MAX_HORIZ_SPEED_PER_TICK, dist * 0.12);
            desiredVx = (dx / dist) * targetSpd;
            desiredVz = (dz / dist) * targetSpd;
        }
        double blend = 0.18;
        double vx = curVx + (desiredVx - curVx) * blend;
        double vz = curVz + (desiredVz - curVz) * blend;
        double spd = Math.hypot(vx, vz);
        if (spd > MAX_HORIZ_SPEED_PER_TICK) {
            double scale = MAX_HORIZ_SPEED_PER_TICK / spd;
            vx *= scale;
            vz *= scale;
        }
        if (spd < 0.0005 && dist <= 0.05) {
            return new double[]{0.0, 0.0};
        }
        return new double[]{vx, vz};
    }

    /**
     * Computes behind-and-slightly-side offset target (3.5m behind, +2.0m high) relative to player yaw.
     */
    public static double[] computeFollowTarget(double px, double py, double pz, float yawDeg) {
        double rad = Math.toRadians(yawDeg);
        // Minecraft forward vector is (-sin(yaw), cos(yaw)), so behind is (+sin(yaw), -cos(yaw)).
        double bx = Math.sin(rad);
        double bz = -Math.cos(rad);
        // Slight shoulder offset (~0.9m to the right) so God never blocks rear view directly
        double rx = Math.cos(rad);
        double rz = Math.sin(rad);
        double tx = px + bx * FOLLOW_BEHIND_DIST + rx * 0.9;
        double tz = pz + bz * FOLLOW_BEHIND_DIST + rz * 0.9;
        return new double[]{tx, py + FOLLOW_HEIGHT_OFFSET, tz};
    }

    /** "Follow me" also holds through a portal; the cooldown keeps a failed teleport from being retried every tick. */
    public static boolean shouldFollowToOtherDimension(GodMode mode, long ticksSinceLastVanish) {
        return mode == GodMode.FOLLOW && ticksSinceLastVanish >= VANISH_COOLDOWN_TICKS;
    }

    public static boolean shouldLightVanish(
            GodMode mode,
            double distToGoal,
            double playerHorizSpeed,
            long ticksSinceLastVanish
    ) {
        if (mode != GodMode.FOLLOW || ticksSinceLastVanish < VANISH_COOLDOWN_TICKS) {
            return false;
        }
        if (distToGoal > VANISH_FAR_DIST) {
            return true;
        }
        return distToGoal > VANISH_SLOW_DIST && playerHorizSpeed < PLAYER_SLOW_SPEED_THRESHOLD;
    }

    /** A wall or floor keeps God from drifting to the player: reappear next to them instead of passing through it. */
    public static boolean shouldVanishPastObstacle(double distToGoal, int blockedTicks, long ticksSinceLastVanish) {
        return distToGoal > 1.0
                && blockedTicks >= FOLLOW_BLOCKED_TICKS
                && ticksSinceLastVanish >= VANISH_COOLDOWN_TICKS;
    }

    /** While closer than MIN_PLAYER_CLEARANCE, aim straight away from the player (still at the normal drift speed). */
    public static double[] keepClearOfPlayer(
            double goalX,
            double goalZ,
            double curX,
            double curZ,
            double playerX,
            double playerZ
    ) {
        double dx = curX - playerX;
        double dz = curZ - playerZ;
        double dist = Math.hypot(dx, dz);
        if (!isTooCloseToPlayer(dist) || dist < 0.01) {
            return new double[]{goalX, goalZ};
        }
        return new double[]{
                playerX + (dx / dist) * FOLLOW_BEHIND_DIST,
                playerZ + (dz / dist) * FOLLOW_BEHIND_DIST
        };
    }

    /**
     * Picks hover feet-Y: 2.4m above ground outdoors, lowered smoothly beneath ceilings so God's
     * 1.8m hitbox never clips ceiling blocks.
     */
    public static double pickCeilingSafeY(double floorY, double ceilingBottomY) {
        double desired = floorY + DEFAULT_HOVER_HEIGHT;
        double maxFeetY = ceilingBottomY - 1.9;
        if (maxFeetY < floorY + 0.1) {
            return floorY + 0.1;
        }
        return Math.min(desired, maxFeetY);
    }

    public static boolean shouldRelocateOnSummon(boolean sameDimension, double distToGod) {
        if (!sameDimension) {
            return true;
        }
        return distToGod > RESUMMON_MOVE_DIST;
    }

    public static boolean isTooCloseToPlayer(double dist) {
        return dist < MIN_PLAYER_CLEARANCE;
    }
}
