package dev.nguyenngocminh.mc1.humanai;

import dev.nguyenngocminh.mc1.humanai.FightStatePolicy.State;

/** Standalone checks: why an NPC cannot hit back, and what a report says about it. */
public final class FightStatePolicyTest {
    private static int passed;

    private static void eq(String name, Object want, Object got) {
        if (!want.equals(got)) {
            throw new AssertionError(name + ": expected " + want + ", got " + got);
        }
        passed++;
    }

    private static void has(String name, String json, String part) {
        if (!json.contains(part)) {
            throw new AssertionError(name + ": no " + part + " in " + json);
        }
        passed++;
    }

    private static int samples(FightStatePolicy.Patience p, State s) {
        for (int i = 1; i < 200; i++) {
            if (p.sample(s, false, false, false)) {
                return i;
            }
        }
        return -1;
    }

    public static void main(String[] args) {
        eq("blade in reach", State.CAN_HIT, FightStatePolicy.classify(false, false, 3.0, true, 3.75, false, true));
        eq("caged but it can strike", State.CAN_HIT, FightStatePolicy.classify(false, true, 2.0, true, 3.75, false, false));
        eq("kited on open ground", State.CHASING, FightStatePolicy.classify(false, false, 15.0, true, 3.75, false, true));
        eq("an archer answers a kiter", State.CAN_HIT, FightStatePolicy.classify(false, false, 15.0, true, 3.75, true, true));
        eq("moat", State.NO_PATH, FightStatePolicy.classify(false, false, 7.0, true, 3.75, false, false));
        eq("iron door", State.NO_LINE, FightStatePolicy.classify(false, false, 2.0, false, 3.75, true, false));
        eq("cage", State.HELD, FightStatePolicy.classify(false, true, 6.0, true, 3.75, false, false));
        eq("sniper", State.TOO_FAR, FightStatePolicy.classify(false, false, 45.0, true, 3.75, true, true));
        eq("a wolf is on it", State.BUSY_WITH_MOB, FightStatePolicy.classify(true, false, 3.0, true, 3.75, false, true));
        eq("chasing is fair", false, FightStatePolicy.isOneSided(State.CHASING));
        eq("a moat is not", true, FightStatePolicy.isOneSided(State.NO_PATH));
        eq("mace dive on the last 3 health", 3.0f, FightStatePolicy.deadlyBlow(60.0f, 3.0f));

        CombatTelemetry t = new CombatTelemetry();
        t.markStart(100L);
        for (int i = 0; i < 8; i++) {
            t.sampleState(State.NO_PATH);
        }
        t.recordDamage("arrow", 7.0f);
        for (int i = 0; i < 4; i++) {
            t.sampleState(State.CAN_HIT);
        }
        t.recordDamage("player", 5.0f);
        t.recordKill("player", 4.0f);
        t.sample(4.0, 0.0, true, false);
        t.sample(4.0, 9.0, true, false, true);
        String json = t.toJson("Riven", "Alex", false, 300L, 0, 1);
        has("seconds by state", json, "\"states\":{\"CAN_HIT\":1.0,\"NO_PATH\":2.0}");
        has("damage by state and cause", json, "\"NO_PATH:arrow\":7.0");
        has("the killing blow counts", json, "\"CAN_HIT:player\":9.0");
        has("and is named", json, "\"kill\":{\"type\":\"player\",\"state\":\"CAN_HIT\",\"dmg\":4.0}");
        has("total by type too", json, "\"player\":9.0");
        has("a pit is no pillar", json, "\"heightDiff\":0.00");
        has("pit seconds", json, "\"pitSec\":0.3");
        has("shield seconds", t.toSnapshotJson("a", "b", "", 300L, "w", "b", "day", false, 0, 0), "\"shieldSec\":0.5");
        eq("explosions of a bed count", true, CombatTelemetry.isExplosion("badRespawnPoint"));
        eq("and of a crystal", true, CombatTelemetry.isExplosion("explosion.player"));
        eq("lava is none", false, CombatTelemetry.isExplosion("lava"));

        FightStatePolicy.Patience p = new FightStatePolicy.Patience();
        eq("a ravine nobody shoots over: 30 s", 120, samples(new FightStatePolicy.Patience(), State.NO_PATH));
        p.onHurt(State.NO_LINE);
        eq("8 s against a door, less for the blow", 24, samples(p, State.NO_LINE));
        eq("refuses the bait", true, p.isRefusing());
        for (int i = 0; i < 3; i++) {
            p.sample(State.CHASING, false, false, false);
        }
        eq("a door that opens for a moment is still bait", true, p.isRefusing());
        p.sample(State.CHASING, false, false, false);
        eq("he comes out: the fight goes on", false, p.isRefusing());
        p.reset();
        eq("the next time 3 s", 12, samples(p, State.NO_LINE));
        FightStatePolicy.Patience hurt = new FightStatePolicy.Patience();
        hurt.onHurt(State.NO_PATH);
        hurt.onHurt(State.NO_PATH);
        eq("every blow opens its eyes", 16, samples(hurt, State.NO_PATH));
        FightStatePolicy.Patience told = new FightStatePolicy.Patience();
        told.learn(State.NO_PATH);
        eq("warned by others", 12, samples(told, State.NO_PATH));
        for (int i = 0; i < 40; i++) {
            told.sample(State.TOO_FAR, false, false, false);
        }
        eq("waits out of bow reach", true, told.isRefusing());
        FightStatePolicy.Patience shot = new FightStatePolicy.Patience();
        shot.learn(State.NO_PATH);
        shot.learn(State.TOO_FAR);
        eq("an archer far away has done nothing yet", false, shot.sample(State.TOO_FAR, false, false, true));
        shot.onHurt(State.TOO_FAR);
        eq("the sniper it knows", true, shot.sample(State.TOO_FAR, false, false, true));
        shot.reset();
        eq("the archer behind the fence it knows", true, shot.sample(State.NO_PATH, false, false, true));
        FightStatePolicy.Patience fair = new FightStatePolicy.Patience();
        for (int i = 0; i < 400; i++) {
            fair.sample(i % 3 == 0 ? State.NO_LINE : State.CAN_HIT, false, false, false);
        }
        eq("trees and corners are no trick", false, fair.isRefusing());

        int blind = 0;
        for (int i = 0; i < 12; i++) {
            blind = FightStatePolicy.blindRide(blind, false, 11.0);
        }
        eq("three seconds behind a house: off the horse", true, blind >= FightStatePolicy.OFF_THE_HORSE_TICKS);
        eq("he sees him again", 55, FightStatePolicy.blindRide(blind, true, 11.0));
        eq("far away he rides on", 0, FightStatePolicy.blindRide(0, false, 40.0));
        eq("he got away", true, FightStatePolicy.gotAway(33.0, 6.0, 30.0, 300L));
        eq("a sniper did not", false, FightStatePolicy.gotAway(45.0, 6.0, 40.0, 100L));
        eq("the NPC itself went away", false, FightStatePolicy.gotAway(40.0, 6.0, 1.0, 100000L));
        eq("not met yet", false, FightStatePolicy.gotAway(40.0, 40.0, 0.0, 100000L));
        eq("a boat is left alone", true, FightStatePolicy.leavesAlone(true, 100000L));
        eq("not when he just struck", false, FightStatePolicy.leavesAlone(true, 200L));
        System.out.println("PASS: FightStatePolicyTest (" + passed + " assertions)");
    }
}
