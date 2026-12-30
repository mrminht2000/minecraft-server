package dev.nguyenngocminh.mc1.humanai;

import java.util.EnumSet;
import java.util.List;

public final class SignaturePolicyTest {

    private static int checks;

    private static void check(boolean ok, String what) {
        checks++;
        if (!ok) throw new AssertionError(what);
    }

    public static void main(String[] args) {
        for (String line : SignaturePolicy.allShouts()) check(!line.isBlank() && line.length() <= 90, line);
        for (SignaturePolicy.Move m : SignaturePolicy.Move.values()) {
            check(m.kind.matches("[a-z_]+"), "the log reader knows such names: " + m.kind);
            check(m.warnTicks >= BigMovePolicy.MIN_WARN_TICKS && m.warnTicks <= BigMovePolicy.MAX_WARN_TICKS, m + " is announced");
            check(("Duskshot" + m.hint).length() <= 60, "fits above the hotbar: " + m.hint);
            check(SignaturePolicy.shout("nobody", m, 7).length() > 3, m + " has words for everybody");
        }
        // Who has what
        check(SignaturePolicy.movesOf("corvus", true, false, false).equals(List.of(SignaturePolicy.Move.STORM)), "a trident calls the storm first");
        check(SignaturePolicy.movesOf("corvus", true, false, true).equals(List.of(SignaturePolicy.Move.RIPTIDE, SignaturePolicy.Move.BOLT)), "then uses it");
        check(SignaturePolicy.movesOf("ignis", false, true, false).equals(List.of(SignaturePolicy.Move.LAVA, SignaturePolicy.Move.SKYFALL)), "lava and mace");
        check(SignaturePolicy.movesOf("riven", false, true, false).equals(List.of(SignaturePolicy.Move.SKYFALL)), "whoever learned the mace");
        check(SignaturePolicy.movesOf("garrett", false, false, false).isEmpty(), "a beginner's foe stays plain");
        EnumSet<SignaturePolicy.Move> used = EnumSet.noneOf(SignaturePolicy.Move.class);
        for (String n : List.of("ignis", "bjorn", "kaelen", "valkyr", "vexia", "zahir", "sylas")) used.addAll(SignaturePolicy.movesOf(n, false, false, false));
        used.addAll(SignaturePolicy.movesOf("x", true, true, true));
        used.addAll(SignaturePolicy.movesOf("x", true, true, false));
        check(used.size() == SignaturePolicy.Move.values().length, "every move belongs to somebody: " + used);
        // When
        check(!SignaturePolicy.mayStart(0.56f, 0, false), "not in the first half");
        check(SignaturePolicy.mayStart(0.55f, 0, false), "from half on");
        check(!SignaturePolicy.mayStart(0.3f, 1, false), "not one after the other");
        check(!SignaturePolicy.mayStart(0.3f, 0, true), "not in a practice duel");
        // A way out: from the middle of any move, within what a person runs after noticing it (0.3 s), there is safe ground
        double run = (SignaturePolicy.FALL_TICKS - 6) * 0.28;
        for (SignaturePolicy.Move m : List.of(SignaturePolicy.Move.LAVA, SignaturePolicy.Move.BOLT, SignaturePolicy.Move.SNOW, SignaturePolicy.Move.VOLLEY, SignaturePolicy.Move.PLAGUE)) {
            for (double turn = 0; turn < 6.3; turn += 0.35) {
                boolean out = false;
                List<double[]> spots = SignaturePolicy.spots(m, turn);
                for (double a = 0; a < 6.3 && !out; a += 0.1) {
                    double x = Math.cos(a) * run, z = Math.sin(a) * run;
                    out = spots.stream().allMatch(s -> Math.hypot(s[0] - x, s[1] - z) > SignaturePolicy.radius(m) + 0.3);
                }
                check(out, m + " leaves a way out, turned by " + turn);
            }
        }
        // The rift pulls slower than a person runs
        check(SignaturePolicy.disc(1.5).size() == 9 && SignaturePolicy.disc(2.6).size() == 21, "discs");
        check(SignaturePolicy.ring(2.0, 8).stream().allMatch(p -> Math.abs(Math.hypot(p[0], p[1]) - 2.0) < 1e-9), "ring");
        System.out.println("SignaturePolicyTest: " + checks + " checks passed");
    }
}
