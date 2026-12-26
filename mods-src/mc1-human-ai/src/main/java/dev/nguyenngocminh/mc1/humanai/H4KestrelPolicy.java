package dev.nguyenngocminh.mc1.humanai;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Locale;
import java.util.Set;

/**
 * Pure Java policy & pricing engine for H4 Kestrel Cartographer & Scout (zero Minecraft dependencies).
 */
public final class H4KestrelPolicy {

    public static final int DEFAULT_SCOUT_PRICE = 4;
    public static final int DEFAULT_EXPLORER_MAP_PRICE = 10;
    public static final int DEFAULT_TREASURE_MAP_PRICE = 12;
    public static final int DEFAULT_MAP_FILL_PRICE = 8;
    public static final int GUIDE_BLOCKS_PER_EMERALD = 500;
    public static final int MIN_TRIP_SECONDS = 180;
    public static final int MAX_TRIP_SECONDS = 1_200;
    public static final long GLOBAL_LOCATE_COOLDOWN_MS = 60_000L;
    public static final int MAP_FILL_REGION_SIZE = 256;
    public static final int MAP_FILL_CHUNKS_PER_SEC = 2;
    public static final double MAP_FILL_PAUSE_MSPT = 40.0;
    public static final double GUIDE_WAIT_DISTANCE = 24.0;
    public static final int GUIDE_NO_PROGRESS_BLINK_TICKS = 120;
    public static final double GUIDE_MIN_NET_PROGRESS = 2.0;
    public static final double LOGOUT_AWAY_DISTANCE = 128.0;
    public static final double RETURN_SPAWN_DISTANCE = 40.0;

    public static final Set<String> KESTREL_STRUCTURES = Set.of(
            "minecraft:village_plains",
            "minecraft:village_desert",
            "minecraft:village_savanna",
            "minecraft:village_snowy",
            "minecraft:village_taiga",
            "minecraft:ruined_portal",
            "minecraft:shipwreck",
            "minecraft:pillager_outpost",
            "minecraft:buried_treasure",
            "minecraft:monument",
            "minecraft:mansion",
            "minecraft:trial_chambers",
            "minecraft:ancient_city",
            "minecraft:fortress",
            "minecraft:bastion_remnant",
            "minecraft:stronghold",
            "minecraft:end_city"
    );

    public enum ServiceType {
        SCOUT_HINT,
        EXPLORER_MAP,
        TREASURE_MAP,
        MAP_FILL,
        GUIDE
    }

    public enum TravelMode {
        FOOT_BOAT(5),
        HORSE(9),
        ELYTRA(30);

        private final int blocksPerSec;

        TravelMode(int blocksPerSec) {
            this.blocksPerSec = blocksPerSec;
        }

        public int blocksPerSec() {
            return blocksPerSec;
        }
    }

    private H4KestrelPolicy() {
    }

    public static String normalizeTarget(String raw) {
        String s = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        if (s.startsWith("biome:")) {
            String sub = s.substring(6);
            return "biome:" + (sub.contains(":") ? sub : "minecraft:" + sub);
        }
        if (s.startsWith("structure:")) {
            String sub = s.substring(10);
            return sub.contains(":") ? sub : "minecraft:" + sub;
        }
        if (!s.isEmpty() && !s.contains(":")) {
            return "minecraft:" + s;
        }
        return s;
    }

    public static ServiceType parseService(String raw) {
        String s = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        return switch (s) {
            case "explorer_map", "explorer", "map" -> ServiceType.EXPLORER_MAP;
            case "treasure_map", "treasure", "buried_treasure" -> ServiceType.TREASURE_MAP;
            case "map_fill", "fill", "chart" -> ServiceType.MAP_FILL;
            case "guide", "escort" -> ServiceType.GUIDE;
            default -> ServiceType.SCOUT_HINT;
        };
    }

    public static int serviceCost(ServiceType service, int guideDistanceBlocks) {
        if (service == null) return DEFAULT_SCOUT_PRICE;
        return switch (service) {
            case SCOUT_HINT -> DEFAULT_SCOUT_PRICE;
            case EXPLORER_MAP -> DEFAULT_EXPLORER_MAP_PRICE;
            case TREASURE_MAP -> DEFAULT_TREASURE_MAP_PRICE;
            case MAP_FILL -> DEFAULT_MAP_FILL_PRICE;
            case GUIDE -> {
                int d = Math.max(1, guideDistanceBlocks);
                yield (d + GUIDE_BLOCKS_PER_EMERALD - 1) / GUIDE_BLOCKS_PER_EMERALD;
            }
        };
    }

    public static boolean requiresEmptyMap(ServiceType service) {
        return service == ServiceType.EXPLORER_MAP
                || service == ServiceType.TREASURE_MAP
                || service == ServiceType.MAP_FILL;
    }

