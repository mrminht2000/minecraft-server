package dev.nguyenngocminh.mc1.humanai;

import java.util.HashMap;
import java.util.Map;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;

/** What the answers about one block mean, and how long they count. Who is asked is up to EditGuard. */
final class EditGuardPolicy {

    enum Act { BREAK, PLACE, USE }

    /** An answer counts for a second. */
    static final int REMEMBER_TICKS = 20;
    static final int MAX_REMEMBERED = 8192;

    private EditGuardPolicy() {
    }

    /**
     * world: spawn protection and border. claimMods: what claim mods with the common interface say. claimed: whether one of
     * them has this block; its word is final then, and without an order nothing in a claim is changed, only a door opened that
     * is open to visitors. events: what the other claim mods say. A question that fails is a no.
     */
    static boolean allows(boolean ordered, Act act, BooleanSupplier world, BooleanSupplier claimMods, BooleanSupplier claimed,
                          BooleanSupplier events, Consumer<Throwable> failed) {
        try {
            if (!world.getAsBoolean() || !claimMods.getAsBoolean()) return false;
            return claimed.getAsBoolean() ? ordered || act == Act.USE : events.getAsBoolean();
        } catch (RuntimeException | LinkageError ex) {
            failed.accept(ex);
            return false;
        }
    }

    /** Per block, not per chunk: the border of a claim may run through the middle of a chunk. */
    record Question(Object dimension, long pos, String who, Act act) {
    }

    private record Answer(boolean yes, long until) {
    }

    static final class Memory {
        private final Map<Question, Answer> answers = new HashMap<>();

        boolean ask(Question question, long tick, BooleanSupplier answer) {
            Answer known = answers.get(question);
            if (known != null && tick < known.until) return known.yes;
            boolean yes = answer.getAsBoolean();
            if (answers.size() >= MAX_REMEMBERED) answers.clear();
            answers.put(question, new Answer(yes, tick + REMEMBER_TICKS));
            return yes;
        }
    }
}
