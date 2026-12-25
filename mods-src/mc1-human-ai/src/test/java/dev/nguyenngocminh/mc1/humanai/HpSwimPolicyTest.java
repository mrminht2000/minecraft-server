package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure standalone unit tests for HP.1 (HpSwimPolicy).
 * Run via: MC_CLASSPATH_DIR=/home/ubuntu/mc1-build-classpath bash scripts/test-human-ai-java.sh
 */
public final class HpSwimPolicyTest {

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

    private static void assertClose(double expected, double actual, double eps, String msg) {
        if (Math.abs(expected - actual) > eps) {
            throw new AssertionError("FAIL: " + msg + " (expected=" + expected + ", actual=" + actual + ")");
        }
        passed++;
    }

    public static void main(String[] args) {
        // 1. Combat air thresholds & hysteresis (<=40% surface until >=80%, <=20% dig if blocked, <=10% blink)
        HpSwimPolicy.AirDecision d1 = HpSwimPolicy.evaluateAir(0.45f, true, true, false, false, false);
        assertEquals(HpSwimPolicy.AirAction.NONE, d1.action(), "combat 45% air does not force surface");
        assertTrue(!d1.mustSurface(), "combat 45% mustSurface=false");

        HpSwimPolicy.AirDecision d2 = HpSwimPolicy.evaluateAir(0.40f, true, true, false, false, false);
        assertEquals(HpSwimPolicy.AirAction.SURFACE, d2.action(), "combat 40% air surfaces");
        assertTrue(d2.mustSurface(), "combat 40% mustSurface=true");
        assertTrue(d2.recoveringAir(), "combat 40% recoveringAir=true");

        HpSwimPolicy.AirDecision d3 = HpSwimPolicy.evaluateAir(0.65f, true, true, false, false, true);
        assertEquals(HpSwimPolicy.AirAction.SURFACE, d3.action(), "hysteresis keeps surfacing at 65%");
        assertTrue(d3.recoveringAir(), "hysteresis keeps recoveringAir=true at 65%");

        HpSwimPolicy.AirDecision d4 = HpSwimPolicy.evaluateAir(0.80f, true, true, false, false, true);
        assertEquals(HpSwimPolicy.AirAction.NONE, d4.action(), "hysteresis stops surfacing at 80%");
        assertTrue(!d4.recoveringAir(), "hysteresis clears recoveringAir at 80%");

        HpSwimPolicy.AirDecision d5 = HpSwimPolicy.evaluateAir(0.20f, true, true, true, false, true);
        assertEquals(HpSwimPolicy.AirAction.DIG_FOR_AIR, d5.action(), "combat <=20% blocked triggers dig");
        assertTrue(d5.mustSurface(), "dig still sets mustSurface");

        HpSwimPolicy.AirDecision d6 = HpSwimPolicy.evaluateAir(0.20f, true, true, false, false, true);
        assertEquals(HpSwimPolicy.AirAction.SURFACE, d6.action(), "combat <=20% unblocked keeps surfacing");

        HpSwimPolicy.AirDecision d7 = HpSwimPolicy.evaluateAir(0.10f, true, true, true, false, true);
        assertEquals(HpSwimPolicy.AirAction.EMERGENCY_BLINK, d7.action(), "combat <=10% triggers emergency blink");

        // 2. Non-combat in water surfaces immediately at 100% air
        HpSwimPolicy.AirDecision nc1 = HpSwimPolicy.evaluateAir(1.0f, true, false, false, false, false);
        assertEquals(HpSwimPolicy.AirAction.SURFACE, nc1.action(), "non-combat in water surfaces even at 100% air");
        assertTrue(nc1.mustSurface(), "non-combat in water mustSurface=true");

        HpSwimPolicy.AirDecision nc2 = HpSwimPolicy.evaluateAir(0.18f, true, false, true, false, false);
        assertEquals(HpSwimPolicy.AirAction.DIG_FOR_AIR, nc2.action(), "non-combat <=20% blocked digs");

        HpSwimPolicy.AirDecision nc3 = HpSwimPolicy.evaluateAir(0.09f, true, false, true, false, false);
        assertEquals(HpSwimPolicy.AirAction.EMERGENCY_BLINK, nc3.action(), "non-combat <=10% blinks");

        HpSwimPolicy.AirDecision nc4 = HpSwimPolicy.evaluateAir(0.50f, false, false, false, false, true);
        assertEquals(HpSwimPolicy.AirAction.NONE, nc4.action(), "dry clears air recovery");
        assertTrue(!nc4.recoveringAir(), "dry resets recoveringAir");

        // 3. Water Breathing (Thalassa) bypasses all air checks and may dive freely
        HpSwimPolicy.AirDecision wb = HpSwimPolicy.evaluateAir(0.05f, true, true, true, true, true);
        assertEquals(HpSwimPolicy.AirAction.NONE, wb.action(), "water_breathing ignores 5% air");
        assertTrue(HpSwimPolicy.canDiveInCombat(0.05f, true), "water_breathing can dive at 5% air");
        assertTrue(!HpSwimPolicy.canDiveInCombat(0.60f, false), "normal NPC cannot dive at 60% air");
        assertTrue(HpSwimPolicy.canDiveInCombat(0.61f, false), "normal NPC can dive above 60% air");

        // 4. Water step costs
        assertClose(0.0, HpSwimPolicy.computeWaterStepCost(false, false, 0, false), 1e-6, "dry cost = 0");
        double shallowCost = HpSwimPolicy.computeWaterStepCost(true, false, 0, false);
        double surfaceCost = HpSwimPolicy.computeWaterStepCost(true, false, 1, false);
        double deep1Cost = HpSwimPolicy.computeWaterStepCost(true, true, 1, false);
        double deep4Cost = HpSwimPolicy.computeWaterStepCost(true, true, 4, false);
        assertTrue(shallowCost > 0.0, "shallow water has positive cost");
        assertClose(4.5, surfaceCost, 1e-6, "surface swim cost = 4.5");
        assertTrue(deep1Cost >= 6.0 + 3.5, "submerged depth 1 cost >= 9.5");
        assertTrue(deep4Cost > deep1Cost, "deeper water costs more");
        assertClose(0.0, HpSwimPolicy.computeWaterStepCost(true, true, 4, true), 1e-6, "water_breathing ignores water cost");

        // 5. Max submerged duration budget (8s ≈ 12 steps)
        assertTrue(!HpSwimPolicy.isSubmergedTooLong(12, false), "12 submerged steps allowed");
        assertTrue(HpSwimPolicy.isSubmergedTooLong(13, false), "13 submerged steps rejected");
        assertTrue(!HpSwimPolicy.isSubmergedTooLong(999, true), "water_breathing ignores submerged limit");

        // 6. Dig ticks (underwater ~5x slower without Aqua Affinity)
        int landTicks = HpSwimPolicy.computeDigTicks(1.5f, false, false);
        int waterNoAa = HpSwimPolicy.computeDigTicks(1.5f, true, false);
        int waterAa = HpSwimPolicy.computeDigTicks(1.5f, true, true);
        assertTrue(landTicks > 0, "stone land ticks > 0");
        assertTrue(waterNoAa >= landTicks * 4, "underwater without aqua affinity ~5x slower");
        assertEquals(landTicks, waterAa, "underwater with aqua affinity matches land");
        assertEquals(-1, HpSwimPolicy.computeDigTicks(-1.0f, false, false), "bedrock unbreakable = -1");
        assertEquals(-1, HpSwimPolicy.computeDigTicks(50.0f, false, false), "obsidian unbreakable = -1");

        // 7. River detour check: 10-block swim river vs 15-block away dry bridge (and 44-tile detour) -> chooses bridge!
        double swimPathCost = 10.0 * (1.0 + surfaceCost);
        double bridgeDetourCost = 15.0 + 10.0 + 15.0;
        assertTrue(bridgeDetourCost < swimPathCost,
                "bridge detour (" + bridgeDetourCost + ") must beat swimming 10-block river (" + swimPathCost + ")");
        assertTrue(44.0 < swimPathCost,
                "44-tile dry bridge detour must beat 10-tile surface swim (" + swimPathCost + ")");

        System.out.println("PASS: HpSwimPolicyTest (" + passed + " assertions)");
    }
}