    public static String requiredAdvancement(String rawTarget) {
        String t = normalizeTarget(rawTarget);
        return switch (t) {
            case "minecraft:monument", "minecraft:mansion", "minecraft:trial_chambers", "minecraft:ancient_city" ->
                    "minecraft:story/mine_diamond";
            case "minecraft:fortress", "minecraft:bastion_remnant" ->
                    "minecraft:story/enter_the_nether";
            case "minecraft:stronghold" ->
                    "minecraft:nether/obtain_blaze_rod";
            case "minecraft:end_city" ->
                    "minecraft:end/kill_dragon";
            default -> "";
        };
    }

    public static int requiredAffinity(String rawTarget) {
        String t = normalizeTarget(rawTarget);
        return switch (t) {
            case "minecraft:monument", "minecraft:mansion", "minecraft:trial_chambers", "minecraft:ancient_city" -> 30;
            case "minecraft:fortress", "minecraft:bastion_remnant" -> 40;
            case "minecraft:stronghold" -> 60;
            case "minecraft:end_city" -> 80;
            default -> 0;
        };
    }

    public static boolean isTargetUnlocked(String rawTarget, boolean hasAdvancement, int playerAffinity) {
        int reqAff = requiredAffinity(rawTarget);
        if (reqAff <= 0) return true;
        return hasAdvancement || playerAffinity >= reqAff;
    }

    public static String dimensionForTarget(String rawTarget) {
        String t = normalizeTarget(rawTarget);
        if ("minecraft:fortress".equals(t) || "minecraft:bastion_remnant".equals(t)) {
            return "minecraft:the_nether";
        }
        if ("minecraft:end_city".equals(t)) {
            return "minecraft:the_end";
        }
        return "minecraft:overworld";
    }

    public static TravelMode selectTravelMode(int playerAffinity, boolean hasElytraAdvancement) {
        if (hasElytraAdvancement || playerAffinity >= 80) {
            return TravelMode.ELYTRA;
        }
        if (playerAffinity >= 15) {
            return TravelMode.HORSE;
        }
        return TravelMode.FOOT_BOAT;
    }

    public static int tripDurationSeconds(int oneWayDistBlocks, TravelMode mode) {
        int d = Math.max(0, oneWayDistBlocks);
        int speed = mode == null ? TravelMode.FOOT_BOAT.blocksPerSec() : mode.blocksPerSec();
        int raw = (int) Math.round((2.0 * d) / Math.max(1, speed));
        if (raw < MIN_TRIP_SECONDS) return MIN_TRIP_SECONDS;
        if (raw > MAX_TRIP_SECONDS) return MAX_TRIP_SECONDS;
        return raw;
    }

    /**
     * Deterministic per-(player, structure) offset in [-150, +150], rounded to nearest 100 blocks.
     * Ensures asking 10 times for the same destination always returns the exact same fuzzy distance.
     */
    public static int fuzzyRoundedDistance(String playerName, String rawTarget, int realDistBlocks) {
        String p = (playerName == null ? "" : playerName).trim().toLowerCase(Locale.ROOT);
        String t = normalizeTarget(rawTarget);
        int offset = 0;
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] dig = md.digest((p + "|" + t).getBytes(StandardCharsets.UTF_8));
            int h = ((dig[0] & 0xFF) << 8) | (dig[1] & 0xFF);
            offset = (h % 301) - 150;
        } catch (NoSuchAlgorithmException ignored) {
            offset = 0;
        }
        int adj = Math.max(0, realDistBlocks + offset);
        return ((adj + 50) / 100) * 100;
    }

    public static String compassDirection(double dx, double dz) {
        double angle = Math.toDegrees(Math.atan2(dx, -dz));
        if (angle < 0) angle += 360.0;
        if (angle < 22.5 || angle >= 337.5) return "North";
        if (angle < 67.5) return "Northeast";
        if (angle < 112.5) return "East";
        if (angle < 157.5) return "Southeast";
        if (angle < 202.5) return "South";
        if (angle < 247.5) return "Southwest";
        if (angle < 292.5) return "West";
        return "Northwest";
    }

    public static int refundIfNotFound(int paidEmeralds) {
        return Math.max(0, paidEmeralds - 1);
    }

    public static boolean canRunLocate(long lastLocateMs, long nowMs) {
        return lastLocateMs <= 0L || (nowMs - lastLocateMs) >= GLOBAL_LOCATE_COOLDOWN_MS;
    }

    public static boolean canFillMapChunk(double avgMspt) {
        return avgMspt <= MAP_FILL_PAUSE_MSPT;
    }

    public static boolean shouldGuideWait(double playerDist) {
        return playerDist > GUIDE_WAIT_DISTANCE;
    }

    public static boolean shouldGuideProgressBlink(int noProgressTicks) {
        return noProgressTicks >= GUIDE_NO_PROGRESS_BLINK_TICKS;
    }

    public static boolean hasGuideNetProgress(double bestRem, double curRem) {
        return curRem <= bestRem - GUIDE_MIN_NET_PROGRESS;
    }

    public static boolean isAllowedForGodWhenKestrelOn(String kind, String target) {
        String k = kind == null ? "" : kind.trim().toLowerCase(Locale.ROOT);
        String t = target == null ? "" : target.trim().toLowerCase(Locale.ROOT);
        if ("biome".equals(k)) return true;
        return t.contains("village");
    }
}
