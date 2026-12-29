package dev.nguyenngocminh.mc1.humanai;

/** Why an NPC can or cannot hit back right now (no Minecraft classes). Damage taken in the last five states may be a trick. */
public final class FightStatePolicy {

    public enum State {
        CAN_HIT,        // the enemy is in reach of the blade, or of a bow with arrows
        CHASING,        // not in reach yet, but there is a way to him
        NO_PATH,        // it sees him and cannot get to him: a fence, a moat, a slab gap, a pillar
        NO_LINE,        // it neither sees nor reaches him: a closed door, a wall with a slit
        HELD,           // caged, webbed, in powder snow or in a boat
        TOO_FAR,        // beyond bow range
        BUSY_WITH_MOB   // a monster or pet is on it
    }

    public static final int SAMPLE_TICKS = 5;
    public static final double BOW_RANGE = 28.0;

    public static final int NOTICE_TICKS = 160;        // 8 s until it sees through a trick
    public static final int NOTICE_KNOWN_TICKS = 60;   // 3 s when it knows the trick
    public static final int NOTICE_HIGH_TICKS = 320;   // a pillar is climbed or shot at first
    public static final int OBSTACLE_TICKS = 600;      // nobody hurts it from there: just an obstacle, it tries for 30 s
    public static final int HURT_TICKS = 40;           // every blow it cannot answer opens its eyes
    public static final int CALM_TICKS = 20;
    public static final long DRAW_TICKS = 1200L;       // 60 s in which it does not take the bait and nobody is hurt
    public static final long FOUND_OUT_TICKS = 160L;   // shot at from afar where it waits as well: it leaves after 8 quiet seconds
    public static final double GIVE_UP_DIST = 32.0;
    public static final double WAS_CLOSE = 24.0;
    public static final long SNIPING_TICKS = 200L;     // somebody who hit it within 10 s is no runaway
    public static final long ROAD_PEACE_TICKS = 600L;  // 30 s after the last blow travellers are left alone again

    public static final int UNANSWERED_TICKS = 2400;   // 2 min: he goes his way, so does the NPC

    public static final int OFF_THE_HORSE_TICKS = 60;     // 3 s

    private FightStatePolicy() {
    }

    /** Sees through a trick: stops running against the door, waits out of sight, and fights on when the enemy comes out. */
    public static final class Patience {
        private final java.util.Set<State> known = java.util.EnumSet.noneOf(State.class);
        private int waited;
        private int calm;
        private boolean refusing;
        private boolean struck; // from a place it cannot answer
        private boolean sniped;

        public void learn(State trick) {
            known.add(trick);
        }

        /**
         * One sample. spoiled: the enemy stands beside a place that already went badly. bow: he holds one, so a trick it knows
         * is refused at once: three seconds are three arrows. Returns true when it sees through it now.
         */
        public boolean sample(State state, boolean spoiled, boolean highGround, boolean bow) {
            if (refusing && state == State.TOO_FAR) {
                return false; // it keeps out of his reach on purpose
            }
            boolean bait = state == State.NO_PATH || state == State.NO_LINE || (spoiled && state != State.CAN_HIT)
                    || (state == State.TOO_FAR && sniped && known.contains(state));
            if (!bait) {
                calm += SAMPLE_TICKS;
                waited = Math.max(0, waited - SAMPLE_TICKS);
                if (calm >= CALM_TICKS) {
                    refusing = false;
                }
                return false;
            }
            calm = 0;
            waited += SAMPLE_TICKS;
            int notice = known.contains(state) ? (bow ? 0 : NOTICE_KNOWN_TICKS) : highGround ? NOTICE_HIGH_TICKS : NOTICE_TICKS;
            if (refusing || waited < notice || !(struck || known.contains(state) || waited >= OBSTACLE_TICKS)) {
                return false;
            }
            refusing = true;
            known.add(state);
            return true;
        }

        public void onHurt(State state) {
            if (state == State.NO_PATH || state == State.NO_LINE) {
                waited += HURT_TICKS;
                struck = true;
            }
            sniped |= state == State.TOO_FAR;
        }

        public boolean knows(State trick) {
            return known.contains(trick);
        }

        public boolean isRefusing() {
            return refusing;
        }

        public void reset() {
            waited = 0;
            calm = 0;
            refusing = false;
            sniped = false;
            struck = false;
        }
    }

    /**
     * A horse gets round no corner and through no door. One sample of the rider: how long the enemy near him has been out of
     * sight, sightings taken off again. From OFF_THE_HORSE_TICKS on he goes on on foot.
     */
    public static int blindRide(int soFar, boolean sees, double dist) {
        return Math.max(0, soFar + (sees || dist > WAS_CLOSE ? -SAMPLE_TICKS : SAMPLE_TICKS));
    }

    /** He was close, went off (moved: how far from where they were closest) and does not shoot: let him go. */
    public static boolean gotAway(double dist, double closest, double moved, long ticksSinceHitByHim) {
        return dist > GIVE_UP_DIST && closest < WAS_CLOSE && moved > GIVE_UP_DIST - WAS_CLOSE && ticksSinceHitByHim > SNIPING_TICKS;
    }

    /** People in a boat, swimming, gliding or riding are called out, never attacked first. A fight that runs goes on. */
    public static boolean leavesAlone(boolean travelling, long ticksSinceLastBlow) {
        return travelling && ticksSinceLastBlow > ROAD_PEACE_TICKS;
    }

    public static State classify(
            boolean busyWithMob, boolean held, double dist, boolean sees, double reach, boolean canShoot, boolean wayOpen
    ) {
        if (busyWithMob) {
            return State.BUSY_WITH_MOB;
        }
        if (sees && (dist <= reach || (canShoot && dist <= BOW_RANGE))) {
            return State.CAN_HIT;
        }
        if (held) {
            return State.HELD;
        }
        if (dist > BOW_RANGE) {
            return State.TOO_FAR;
        }
        if (wayOpen) {
            return State.CHASING;
        }
        return sees ? State.NO_PATH : State.NO_LINE;
    }

    /** The enemy fights from where the NPC has no answer. */
    public static boolean isOneSided(State state) {
        return state != State.CAN_HIT && state != State.CHASING;
    }

    /** What the last blow really took: the event reports a mace dive on 3 health as 60 damage. */
    public static float deadlyBlow(float reported, float healthBefore) {
        return Math.max(0.0f, Math.min(reported, healthBefore));
    }
}
