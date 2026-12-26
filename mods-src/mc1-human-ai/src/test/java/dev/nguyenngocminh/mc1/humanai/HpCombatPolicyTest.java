package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure standalone unit tests for HP.2 (HpCombatPolicy).
 */
public final class HpCombatPolicyTest {

    private static int passed = 0;

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) throw new AssertionError("FAIL: " + msg);
        passed++;
    }

    private static void assertEquals(Object expected, Object actual, String msg) {
        if (!java.util.Objects.equals(expected, actual)) {
            throw new AssertionError("FAIL: " + msg + " (expected=" + expected + ", actual=" + actual + ")");
        }
        passed++;
    }

    public static void main(String[] args) {
        // 1. No counter-situation triggered before 4s (80 ticks) without landing a hit
        assertEquals(
                HpCombatPolicy.CounterSituation.NORMAL,
                HpCombatPolicy.classifySituation(79L, true, 12.0, 0.0, true, false, false),
                "before 80 ticks no hit -> NORMAL"
        );

        // 2. All 5 situations accurately classified at >= 80 ticks
        assertEquals(
                HpCombatPolicy.CounterSituation.BOXED_IN,
                HpCombatPolicy.classifySituation(100L, true, 4.0, 0.0, false, false, true),
                "boxed in takes priority"
        );
        assertEquals(
                HpCombatPolicy.CounterSituation.NARROW_SLIT,
                HpCombatPolicy.classifySituation(100L, true, 6.0, 0.0, false, true, false),
                "narrow slit classified"
        );
        assertEquals(
                HpCombatPolicy.CounterSituation.HIGH_GROUND,
                HpCombatPolicy.classifySituation(100L, true, 8.0, 2.5, true, false, false),
                "high ground classified when heightDiff >= 2.0"
        );
        assertEquals(
                HpCombatPolicy.CounterSituation.RANGED_OUTPACED,
                HpCombatPolicy.classifySituation(100L, true, 16.0, 0.0, true, false, false),
                "ranged outpaced when far and taking ranged/being outdistanced"
        );
        assertEquals(
                HpCombatPolicy.CounterSituation.KITED,
                HpCombatPolicy.classifySituation(100L, true, 9.0, 0.0, true, false, false),
                "kited when visible mid-range no hit >= 80 ticks"
        );

        // 3. Tactic rotation (6-10s = 120..200 ticks, wraps across distinct tactics)
        HpCombatPolicy.CounterTactic k0 = HpCombatPolicy.pickCounterTactic(HpCombatPolicy.CounterSituation.KITED, 0);
        HpCombatPolicy.CounterTactic k1 = HpCombatPolicy.pickCounterTactic(HpCombatPolicy.CounterSituation.KITED, 1);
        HpCombatPolicy.CounterTactic k2 = HpCombatPolicy.pickCounterTactic(HpCombatPolicy.CounterSituation.KITED, 2);
        assertTrue(k0 != k1, "KITED rotates from tactic 0 to 1");
        assertEquals(k0, HpCombatPolicy.pickCounterTactic(HpCombatPolicy.CounterSituation.KITED, 3), "KITED wraps after 3 tactics");
        assertTrue(k2 != null, "KITED tactic 2 non-null");
        assertEquals(HpCombatPolicy.CounterTactic.BREAK_CAGE_BLOCKS,
                HpCombatPolicy.pickCounterTactic(HpCombatPolicy.CounterSituation.BOXED_IN, 0),
                "BOXED_IN tries BREAK_CAGE_BLOCKS first");
        assertEquals(HpCombatPolicy.CounterTactic.REPOSITION_OFF_LINE,
                HpCombatPolicy.pickCounterTactic(HpCombatPolicy.CounterSituation.NARROW_SLIT, 0),
                "NARROW_SLIT repositions off firing line first");
        assertTrue(HpCombatPolicy.allTacticsTried(HpCombatPolicy.CounterSituation.KITED, 0b111), "all 3 KITED tactics tried");
        assertTrue(!HpCombatPolicy.allTacticsTried(HpCombatPolicy.CounterSituation.KITED, 0b011), "missing 3rd KITED tactic");
        assertTrue(HpCombatPolicy.TACTIC_MIN_TICKS >= 120 && HpCombatPolicy.TACTIC_MAX_TICKS <= 200, "tactic window 6-10s");

        // 4. Bounded heal-retreat (HP < 34% AND consumable; max 1 normal, max 2 boss; <= 100 ticks)
        assertTrue(HpCombatPolicy.canHealRetreat(0.30f, true, 0, false), "normal NPC can heal-retreat once");
        assertTrue(!HpCombatPolicy.canHealRetreat(0.30f, true, 1, false), "normal NPC cannot heal-retreat twice");
        assertTrue(HpCombatPolicy.canHealRetreat(0.30f, true, 1, true), "boss can heal-retreat a second time");
        assertTrue(!HpCombatPolicy.canHealRetreat(0.30f, true, 2, true), "boss cannot heal-retreat a third time");
        assertTrue(!HpCombatPolicy.canHealRetreat(0.34f, true, 0, false), "HP >= 34% cannot heal-retreat");
        assertTrue(!HpCombatPolicy.canHealRetreat(0.20f, false, 0, false), "without consumable cannot heal-retreat");
        assertTrue(HpCombatPolicy.MAX_HEAL_RETREAT_TICKS <= 100, "heal-retreat duration <= 5s");
        assertTrue(HpCombatPolicy.shouldContinueHealRetreat(60, 0.30f, true), "keep retreating while injured with consumable");
        assertTrue(!HpCombatPolicy.shouldContinueHealRetreat(60, 0.72f, true), "stop retreating once HP >= 70%");
        assertTrue(!HpCombatPolicy.shouldContinueHealRetreat(60, 0.50f, false), "stop retreating once consumable is spent");
        assertTrue(!HpCombatPolicy.shouldContinueHealRetreat(0, 0.30f, true), "stop retreating when timer expires");

        // 5. bait_and_retreat gated to <= 5m and 20s (400 tick) cooldown
        assertTrue(HpCombatPolicy.canBaitAndRetreat(4.9, 400L, 0L), "bait allowed at 4.9m after 20s");
        assertTrue(!HpCombatPolicy.canBaitAndRetreat(5.1, 400L, 0L), "bait blocked > 5.0m");
        assertTrue(!HpCombatPolicy.canBaitAndRetreat(3.0, 399L, 0L), "bait blocked < 20s cooldown");

        // 6. Valid leave conditions (NO cheese-logout!)
        assertEquals(
                HpCombatPolicy.LeaveDecision.STAY,
                HpCombatPolicy.evaluateLeaveCondition(1200L, 1000L, 100L, 100L, false, true),
                "stay while player within 64m seen 10s ago"
        );
        assertEquals(
                HpCombatPolicy.LeaveDecision.LEAVE_NO_PLAYER,
                HpCombatPolicy.evaluateLeaveCondition(1300L, 100L, 100L, 100L, false, false),
                "leave after 60s with no player within 64m"
        );
        assertEquals(
                HpCombatPolicy.LeaveDecision.STAY,
                HpCombatPolicy.evaluateLeaveCondition(4000L, 4000L, 4000L, 100L, false, true),
                "stay at 3+ min zero damage if tactics NOT exhausted"
        );
        assertEquals(
                HpCombatPolicy.LeaveDecision.STAY,
                HpCombatPolicy.evaluateLeaveCondition(3699L, 3699L, 100L, 100L, true, true),
                "stay before 3 min (3600 ticks) zero damage"
        );
        assertEquals(
                HpCombatPolicy.LeaveDecision.LEAVE_STALEMATE,
                HpCombatPolicy.evaluateLeaveCondition(3700L, 3700L, 100L, 100L, true, true),
                "leave neutrally after 3 min zero damage and all tactics exhausted"
        );

        System.out.println("PASS: HpCombatPolicyTest (" + passed + " assertions)");
    }
}
