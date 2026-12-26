package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Pure Java policy & tunnel-planning engine for H3 Dorin Deep Tunnel Miner (zero Minecraft dependencies).
 */
public final class H3DorinPolicy {

    public static final int MAX_SEGMENT_LENGTH = 1_024;
    public static final int DEFAULT_BLOCKS_PER_EMERALD = 128;
    public static final int ORE_COMMON_PER_EMERALD = 16; // coal, copper, redstone, lapis
    public static final int ORE_MID_PER_EMERALD = 8;     // iron, gold
    public static final int ORE_RARE_PER_EMERALD = 1;    // diamond, emerald
    public static final int TORCH_INTERVAL = 8;
    public static final int MAX_VEIN_BLOCKS = 32;
    public static final int MAX_VEIN_DIST_FROM_TUNNEL = 6;
    public static final int DETOUR_LIMIT_BLOCKS = 8;
    public static final int MIN_PICKAXE_DURABILITY_PCT = 5;

    public enum Profile {
        P1X2(1, 2),
        P2X3(2, 3),
        P3X3(3, 3);

        private final int width;
        private final int height;

        Profile(int width, int height) {
            this.width = width;
            this.height = height;
        }

        public int width() { return width; }
        public int height() { return height; }
        public int area() { return width * height; }
    }

    public enum Direction2D {
        NORTH(0, -1, 1, 0),
        SOUTH(0, 1, -1, 0),
        EAST(1, 0, 0, 1),
        WEST(-1, 0, 0, -1);

        private final int dx;
        private final int dz;
        private final int rightDx;
        private final int rightDz;

        Direction2D(int dx, int dz, int rightDx, int rightDz) {
            this.dx = dx;
            this.dz = dz;
            this.rightDx = rightDx;
            this.rightDz = rightDz;
        }

        public int dx() { return dx; }
        public int dz() { return dz; }
        public int rightDx() { return rightDx; }
        public int rightDz() { return rightDz; }
    }

    public enum SegmentType {
        HORIZONTAL(0),
        STAIRS_DOWN(-1),
        STAIRS_UP(1);

        private final int dy;

        SegmentType(int dy) {
            this.dy = dy;
        }

        public int dy() { return dy; }
    }

    public enum OreTier {
        NONE(0),
        COMMON(ORE_COMMON_PER_EMERALD),
        MID(ORE_MID_PER_EMERALD),
        RARE(ORE_RARE_PER_EMERALD);

        private final int blocksPerEmerald;

        OreTier(int blocksPerEmerald) {
            this.blocksPerEmerald = blocksPerEmerald;
        }

        public int blocksPerEmerald() { return blocksPerEmerald; }
    }

    public record Pos(int x, int y, int z) {
    }

    public record TunnelSegment(SegmentType type, Direction2D dir, int length, Profile profile) {
    }

    public record TunnelStep(
            int stepIdx,
            int floorX,
            int floorY,
            int floorZ,
            Direction2D dir,
            Profile profile,
            boolean isStair,
            int stairDeltaY
    ) {
    }

    /**
     * Integer credit ledger for opt-in ore mining fees.
     * Each 1 Emerald purchased grants 16 common / 8 mid / 1 rare ore credits with zero rounding loss.
     */
    public static final class OreFeeLedger {
        public int commonCredits;
        public int midCredits;
        public int rareCredits;

        public OreFeeLedger(int commonCredits, int midCredits, int rareCredits) {
            this.commonCredits = Math.max(0, commonCredits);
            this.midCredits = Math.max(0, midCredits);
            this.rareCredits = Math.max(0, rareCredits);
        }

