package dev.nguyenngocminh.mc1.humanai;

import java.util.EnumSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import dev.nguyenngocminh.mc1.humanai.SignaturePolicy.Move;
import dev.nguyenngocminh.mc1.humanai.SignaturePolicy.Weapon;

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
        Set<Weapon> none = EnumSet.noneOf(Weapon.class), all = EnumSet.allOf(Weapon.class);
        check(SignaturePolicy.movesOf("corvus", EnumSet.of(Weapon.TRIDENT), false).equals(List.of(Move.STORM)), "a trident calls the storm first");
        check(SignaturePolicy.movesOf("corvus", EnumSet.of(Weapon.TRIDENT), true).equals(List.of(Move.RIPTIDE, Move.BOLT)), "then uses it");
        check(SignaturePolicy.movesOf("ignis", EnumSet.of(Weapon.MACE), false).equals(List.of(Move.METEOR, Move.LAVA, Move.SKYFALL)), "no great cut without a sword");
        check(SignaturePolicy.movesOf("riven", EnumSet.of(Weapon.SWORD, Weapon.MACE, Weapon.SPEAR, Weapon.CROSSBOW), false)
                .equals(List.of(Move.SWORD_WAVE, Move.SKYFALL, Move.SPEAR_DIVE, Move.RAPID)), "whoever learned a weapon has its move");
        check(SignaturePolicy.movesOf("garrett", all, false).isEmpty() && SignaturePolicy.movesOf("pip", all, true).isEmpty(), "a beginner's foe stays plain");
        EnumSet<Move> used = EnumSet.noneOf(Move.class);
        for (String n : List.of("ignis", "malakor", "bjorn", "kaelen", "morrigan", "valkyr", "malrec", "vexia", "kiana", "duskshot", "zahir", "vanguard", "sylas",
                "acolyte", "doc", "thalassa", "talon", "brute", "riven", "rosalind")) {
            Set<Weapon> had = EnumSet.allOf(Weapon.class);
            had.remove(Weapon.TRIDENT);
            check(!SignaturePolicy.movesOf(n, had, false).isEmpty(), n + " has a move");
            used.addAll(SignaturePolicy.movesOf(n, had, false));
        }
        used.addAll(SignaturePolicy.movesOf("x", all, true));
        used.addAll(SignaturePolicy.movesOf("x", all, false));
        check(used.size() == Move.values().length, "every move belongs to somebody: " + EnumSet.complementOf(used));
        check(SignaturePolicy.movesOf("x", none, false).isEmpty(), "empty hands");
        // When
        check(SignaturePolicy.mayStart("kaelen", 1.0f, 120, 0, false), "after the first seconds");
        check(!SignaturePolicy.mayStart("kaelen", 1.0f, 100, 0, false), "not as a greeting");
        check(!SignaturePolicy.mayStart("riven", 0.56f, 900, 0, false) && SignaturePolicy.mayStart("riven", 0.55f, 900, 0, false), "an easy foe waits for the second half");
        check(!SignaturePolicy.mayStart("kaelen", 0.3f, 900, 1, false), "not one after the other");
        check(!SignaturePolicy.mayStart("kaelen", 0.3f, 900, 0, true), "not in a practice duel");
        check(SignaturePolicy.pauseAfter(Move.LAVA, 0.4f) < SignaturePolicy.pauseAfter(Move.LAVA, 0.9f), "faster when it gets serious");
        // He learns with every lost fight, and only what he can hold in his hands
        Set<Weapon> sword = EnumSet.of(Weapon.SWORD, Weapon.BOW);
        check(SignaturePolicy.movesOf("riven", sword, false, 2).equals(SignaturePolicy.movesOf("riven", sword, false)), "a stranger knows only his own");
        List<Move> grown = SignaturePolicy.movesOf("riven", sword, false, 10);
        check(grown.size() == 4 && grown.stream().allMatch(m -> sword.contains(m.with)), "a swordsman learns blade and bow, no spells: " + grown);
        check(SignaturePolicy.movesOf("bjorn", EnumSet.of(Weapon.AXE), false, 9).stream().filter(m -> m.with == null).count() > 2, "who casts learns spells");
        check(SignaturePolicy.movesOf("garrett", all, false, 10).isEmpty(), "a beginner's foe stays plain however often he loses");
        // What works comes more often, nothing is given up, and never the same twice in a row
        Map<Move, int[]> seen = new java.util.EnumMap<>(Move.class);
        seen.put(Move.LAVA, new int[]{8, 8});
        seen.put(Move.SNOW, new int[]{8, 0});
        int lava = 0, snow = 0;
        for (int i = 0; i < 1000; i++) {
            Move m = SignaturePolicy.pick(List.of(Move.LAVA, Move.SNOW, Move.BOLT), seen, Move.BOLT, i / 1000.0);
            check(m != Move.BOLT, "not twice in a row");
            if (m == Move.LAVA) lava++; else snow++;
        }
        check(lava > 2 * snow && snow > 100, "learns what works: " + lava + " to " + snow);
        check(SignaturePolicy.pick(List.of(Move.BOLT), seen, Move.BOLT, 0.5) == Move.BOLT && SignaturePolicy.pick(List.of(), seen, null, 0.5) == null, "the only one, and none");
        // The great cut stands still long enough to step off it
        check((SignaturePolicy.LINE_FIXED_TICKS - 3) * 0.28 + 0.3 > SignaturePolicy.LINE_WIDE, "off the line in time");
        // A way out: from the middle of any move, within what a person runs after noticing it (0.3 s), there is safe ground
        double run = (SignaturePolicy.FALL_TICKS - 6) * 0.28;
        for (SignaturePolicy.Move m : List.of(SignaturePolicy.Move.LAVA, SignaturePolicy.Move.BOLT, SignaturePolicy.Move.SNOW, SignaturePolicy.Move.VOLLEY, SignaturePolicy.Move.PLAGUE, Move.HEX, Move.METEOR, Move.SPEAR_RAIN)) {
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
