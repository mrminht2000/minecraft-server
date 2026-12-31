package dev.nguyenngocminh.mc1.humanai;

/** Who of a group stands where (no Minecraft classes). Of a pair one fights at close range at a time, the other circles, shoots
 * or helps; three and more surround their foe, and who is badly hurt falls back behind the others. */
public final class SquadPolicy {

    public static final String PAIR = "duo_";          // squad ids that start like this take turns
    public static final String BRAWL = "brawl_";       // as many of them as of their foes: nobody grows stronger by company
    public static final long TURN_TICKS = 160L;        // 8 s
    public static final float TIRED_HP = 0.35f;

    /** Fighters at close range stand this far from the foe, archers and healers that far. */
    public static final double FRONT_FAR = 2.7;
    public static final double BACK_FAR = 11.0;

    private SquadPolicy() {
    }

    /** The side (radians, seen from the foe) of number `index` of `all` at close range. The first keeps the side he is on. */
    public static double side(int index, int all, double first) {
        double apart = Math.min(2 * Math.PI / 3, 2 * Math.PI / Math.max(1, all));
        int step = (index + 1) / 2;
        return first + (index % 2 == 1 ? step : -step) * apart;
    }

    /** The next point {x, z}, seen from the foe, for somebody at angle `now` who has to get round by `by`: always nearer than he is. */
    public static double[] roundWay(double now, double by, double dist) {
        double a = now + Math.max(-0.9, Math.min(0.9, by)), far = Math.max(FRONT_FAR, dist - 3.0);
        return new double[]{Math.cos(a) * far, Math.sin(a) * far};
    }

    /** Archers and healers stand behind the first fighter, spread out so that no friend is in the line of fire. */
    public static double sideBehind(int index, double first) {
        int step = index / 2 + 1;
        return first + (index % 2 == 0 ? step : -step) * Math.toRadians(32);
    }

    /** Badly hurt, while somebody healthier is there to stand in front. */
    public static boolean fallsBack(float hp, float bestMate) {
        return hp < TIRED_HP && bestMate > hp + 0.25f;
    }

    /** `backs`: he shoots or heals, so the other one is always in front. */
    public static boolean waits(String name, float hp, boolean backs, String mate, float mateHp, boolean mateBacks, long tick) {
        if (backs != mateBacks) {
            return backs;
        }
        boolean tired = hp < TIRED_HP, mateTired = mateHp < TIRED_HP;
        if (tired != mateTired) {
            return tired;
        }
        boolean firstByName = name.compareTo(mate) < 0;
        return ((tick / TURN_TICKS) % 2L == 0L) != firstByName;
    }
}