        /**
         * Returns Emeralds to charge right now (0 if covered by credits, 1 if deducting 1E),
         * or -1 if availableEmeralds < 1 and credits == 0 (leave ore untouched).
         */
        public int chargeOre(OreTier tier, int availableEmeralds) {
            if (tier == null || tier == OreTier.NONE) return 0;
            return switch (tier) {
                case COMMON -> {
                    if (commonCredits > 0) {
                        commonCredits--;
                        yield 0;
                    }
                    if (availableEmeralds < 1) yield -1;
                    commonCredits = ORE_COMMON_PER_EMERALD - 1;
                    yield 1;
                }
                case MID -> {
                    if (midCredits > 0) {
                        midCredits--;
                        yield 0;
                    }
                    if (availableEmeralds < 1) yield -1;
                    midCredits = ORE_MID_PER_EMERALD - 1;
                    yield 1;
                }
                case RARE -> {
                    if (rareCredits > 0) {
                        rareCredits--;
                        yield 0;
                    }
                    if (availableEmeralds < 1) yield -1;
                    rareCredits = ORE_RARE_PER_EMERALD - 1;
                    yield 1;
                }
                case NONE -> 0;
            };
        }
    }

    private H3DorinPolicy() {
    }

    public static boolean isValidSegmentLength(int length) {
        return length >= 1 && length <= MAX_SEGMENT_LENGTH;
    }

    public static int estimateBaseEmeralds(int totalBlocks, int blocksPerEmerald) {
        if (totalBlocks <= 0) return 0;
        int bpe = Math.max(1, blocksPerEmerald);
        return (totalBlocks + bpe - 1) / bpe;
    }

    public static int estimateOreEmeralds(int commonCount, int midCount, int rareCount) {
        int ec = commonCount <= 0 ? 0 : (commonCount + ORE_COMMON_PER_EMERALD - 1) / ORE_COMMON_PER_EMERALD;
        int em = midCount <= 0 ? 0 : (midCount + ORE_MID_PER_EMERALD - 1) / ORE_MID_PER_EMERALD;
        int er = rareCount <= 0 ? 0 : (rareCount + ORE_RARE_PER_EMERALD - 1) / ORE_RARE_PER_EMERALD;
        return ec + em + er;
    }

    public static Profile parseProfile(String raw) {
        String s = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        return switch (s) {
            case "1x2", "1*2", "narrow" -> Profile.P1X2;
            case "3x3", "3*3", "wide" -> Profile.P3X3;
            default -> Profile.P2X3;
        };
    }

    public static Direction2D parseDirection(String raw) {
        String s = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        return switch (s) {
            case "south", "s", "nam" -> Direction2D.SOUTH;
            case "east", "e", "dong" -> Direction2D.EAST;
            case "west", "w", "tay" -> Direction2D.WEST;
            default -> Direction2D.NORTH;
        };
    }

    public static SegmentType parseSegmentType(String raw) {
        String s = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        return switch (s) {
            case "stairs_down", "down", "xuong" -> SegmentType.STAIRS_DOWN;
            case "stairs_up", "up", "len" -> SegmentType.STAIRS_UP;
            default -> SegmentType.HORIZONTAL;
        };
    }

    public static List<TunnelStep> generateTunnelSteps(int startX, int startY, int startZ, List<TunnelSegment> segments) {
        List<TunnelStep> out = new ArrayList<>();
        if (segments == null || segments.isEmpty()) return out;
        int cx = startX;
        int cy = startY;
        int cz = startZ;
        int idx = 0;
        for (TunnelSegment seg : segments) {
            if (seg == null || !isValidSegmentLength(seg.length())) continue;
            Profile prof = seg.profile() == null ? Profile.P2X3 : seg.profile();
            Direction2D dir = seg.dir() == null ? Direction2D.NORTH : seg.dir();
            SegmentType type = seg.type() == null ? SegmentType.HORIZONTAL : seg.type();
            boolean stair = type != SegmentType.HORIZONTAL;
            for (int i = 0; i < seg.length(); i++) {
                cx += dir.dx();
                cz += dir.dz();
                cy += type.dy();
                out.add(new TunnelStep(idx++, cx, cy, cz, dir, prof, stair, type.dy()));
            }
        }
        return out;
    }

