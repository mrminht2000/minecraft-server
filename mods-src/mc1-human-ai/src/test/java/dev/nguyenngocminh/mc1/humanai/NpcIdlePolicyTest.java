package dev.nguyenngocminh.mc1.humanai;

import dev.nguyenngocminh.mc1.humanai.NpcIdlePolicy.Activity;
import dev.nguyenngocminh.mc1.humanai.NpcIdlePolicy.Cooldowns;
import dev.nguyenngocminh.mc1.humanai.NpcIdlePolicy.Situation;

import java.util.EnumSet;
import java.util.Set;

/** Standalone pure-Java unit test suite for NpcIdlePolicy. */
public final class NpcIdlePolicyTest {
    private static int passed = 0;

    private static void check(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError("FAIL: " + msg);
        }
        passed++;
    }

    private static Situation at(double playerDist, double homeDist) {
        return new Situation(playerDist, homeDist, false, false, true, false);
    }

    /** Every activity the policy can return for this situation. */
    private static Set<Activity> choices(Situation s, Cooldowns cd, long tick) {
        Set<Activity> out = EnumSet.noneOf(Activity.class);
        for (int i = 0; i < 1000; i++) {
            out.add(NpcIdlePolicy.choose(s, cd, tick, i / 1000.0));
        }
        return out;
    }

    public static void main(String[] args) {
        Cooldowns fresh = new Cooldowns();

        // 1. Activity choice
        check(choices(at(10, 0), fresh, 0).equals(EnumSet.of(Activity.GLANCE, Activity.LOOK_PLAYER, Activity.GESTURE,
                Activity.STROLL, Activity.INTERACT, Activity.SIT)), "merchant at home can do everything but return");
        check(choices(at(10, 5), fresh, 0).equals(EnumSet.of(Activity.GLANCE, Activity.LOOK_PLAYER, Activity.GESTURE,
                Activity.RETURN_HOME, Activity.INTERACT, Activity.SIT)), "merchant away from home returns, never strolls on");
        Set<Activity> patrol = choices(new Situation(10, 5, false, false, false, false), fresh, 0);
        check(!patrol.contains(Activity.STROLL) && !patrol.contains(Activity.RETURN_HOME) && patrol.contains(Activity.SIT),
                "patrol NPC wanders on its own but may sit");
        check(choices(new Situation(10, 0, false, false, true, true), fresh, 0)
                .equals(EnumSet.of(Activity.GLANCE, Activity.LOOK_PLAYER)), "a mounted NPC only moves its head");
        check(choices(at(4.0, 0), fresh, 0).equals(EnumSet.of(Activity.LOOK_PLAYER, Activity.GESTURE)),
                "a player within 4 blocks keeps the NPC in place and attentive");
        check(choices(at(4.1, 0), fresh, 0).contains(Activity.STROLL), "strolling is allowed beyond 4 blocks");

        // 2. No player, no activity
        check(choices(at(24.0, 0), fresh, 0).size() > 1, "player at 24 blocks counts as near");
        check(choices(at(24.1, 0), fresh, 0).equals(EnumSet.of(Activity.NONE)), "player beyond 24 blocks: stand still");
        check(choices(at(Double.POSITIVE_INFINITY, 0), fresh, 0).equals(EnumSet.of(Activity.NONE)), "no player: stand still");
        check(NpcIdlePolicy.mustStop(false, at(24.1, 0)), "running activity ends when the last player leaves");

        // 3. Talking and danger win over idling
        Situation talking = new Situation(10, 0, true, false, true, false);
        Situation busy = new Situation(10, 0, false, true, true, false);
        check(choices(talking, fresh, 0).equals(EnumSet.of(Activity.NONE)), "no new activity while talking");
        check(NpcIdlePolicy.mustStop(false, talking), "talking interrupts");
        check(choices(busy, fresh, 0).equals(EnumSet.of(Activity.NONE)), "no new activity in danger or at work");
        check(NpcIdlePolicy.mustStop(false, busy), "danger interrupts");

        // 4. An approaching player stops walking, not sitting
        check(NpcIdlePolicy.mustStop(true, at(4.0, 3)), "walking stops at 4 blocks");
        check(!NpcIdlePolicy.mustStop(true, at(4.1, 3)), "walking goes on beyond 4 blocks");
        check(!NpcIdlePolicy.mustStop(false, at(1.0, 3)), "a seated NPC may stay seated to trade");

        // 5. Cooldowns
        Cooldowns cd = new Cooldowns();
        cd.start(Activity.SIT, 1000);
        check(!cd.isReady(Activity.SIT, 3399) && cd.isReady(Activity.SIT, 3400), "sit cooldown is 2400 ticks");
        check(!choices(at(10, 0), cd, 3399).contains(Activity.SIT), "no sitting during its cooldown");
        check(choices(at(10, 0), cd, 3400).contains(Activity.SIT), "sitting again after its cooldown");
        check(cd.isReady(Activity.STROLL, 1000), "cooldowns are per activity");
        Cooldowns all = new Cooldowns();
        for (Activity a : Activity.values()) {
            all.start(a, 0);
        }
        check(choices(at(10, 0), all, 10).equals(EnumSet.of(Activity.NONE)), "everything on cooldown: nothing to do");

        // 6. Durations and pauses
        check(NpcIdlePolicy.durationTicks(Activity.SIT, 0.0) == 400
                && NpcIdlePolicy.durationTicks(Activity.SIT, 0.99999) == 1200, "sitting lasts 20-60 s");
        check(NpcIdlePolicy.pauseTicks(true, 0.0) >= NpcIdlePolicy.DECISION_TICKS
                && NpcIdlePolicy.pauseTicks(false, 0.0) > NpcIdlePolicy.pauseTicks(true, 0.99999),
                "at most one decision per second; patrol NPCs wander longer in between");

        // 7. Distance limits
        for (int i = 0; i < 100; i++) {
            double[] d = NpcIdlePolicy.strollOffset(i / 100.0, (i % 10) / 9.0);
            double len = Math.hypot(d[0], d[1]);
            check(len >= 3.0 - 1e-9 && len <= 6.0 + 1e-9, "stroll is 3-6 blocks");
        }
        check(NpcIdlePolicy.isWithinHome(8.0, 0, 0) && !NpcIdlePolicy.isWithinHome(8.0, 1.0, 0), "8-block home radius");
        check(NpcIdlePolicy.isWithinHome(10.0, 0, 10.5) && !NpcIdlePolicy.isWithinHome(11.0, 0, 10.5),
                "a displaced NPC may only walk back in, not farther out");
        check(NpcIdlePolicy.SCAN_RADIUS_XZ == 4 && NpcIdlePolicy.SCAN_RADIUS_Y == 1
                && NpcIdlePolicy.SCAN_COOLDOWN_TICKS >= 100, "scan is at most 9x3x9 every 5 s");

        // 8. Block rules
        check(NpcIdlePolicy.isTriggerBlock("oak_pressure_plate") && NpcIdlePolicy.isTriggerBlock("tripwire")
                && NpcIdlePolicy.isTriggerBlock("nether_portal"), "never step on plates, tripwires or portals");
        check(!NpcIdlePolicy.isTriggerBlock("air") && !NpcIdlePolicy.isTriggerBlock("short_grass"), "plain ground is fine");
        check(NpcIdlePolicy.isInteresting("bell") && NpcIdlePolicy.isInteresting("lectern"), "bell and lectern draw attention");
        check(!NpcIdlePolicy.isInteresting("lever") && !NpcIdlePolicy.isInteresting("oak_door")
                && !NpcIdlePolicy.isInteresting("wither_rose"), "levers, doors and wither roses are left alone");

        // 9. Switch: on unless set to false
        check(NpcIdlePolicy.parseEnabled(null) && NpcIdlePolicy.parseEnabled(" ") && NpcIdlePolicy.parseEnabled("true"), "default on");
        check(!NpcIdlePolicy.parseEnabled("false") && !NpcIdlePolicy.parseEnabled(" FALSE "), "false turns it off");

        System.out.println("NpcIdlePolicyTest: " + passed + " checks passed");
    }
}
