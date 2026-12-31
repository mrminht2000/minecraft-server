package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

public final class MoveShapesTest {

    private static int checks;

    private static void check(boolean ok, String what) {
        checks++;
        if (!ok) throw new AssertionError(what);
    }

    /** Leaps at somebody who moves with (vx, vz) all the time and returns how far beside him it lands. */
    private static double leap(double dist, double vx, double vz) {
        double x = 0, y = 0, z = 0, vy = 0.92, tx = dist, tz = 0;
        double[] v = {0, 0};
        for (int t = 0; t < 80; t++) {
            int left = MoveShapes.airTicks(vy, y);
            if (left > MoveShapes.LEAP_LOCK_TICKS) v = MoveShapes.leapSpeed(tx + vx * 2 - x, tz + vz * 2 - z, left);
            x += v[0];
            z += v[1];
            y += vy;
            vy = (vy - 0.08) * 0.98;
            tx += vx;
            tz += vz;
            if (y <= 0) return Math.hypot(tx - x, tz - z);
        }
        throw new AssertionError("never lands");
    }

    public static void main(String[] args) {
        // The leap meets whoever stands, walks or runs on without a turn, from any distance it starts at
        for (double d = 1; d <= 9; d += 0.5) {
            check(leap(d, 0, 0) < 0.3, "stands at " + d + ": " + leap(d, 0, 0));
            check(leap(d, 0, 0.22) < 1.2, "walks aside at " + d + ": " + leap(d, 0, 0.22));
            check(leap(d, 0, 0.28) < 1.5, "runs aside at " + d + ": " + leap(d, 0, 0.28));
            check(leap(d, 0.28, 0) < 1.6, "runs away at " + d + ": " + leap(d, 0.28, 0));
        }
        int up = MoveShapes.airTicks(0.92, 0);
        check(up > 18 && up < 26, "a leap lasts about a second: " + up);
        check(MoveShapes.airTicks(-1.0, 0) == 1, "down already");
        check(MoveShapes.falloff(0.5, 1.5, 4) == 1.0 && MoveShapes.falloff(4.1, 1.5, 4) == 0.0, "full in the middle, nothing outside");
        check(MoveShapes.falloff(3.9, 1.5, 4) > 0.3 && MoveShapes.falloff(2, 1.5, 4) > MoveShapes.falloff(3, 1.5, 4), "less toward the edge");
        List<double[]> bow = MoveShapes.crescent(0, 1, 2, 120, 0, 9);
        check(bow.stream().allMatch(p -> Math.abs(Math.hypot(p[0], p[2]) - 2) < 1e-9 && p[2] >= 1 - 1e-9), "the bow lies in front");
        check(MoveShapes.crescent(1, 0, 2, 120, Math.PI / 2, 9).stream().anyMatch(p -> p[1] > 1.5), "it can stand upright");
        check(MoveShapes.helix(1, 3, 1, 0, 2, 8).size() == 16 && MoveShapes.ball(2, 30).stream().allMatch(p -> Math.abs(Math.sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]) - 2) < 1e-9), "helix and ball");
        // Looking south (yaw 0) the wings are to the north, one on each side
        List<double[]> w = MoveShapes.wings(0, 0, 1.6);
        check(w.stream().allMatch(p -> p[2] < 0) && w.stream().anyMatch(p -> p[0] > 1) && w.stream().anyMatch(p -> p[0] < -1), "wings on the back");
        check(MoveShapes.besideLine(5, 1, 1, 0, 14) == 1.0 && Double.isInfinite(MoveShapes.besideLine(-1, 0, 1, 0, 14)) && Double.isInfinite(MoveShapes.besideLine(15, 0, 1, 0, 14)), "beside the line");
        double[] t = MoveShapes.turn(1, 0, 0, 1, 0.1);
        check(Math.abs(Math.atan2(t[1], t[0]) - 0.1) < 1e-9 && MoveShapes.turn(1, 0, 1, 0.05, 0.1)[1] < 0.06, "turns no faster than it may");
        System.out.println("MoveShapesTest: " + checks + " checks passed");
    }
}
