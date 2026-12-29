package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

public final class VillagerMovePolicyTest {

    private static int passed = 0;

    private static void check(String name, boolean ok) {
        if (!ok) throw new AssertionError(name);
        passed++;
    }

    public static void main(String[] args) {
        check("five Emeralds near by", VillagerMovePolicy.fee(0) == 5 && VillagerMovePolicy.fee(99.9) == 5);
        check("one more for every hundred blocks", VillagerMovePolicy.fee(100) == 6 && VillagerMovePolicy.fee(1050) == 15);
        check("all together", VillagerMovePolicy.total(List.of(3.0, 250.0, 99.0)) == 17 && VillagerMovePolicy.total(List.of()) == 0);
        check("a wall is looked through, a floor is stood on", VillagerMovePolicy.goesThrough(0, false) && !VillagerMovePolicy.goesThrough(1, false));
        check("sneaking turns it round", !VillagerMovePolicy.goesThrough(0, true) && VillagerMovePolicy.goesThrough(1, true));
        check("a ceiling clicked from inside means the room below", !VillagerMovePolicy.goesThrough(-1, false) && !VillagerMovePolicy.goesThrough(-1, true));
        System.out.println("PASS: VillagerMovePolicyTest (" + passed + " assertions)");
    }
}
