package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Pure Java policy engine for H2 Tomas Farmhand & Herd Tender (zero Minecraft dependencies).
 */
public final class H2TomasPolicy {

    public static final int MAX_FIELDS = 8;
    public static final int MAX_FIELD_Y = 16;
    public static final int MAX_PEN_SIDE = 64;
    /** By bond level (BondPolicy): how long and wide one field may be, and how many chunks all fields may take up. */
    private static final int[] FIELD_SIDE = {64, 96, 128, 192, 256};
    private static final int[] LAND_CHUNKS = {64, 96, 128, 192, 320};
    public static final int MAX_FORCED_CHUNKS = 320;
    public static final int MAX_PEN_SPECIES_CAP = 24;
    public static final int WAKE_MATURE_ABS = 64;
    public static final int WAKE_MATURE_PCT = 30;
    /** Vanilla block reach (4.5) measured to the block centre, so half a block more. */
    public static final double WORK_REACH_BLOCKS = 5.0;

    public record FieldBox(int minX, int minY, int minZ, int maxX, int maxY, int maxZ) {
        public FieldBox {
            int ax = Math.min(minX, maxX), bx = Math.max(minX, maxX);
            int ay = Math.min(minY, maxY), by = Math.max(minY, maxY);
            int az = Math.min(minZ, maxZ), bz = Math.max(minZ, maxZ);
            minX = ax; maxX = bx;
            minY = ay; maxY = by;
            minZ = az; maxZ = bz;
        }

        public int sizeX() { return maxX - minX + 1; }
        public int sizeY() { return maxY - minY + 1; }
        public int sizeZ() { return maxZ - minZ + 1; }

        public boolean contains(int x, int y, int z) {
            return x >= minX && x <= maxX && y >= minY && y <= maxY && z >= minZ && z <= maxZ;
        }

        public boolean covers(FieldBox o) {
            return contains(o.minX, o.minY, o.minZ) && contains(o.maxX, o.maxY, o.maxZ);
        }
    }

    private static final Set<String> BONEMEAL_ELIGIBLE = Set.of(
            "minecraft:wheat",
            "minecraft:carrots",
            "minecraft:potatoes",
            "minecraft:beetroots",
            "minecraft:cocoa",
            "minecraft:torchflower_crop",
            "minecraft:pitcher_crop",
            "minecraft:sweet_berry_bush",
            "minecraft:cave_vines",
            "minecraft:cave_vines_plant",
            "minecraft:bamboo",
            "minecraft:bamboo_sapling",
            "minecraft:kelp",
            "minecraft:kelp_plant"
    );

    private static final Set<String> SOWABLE = Set.of(
            "minecraft:wheat_seeds", "minecraft:carrot", "minecraft:potato", "minecraft:beetroot_seeds"
    );

    private H2TomasPolicy() {
    }

    public static int fieldSide(int bondLevel) {
        return FIELD_SIDE[bondLevel];
    }

    public static boolean isValidFieldDims(int dx, int dy, int dz, int maxSide) {
        return dx >= 1 && dy >= 1 && dz >= 1 && dx <= maxSide && dy <= MAX_FIELD_Y && dz <= maxSide;
    }

    public static boolean canAddField(int existingFieldCount, int totalDistinctChunksAfterAdd, int bondLevel) {
        return existingFieldCount >= 0 && existingFieldCount < MAX_FIELDS
                && totalDistinctChunksAfterAdd >= 0 && totalDistinctChunksAfterAdd <= LAND_CHUNKS[bondLevel];
    }

    public static int countDistinctChunks(List<FieldBox> fields) {
        if (fields == null || fields.isEmpty()) {
            return 0;
        }
        Set<Long> seen = new HashSet<>();
        for (FieldBox f : fields) {
            int minCx = f.minX() >> 4, maxCx = f.maxX() >> 4;
            int minCz = f.minZ() >> 4, maxCz = f.maxZ() >> 4;
            for (int cx = minCx; cx <= maxCx; cx++) {
                for (int cz = minCz; cz <= maxCz; cz++) {
                    seen.add(chunkKey(cx, cz));
                }
            }
        }
        return seen.size();
    }

    public static long chunkKey(int cx, int cz) {
        return (((long) cx) << 32) ^ (cz & 0xFFFFFFFFL);
    }

