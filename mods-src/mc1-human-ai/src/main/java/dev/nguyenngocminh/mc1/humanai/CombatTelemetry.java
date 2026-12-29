package dev.nguyenngocminh.mc1.humanai;

import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/**
 * Lightweight 20 TPS real-combat telemetry recorder (v4.0 — Granular DamageType + Anti-Cheese Signals).
 * Emits a structured JSON MATCH_REPORT at the end of every fight for the Collective Combat Harness.
 */
public final class CombatTelemetry {
    public long startTick = -1L;
    public int samples;
    public double sumDist;
    public double sumHeightDiff;
    public float playerMeleeDmg;
    public float playerRangedDmg;
    public float playerOtherDmg;
    public float botDamageDealt;
    public int botHitsLanded;
    public int playerShieldBlockTicks;
    public boolean usedFire;
    public int sprintAwaySamples;
    public boolean reportSent;

    // v4 Anti-Cheese & Granular DamageType Telemetry
    public final Map<String, Float> damageByType = new HashMap<>();
    public int vehicleTrapCount;
    public int trapBreakCount;
    public int tacticalRetreatCount;
    public int noLosHitTicks;
    public boolean tacticalDisengage;
    public int maceSmashHits;
    public int spearHits;
    public int shieldBreaks;
    public float lavaPushedDmg;
    public int combatBoxBreaks;

    // Why it could or could not hit back: samples by state, damage by "state:cause", the last blow
    private final int[] stateSamples = new int[FightStatePolicy.State.values().length];
    private final Map<String, Float> damageByState = new java.util.TreeMap<>();
    private FightStatePolicy.State state = FightStatePolicy.State.CAN_HIT;
    private String kill = "";
    private int pitSamples;

    // HT.4 Live Combat Snapshot signals
    public int fleeCount;
    public int playerHealCount;
    public int highGroundTicks;
    public int trappedCount;

    public void markStart(long tick) {
        if (startTick < 0) {
            startTick = tick;
        }
    }

    /** Beds and respawn anchors explode as "badRespawnPoint". */
    public static boolean isExplosion(String msgId) {
        String m = msgId == null ? "" : msgId.toLowerCase(Locale.ROOT);
        return m.contains("explosion") || m.contains("badrespawnpoint");
    }

    private static String cause(String msgId) {
        return (msgId == null || msgId.isBlank()) ? "other" : msgId.toLowerCase(Locale.ROOT);
    }

    public void sampleState(FightStatePolicy.State now) {
        state = now;
        stateSamples[now.ordinal()]++;
    }

    /** A blow from so far away, also before it had seen anybody. */
    public void struckFrom(double dist) {
        if (dist > FightStatePolicy.BOW_RANGE) {
            state = FightStatePolicy.State.TOO_FAR;
        }
    }

    public FightStatePolicy.State state() {
        return state;
    }

    public void recordDamage(String msgId, float amount) {
        if (amount <= 0.0f) return;
        damageByType.merge(cause(msgId), amount, Float::sum);
        damageByState.merge(state.name() + ":" + cause(msgId), amount, Float::sum);
    }

    /** The deadly blow: it reaches no after-damage event. */
    public void recordKill(String msgId, float amount) {
        recordDamage(msgId, amount);
        kill = String.format(Locale.ROOT, ",\"kill\":{\"type\":\"%s\",\"state\":\"%s\",\"dmg\":%.1f}", esc(cause(msgId)), state.name(), amount);
    }

    public void sample(double dist, double heightDiff, boolean playerBlocking, boolean playerSprintingAway) {
        sample(dist, heightDiff, playerBlocking, playerSprintingAway, false);
    }

    /** inPit: the NPC sits in a hole, so the player above it stands on no pillar. */
    public void sample(double dist, double heightDiff, boolean playerBlocking, boolean playerSprintingAway, boolean inPit) {
        samples++;
        sumDist += dist;
        if (inPit) {
            pitSamples++;
        } else {
            sumHeightDiff += heightDiff;
        }
        if (playerBlocking) {
            playerShieldBlockTicks++;
        }
        if (playerSprintingAway) {
            sprintAwaySamples++;
        }
    }