    /**
     * Exact air-space excavation positions for one tunnel step.
     * Stair steps include +1 extra headroom layer so players walk smoothly without hitting ceilings.
     */
    public static List<Pos> excavationBlocks(TunnelStep step) {
        int h = step.profile().height() + (step.isStair() ? 1 : 0);
        int w = step.profile().width();
        int rOff = -(w / 2);
        List<Pos> list = new ArrayList<>(w * h);
        for (int dw = 0; dw < w; dw++) {
            int x = step.floorX() + (rOff + dw) * step.dir().rightDx();
            int z = step.floorZ() + (rOff + dw) * step.dir().rightDz();
            for (int dy = 0; dy < h; dy++) {
                list.add(new Pos(x, step.floorY() + dy, z));
            }
        }
        return list;
    }

    public static List<Pos> floorBlocks(TunnelStep step) {
        int w = step.profile().width();
        int rOff = -(w / 2);
        List<Pos> list = new ArrayList<>(w);
        for (int dw = 0; dw < w; dw++) {
            int x = step.floorX() + (rOff + dw) * step.dir().rightDx();
            int z = step.floorZ() + (rOff + dw) * step.dir().rightDz();
            list.add(new Pos(x, step.floorY() - 1, z));
        }
        return list;
    }

    public static List<Pos> railingBlocks(TunnelStep step) {
        int w = step.profile().width();
        int rOff = -(w / 2);
        int leftIdx = rOff - 1;
        int rightIdx = rOff + w;
        return List.of(
                new Pos(step.floorX() + leftIdx * step.dir().rightDx(), step.floorY(), step.floorZ() + leftIdx * step.dir().rightDz()),
                new Pos(step.floorX() + rightIdx * step.dir().rightDx(), step.floorY(), step.floorZ() + rightIdx * step.dir().rightDz())
        );
    }

    public static boolean shouldPlaceTorch(int stepIdx) {
        return stepIdx >= 0 && (stepIdx % TORCH_INTERVAL) == 0;
    }

    public static boolean canMineVeinBlock(int minedInVein, int manhattanDistFromTunnel) {
        return minedInVein >= 0 && minedInVein < MAX_VEIN_BLOCKS
                && manhattanDistFromTunnel >= 0 && manhattanDistFromTunnel <= MAX_VEIN_DIST_FROM_TUNNEL;
    }

    public static boolean shouldReturnPickaxe(int currentDamage, int maxDamage) {
        if (maxDamage <= 0) return false;
        long remaining = Math.max(0L, (long) maxDamage - Math.max(0, currentDamage));
        return (remaining * 100L) < ((long) maxDamage * MIN_PICKAXE_DURABILITY_PCT);
    }

    public static String normalizeBlockId(String raw) {
        String s = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        if (!s.isEmpty() && !s.contains(":")) {
            s = "minecraft:" + s;
        }
        return s;
    }

    public static OreTier classifyOreTier(String blockId) {
        String id = normalizeBlockId(blockId);
        return switch (id) {
            case "minecraft:coal_ore", "minecraft:deepslate_coal_ore",
                 "minecraft:copper_ore", "minecraft:deepslate_copper_ore",
                 "minecraft:redstone_ore", "minecraft:deepslate_redstone_ore",
                 "minecraft:lapis_ore", "minecraft:deepslate_lapis_ore" -> OreTier.COMMON;
            case "minecraft:iron_ore", "minecraft:deepslate_iron_ore",
                 "minecraft:gold_ore", "minecraft:deepslate_gold_ore" -> OreTier.MID;
            case "minecraft:diamond_ore", "minecraft:deepslate_diamond_ore",
                 "minecraft:emerald_ore", "minecraft:deepslate_emerald_ore" -> OreTier.RARE;
            default -> OreTier.NONE;
        };
    }

    public static boolean isFluidBlockId(String blockId) {
        String id = normalizeBlockId(blockId);
        return "minecraft:water".equals(id)
                || "minecraft:lava".equals(id)
                || "minecraft:flowing_water".equals(id)
                || "minecraft:flowing_lava".equals(id);
    }

    public static boolean isFallingBlockId(String blockId) {
        String id = normalizeBlockId(blockId);
        return "minecraft:sand".equals(id)
                || "minecraft:red_sand".equals(id)
                || "minecraft:gravel".equals(id)
                || "minecraft:suspicious_sand".equals(id)
                || "minecraft:suspicious_gravel".equals(id);
    }
}