    /** Chunks to keep loaded, at most MAX_FORCED_CHUNKS: the chests come first, because without them no field can be worked at all. */
    public static List<Long> chunksToHold(List<FieldBox> fields, List<Long> chestChunks) {
        if (fields.isEmpty()) return List.of();
        Set<Long> wanted = new LinkedHashSet<>(chestChunks);
        for (FieldBox f : fields) {
            for (int cx = f.minX() >> 4; cx <= f.maxX() >> 4; cx++) {
                for (int cz = f.minZ() >> 4; cz <= f.maxZ() >> 4; cz++) {
                    wanted.add(chunkKey(cx, cz));
                }
            }
        }
        List<Long> out = new ArrayList<>(wanted);
        return out.subList(0, Math.min(out.size(), MAX_FORCED_CHUNKS));
    }

    public static boolean shouldWakeForHarvest(int matureCount, int totalPlanted) {
        if (matureCount <= 0) {
            return false;
        }
        if (matureCount >= WAKE_MATURE_ABS) {
            return true;
        }
        return totalPlanted > 0 && (matureCount * 100L) >= (totalPlanted * (long) WAKE_MATURE_PCT);
    }

    /**
     * After a field count: is Tomas needed? Enough ripe crops always count. A few ripe crops only when the owner
     * just said "start". Sowing and bone meal never call him in, but he does them while he is there.
     */
    public static boolean hasWork(
            int matureCount, int totalPlanted, boolean anyRipe, boolean upkeep, boolean justStarted, boolean online
    ) {
        return shouldWakeForHarvest(matureCount, totalPlanted)
                || (justStarted && (anyRipe || upkeep))
                || (online && upkeep);
    }

    public static boolean inReach(double eyeX, double eyeY, double eyeZ, int blockX, int blockY, int blockZ) {
        double dx = blockX + 0.5 - eyeX;
        double dy = blockY + 0.5 - eyeY;
        double dz = blockZ + 0.5 - eyeZ;
        return dx * dx + dy * dy + dz * dz <= WORK_REACH_BLOCKS * WORK_REACH_BLOCKS;
    }

    /** A chunk already kept loaded by an admin or another job is not ours to claim, so it is never released by us. */
    public static boolean mayClaimChunk(boolean alreadyForced, boolean forcedByOurContracts) {
        return !alreadyForced || forcedByOurContracts;
    }

    /** H0.3 / H2: when 0 real players are online and crops are growing, stay logged in so server does not pause. */
    public static boolean shouldLogoutWhenWaiting(int realPlayersOnline, boolean hasGrowingCrops) {
        if (realPlayersOnline <= 0 && hasGrowingCrops) {
            return false;
        }
        return true;
    }

    public static int clampPenCap(int requested) {
        return Math.max(1, Math.min(MAX_PEN_SPECIES_CAP, requested));
    }

    /** Animals already in love count as the young they are about to have; one more must still fit for the next pair. */
    public static boolean canFeedSpecies(boolean feedingAllowed, int currentSpeciesCount, int inLove, int cap) {
        return feedingAllowed && currentSpeciesCount + (inLove + 1) / 2 < clampPenCap(cap);
    }

    public static int feedableFoodAvailable(int chestStock, int plantedSameCrop) {
        return Math.max(0, chestStock - Math.max(0, plantedSameCrop));
    }

    /** Seeds Tomas sows on a field without a single plant. Anything rarer is planted by its owner first. */
    public static boolean isSowable(String itemId) {
        return itemId != null && SOWABLE.contains(itemId);
    }

    /** What the owner may keep apart from the harvest: seeds and poisonous potatoes. */
    public static boolean goesWithSeeds(String itemId) {
        return itemId != null && (itemId.endsWith("_seeds") || itemId.equals("minecraft:poisonous_potato"));
    }

    public static boolean isBonemealEligibleCrop(String blockId) {
        if (blockId == null || blockId.isBlank()) {
            return false;
        }
        String norm = blockId.trim().toLowerCase(Locale.ROOT);
        if (!norm.contains(":")) {
            norm = "minecraft:" + norm;
        }
        return BONEMEAL_ELIGIBLE.contains(norm);
    }

    public static int estimateNextWakeMinutes(long lastCycleDurationMs) {
        long min = (Math.max(0L, lastCycleDurationMs) + 59_999L) / 60_000L;
        return (int) Math.max(1L, Math.min(120L, min));
    }
}
