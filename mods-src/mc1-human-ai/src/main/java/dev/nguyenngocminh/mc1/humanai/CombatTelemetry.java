package dev.nguyenngocminh.mc1.humanai;

import java.util.Locale;

/**
 * Lightweight 20 TPS real-combat telemetry recorder (v3.0).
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

    public void markStart(long tick) {
        if (startTick < 0) {
            startTick = tick;
        }
    }

    public void sample(double dist, double heightDiff, boolean playerBlocking, boolean playerSprintingAway) {
        samples++;
        sumDist += dist;
        sumHeightDiff += heightDiff;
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

        return String.format(
                Locale.ROOT,
                "{\"bot\":\"%s\",\"player\":\"%s\",\"won\":%s,\"duration\":%.1f,\"dmgDealt\":%.1f,"
                        + "\"hits\":%d,\"meleeDmg\":%.1f,\"rangedDmg\":%.1f,\"otherDmg\":%.1f,"
                        + "\"blocks\":%d,\"avgDist\":%.1f,\"heightDiff\":%.2f,\"unusedGapples\":%d,"
                        + "\"usedFire\":%s,\"sprintedAway\":%s,\"burstDps\":%.2f,\"adapt\":%d}",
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
                adaptLvl
        );
    }

    private static String esc(String s) {
        return s == null ? "unknown" : s.replace("\\", "").replace("\"", "");
    }
}
