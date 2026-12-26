package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure Java single source of truth for HP.3 combat teleport cooldowns, HP.4 out-of-combat
 * nav blink cooldowns, stuck preconditions, landing range rules, telegraph, and attack lock.
 */
public final class HpBlinkPolicy {

    public enum TeleportMove {
        NONE,
        PILLAR_CLIMB,
        VAULT,
        ARCANE_BLINK,
        SHADOW_STEP,
        EMERGENCY_BLINK,
        VEXIA_SHADOW_BLINK,
        ENDER_PEARL,
        CHORUS_DODGE,
        VOID_SAVE
    }

    public static final int COMBAT_STUCK_MIN_TICKS = 40;      // 2.0s moving-intent stuck
    public static final double COMBAT_STUCK_MIN_DIST = 4.5;   // only blink when > 4.5m from target
    public static final double COMBAT_BLINK_MAX_RANGE = 8.0;  // max jump range in combat
    public static final double COMBAT_LANDING_MIN_DIST = 5.0; // land >= 5.0m away from player
    public static final double VAULT_MAX_RANGE = 3.0;         // parkour vault <= 3.0m
    public static final int COMBAT_TELEGRAPH_TICKS = 10;      // 0.5s telegraph before combat blink
    public static final int POST_BLINK_ATTACK_LOCK_TICKS = 15;// 0.75s attack lock after landing

    public static final int NAV_STUCK_MIN_TICKS = 30;         // 1.5s out-of-combat stuck
    public static final double NAV_BLINK_MAX_RANGE = 12.0;    // max range out of combat
    public static final double STUCK_ANCHOR_RADIUS_SQ = 2.25; // 1.5m radius for anchor no-progress check
    public static final long IN_COMBAT_HIT_WINDOW_TICKS = 200L; // 10s since hit by real player

    private static final int PVP_PCT = clampPvpCooldownPercent(parseEnvInt("MC1_PVP_BLINK_COOLDOWN_PERCENT", 100));
    private static final int NAV_SEC = clampNavCooldownSeconds(parseEnvInt("MC1_NAV_BLINK_COOLDOWN_SECONDS", 5));

    private HpBlinkPolicy() {
    }

    private static int parseEnvInt(String name, int fallback) {
        String raw = System.getenv(name);
        if (raw == null || raw.isBlank()) {
            return fallback;
        }
        try {
            return Integer.parseInt(raw.trim());
        } catch (NumberFormatException ignored) {
            return fallback;
        }
    }

    public static int getConfiguredPvpCooldownPercent() {
        return PVP_PCT;
    }

    public static int getConfiguredNavCooldownSeconds() {
        return NAV_SEC;
    }

    public static int clampPvpCooldownPercent(int rawPercent) {
        return Math.max(50, Math.min(300, rawPercent));
    }

    public static int clampNavCooldownSeconds(int rawSeconds) {
        return Math.max(2, Math.min(30, rawSeconds));
    }

    /** HP.3 base combat cooldown table (20 TPS ticks). */
    public static long baseCombatCooldownTicks(TeleportMove move) {
        if (move == null) return 0L;
        return switch (move) {
            case ARCANE_BLINK -> 400L;       // 20s
            case SHADOW_STEP -> 320L;        // 16s
            case EMERGENCY_BLINK -> 900L;    // 45s
            case VAULT -> 120L;              // 6s
            case VEXIA_SHADOW_BLINK -> 400L; // 20s
            case ENDER_PEARL -> 400L;        // 20s
            case CHORUS_DODGE -> 360L;       // 18s
            case VOID_SAVE -> 1200L;         // 60s
            case PILLAR_CLIMB, NONE -> 0L;
        };
    }

    public static long combatCooldownTicks(TeleportMove move, int pvpCooldownPercent) {
        long base = baseCombatCooldownTicks(move);
        if (base <= 0L) return 0L;
        int pct = clampPvpCooldownPercent(pvpCooldownPercent);
        return Math.round((base * (double) pct) / 100.0);
    }

    public static long navCooldownTicks(int navCooldownSeconds) {
        return clampNavCooldownSeconds(navCooldownSeconds) * 20L;
    }

