package dev.nguyenngocminh.mc1.humanai;

import java.util.UUID;

/** Rules of a practice duel, without Minecraft classes. */
public final class SparPolicy {
    public static final long MAX_TICKS = 5L * 60L * 20L;
    /** Nothing hurts the two for this long after the duel. */
    public static final long REST_TICKS = 5L * 20L;
    public static final long COMBAT_BLOCK_TICKS = 10L * 20L;
    private static final double LONG_FALL = 3.0;

    private SparPolicy() {
    }

    /** Only the two hurt each other, and neither hurts anybody else. Falls, fire and lava (no attacker) still count. */
    public static boolean allowsDamage(UUID player, UUID npc, UUID victim, UUID attacker) {
        if (attacker == null) return true;
        boolean victimIn = victim.equals(player) || victim.equals(npc);
        boolean attackerIn = attacker.equals(player) || attacker.equals(npc);
        return victimIn == attackerIn;
    }

    /** Lava, a long fall, the void or drowning would go on hurting where the duel ended: back to where it began. */
    public static boolean mustReturnToStart(boolean lost, boolean byOpponent, boolean inLava, double fallDistance) {
        return inLava || fallDistance > LONG_FALL || (lost && !byOpponent);
    }

    /** What is left of an effect the player had before; 0 = it would have run out by now, -1 = endless. */
    public static int remainingEffectTicks(boolean endless, int ticksAtStart, long elapsed) {
        return endless ? -1 : (int) Math.max(0L, ticksAtStart - elapsed);
    }
}
