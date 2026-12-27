package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure standalone unit tests for HP.5 (HpGodHoverPolicy).
 */
public final class HpGodHoverPolicyTest {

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
        // 1. Max horizontal speed cap <= 0.02 blocks/tick (0.4 m/s) in ALL modes even with huge delta
        double[] v1 = HpGodHoverPolicy.stepHorizontalVelocity(0.0, 0.0, 10.0, 0.0, 0.0, 0.0);
        double spd1 = Math.hypot(v1[0], v1[1]);
        assertTrue(spd1 <= HpGodHoverPolicy.MAX_HORIZ_SPEED_PER_TICK + 1e-9, "max horiz speed <= 0.02 b/t (0.4 m/s)");
        assertTrue(spd1 > 0.0, "accelerates smoothly toward target");

        double[] v2 = HpGodHoverPolicy.stepHorizontalVelocity(0.015, 0.015, 100.0, 100.0, 0.0, 0.0);
        assertTrue(Math.hypot(v2[0], v2[1]) <= HpGodHoverPolicy.MAX_HORIZ_SPEED_PER_TICK + 1e-9, "diagonal speed clamped <= 0.02 b/t");

        double[] vStop = HpGodHoverPolicy.stepHorizontalVelocity(0.01, 0.0, 0.0, 0.0, 0.0, 0.0);
        assertTrue(Math.hypot(vStop[0], vStop[1]) < 0.01, "decelerates smoothly when arrived");

        // 2. Follow behind-offset (3-4m behind, +2m high)
        double[] behind = HpGodHoverPolicy.computeFollowTarget(0.0, 64.0, 0.0, 0.0f); // yaw 0 faces +Z -> behind is -Z
        double hDist = Math.hypot(behind[0], behind[2]);
        assertTrue(hDist >= 3.0 && hDist <= 4.5, "follow target 3-4.5m away from player (got " + hDist + ")");
        assertClose(66.0, behind[1], 0.1, "follow target +2.0m high");
        assertTrue(behind[2] < 0.0, "follow target behind player facing +Z");

        // 3. Light-vanish conditions (ONLY in FOLLOW mode, >=60 ticks CD, >16m OR (>8m && player slow))
        assertTrue(!HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.HOVER, 25.0, 0.0, 100L), "never vanish in HOVER mode");
        assertTrue(!HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.TALKING, 25.0, 0.0, 100L), "never vanish in TALKING mode");
        assertTrue(!HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.FOLLOW, 20.0, 0.0, 59L), "cooldown < 3s (60 ticks) blocks vanish");
        assertTrue(HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.FOLLOW, 16.5, 0.25, 60L), "> 16m triggers vanish even while sprinting");
        assertTrue(!HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.FOLLOW, 10.0, 0.20, 60L), "10m while moving fast waits");
        assertTrue(HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.FOLLOW, 8.5, 0.02, 60L), "> 8m and player slowed triggers vanish");
        assertTrue(!HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.FOLLOW, 7.9, 0.0, 60L), "<= 8m never vanishes");

        // 4. Ceiling-safe Y (2-3m outdoors, lowers smoothly indoors)
        assertClose(66.4, HpGodHoverPolicy.pickCeilingSafeY(64.0, 80.0), 0.1, "outdoors hovers 2.4m above ground");
        assertClose(65.0, HpGodHoverPolicy.pickCeilingSafeY(64.0, 67.0), 0.1, "low 3m ceiling lowers God cleanly to avoid clipping");
        assertClose(64.1, HpGodHoverPolicy.pickCeilingSafeY(64.0, 66.0), 0.1, "very low 2m ceiling keeps God above floor");

        // 5. Re-summon 24m rule
        assertTrue(!HpGodHoverPolicy.shouldRelocateOnSummon(true, 20.0), "same dim 20m stays put");
        assertTrue(!HpGodHoverPolicy.shouldRelocateOnSummon(true, 24.0), "same dim 24m stays put");
        assertTrue(HpGodHoverPolicy.shouldRelocateOnSummon(true, 24.1), "same dim >24m relocates");
        assertTrue(HpGodHoverPolicy.shouldRelocateOnSummon(false, 2.0), "different dim always relocates");

        // 6. Blocking player view check (<2m)
        assertTrue(HpGodHoverPolicy.isTooCloseToPlayer(1.5), "1.5m too close");
        assertTrue(!HpGodHoverPolicy.isTooCloseToPlayer(2.1), "2.1m clear");

        // 6b. A player walking into God: he drifts out to >= 2m, never faster than the cap, and does not run through them
        double gx = 0.5, gz = 0.0, vx = 0.0, vz = 0.0, maxSpeed = 0.0;
        for (int i = 0; i < 400; i++) {
            double[] goal = HpGodHoverPolicy.keepClearOfPlayer(-3.5, 0.0, gx, gz, 0.0, 0.0);
            double[] v = HpGodHoverPolicy.stepHorizontalVelocity(vx, vz, goal[0], goal[1], gx, gz);
            vx = v[0];
            vz = v[1];
            maxSpeed = Math.max(maxSpeed, Math.hypot(vx, vz));
            gx += vx;
            gz += vz;
        }
        assertTrue(maxSpeed <= HpGodHoverPolicy.MAX_HORIZ_SPEED_PER_TICK + 1e-9, "clearance never exceeds the drift speed");
        assertTrue(gx > 1.9, "drifts away from the player instead of through them (x=" + gx + ")");
        assertClose(-3.5, HpGodHoverPolicy.keepClearOfPlayer(-3.5, 1.0, 5.0, 0.0, 0.0, 0.0)[0], 1e-9, "far enough: normal goal");

        // 6c. Stuck behind a wall or floor: reappear, but only after 3s and never inside the vanish cooldown
        assertTrue(HpGodHoverPolicy.shouldVanishPastObstacle(4.0, 60, 60L), "3s against a wall reappears beside the player");
        assertTrue(!HpGodHoverPolicy.shouldVanishPastObstacle(4.0, 59, 60L), "not before 3s");
        assertTrue(!HpGodHoverPolicy.shouldVanishPastObstacle(4.0, 60, 59L), "vanish cooldown still applies");
        assertTrue(!HpGodHoverPolicy.shouldVanishPastObstacle(0.5, 600, 600L), "arrived: nothing to do");

        // 6b. "Follow me" holds through a portal, "stay here" and talking do not
        assertTrue(HpGodHoverPolicy.shouldFollowToOtherDimension(HpGodHoverPolicy.GodMode.FOLLOW, 60L), "follows into the Nether");
        assertTrue(!HpGodHoverPolicy.shouldFollowToOtherDimension(HpGodHoverPolicy.GodMode.FOLLOW, 59L), "not every tick");
        assertTrue(!HpGodHoverPolicy.shouldFollowToOtherDimension(HpGodHoverPolicy.GodMode.HOVER, 600L), "hovering stays");
        assertTrue(!HpGodHoverPolicy.shouldFollowToOtherDimension(HpGodHoverPolicy.GodMode.TALKING, 600L), "finishes talking first");

        // 7. Constants
        assertEquals(200, HpGodHoverPolicy.TALKING_DURATION_TICKS, "talking pauses 10s (200 ticks)");
        assertEquals(4, HpGodHoverPolicy.VANISH_HIDE_TICKS, "vanish hides for 4 ticks");

        System.out.println("PASS: HpGodHoverPolicyTest (" + passed + " assertions)");
    }
}
