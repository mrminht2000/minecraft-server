package dev.nguyenngocminh.mc1.humanai;

/** Who of a pair fights at close range right now (no Minecraft classes). The other circles, shoots or helps. */
public final class SquadPolicy {

    public static final String PAIR = "duo_";          // squad ids that start like this take turns
    public static final long TURN_TICKS = 160L;        // 8 s
    public static final float TIRED_HP = 0.35f;

    private SquadPolicy() {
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
