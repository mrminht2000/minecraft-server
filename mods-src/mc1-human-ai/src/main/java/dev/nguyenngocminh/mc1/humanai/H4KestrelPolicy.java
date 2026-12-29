package dev.nguyenngocminh.mc1.humanai;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.List;
import java.util.Locale;
import java.util.Map;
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
    public static final int GUIDE_LONG_WAY_TICKS = 180; // his employer waits: no way around takes longer than this
    public static final double GUIDE_MIN_NET_PROGRESS = 2.0;
    public static final double LOGOUT_AWAY_DISTANCE = 128.0;
    public static final double RETURN_SPAWN_DISTANCE = 40.0;
    public static final int NETHER_SCALE = 8;
    public static final long LOCATE_BUDGET_MS = 5_000L;          // the caller's RCON gives up at 8 seconds
    public static final long DELIVERED_KEEP_MS = 3_600_000L;
    public static final int IDLE_LOGOUT_AWAY_TICKS = 100;
    public static final int IDLE_LOGOUT_TRIP_TICKS = 400;

    private static final String NETHER = "minecraft:the_nether";
    private static final String END = "minecraft:the_end";

    /** Player-facing lines. */
    private static final Map<String, String> TEXT = Map.ofEntries(
            Map.entry("hint", "Kestrel: %s lies roughly %s blocks to the %s%s."),
            Map.entry("map", "Kestrel: here is your map to %s."),
            Map.entry("map_fill", "Kestrel: your map of the land is drawn."),
            Map.entry("full", "Kestrel: your bags are full. Free a slot and I will hand it over."),
            Map.entry("not_found", "Kestrel: I could not find %s. Here is %s back; I keep 1 for the road."),
            Map.entry("not_found_none", "Kestrel: I could not find %s. The Emerald paid for the road."),
            Map.entry("guide_timeout", "Kestrel: I cannot get us to %s. Here is %s back."),
            Map.entry("cancelled", "Kestrel: the trip to %s is off. Here is %s back."),
            Map.entry("arrived", "Kestrel: we have arrived at %s."),
            Map.entry("guide_wait", "Kestrel: I am waiting for you, to the %s."),
            Map.entry("guide_dimension", "Kestrel: %s is %s. Meet me there and I will lead on.")
    );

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

    private static final List<String> VILLAGES = List.of(
            "minecraft:village_plains", "minecraft:village_desert", "minecraft:village_savanna",
            "minecraft:village_snowy", "minecraft:village_taiga"
    );

    /** Structures that answer a request: "a village" (asked for as the plains one) is a village of any kind. */
    public static List<String> structuresFor(String target) {
        return VILLAGES.get(0).equals(target) ? VILLAGES : List.of(target);
    }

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
            case GUIDE -> guideCost(guideDistanceBlocks, GUIDE_BLOCKS_PER_EMERALD);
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

    public static String text(String key, Object... args) {
        return String.format(Locale.ROOT, TEXT.get(key), args);
    }

    public static String placeName(String target) {
        String t = target == null ? "" : target;
        String key = t.substring(t.lastIndexOf(':') + 1);
        if ("village_plains".equals(key)) return "a village";
        return "guide_coords".equals(key) ? "your destination" : key.replace('_', ' ');
    }

    public static String dimensionName(String dimId) {
        if (NETHER.equals(dimId)) return "in the Nether";
        if (END.equals(dimId)) return "in the End";
        return "in the Overworld";
    }

    /** " in the Nether" and so on, ready to append; empty for the Overworld. */
    public static String dimensionSuffix(String dimId) {
        return NETHER.equals(dimId) || END.equals(dimId) ? " " + dimensionName(dimId) : "";
    }

    public static String refundText(int emeralds, boolean map) {
        String coins = emeralds + (emeralds == 1 ? " Emerald" : " Emeralds");
        return map ? coins + " and the empty map" : coins;
    }

    /**
     * One horizontal coordinate of the same spot seen from another dimension: 8 Overworld blocks are 1 Nether block.
     * The End has no such link, so a search into or out of it starts at the centre.
     */
    public static int scaleCoord(int v, String fromDim, String toDim) {
        if (fromDim.equals(toDim)) return v;
        if (END.equals(fromDim) || END.equals(toDim)) return 0;
        if (NETHER.equals(toDim)) return Math.floorDiv(v, NETHER_SCALE);
        if (NETHER.equals(fromDim)) return v * NETHER_SCALE;
        return v;
    }

    /** What is still owed after offering `offered` items of which `leftover` did not fit. */
    public static int stillOwed(int owed, int offered, int leftover) {
        int taken = offered - Math.max(0, Math.min(offered, leftover));
        return Math.max(0, owed - taken);
    }

    /** Share of the price for work not done, rounded up in the player's favour, never above what was paid. */
    public static int proportionalRefund(int paidEmeralds, int remaining, int total) {
        int paid = Math.max(0, paidEmeralds);
        if (total <= 0) return paid;
        long rem = Math.max(0, Math.min(total, remaining));
        return (int) ((paid * rem + total - 1) / total);
    }

    public static int guideCost(int distanceBlocks, int blocksPerEmerald) {
        int per = Math.max(1, blocksPerEmerald);
        return (Math.max(1, distanceBlocks) + per - 1) / per;
    }

    /** Three times the walking time plus five minutes, counted only while the owner is online and this trip leads. */
    public static long guideTimeLimitTicks(int distanceBlocks) {
        long walkSec = Math.max(0, distanceBlocks) / TravelMode.FOOT_BOAT.blocksPerSec();
        return 20L * (300L + 3L * walkSec);
    }

    public record GuideSlot(String id, boolean ownerOnline, long departAtMs) {
    }

    /** The trip Kestrel leads now: the current one while its owner is online, else the oldest whose owner is. */
    public static String nextGuide(List<GuideSlot> open, String currentId) {
        GuideSlot best = null;
        for (GuideSlot s : open) {
            if (!s.ownerOnline()) continue;
            if (s.id().equals(currentId)) return currentId;
            if (best == null || s.departAtMs() < best.departAtMs()
                    || (s.departAtMs() == best.departAtMs() && s.id().compareTo(best.id()) < 0)) {
                best = s;
            }
        }
        return best == null ? null : best.id();
    }

    /** One game day to decide on a trip. */
    public static final int NO_TRIP_WAIT_TICKS = 24_000;

    public static boolean shouldIdleLogout(int idleTicks, boolean tripOpen, boolean farFromPlayers) {
        if (!tripOpen) return idleTicks >= NO_TRIP_WAIT_TICKS;
        return idleTicks >= (farFromPlayers ? IDLE_LOGOUT_AWAY_TICKS : IDLE_LOGOUT_TRIP_TICKS);
    }

    public static boolean canPrune(boolean delivered, long deliveredAtMs, long nowMs) {
        return delivered && nowMs - deliveredAtMs >= DELIVERED_KEEP_MS;
    }

    public static boolean isLocateTooSlow(long elapsedMs) {
        return elapsedMs >= LOCATE_BUDGET_MS;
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

    /** The trip whose map gets the next chunk, longest waiting first; all trips together share the 2 chunks per second. */
    public static String nextMapFill(Map<String, Long> lastFillTickByTrip, long ticksSinceAnyFill) {
        if (ticksSinceAnyFill < 20L / MAP_FILL_CHUNKS_PER_SEC) return null;
        String next = null;
        for (Map.Entry<String, Long> e : lastFillTickByTrip.entrySet()) {
            if (next == null || e.getValue() < lastFillTickByTrip.get(next)) next = e.getKey();
        }
        return next;
    }

    /** Items given to a dead player are lost at respawn, and a creative inventory destroys what does not fit. */
    public static boolean canTakeItems(boolean alive, boolean creative, boolean spectator) {
        return alive && !creative && !spectator;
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
