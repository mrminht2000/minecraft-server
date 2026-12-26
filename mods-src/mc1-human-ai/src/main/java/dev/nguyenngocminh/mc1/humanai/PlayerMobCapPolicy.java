package dev.nguyenngocminh.mc1.humanai;

/**
 * Hostile mob cap counted per real player, as if each of them played alone. A mob counts for every player within its
 * despawn distance, height included. Every spawn uses up room of a player who still has some, so a dimension never
 * holds more than cap x players.
 */
public final class PlayerMobCapPolicy {
    private PlayerMobCapPolicy() {
    }

    /** On unless switched off, so a typo does not silently change farm rates. */
    public static boolean parseEnabled(String env) {
        return env == null || !env.trim().equalsIgnoreCase("false");
    }

    /** Alone, the normal rules already give the player the whole cap. */
    public static boolean applies(int realPlayers) {
        return realPlayers >= 2;
    }

    public static void addMob(double[] distanceSqr, double range, int[] counts) {
        for (int i = 0; i < counts.length; i++) {
            if (distanceSqr[i] <= range * range) counts[i]++;
        }
    }

    /** True when a player in range is still below the cap. */
    public static boolean hasRoom(double[] distanceSqr, double range, int[] counts, int cap) {
        for (int i = 0; i < counts.length; i++) {
            if (distanceSqr[i] <= range * range && counts[i] < cap) return true;
        }
        return false;
    }
}
