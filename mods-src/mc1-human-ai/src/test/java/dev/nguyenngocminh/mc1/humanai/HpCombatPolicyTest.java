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

    private static String offsets(double dx, double dy, double dz) {
        StringBuilder sb = new StringBuilder();
        for (int[] o : HpCombatPolicy.cageDigOffsets(dx, dy, dz)) {
            sb.append('[').append(o[0]).append(',').append(o[1]).append(',').append(o[2]).append(']');
        }
        return sb.toString();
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
        assertEquals(HpCombatPolicy.CounterTactic.SEEK_COVER_FLANK,
                HpCombatPolicy.tacticUnderFire(HpCombatPolicy.CounterTactic.SEEK_COVER_FLANK, 60L, false), "cover while being shot at");
        assertEquals(HpCombatPolicy.CounterTactic.INTERCEPT_CUTOFF,
                HpCombatPolicy.tacticUnderFire(HpCombatPolicy.CounterTactic.SEEK_COVER_FLANK, 400L, false), "nobody shoots: chase");
        assertEquals(HpCombatPolicy.CounterTactic.RANGED_RETURN_FIRE,
                HpCombatPolicy.tacticUnderFire(HpCombatPolicy.CounterTactic.RANGED_RETURN_FIRE, 400L, true), "an archer still shoots");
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
                HpCombatPolicy.evaluateLeaveCondition(4000L, 4000L, 100L, 100L, false, true),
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

        // 7. A5: the 3-minute exit also opens in NORMAL and without a target
        HpCombatPolicy.CounterSituation normal = HpCombatPolicy.CounterSituation.NORMAL;
        HpCombatPolicy.CounterSituation kited = HpCombatPolicy.CounterSituation.KITED;
        assertTrue(HpCombatPolicy.nothingLeftToTry(true, normal, 0), "NORMAL has no tactic to wait for");
        assertTrue(HpCombatPolicy.nothingLeftToTry(false, kited, 0), "no target -> no tactic to wait for");
        assertTrue(!HpCombatPolicy.nothingLeftToTry(true, kited, 0b011), "untried KITED tactic keeps the NPC fighting");
        assertTrue(HpCombatPolicy.nothingLeftToTry(true, kited, 0b111), "all KITED tactics tried");
        assertEquals(
                HpCombatPolicy.LeaveDecision.LEAVE_STALEMATE,
                HpCombatPolicy.evaluateLeaveCondition(3700L, 3700L, 100L, 100L,
                        HpCombatPolicy.nothingLeftToTry(true, normal, 0), true),
                "player hidden in a house nearby: NORMAL + 3 min zero damage -> leave"
        );

        // 8. A10 / D23: hit while walking away -> back to the fight
        assertTrue(!HpCombatPolicy.shouldReturnToFight(5000L, 1400L), "old damage does not stop the walk-away");
        assertTrue(!HpCombatPolicy.shouldReturnToFight(5000L, 4999L), "damage before the walk-away does not count");
        assertTrue(HpCombatPolicy.shouldReturnToFight(5000L, 5000L), "hit in the tick it turned away counts");
        assertTrue(HpCombatPolicy.shouldReturnToFight(5000L, 5060L), "hit while walking away counts");

        // 9. A7: only blocks touching the body, toward the target, head level first
        assertEquals("[1,1,0][1,0,0]", offsets(6.0, 0.0, 0.4), "straight +x");
        assertEquals("[0,1,-1][0,0,-1][-1,1,0][-1,0,0]", offsets(-2.0, 0.0, -5.0), "bigger axis first");
        assertEquals("[0,2,0][1,1,0][1,0,0]", offsets(1.5, 4.0, 0.0), "target overhead -> up first");
        assertEquals("[1,1,0][1,0,0][0,2,0]", offsets(8.0, 3.0, 0.0), "target higher but far -> up last");
        assertEquals("[0,2,0]", offsets(0.2, 3.0, -0.3), "target straight above -> only up");
        assertEquals("", offsets(0.3, 0.0, 0.3), "target on top of the NPC -> nothing to dig");
        for (double[] t : new double[][]{{9, 5, 9}, {-9, 0, 3}, {1, 9, -1}, {-3, -4, -3}}) {
            for (int[] o : HpCombatPolicy.cageDigOffsets(t[0], t[1], t[2])) {
                assertTrue(HpCombatPolicy.isNextToBody(o[0], o[1], o[2]), "every dig offset touches the body");
                assertTrue(o[0] * t[0] >= 0 && o[2] * t[2] >= 0, "never digs away from the target");
            }
        }
        assertTrue(!HpCombatPolicy.isNextToBody(2, 0, 0), "2 blocks away is out of reach");
        assertTrue(!HpCombatPolicy.isNextToBody(1, 0, 1), "diagonal is not adjacent");
        assertTrue(!HpCombatPolicy.isNextToBody(1, 2, 0), "above the head level at the side is not adjacent");
        assertTrue(!HpCombatPolicy.isNextToBody(0, -1, 0), "the floor is never dug");

        // 10. A7: leaning on an old stone wall is not a cage
        assertTrue(HpCombatPolicy.isBoxedIn(3, 0, false), "3 blocked sides = cage");
        assertTrue(!HpCombatPolicy.isBoxedIn(2, 500, false), "stuck in the corner of an old house -> do not dig");
        assertTrue(HpCombatPolicy.isBoxedIn(1, 20, true), "stuck on a block placed in this fight -> dig");
        assertTrue(!HpCombatPolicy.isBoxedIn(1, 19, true), "not stuck long enough");

        // 10b. HP-6: the stuck blink is ready after 2 s, digging starts after 4 s, so the blink has to wait for the dig
        HpCombatPolicy.CounterSituation boxed = HpCombatPolicy.CounterSituation.BOXED_IN;
        assertTrue(HpCombatPolicy.mustDigBeforeBlink(true, normal, 0), "caged, first 4 s -> no blink yet");
        assertTrue(HpCombatPolicy.mustDigBeforeBlink(true, normal, 3), "rotation left over from another situation does not count");
        assertTrue(HpCombatPolicy.mustDigBeforeBlink(true, boxed, 0), "digging -> no blink");
        assertTrue(!HpCombatPolicy.mustDigBeforeBlink(true, boxed, 1), "a full digging turn did not help -> blink");
        assertTrue(!HpCombatPolicy.mustDigBeforeBlink(false, normal, 0), "nothing diggable (obsidian, Bell zone) -> blink");

        // 11. A10: pillar needs headroom and at most one block per 8 ticks
        assertEquals(HpCombatPolicy.PillarMove.PLACE, HpCombatPolicy.pillarMove(3.0, true, 8L), "8 ticks -> next block");
        assertEquals(HpCombatPolicy.PillarMove.WAIT, HpCombatPolicy.pillarMove(3.0, true, 7L), "7 ticks -> wait on the pillar");
        assertEquals(HpCombatPolicy.PillarMove.NONE, HpCombatPolicy.pillarMove(3.0, false, 100L), "ceiling -> no pillar");
        assertEquals(HpCombatPolicy.PillarMove.NONE, HpCombatPolicy.pillarMove(1.0, true, 100L), "high enough -> stop");

        // 12. A10: a Water Breathing NPC rises only for a target above it
        assertTrue(!HpCombatPolicy.diverMustRise(-6.0), "target below -> dive");
        assertTrue(!HpCombatPolicy.diverMustRise(0.0), "same depth -> stay level");
        assertTrue(!HpCombatPolicy.diverMustRise(0.5), "bobbing at the same depth -> stay level");
        assertTrue(HpCombatPolicy.diverMustRise(1.0), "target above -> swim up");

        // 13. After a victory the NPC walks away for the full time; otherwise it is gone once out of sight
        assertTrue(HpCombatPolicy.holdsTheField(HpCombatPolicy.VICTORY_WAIT_TICKS, HpCombatPolicy.LEAVE_AFTER_VICTORY), "victor waits for revenge");
        assertTrue(!HpCombatPolicy.holdsTheField(HpCombatPolicy.WALK_AWAY_TICKS, HpCombatPolicy.LEAVE_AFTER_VICTORY), "then he goes");
        assertTrue(!HpCombatPolicy.holdsTheField(2000, "stalemate_3m"), "nobody else waits");
        assertTrue(!HpCombatPolicy.isWalkAwayDone(60, true, HpCombatPolicy.LEAVE_AFTER_VICTORY), "victor does not vanish on the spot");
        assertTrue(HpCombatPolicy.isWalkAwayDone(0, false, HpCombatPolicy.LEAVE_AFTER_VICTORY), "victor leaves after its walk");
        assertTrue(HpCombatPolicy.isWalkAwayDone(60, true, "stalemate_3m"), "out of sight -> gone");
        assertTrue(!HpCombatPolicy.isWalkAwayDone(60, false, "stalemate_3m"), "still in sight -> keep walking");

        // 14. A friendly NPC forgives a stray hit, not two within 10 seconds
        assertTrue(HpCombatPolicy.isStrayHit(100000L), "first hit is forgiven");
        assertTrue(!HpCombatPolicy.isStrayHit(200L), "second hit within 10 s is not");
        assertTrue(HpCombatPolicy.isStrayHit(201L), "much later it is a stray hit again");

        System.out.println("PASS: HpCombatPolicyTest (" + passed + " assertions)");
    }
}
