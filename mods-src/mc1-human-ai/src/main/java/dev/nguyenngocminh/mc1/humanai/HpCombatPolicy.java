package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;

/**
 * Pure Java decision rules for HP.2 anti-run combat:
 * - 5-situation rotating counter-tactics after 4s (80 ticks) without landing a hit
 * - Bounded heal-retreat (HP < 34% AND consumable; 1 normal / 2 boss; <= 5s)
 * - bait_and_retreat gated to <= 5m and 20s cooldown
 * - Valid neutral leave conditions ONLY (NO cheese-logout!)
 * - Which adjacent block a caged NPC may dig, pillar pacing, Water Breathing dive rule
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

    public enum PillarMove {
        NONE,
        WAIT,
        PLACE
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
    public static final int WALK_AWAY_TICKS = 120;             // 6s
    public static final String LEAVE_AFTER_VICTORY = "victory";
    public static final int VICTORY_WAIT_TICKS = 2400;         // 2 min: time for the fallen and his friends to come back
    public static final long STRAY_HIT_TICKS = 200L;           // 10s
    public static final int BOXED_IN_SIDES = 3;
    public static final int CAGE_STUCK_TICKS = 20;
    public static final long PILLAR_STEP_TICKS = 8L;
    public static final double DIVE_RISE_MIN = 0.5;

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

    /** Taking cover is an answer to being shot at. An opponent who only runs, or stands behind a house, is chased instead. */
    public static CounterTactic tacticUnderFire(CounterTactic tactic, long ticksSinceHitByPlayer, boolean hasBow) {
        boolean hides = tactic == CounterTactic.SEEK_COVER_FLANK || tactic == CounterTactic.REPOSITION_OFF_LINE
                || (tactic == CounterTactic.RANGED_RETURN_FIRE && !hasBow);
        return hides && ticksSinceHitByPlayer >= HpBlinkPolicy.IN_COMBAT_HIT_WINDOW_TICKS ? CounterTactic.INTERCEPT_CUTOFF : tactic;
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

    /** The 3-minute stalemate exit waits only for an open counter-tactic: none is open without a target or in NORMAL. */
    public static boolean nothingLeftToTry(boolean hasTarget, CounterSituation situation, int triedMask) {
        return !hasTarget || situation == CounterSituation.NORMAL || allTacticsTried(situation, triedMask);
    }

    /** A hit landed since the NPC started walking away: it goes back to the fight (D23). */
    public static boolean shouldReturnToFight(long walkAwayStartTick, long lastCombatDamageTick) {
        return lastCombatDamageTick >= walkAwayStartTick;
    }

    /** A walk-away ends out of sight. After a victory nobody is left to see it go, so the NPC walks the full time. */
    public static boolean isWalkAwayDone(int ticksLeft, boolean outOfSight, String reason) {
        return ticksLeft <= 0 || (outOfSight && !LEAVE_AFTER_VICTORY.equals(reason));
    }

    /** The victor holds the field and strikes nobody first, before he walks off. */
    public static boolean holdsTheField(int ticksLeft, String reason) {
        return LEAVE_AFTER_VICTORY.equals(reason) && ticksLeft > WALK_AWAY_TICKS;
    }

    /** A friendly NPC forgives a hit unless it already had to within the last 10 seconds. */
    public static boolean isStrayHit(long ticksSinceLastWarning) {
        return ticksSinceLastWarning > STRAY_HIT_TICKS;
    }

    /**
     * Offsets from the NPC's feet of the blocks touching its body that stand between it and the target,
     * best first. Head level comes before feet level: it opens the line of sight and a step up.
     */
    public static List<int[]> cageDigOffsets(double toTargetX, double toTargetY, double toTargetZ) {
        List<int[]> out = new ArrayList<>();
        double ax = Math.abs(toTargetX);
        double az = Math.abs(toTargetZ);
        int[] up = {0, 2, 0};
        boolean above = toTargetY >= 2.0;
        if (above && toTargetY > Math.max(ax, az)) {
            out.add(up);
        }
        int[] alongX = {(int) Math.signum(toTargetX), 0};
        int[] alongZ = {0, (int) Math.signum(toTargetZ)};
        for (int[] side : ax >= az ? new int[][]{alongX, alongZ} : new int[][]{alongZ, alongX}) {
            if ((side[0] != 0 ? ax : az) >= 1.0) {
                out.add(new int[]{side[0], 1, side[1]});
                out.add(new int[]{side[0], 0, side[1]});
            }
        }
        if (above && !out.contains(up)) {
            out.add(up);
        }
        return out;
    }

    /** True for the 8 cells beside the NPC's feet/head and the one above its head. */
    public static boolean isNextToBody(int dx, int dy, int dz) {
        int side = Math.abs(dx) + Math.abs(dz);
        return (side == 1 && (dy == 0 || dy == 1)) || (side == 0 && dy == 2);
    }

    /** Pre-existing natural blocks are dug only out of a real cage; blocks placed in this fight also when just stuck on them. */
    public static boolean isBoxedIn(int blockedSides, int stuckTicks, boolean placedInThisFight) {
        return blockedSides >= BOXED_IN_SIDES || (placedInThisFight && stuckTicks >= CAGE_STUCK_TICKS);
    }

    /** HP.2 #5: a caged NPC digs first. The stuck blink opens once a full digging turn did not get it out. */
    public static boolean mustDigBeforeBlink(boolean boxedIn, CounterSituation active, int rotationIdx) {
        return boxedIn && !(active == CounterSituation.BOXED_IN && rotationIdx > 0);
    }

    public static PillarMove pillarMove(double heightDiff, boolean headroomClear, long ticksSinceLastPillar) {
        if (heightDiff <= 1.0 || !headroomClear) {
            return PillarMove.NONE;
        }
        return ticksSinceLastPillar >= PILLAR_STEP_TICKS ? PillarMove.PLACE : PillarMove.WAIT;
    }

    /** A Water Breathing NPC chasing a target swims up only when the target is above it. */
    public static boolean diverMustRise(double targetRise) {
        return targetRise > DIVE_RISE_MIN;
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
            boolean nothingLeftToTry,
            boolean anyCombatPlayerWithin64
    ) {
        if (!anyCombatPlayerWithin64 && lastTargetWithin64Tick >= 0L
                && (serverTick - lastTargetWithin64Tick) >= LEAVE_NO_PLAYER_TICKS) {
            return LeaveDecision.LEAVE_NO_PLAYER;
        }
        if (nothingLeftToTry && lastAnyDamageTick >= 0L
                && (serverTick - combatStartTick) >= LEAVE_STALEMATE_TICKS
                && (serverTick - lastAnyDamageTick) >= LEAVE_STALEMATE_TICKS) {
            return LeaveDecision.LEAVE_STALEMATE;
        }
        return LeaveDecision.STAY;
    }
}