    public static long requiredCooldownTicks(TeleportMove lastMove, boolean inCombat, int pvpCooldownPercent, int navCooldownSeconds) {
        if (lastMove == null || lastMove == TeleportMove.NONE || lastMove == TeleportMove.PILLAR_CLIMB) {
            return 0L;
        }
        if (inCombat) {
            return combatCooldownTicks(lastMove, pvpCooldownPercent);
        }
        return navCooldownTicks(navCooldownSeconds);
    }

    /**
     * Single shared teleport cooldown check evaluated against CURRENT combat state.
     * Transitioning from out-of-combat to in-combat immediately enforces the HP.3 table on the prior blink!
     */
    public static boolean isTeleportReady(
            long serverTick,
            long lastTeleportTick,
            TeleportMove lastMove,
            boolean inCombat,
            int pvpCooldownPercent,
            int navCooldownSeconds
    ) {
        if (lastMove == null || lastMove == TeleportMove.NONE || lastMove == TeleportMove.PILLAR_CLIMB) {
            return true;
        }
        long req = requiredCooldownTicks(lastMove, inCombat, pvpCooldownPercent, navCooldownSeconds);
        return (serverTick - lastTeleportTick) >= req;
    }

    public static boolean isCombatBlinkMove(TeleportMove move) {
        return move == TeleportMove.ARCANE_BLINK
                || move == TeleportMove.SHADOW_STEP
                || move == TeleportMove.EMERGENCY_BLINK
                || move == TeleportMove.VEXIA_SHADOW_BLINK;
    }

    public static boolean canCombatStuckBlink(
            boolean intentionalPause,
            int movingStuckTicks,
            double distToTarget,
            boolean cooldownReady
    ) {
        if (intentionalPause || !cooldownReady) {
            return false;
        }
        if (movingStuckTicks < COMBAT_STUCK_MIN_TICKS) {
            return false;
        }
        return distToTarget > COMBAT_STUCK_MIN_DIST;
    }

    public static boolean isValidCombatBlinkLanding(double jumpDist, double distLandingToTarget) {
        return jumpDist <= COMBAT_BLINK_MAX_RANGE + 1e-6
                && distLandingToTarget >= COMBAT_LANDING_MIN_DIST - 1e-6;
    }

    public static boolean isValidVaultLanding(double jumpDist) {
        return jumpDist <= VAULT_MAX_RANGE + 1e-6;
    }

    public static boolean isNpcInCombat(
            boolean isHostileStance,
            boolean isCompanion,
            boolean companionTargetingPvpNpc,
            long serverTick,
            long lastHitByRealPlayerTick
    ) {
        if (isHostileStance && !isCompanion) {
            return true;
        }
        if (isCompanion && companionTargetingPvpNpc) {
            return true;
        }
        return lastHitByRealPlayerTick >= 0L
                && (serverTick - lastHitByRealPlayerTick) >= 0L
                && (serverTick - lastHitByRealPlayerTick) < IN_COMBAT_HIT_WINDOW_TICKS;
    }

    public static boolean canNavBlink(boolean intentionalPause, int movingStuckTicks, boolean cooldownReady) {
        return !intentionalPause && cooldownReady && movingStuckTicks >= NAV_STUCK_MIN_TICKS;
    }

    /**
     * Checks whether a per-tick displacement counts as stuck.
     * On dry land (not swimming/climbing), jumping vertically in place must NOT reset stuckTicks!
     */
    public static boolean isStuckStep(double dx, double dy, double dz, boolean inWaterOrClimbable) {
        double distSq = inWaterOrClimbable
                ? (dx * dx + dy * dy + dz * dz)
                : (dx * dx + dz * dz);
        return distSq < 0.004;
    }

    /**
     * Checks whether an NPC remains trapped inside its 1.5m no-progress anchor radius
     * (catches pacing back and forth inside a small sealed room).
     */
    public static boolean isWithinStuckAnchor(double dx, double dy, double dz, boolean inWaterOrClimbable) {
        double distSq = inWaterOrClimbable
                ? (dx * dx + dy * dy + dz * dz)
                : (dx * dx + dz * dz);
        return distSq < STUCK_ANCHOR_RADIUS_SQ;
    }
}
