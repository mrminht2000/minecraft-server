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
        System.out.println("SquadPolicyTest: " + checks + " assertions passed");
    }
}
