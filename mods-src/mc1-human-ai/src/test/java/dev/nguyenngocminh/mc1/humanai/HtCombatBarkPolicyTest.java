package dev.nguyenngocminh.mc1.humanai;

import java.util.EnumSet;
import java.util.Set;

/**
 * Pure standalone unit tests for HT.3 / HT.4 combat bark policy and snapshot cadence.
 */
public final class HtCombatBarkPolicyTest {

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
        // 1. All 13 required cue codes exist
        assertEquals(13, HtCombatBarkPolicy.CueCode.values().length, "Exactly 13 cue codes");
        for (String name : new String[]{
                "KITED", "FLEEING", "RETURNED", "HIGH_GROUND", "HIDING", "TRAPPED",
                "SHIELDED", "PLAYER_HEALS", "BIG_HIT", "COMBO", "NPC_LOW", "ALLY_DOWN", "LONG_FIGHT"
        }) {
            HtCombatBarkPolicy.CueCode parsed = HtCombatBarkPolicy.CueCode.parse(name);
            assertTrue(parsed != null, "CueCode exists: " + name);
        }

        // 2. Env clamping (10..120 seconds)
        assertEquals(10, HtCombatBarkPolicy.clampBarkSeconds(3), "clamp low 10");
        assertEquals(20, HtCombatBarkPolicy.clampBarkSeconds(20), "default 20");
        assertEquals(120, HtCombatBarkPolicy.clampBarkSeconds(300), "clamp high 120");

        // 3. Priority order: ALLY_DOWN > NPC_LOW > BIG_HIT > others
        Set<HtCombatBarkPolicy.CueCode> cues = EnumSet.of(
                HtCombatBarkPolicy.CueCode.KITED,
                HtCombatBarkPolicy.CueCode.BIG_HIT,
                HtCombatBarkPolicy.CueCode.NPC_LOW,
                HtCombatBarkPolicy.CueCode.ALLY_DOWN
        );
        assertEquals(HtCombatBarkPolicy.CueCode.ALLY_DOWN, HtCombatBarkPolicy.pickHighestPriority(cues), "ALLY_DOWN top priority");
        cues.remove(HtCombatBarkPolicy.CueCode.ALLY_DOWN);
        assertEquals(HtCombatBarkPolicy.CueCode.NPC_LOW, HtCombatBarkPolicy.pickHighestPriority(cues), "NPC_LOW second priority");
        cues.remove(HtCombatBarkPolicy.CueCode.NPC_LOW);
        assertEquals(HtCombatBarkPolicy.CueCode.BIG_HIT, HtCombatBarkPolicy.pickHighestPriority(cues), "BIG_HIT third priority");
        cues.remove(HtCombatBarkPolicy.CueCode.BIG_HIT);
        assertEquals(HtCombatBarkPolicy.CueCode.KITED, HtCombatBarkPolicy.pickHighestPriority(cues), "KITED remaining");
        assertEquals(null, HtCombatBarkPolicy.pickHighestPriority(EnumSet.noneOf(HtCombatBarkPolicy.CueCode.class)), "empty returns null");

        long[] freshCodes = new long[HtCombatBarkPolicy.CueCode.values().length];
        java.util.Arrays.fill(freshCodes, -100000L);

        // 4. First-time guaranteed emission for KITED, FLEEING, ALLY_DOWN even when rand=0.99
        for (HtCombatBarkPolicy.CueCode guaranteed : new HtCombatBarkPolicy.CueCode[]{
                HtCombatBarkPolicy.CueCode.KITED,
                HtCombatBarkPolicy.CueCode.FLEEING,
                HtCombatBarkPolicy.CueCode.ALLY_DOWN
        }) {
            assertTrue(HtCombatBarkPolicy.canEmit(
                    guaranteed, 1000L, -100000L, freshCodes, -100000L, -100000L,
                    0, 20, true, true, false, false, false, 0.99
            ), guaranteed + " first time always emits");
        }

