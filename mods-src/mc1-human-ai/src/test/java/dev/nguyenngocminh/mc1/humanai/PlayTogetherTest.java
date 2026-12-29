package dev.nguyenngocminh.mc1.humanai;

public final class PlayTogetherTest {

    private static int passed = 0;

    private static void check(String name, boolean ok) {
        if (!ok) throw new AssertionError(name);
        passed++;
    }

    public static void main(String[] args) {
        check("friends share unless told otherwise", PlayTogether.on() && !PlayTogether.keepsApart("ann", "bob"));
        PlayTogether.set(false);
        check("apart", PlayTogether.keepsApart("ann", "bob"));
        check("his own stays his own", !PlayTogether.keepsApart("ann", "Ann"));
        PlayTogether.set(true);
        check("and back", !PlayTogether.keepsApart("ann", "bob"));
        System.out.println("PASS: PlayTogetherTest (" + passed + " assertions)");
    }
}
