package dev.nguyenngocminh.mc1.humanai;

import java.util.Set;

/** When a PvP NPC spares a beaten beginner, and what a blow against it means afterwards (no Minecraft classes). */
public final class MercyPolicy {

    public enum Blow { IGNORED, REFUSES, BETRAYS }

    public static final float SPARE_HEALTH = 4.0f;     // two hearts
    public static final int ASK_TICKS = 400;           // the director waits 15 s for an answer; without it the NPC leaves
    public static final int IN_FLIGHT_TICKS = 20;      // a blow already on its way is no answer
    public static final long LAST_HIT_TICKS = 100L;    // fire or poison of a blow this fresh is the NPC's own doing

    private static final Set<String> LINGERING = Set.of("onfire", "magic", "indirectmagic", "wither", "fall");

    private MercyPolicy() {
    }

    /** `ownBlow`: struck by the NPC itself. Lava, mobs, the void and /kill are never its doing. */
    public static boolean isItsDoing(boolean ownBlow, boolean otherAttacker, String damageType, long ticksSinceItsHit) {
        return ownBlow || (!otherAttacker && ticksSinceItsHit <= LAST_HIT_TICKS
                && damageType != null && LINGERING.contains(damageType.toLowerCase(java.util.Locale.ROOT)));
    }

    public static boolean sparesNow(boolean promised, boolean itsDoing, boolean deadly, float health) {
        return promised && itsDoing && (deadly || health <= SPARE_HEALTH);
    }

    /** Who stops when one NPC spares somebody: everybody that promised it, and its squad, promise or not. */
    public static boolean stops(boolean promised, String squad, String squadOfSparer) {
        return promised || (squad != null && !squad.isBlank() && squad.equals(squadOfSparer));
    }

    public static Blow blowByPlayer(boolean leaving, long ticksSince) {
        if (ticksSince < IN_FLIGHT_TICKS) {
            return Blow.IGNORED;
        }
        return leaving ? Blow.BETRAYS : Blow.REFUSES;
    }
}
