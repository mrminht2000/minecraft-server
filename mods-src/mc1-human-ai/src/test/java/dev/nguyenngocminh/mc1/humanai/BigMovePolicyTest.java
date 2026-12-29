package dev.nguyenngocminh.mc1.humanai;

/** Standalone checks for the wind-up of strong moves. */
public final class BigMovePolicyTest {
    private static int passed;

    private static void eq(String name, Object want, Object got) {
        if (!want.equals(got)) {
            throw new AssertionError(name + ": expected " + want + ", got " + got);
        }
        passed++;
    }

    public static void main(String[] args) {
        BigMovePolicy.Phase no = BigMovePolicy.Phase.NO;
        BigMovePolicy.Phase wait = BigMovePolicy.Phase.WAIT;
        BigMovePolicy.Phase go = BigMovePolicy.Phase.GO;

        BigMovePolicy m = new BigMovePolicy();
        long t = 1000L;
        eq("starts", wait, m.ask("mace", 20, t));
        eq("other move waits its turn", no, m.ask("trident", 20, t));
        for (int i = 1; i < 20; i++) {
            eq("winding up " + i, wait, m.tick(true, true, 40.0f, t + i));
            eq("still asked " + i, wait, m.ask("mace", 20, t + i));
        }
        eq("a full second later", go, m.tick(true, true, 40.0f, t + 20));
        eq("the move is said once", go, m.ask("mace", 20, t + 20));
        eq("never twice in a row", no, m.ask("mace", 20, t + 21));
        eq("nor another one", no, m.ask("trident", 20, t + 79));
        eq("3 s later", wait, m.ask("trident", 20, t + 80));

        m.onHurt(7.5f);
        eq("one blow does not stop it, however little health it has", wait, m.tick(true, true, 24.0f, t + 81));
        m.onHurt(1.0f);
        eq("the next one on top does", no, m.tick(true, true, 24.0f, t + 82));
        eq("broken off", false, m.isWindingUp());
        eq("and it has to recover", no, m.ask("trident", 20, t + 90));

        t += 200;
        m.ask("mace", 20, t);
        m.onHurt(20.0f);
        eq("a boss takes more: a quarter of its health", wait, m.tick(true, true, 100.0f, t + 1));
        m.onHurt(5.0f);
        eq("and then staggers", no, m.tick(true, true, 100.0f, t + 2));
        t += 200;
        m.ask("mace", 20, t);
        eq("no target, no move", no, m.tick(false, false, 40.0f, t + 1));
        t += 200;
        m.ask("mace", 20, t);
        for (int i = 1; i <= BigMovePolicy.LOST_SIGHT_TICKS; i++) {
            eq("a moment behind a tree is fine", wait, m.tick(true, false, 40.0f, t + i));
        }
        eq("hidden: broken off", no, m.tick(true, false, 40.0f, t + 11));

        t += 200;
        m.ask("mace", 3, t);
        eq("never shorter than half a second", BigMovePolicy.MIN_WARN_TICKS, m.ticksLeft());
        for (int i = 1; i <= 10; i++) {
            m.tick(true, true, 40.0f, t + i);
        }
        eq("a missed moment is gone", no, m.ask("mace", 20, t + 16));
        System.out.println("PASS: BigMovePolicyTest (" + passed + " assertions)");
    }
}
