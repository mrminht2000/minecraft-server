package dev.nguyenngocminh.mc1.humanai;

public final class SquadPolicyTest {
    private static int checks;

    private static void eq(boolean want, boolean got, String what) {
        checks++;
        if (want != got) throw new AssertionError(what + ": expected " + want + ", got " + got);
    }

    public static void main(String[] args) {
        for (long t = 0; t < 2000; t += 7) {
            boolean a = SquadPolicy.waits("garrett", 0.9f, false, "riven", 0.8f, false, t);
            boolean b = SquadPolicy.waits("riven", 0.8f, false, "garrett", 0.9f, false, t);
            eq(true, a != b, "exactly one of a pair is in front, tick " + t);
        }
        eq(true, SquadPolicy.waits("a", 1f, false, "b", 1f, false, 160) != SquadPolicy.waits("a", 1f, false, "b", 1f, false, 0), "they take turns");
        for (long t : new long[]{0, 160}) {
            eq(true, SquadPolicy.waits("vexia", 1f, true, "riven", 0.1f, false, t), "the archer never goes in front");
            eq(false, SquadPolicy.waits("riven", 0.1f, false, "vexia", 1f, true, t), "so the other one does");
            eq(true, SquadPolicy.waits("a", 0.2f, false, "b", 0.9f, false, t), "the wounded one steps back");
            eq(false, SquadPolicy.waits("b", 0.9f, false, "a", 0.2f, false, t), "and is relieved");
        }
        for (int all = 2; all <= 6; all++) {
            for (int a = 0; a < all; a++) {
                for (int b = 0; b < a; b++) {
                    double apart = Math.abs(Math.IEEEremainder(SquadPolicy.side(a, all, 0.4) - SquadPolicy.side(b, all, 0.4), 2 * Math.PI));
                    eq(true, apart > 2 * Math.PI / all - 0.01 || apart > Math.PI / 2, all + " fighters stand on different sides: " + a + ", " + b);
                }
            }
        }
        eq(true, SquadPolicy.side(0, 4, 1.0) == 1.0, "the first stays where he is");
        for (int i = 0; i < 4; i++) {
            double off = Math.abs(SquadPolicy.sideBehind(i, 0.0));
            eq(true, off > 0.5 && off < Math.PI / 2, "archers behind the first, but not in his back");
        }
        eq(true, SquadPolicy.fallsBack(0.2f, 0.9f) && !SquadPolicy.fallsBack(0.2f, 0.3f) && !SquadPolicy.fallsBack(0.5f, 1f), "only behind somebody healthier");
        // On the way round he always arrives, also after a foe who backs off
        for (double by : new double[]{-3.0, -1.6, -1.0, 1.0, 1.6, 3.0}) {
            for (double flees : new double[]{0.0, 0.1, 0.2}) {
                double x = 9, z = 0, fx = 0, side = by;
                int ticks = 0;
                for (; ticks < 400 && Math.hypot(x - fx, z) > 4.2; ticks++) {
                    double now = Math.atan2(z, x - fx), left = Math.IEEEremainder(side - now, 2 * Math.PI), dist = Math.hypot(x - fx, z);
                    double[] go = Math.abs(left) > 0.9 ? SquadPolicy.roundWay(now, left, dist) : new double[]{0, 0};
                    double dx = fx + go[0] - x, dz = go[1] - z, n = Math.max(0.01, Math.hypot(dx, dz));
                    x += dx / n * 0.28;
                    z += dz / n * 0.28;
                    fx -= flees;
                }
                eq(true, ticks < 250, "gets there, round by " + by + ", foe backs off at " + flees + ": " + ticks);
            }
        }
        System.out.println("SquadPolicyTest: " + checks + " assertions passed");
    }
}
