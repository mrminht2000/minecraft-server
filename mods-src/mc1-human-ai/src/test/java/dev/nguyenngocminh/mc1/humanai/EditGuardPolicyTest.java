package dev.nguyenngocminh.mc1.humanai;

import dev.nguyenngocminh.mc1.humanai.EditGuardPolicy.Act;

import java.util.function.BooleanSupplier;

/** Standalone pure-Java unit test suite for EditGuardPolicy. */
public final class EditGuardPolicyTest {
    private static int passed = 0;
    private static int failures = 0;
    private static final BooleanSupplier YES = () -> true, NO = () -> false;
    private static final BooleanSupplier BROKEN = () -> {
        throw new IllegalStateException("claim mod broke");
    };
    private static final BooleanSupplier OLD = () -> {
        throw new NoSuchMethodError("claim mod of another version");
    };

    private static void check(String what, boolean ok) {
        if (!ok) throw new AssertionError("FAIL: " + what);
        passed++;
    }

    private static boolean allows(boolean ordered, Act act, BooleanSupplier world, BooleanSupplier mods, BooleanSupplier claimed, BooleanSupplier events) {
        return EditGuardPolicy.allows(ordered, act, world, mods, claimed, events, ex -> failures++);
    }

    public static void main(String[] args) {
        for (Act act : Act.values()) {
            check("open land, ordered: " + act, allows(true, act, YES, YES, NO, YES));
            check("open land, nobody: " + act, allows(false, act, YES, YES, NO, YES));
            check("spawn protection: " + act, !allows(true, act, NO, YES, NO, YES));
            check("no leave in the claim: " + act, !allows(true, act, YES, NO, YES, YES));
            check("claim mod without the common interface: " + act, !allows(true, act, YES, YES, NO, NO));
            check("the common interface has the last word: " + act, allows(true, act, YES, YES, YES, NO));
        }
        check("a fight changes nothing in a claim", !allows(false, Act.BREAK, YES, YES, YES, YES) && !allows(false, Act.PLACE, YES, YES, YES, YES));
        check("a door open to visitors", allows(false, Act.USE, YES, YES, YES, NO));
        check("a door closed to visitors", !allows(false, Act.USE, YES, NO, YES, NO));

        failures = 0;
        for (BooleanSupplier bad : new BooleanSupplier[]{BROKEN, OLD}) {
            check("world fails", !allows(true, Act.BREAK, bad, YES, NO, YES));
            check("claim mod fails", !allows(true, Act.BREAK, YES, bad, NO, YES));
            check("claim lookup fails", !allows(true, Act.BREAK, YES, YES, bad, YES));
            check("event fails", !allows(true, Act.BREAK, YES, YES, NO, bad));
        }
        check("every failure is told", failures == 8);

        EditGuardPolicy.Memory memory = new EditGuardPolicy.Memory();
        int[] asked = {0};
        BooleanSupplier land = () -> ++asked[0] == 1;
        EditGuardPolicy.Question here = new EditGuardPolicy.Question("overworld", 5L, "anna", Act.BREAK);
        check("first answer", memory.ask(here, 100, land));
        check("remembered", memory.ask(new EditGuardPolicy.Question("overworld", 5L, "anna", Act.BREAK), 119, land) && asked[0] == 1);
        check("asked anew after a second", !memory.ask(here, 120, land) && asked[0] == 2);
        check("a no is remembered too", !memory.ask(here, 139, land) && asked[0] == 2);
        memory.ask(new EditGuardPolicy.Question("overworld", 6L, "anna", Act.BREAK), 121, land);
        memory.ask(new EditGuardPolicy.Question("overworld", 5L, "ben", Act.BREAK), 121, land);
        memory.ask(new EditGuardPolicy.Question("overworld", 5L, "anna", Act.USE), 121, land);
        memory.ask(new EditGuardPolicy.Question("the_nether", 5L, "anna", Act.BREAK), 121, land);
        check("another block, player, act or dimension is another question", asked[0] == 6);
        for (long i = 0; i <= EditGuardPolicy.MAX_REMEMBERED; i++) {
            memory.ask(new EditGuardPolicy.Question("overworld", 1000 + i, "anna", Act.BREAK), 122, NO);
        }
        memory.ask(here, 123, land);
        check("never grows without end", asked[0] == 7);
        System.out.println("PASS: EditGuardPolicyTest (" + passed + " assertions)");
    }
}
