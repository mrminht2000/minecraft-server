package dev.nguyenngocminh.mc1.humanai;

import java.util.Locale;
import java.util.Set;

/**
 * Pure Java decision rules for HT.3 / HT.4 combat barks and COMBAT_SNAPSHOT cadence.
 * Zero Minecraft dependencies so it compiles and tests standalone.
 */
public final class HtCombatBarkPolicy {

    public enum CueCode {
        KITED,
        FLEEING,
        RETURNED,
        HIGH_GROUND,
        HIDING,
        TRAPPED,
        SHIELDED,
        PLAYER_HEALS,
        BIG_HIT,
        COMBO,
        NPC_LOW,
        ALLY_DOWN,
        LONG_FIGHT;

        public static CueCode parse(String raw) {
            if (raw == null || raw.isBlank()) {
                return null;
            }
            try {
                return valueOf(raw.trim().toUpperCase(Locale.ROOT));
            } catch (IllegalArgumentException ignored) {
                return null;
            }
        }
    }

    public static final int DEFAULT_BARK_SECONDS = 20;
    public static final int MIN_BARK_SECONDS = 10;
    public static final int MAX_BARK_SECONDS = 120;
    public static final long SAME_CODE_COOLDOWN_TICKS = 1200L;    // 60s
    public static final long SQUAD_PER_PLAYER_COOLDOWN_TICKS = 240L; // 12s
    public static final long POST_CHAT_QUIET_TICKS = 200L;        // 10s
    public static final long SNAPSHOT_INTERVAL_TICKS = 1200L;     // 60s
    public static final long LONG_FIGHT_INTERVAL_TICKS = 3600L;   // 3m
    public static final double BARK_PROBABILITY = 0.50;

    public static final long FLEE_TRIGGER_TICKS = 100L;           // 5s
    public static final double FLEE_MIN_DIST = 16.0;
    public static final double FLEE_MIN_RETREAT = 4.0;            // blocks gained away from the NPC in one 5s window
    public static final long PROVOKE_GRACE_TICKS = 20L;           // the provoking hit lands just before the fight starts
    public static final double RETURN_MAX_DIST = 10.0;
    public static final int SHIELD_TRIGGER_TICKS = 80;            // 4s
    public static final double PLAYER_HEAL_MAX_DIST = 16.0;
    public static final float BIG_HIT_HP_RATIO = 0.20f;
    public static final float NPC_LOW_HP_RATIO = 0.30f;

    private static volatile boolean configuredEnabled = parseBoolEnv("MC1_COMBAT_BARKS", true);
    private static volatile int configuredBarkSeconds = clampBarkSeconds(parseIntEnv("MC1_COMBAT_BARK_SECONDS", DEFAULT_BARK_SECONDS));

    private HtCombatBarkPolicy() {
    }

    /** Both sides have hit each other in this fight (lastBotHitTick starts equal to combatStartTick). */
    public static boolean hitsExchanged(long combatStartTick, long lastBotHitTick, long lastHitByPlayerTick) {
        return lastBotHitTick > combatStartTick && lastHitByPlayerTick >= combatStartTick - PROVOKE_GRACE_TICKS;
    }

    /** Did the player really run from the NPC between the start of the window and now? */
    public static boolean isMovingAway(double npcX, double npcZ, double startX, double startZ, double nowX, double nowZ) {
        double awayX = nowX - npcX;
        double awayZ = nowZ - npcZ;
        double len = Math.max(0.01, Math.hypot(awayX, awayZ));
        return ((nowX - startX) * awayX + (nowZ - startZ) * awayZ) / len >= FLEE_MIN_RETREAT;
    }

    private static boolean parseBoolEnv(String name, boolean def) {
        String raw = System.getenv(name);
        if (raw == null || raw.isBlank()) {
            return def;
        }
        String low = raw.trim().toLowerCase(Locale.ROOT);
        if (low.equals("0") || low.equals("false") || low.equals("no") || low.equals("off")) {
            return false;
        }
        return true;
    }

    private static int parseIntEnv(String name, int def) {
        String raw = System.getenv(name);
        if (raw == null || raw.isBlank()) {
            return def;
        }
        try {
            return Integer.parseInt(raw.trim());
        } catch (NumberFormatException ignored) {
            return def;
        }
    }

    public static boolean isEnabled() {
        return configuredEnabled;
    }

    public static int getConfiguredBarkSeconds() {
        return configuredBarkSeconds;
    }

    public static void setConfiguredForTest(boolean enabled, int seconds) {
        configuredEnabled = enabled;
        configuredBarkSeconds = clampBarkSeconds(seconds);
    }

    public static int clampBarkSeconds(int seconds) {
        return Math.max(MIN_BARK_SECONDS, Math.min(MAX_BARK_SECONDS, seconds));
    }

    public static boolean isGuaranteedFirstTime(CueCode code) {
        return code == CueCode.KITED || code == CueCode.FLEEING || code == CueCode.ALLY_DOWN;
    }

    /** Priority: ALLY_DOWN > NPC_LOW > BIG_HIT > all other cues. */
    public static CueCode pickHighestPriority(Set<CueCode> cues) {
        if (cues == null || cues.isEmpty()) {
            return null;
        }
        if (cues.contains(CueCode.ALLY_DOWN)) return CueCode.ALLY_DOWN;
        if (cues.contains(CueCode.NPC_LOW)) return CueCode.NPC_LOW;
        if (cues.contains(CueCode.BIG_HIT)) return CueCode.BIG_HIT;
        for (CueCode code : CueCode.values()) {
            if (cues.contains(code)) {
                return code;
            }
        }
        return null;
    }

    public static boolean canEmit(
            CueCode code,
            long serverTick,
            long npcLastBarkTick,
            long[] npcLastCodeTick,
            long playerLastBarkTick,
            long playerLastChatTick,
            int seenCodeMask,
            int barkSeconds,
            boolean barksEnabled,
            boolean fightActive,
            boolean playerAfk,
            boolean playerDead,
            boolean playerSurrendered,
            double randomSample
    ) {
        if (code == null || !barksEnabled || !fightActive) {
            return false;
        }
        if (playerAfk || playerDead || playerSurrendered) {
            return false;
        }
        long npcCooldownTicks = clampBarkSeconds(barkSeconds) * 20L;
        if (npcLastBarkTick >= 0L && (serverTick - npcLastBarkTick) < npcCooldownTicks) {
            return false;
        }
        if (npcLastCodeTick != null && code.ordinal() < npcLastCodeTick.length) {
            long lastCode = npcLastCodeTick[code.ordinal()];
            if (lastCode >= 0L && (serverTick - lastCode) < SAME_CODE_COOLDOWN_TICKS) {
                return false;
            }
        }
        if (playerLastBarkTick >= 0L && (serverTick - playerLastBarkTick) < SQUAD_PER_PLAYER_COOLDOWN_TICKS) {
            return false;
        }
        if (playerLastChatTick >= 0L && (serverTick - playerLastChatTick) < POST_CHAT_QUIET_TICKS) {
            return false;
        }
        boolean seenBefore = (seenCodeMask & (1 << code.ordinal())) != 0;
        if (!seenBefore && isGuaranteedFirstTime(code)) {
            return true;
        }
        return randomSample < BARK_PROBABILITY;
    }

    public static boolean shouldEmitCombatSnapshot(long serverTick, long lastEmitTick) {
        if (lastEmitTick < 0L) {
            return true;
        }
        return (serverTick - lastEmitTick) >= SNAPSHOT_INTERVAL_TICKS;
    }
}
