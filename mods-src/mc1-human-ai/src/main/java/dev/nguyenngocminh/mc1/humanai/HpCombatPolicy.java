package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure Java decision rules for HP.2 anti-run combat:
 * - 5-situation rotating counter-tactics after 4s (80 ticks) without landing a hit
 * - Bounded heal-retreat (HP < 34% AND consumable; 1 normal / 2 boss; <= 5s)
 * - bait_and_retreat gated to <= 5m and 20s cooldown
 * - Valid neutral leave conditions ONLY (NO cheese-logout!)
 */
public final class HpCombatPolicy {

    public enum CounterSituation {
        NORMAL,
        KITED,
        RANGED_OUTPACED,
        HIGH_GROUND,
        NARROW_SLIT,
        BOXED_IN
    }

    public enum CounterTactic {
        INTERCEPT_CUTOFF,
        SHIELD_AND_CLOSE,
        RANGED_RETURN_FIRE,
        SEEK_COVER_FLANK,
        ELEVATION_COUNTER,
        REPOSITION_OFF_LINE,
        BREAK_CAGE_BLOCKS
    }

    public enum LeaveDecision {
        STAY,
        LEAVE_NO_PLAYER,
        LEAVE_STALEMATE
    }

    public static final long NO_HIT_TRIGGER_TICKS = 80L;       // 4s
    public static final int TACTIC_MIN_TICKS = 120;            // 6s
    public static final int TACTIC_MAX_TICKS = 200;            // 10s
    public static final int TACTIC_DEFAULT_TICKS = 160;        // 8s
    public static final float HEAL_RETREAT_HP_RATIO = 0.34f;
    public static final float HEAL_RETREAT_DONE_HP_RATIO = 0.70f;
    public static final int MAX_HEAL_RETREAT_TICKS = 100;      // 5s
    public static final double BAIT_MAX_DIST = 5.0;
    public static final long BAIT_COOLDOWN_TICKS = 400L;       // 20s
    public static final long LEAVE_NO_PLAYER_TICKS = 1200L;    // 60s
    public static final long LEAVE_STALEMATE_TICKS = 3600L;    // 3m
    public static final double LEAVE_PLAYER_RADIUS = 64.0;

    private static final CounterTactic[] KITED_SEQ = {
            CounterTactic.INTERCEPT_CUTOFF,
            CounterTactic.SHIELD_AND_CLOSE,
            CounterTactic.RANGED_RETURN_FIRE
    };
    private static final CounterTactic[] RANGED_SEQ = {
            CounterTactic.RANGED_RETURN_FIRE,
            CounterTactic.SEEK_COVER_FLANK,
            CounterTactic.SHIELD_AND_CLOSE
    };
    private static final CounterTactic[] HIGH_GROUND_SEQ = {
            CounterTactic.RANGED_RETURN_FIRE,
            CounterTactic.ELEVATION_COUNTER,
            CounterTactic.SEEK_COVER_FLANK
    };
    private static final CounterTactic[] NARROW_SLIT_SEQ = {
            CounterTactic.REPOSITION_OFF_LINE,
            CounterTactic.SEEK_COVER_FLANK,
            CounterTactic.RANGED_RETURN_FIRE
    };
    private static final CounterTactic[] BOXED_IN_SEQ = {
            CounterTactic.BREAK_CAGE_BLOCKS,
            CounterTactic.REPOSITION_OFF_LINE
    };

    private HpCombatPolicy() {
    }

    public static CounterSituation classifySituation(
            long ticksSinceBotHit,
            boolean targetExists,
            double dist,
            double heightDiff,
            boolean hasLos,
            boolean narrowSlit,
            boolean boxedIn
    ) {
        if (!targetExists || ticksSinceBotHit < NO_HIT_TRIGGER_TICKS) {
            return CounterSituation.NORMAL;
        }
        if (boxedIn) {
            return CounterSituation.BOXED_IN;
        }
        if (narrowSlit) {
            return CounterSituation.NARROW_SLIT;
        }
        if (heightDiff >= 2.0 && dist <= 28.0) {
            return CounterSituation.HIGH_GROUND;
        }
        if (hasLos && dist >= 13.0) {
            return CounterSituation.RANGED_OUTPACED;
        }
        if (hasLos && dist >= 5.5) {
            return CounterSituation.KITED;
        }
        return CounterSituation.NORMAL;
    }

    public static CounterTactic[] sequenceFor(CounterSituation situation) {
        return switch (situation) {
            case KITED -> KITED_SEQ;
            case RANGED_OUTPACED -> RANGED_SEQ;
            case HIGH_GROUND -> HIGH_GROUND_SEQ;
            case NARROW_SLIT -> NARROW_SLIT_SEQ;
            case BOXED_IN -> BOXED_IN_SEQ;
            case NORMAL -> new CounterTactic[0];
        };
    }

    public static CounterTactic pickCounterTactic(CounterSituation situation, int rotationIdx) {
        CounterTactic[] seq = sequenceFor(situation);
        if (seq.length == 0) {
            return null;
        }
        int idx = Math.floorMod(rotationIdx, seq.length);
        return seq[idx];
    }

    public static int tacticBit(CounterSituation situation, int rotationIdx) {
        CounterTactic[] seq = sequenceFor(situation);
        if (seq.length == 0) {
            return 0;
        }
        return 1 << Math.floorMod(rotationIdx, seq.length);
    }

    public static boolean allTacticsTried(CounterSituation situation, int triedMask) {
        CounterTactic[] seq = sequenceFor(situation);
        if (seq.length == 0) {
            return false;
        }
        int full = (1 << seq.length) - 1;
        return (triedMask & full) == full;
    }

    public static boolean canHealRetreat(float hpRatio, boolean hasConsumable, int retreatsUsed, boolean isBossOrMiniBoss) {
        if (!hasConsumable || hpRatio >= HEAL_RETREAT_HP_RATIO) {
            return false;
        }
        int maxRetreats = isBossOrMiniBoss ? 2 : 1;
        return retreatsUsed < maxRetreats;
    }

    /** Ends bounded heal-retreat early as soon as HP recovers >= 70% or the healing item is spent. */
    public static boolean shouldContinueHealRetreat(int retreatTicksRemaining, float hpRatio, boolean hasHealConsumable) {
        return retreatTicksRemaining > 0 && hasHealConsumable && hpRatio < HEAL_RETREAT_DONE_HP_RATIO;
    }

    public static boolean canBaitAndRetreat(double dist, long serverTick, long lastBaitTick) {
        if (dist > BAIT_MAX_DIST) {
            return false;
        }
        return (serverTick - lastBaitTick) >= BAIT_COOLDOWN_TICKS;
    }

    public static LeaveDecision evaluateLeaveCondition(
            long serverTick,
            long lastTargetWithin64Tick,
            long lastAnyDamageTick,
            long combatStartTick,
            boolean exhaustedAllTactics,
            boolean anyCombatPlayerWithin64
    ) {
        if (!anyCombatPlayerWithin64 && lastTargetWithin64Tick >= 0L
                && (serverTick - lastTargetWithin64Tick) >= LEAVE_NO_PLAYER_TICKS) {
            return LeaveDecision.LEAVE_NO_PLAYER;
        }
        if (exhaustedAllTactics && lastAnyDamageTick >= 0L
                && (serverTick - combatStartTick) >= LEAVE_STALEMATE_TICKS
                && (serverTick - lastAnyDamageTick) >= LEAVE_STALEMATE_TICKS) {
            return LeaveDecision.LEAVE_STALEMATE;
        }
        return LeaveDecision.STAY;
    }
}