    public String toJson(String botName, String playerName, boolean botWon, long currentTick, int unusedGapples, int adaptLvl) {
        double durationSec = (startTick >= 0 && currentTick >= startTick)
                ? Math.max(0.5, (currentTick - startTick) / 20.0)
                : 1.0;
        double avgDist = samples > 0 ? (sumDist / samples) : 4.0;
        double avgHeight = samples > 0 ? (sumHeightDiff / samples) : 0.0;
        int blocks = playerShieldBlockTicks / 2;
        boolean sprintedAway = sprintAwaySamples >= 3;
        double totalTaken = playerMeleeDmg + playerRangedDmg + playerOtherDmg;
        double burstDps = totalTaken / Math.max(1.0, durationSec);

        Map<String, Float> seconds = new java.util.TreeMap<>();
        for (FightStatePolicy.State s : FightStatePolicy.State.values()) {
            if (stateSamples[s.ordinal()] > 0) {
                seconds.put(s.name(), stateSamples[s.ordinal()] * FightStatePolicy.SAMPLE_TICKS / 20.0f);
            }
        }

        return String.format(
                Locale.ROOT,
                "{\"bot\":\"%s\",\"player\":\"%s\",\"won\":%s,\"duration\":%.1f,\"dmgDealt\":%.1f,"
                        + "\"hits\":%d,\"meleeDmg\":%.1f,\"rangedDmg\":%.1f,\"otherDmg\":%.1f,"
                        + "\"blocks\":%d,\"avgDist\":%.1f,\"heightDiff\":%.2f,\"unusedGapples\":%d,"
                        + "\"usedFire\":%s,\"sprintedAway\":%s,\"burstDps\":%.2f,\"adapt\":%d,"
                        + "\"dmgByType\":%s,\"vehicleTraps\":%d,\"trapBreaks\":%d,\"retreats\":%d,"
                        + "\"noLosHits\":%d,\"disengaged\":%s,\"maceSmashes\":%d,\"spearHits\":%d,\"shieldBreaks\":%d,"
                        + "\"lavaPushedDmg\":%.1f,\"combatBoxBreaks\":%d,"
                        + "\"states\":%s,\"dmgByState\":%s,\"pitSec\":%.1f%s}",
                esc(botName),
                esc(playerName),
                botWon ? "true" : "false",
                durationSec,
                botDamageDealt,
                botHitsLanded,
                playerMeleeDmg,
                playerRangedDmg,
                playerOtherDmg,
                blocks,
                avgDist,
                avgHeight,
                unusedGapples,
                usedFire ? "true" : "false",
                sprintedAway ? "true" : "false",
                burstDps,
                adaptLvl,
                json(damageByType),
                vehicleTrapCount,
                trapBreakCount,
                tacticalRetreatCount,
                noLosHitTicks,
                tacticalDisengage ? "true" : "false",
                maceSmashHits,
                spearHits,
                shieldBreaks,
                lavaPushedDmg,
                combatBoxBreaks,
                json(seconds),
                json(damageByState),
                pitSamples * FightStatePolicy.SAMPLE_TICKS / 20.0,
                kill
        );
    }

    public String toSnapshotJson(
            String botName,
            String playerName,
            String squadId,
            long currentTick,
            String weapon,
            String biome,
            String timePhase,
            boolean raining,
            int npcAllies,
            int playerAllies
    ) {
        double durationSec = (startTick >= 0 && currentTick >= startTick)
                ? Math.max(0.0, (currentTick - startTick) / 20.0)
                : 0.0;
        double avgDist = samples > 0 ? (sumDist / samples) : 0.0;
        double shieldSec = playerShieldBlockTicks * FightStatePolicy.SAMPLE_TICKS / 20.0; // one sample every 5 ticks
        double highGroundSec = highGroundTicks / 20.0;
        return String.format(
                Locale.ROOT,
                "{\"bot\":\"%s\",\"player\":\"%s\",\"squad\":\"%s\",\"duration\":%.1f,"
                        + "\"meleeDmg\":%.1f,\"rangedDmg\":%.1f,\"otherDmg\":%.1f,"
                        + "\"avgDist\":%.1f,\"shieldSec\":%.1f,\"fleeCount\":%d,"
                        + "\"playerHeals\":%d,\"highGroundSec\":%.1f,\"trappedCount\":%d,"
                        + "\"weapon\":\"%s\",\"biome\":\"%s\",\"timePhase\":\"%s\","
                        + "\"raining\":%s,\"npcAllies\":%d,\"playerAllies\":%d}",
                esc(botName),
                esc(playerName),
                esc(squadId == null ? "" : squadId),
                durationSec,
                playerMeleeDmg,
                playerRangedDmg,
                playerOtherDmg,
                avgDist,
                shieldSec,
                fleeCount,
                playerHealCount,
                highGroundSec,
                trappedCount,
                esc(weapon == null ? "none" : weapon),
                esc(biome == null ? "unknown" : biome),
                esc(timePhase == null ? "day" : timePhase),
                raining ? "true" : "false",
                Math.max(0, npcAllies),
                Math.max(0, playerAllies)
        );
    }

    private static String json(Map<String, Float> values) {
        StringBuilder out = new StringBuilder("{");
        for (Map.Entry<String, Float> e : values.entrySet()) {
            out.append(out.length() > 1 ? "," : "").append('"').append(esc(e.getKey())).append("\":")
                    .append(String.format(Locale.ROOT, "%.1f", e.getValue()));
        }
        return out.append('}').toString();
    }

    private static String esc(String s) {
        return s == null ? "unknown" : s.replace("\\", "").replace("\"", "");
    }
}
