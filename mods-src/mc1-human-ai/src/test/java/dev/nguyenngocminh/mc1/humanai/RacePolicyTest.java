package dev.nguyenngocminh.mc1.humanai;

import java.util.List;
import java.util.Random;

public final class RacePolicyTest {
    private static int checks;

    private static void check(boolean ok, String what) {
        checks++;
        if (!ok) throw new AssertionError(what);
    }

    public static void main(String[] args) {
        for (int seed = 0; seed < 50; seed++) {
            RacePolicy.Water sea = (x, z) -> !(Math.abs(x - 40) < 6 && Math.abs(z) < 60); // an island beside the start
            List<int[]> course = RacePolicy.course(0, 0, sea, new Random(seed));
            check(course != null && course.size() == RacePolicy.MARKS, "a course on open water");
            int x = 0, z = 0;
            for (int[] m : course) {
                check(Math.abs(Math.hypot(m[0] - x, m[1] - z) - RacePolicy.LEG) < 1.5, "even legs");
                check(RacePolicy.isClear(x, z, m[0], m[1], sea), "never across the island");
                x = m[0];
                z = m[1];
            }
        }
        check(RacePolicy.course(0, 0, (x, z) -> Math.hypot(x, z) < 20, new Random(1)) == null, "a pond is too small");
        check(RacePolicy.course(0, 0, (x, z) -> Math.abs(z) < 8, new Random(1)) != null, "a river is enough");
        check(RacePolicy.passes(4.0, 0.5, new int[]{0, 0}) && !RacePolicy.passes(7.0, 0.5, new int[]{0, 0}), "close by counts as passed");
        System.out.println("RacePolicyTest: " + checks + " assertions passed");
    }
}
