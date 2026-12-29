package dev.nguyenngocminh.mc1.humanai;

/**
 * One switch for the whole server. Together: hired NPCs, their chests, villagers and buildings are everybody's, whoever
 * hired or built them. Apart: each player has his own, and nobody else's NPC touches it.
 */
public final class PlayTogether {

    private static volatile boolean on = !"false".equalsIgnoreCase(System.getenv("MC1_PLAY_TOGETHER"));

    private PlayTogether() {
    }

    public static boolean on() {
        return on;
    }

    public static void set(boolean together) {
        on = together;
    }

    /** True when what belongs to one of them is not for the other. */
    public static boolean keepsApart(String owner, String other) {
        return !on && !owner.equalsIgnoreCase(other);
    }
}
