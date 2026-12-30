package dev.nguyenngocminh.mc1.humanai;

import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

/**
 * Who hurt one NPC in its fight, by person (no Minecraft classes). Blows of a hired companion are kept apart, under the
 * name of its employer. The director turns the shares into spoils and rank.
 */
public final class FightSharePolicy {

    public static final double JOIN_DAMAGE = 4.0;          // a stray arrow does not make somebody part of the fight
    // What the NPC gets for every further person, and for every hired fighter, who hurts it: twice as many enemies share its
    // blows and strike twice as often, so health alone never made up for company
    public static final double HEALTH_PER_PLAYER = 1.0;
    public static final double DAMAGE_PER_PLAYER = 0.30;
    public static final double HEALTH_PER_ALLY = 0.50;
    public static final double DAMAGE_PER_ALLY = 0.15;
    public static final int MAX_PEOPLE = 4;
    public static final int MAX_ALLIES = 4;

    private final Map<String, Double> own = new LinkedHashMap<>();
    private final Map<String, Double> ally = new LinkedHashMap<>();
    private final Map<String, Double> helpers = new LinkedHashMap<>();
    private double total;
    private int people;
    private int allies;
    private double healthLeft = Double.MAX_VALUE;

    /** True when this blow makes a second, third or fourth person part of the fight: the NPC then gets its extra health. */
    public boolean addOwn(String player, double damage) {
        if (damage <= 0.0) {
            return false;
        }
        total += damage;
        double before = own.getOrDefault(player, 0.0);
        own.put(player, before + damage);
        if (before >= JOIN_DAMAGE || before + damage < JOIN_DAMAGE) {
            return false;
        }
        people++;
        return people > 1 && people <= MAX_PEOPLE;
    }

    /** True when this blow makes one more hired fighter part of the fight. */
    public boolean addAlly(String employer, String fighter, double damage) {
        if (damage <= 0.0) {
            return false;
        }
        total += damage;
        ally.merge(employer, damage, Double::sum);
        double before = helpers.getOrDefault(fighter, 0.0);
        helpers.put(fighter, before + damage);
        return before < JOIN_DAMAGE && before + damage >= JOIN_DAMAGE && ++allies <= MAX_ALLIES;
    }

    public void addOther(double damage) {
        total += Math.max(0.0, damage);
    }

    public void setHealthLeft(double health) {
        healthLeft = Math.max(0.0, health);
    }

    /** What the deadly blow really took: a mace that hits for 60 counts no more than the health that was left. */
    public double deadlyDamage(double damage) {
        return Math.min(Math.max(0.0, damage), healthLeft);
    }

    /** `last`: whose blow was the last ("" = nobody's), `lastByAlly`: struck by his companion. */
    public String toJson(String bot, String last, boolean lastByAlly) {
        return String.format(Locale.ROOT, "{\"bot\":\"%s\",\"total\":%.1f,\"last\":\"%s\",\"lastAlly\":%s,\"own\":%s,\"ally\":%s}",
                bot, total, last, lastByAlly, json(own), json(ally));
    }

    private static String json(Map<String, Double> damage) {
        StringBuilder out = new StringBuilder("{");
        for (Map.Entry<String, Double> e : damage.entrySet()) {
            out.append(out.length() > 1 ? "," : "").append(String.format(Locale.ROOT, "\"%s\":%.1f", e.getKey(), e.getValue()));
        }
        return out.append('}').toString();
    }
}