        // Second time uses 50% probability
        int kitedBit = 1 << HtCombatBarkPolicy.CueCode.KITED.ordinal();
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.KITED, 3000L, -100000L, freshCodes, -100000L, -100000L,
                kitedBit, 20, true, true, false, false, false, 0.50
        ), "2nd KITED with rand=0.50 skipped");
        assertTrue(HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.KITED, 3000L, -100000L, freshCodes, -100000L, -100000L,
                kitedBit, 20, true, true, false, false, false, 0.49
        ), "2nd KITED with rand=0.49 emitted");

        // Non-guaranteed cue uses 50% on first try
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.SHIELDED, 1000L, -100000L, freshCodes, -100000L, -100000L,
                0, 20, true, true, false, false, false, 0.75
        ), "SHIELDED uses 50% even first time");

        // 5. Per-NPC cooldown (20s = 400t default)
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.BIG_HIT, 1399L, 1000L, freshCodes, -100000L, -100000L,
                0, 20, true, true, false, false, false, 0.1
        ), "399 ticks < 20s per-NPC cooldown blocks");
        assertTrue(HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.BIG_HIT, 1400L, 1000L, freshCodes, -100000L, -100000L,
                0, 20, true, true, false, false, false, 0.1
        ), "400 ticks == 20s per-NPC cooldown allows");

        // 6. Same-code cooldown (60s = 1200t)
        long[] usedShield = freshCodes.clone();
        usedShield[HtCombatBarkPolicy.CueCode.SHIELDED.ordinal()] = 1000L;
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.SHIELDED, 2199L, 1000L, usedShield, -100000L, -100000L,
                0, 20, true, true, false, false, false, 0.1
        ), "1199 ticks < 60s same-code cooldown blocks");
        assertTrue(HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.SHIELDED, 2200L, 1000L, usedShield, -100000L, -100000L,
                0, 20, true, true, false, false, false, 0.1
        ), "1200 ticks == 60s same-code cooldown allows");

        // 7. Squad / global per-player cooldown (12s = 240t)
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.ALLY_DOWN, 1239L, -100000L, freshCodes, 1000L, -100000L,
                0, 20, true, true, false, false, false, 0.0
        ), "239 ticks < 12s squad-per-player cooldown blocks");
        assertTrue(HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.ALLY_DOWN, 1240L, -100000L, freshCodes, 1000L, -100000L,
                0, 20, true, true, false, false, false, 0.0
        ), "240 ticks == 12s squad-per-player cooldown allows");

        // 8. 10s (200t) quiet window after player chat
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.KITED, 1199L, -100000L, freshCodes, -100000L, 1000L,
                0, 20, true, true, false, false, false, 0.0
        ), "199 ticks < 10s chat quiet window blocks");
        assertTrue(HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.KITED, 1200L, -100000L, freshCodes, -100000L, 1000L,
                0, 20, true, true, false, false, false, 0.0
        ), "200 ticks == 10s chat quiet window allows");

        // 9. Hard silence gates
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.ALLY_DOWN, 5000L, -100000L, freshCodes, -100000L, -100000L,
                0, 20, false, true, false, false, false, 0.0
        ), "disabled flag blocks");
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.ALLY_DOWN, 5000L, -100000L, freshCodes, -100000L, -100000L,
                0, 20, true, false, false, false, false, 0.0
        ), "inactive fight blocks");
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.ALLY_DOWN, 5000L, -100000L, freshCodes, -100000L, -100000L,
                0, 20, true, true, true, false, false, 0.0
        ), "AFK player blocks");
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.ALLY_DOWN, 5000L, -100000L, freshCodes, -100000L, -100000L,
                0, 20, true, true, false, true, false, 0.0
        ), "dead player blocks");
        assertTrue(!HtCombatBarkPolicy.canEmit(
                HtCombatBarkPolicy.CueCode.ALLY_DOWN, 5000L, -100000L, freshCodes, -100000L, -100000L,
                0, 20, true, true, false, false, true, 0.0
        ), "surrendered player blocks");

        // 10. Snapshot cadence: immediately at start (-1), then every 1200 ticks (60s)
        assertTrue(HtCombatBarkPolicy.shouldEmitCombatSnapshot(100L, -1L), "emit immediately on fight start");
        assertTrue(!HtCombatBarkPolicy.shouldEmitCombatSnapshot(1299L, 100L), "1199 ticks -> no snapshot");
        assertTrue(HtCombatBarkPolicy.shouldEmitCombatSnapshot(1300L, 100L), "1200 ticks -> emit snapshot");

        // 11. A11: FLEEING needs traded hits and a player who really runs
        assertTrue(!HtCombatBarkPolicy.hitsExchanged(1000L, 1000L, 1200L), "NPC has not landed a hit yet");
        assertTrue(!HtCombatBarkPolicy.hitsExchanged(1000L, 1100L, 500L), "player has not hit in this fight");
        assertTrue(HtCombatBarkPolicy.hitsExchanged(1000L, 1100L, 1200L), "both landed a hit");
        assertTrue(HtCombatBarkPolicy.hitsExchanged(1000L, 1100L, 999L), "the provoking hit counts");
        assertTrue(!HtCombatBarkPolicy.hitsExchanged(1000L, 1100L, 979L), "a hit from an earlier fight does not count");
        assertTrue(HtCombatBarkPolicy.isMovingAway(0, 0, 17, 0, 30, 0), "ran 13 blocks away");
        assertTrue(HtCombatBarkPolicy.isMovingAway(15, 0, 17, 0, 35, 0), "still fleeing when the NPC keeps up");
        assertTrue(!HtCombatBarkPolicy.isMovingAway(0, 0, 20, 0, 20, 0), "standing still at range is not fleeing");
        assertTrue(!HtCombatBarkPolicy.isMovingAway(0, 0, 20, -6, 20, 6), "strafing at range is not fleeing");
        assertTrue(!HtCombatBarkPolicy.isMovingAway(0, 0, 30, 0, 18, 0), "coming closer is not fleeing");

        System.out.println("PASS: HtCombatBarkPolicyTest (" + passed + " assertions)");
    }
}
