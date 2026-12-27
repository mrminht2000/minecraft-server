package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;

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
    public static final int STAIR_HEADROOM = 3;          // a walking player needs 2.3 blocks above a stair
    public static final int ORE_REPORT_GAP_STEPS = 16;
    public static final double IRON_PICKAXE_SPEED = 6.0;

    /** Natural blocks a pickaxe digs at full speed. Anything not listed here or below is an obstacle to ask about. */
    private static final Set<String> NATURAL_ROCK = Set.of(
            "minecraft:stone", "minecraft:deepslate", "minecraft:granite", "minecraft:diorite", "minecraft:andesite",
            "minecraft:tuff", "minecraft:calcite", "minecraft:smooth_basalt", "minecraft:dripstone_block",
            "minecraft:pointed_dripstone", "minecraft:sandstone", "minecraft:red_sandstone", "minecraft:magma_block",
            "minecraft:infested_stone", "minecraft:infested_deepslate", "minecraft:amethyst_block",
            "minecraft:small_amethyst_bud", "minecraft:medium_amethyst_bud", "minecraft:large_amethyst_bud",
            "minecraft:amethyst_cluster", "minecraft:ice", "minecraft:packed_ice", "minecraft:blue_ice"
    );

    /** Natural soil, plants and fluids (dug at hand speed). */
    private static final Set<String> NATURAL_SOFT = Set.of(
            "minecraft:dirt", "minecraft:grass_block", "minecraft:coarse_dirt", "minecraft:rooted_dirt",
            "minecraft:podzol", "minecraft:mycelium", "minecraft:mud", "minecraft:clay", "minecraft:gravel",
            "minecraft:sand", "minecraft:red_sand", "minecraft:snow", "minecraft:snow_block", "minecraft:powder_snow",
            "minecraft:moss_block", "minecraft:moss_carpet", "minecraft:sculk", "minecraft:sculk_vein",
            "minecraft:short_grass", "minecraft:tall_grass", "minecraft:fern", "minecraft:large_fern",
            "minecraft:dead_bush", "minecraft:vine", "minecraft:glow_lichen", "minecraft:hanging_roots",
            "minecraft:cave_vines", "minecraft:cave_vines_plant", "minecraft:spore_blossom",
            "minecraft:small_dripleaf", "minecraft:big_dripleaf", "minecraft:big_dripleaf_stem",
            "minecraft:azalea", "minecraft:flowering_azalea", "minecraft:brown_mushroom", "minecraft:red_mushroom",
            "minecraft:water", "minecraft:lava", "minecraft:bubble_column",
            "minecraft:kelp", "minecraft:kelp_plant", "minecraft:seagrass", "minecraft:tall_seagrass"
    );

    /** What Dorin himself builds with; a recorded own position only counts while it still holds one of these. */
    private static final Set<String> OWN_MATERIAL = Set.of(
            "minecraft:cobblestone", "minecraft:cobblestone_stairs", "minecraft:cobblestone_wall", "minecraft:torch"
    );

    /** Placed blocks that pop off without the block under them, besides rails, signs, carpets and the like. */
    private static final Set<String> NEEDS_FLOOR = Set.of(
            "minecraft:lever", "minecraft:redstone_wire", "minecraft:repeater", "minecraft:comparator",
            "minecraft:tripwire", "minecraft:bell", "minecraft:scaffolding", "minecraft:sugar_cane", "minecraft:cactus",
            "minecraft:bamboo", "minecraft:sweet_berry_bush"
    );

    public enum OverheadCell { AIR, FLUID, FALLING, SOLID }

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
            int stairDeltaY,
            int baseY,
            int clearCells
    ) {
        /** Feet level of someone standing on this step (on top of the stair for stair steps). */
        public int standY() {
            return isStair ? baseY + 1 : baseY;
        }
    }

    /** Sidestep, pass, come back: always three horizontal segments ending on the original axis. */
    public record Detour(List<TunnelSegment> segments, int forward) {
        public int steps() {
            int n = 0;
            for (TunnelSegment s : segments) n += s.length();
            return n;
        }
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

    /** Floor level at the end of the plan; every stair step changes it by one. */
    public static int endY(int startY, List<TunnelSegment> segments) {
        int y = startY;
        for (TunnelSegment s : segments) y += s.type().dy() * s.length();
        return y;
    }

    /** A finished tunnel may be forgotten once it takes up half the plan, so that a contract never runs out of segments. */
    public static boolean mayForgetDug(int segments, int maxSegments, int stepsDone, int stepsTotal) {
        return segments >= maxSegments / 2 && stepsDone >= stepsTotal;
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
                // Going down the stair fills the feet cell; going up it lies one lower, in front of the previous step.
                int baseY = type == SegmentType.STAIRS_UP ? cy - 1 : cy;
                int clear = stair ? 1 + Math.max(STAIR_HEADROOM, prof.height()) : prof.height();
                out.add(new TunnelStep(idx++, cx, cy, cz, dir, prof, stair, type.dy(), baseY, clear));
            }
        }
        // A flat step touching a stair needs the stair's headroom too, or a 2-high tunnel blocks the player there.
        for (int i = 0; i < out.size(); i++) {
            TunnelStep st = out.get(i);
            boolean nextToStair = (i > 0 && out.get(i - 1).isStair()) || (i + 1 < out.size() && out.get(i + 1).isStair());
            if (!st.isStair() && nextToStair && st.clearCells() < STAIR_HEADROOM) {
                out.set(i, new TunnelStep(st.stepIdx(), st.floorX(), st.floorY(), st.floorZ(), st.dir(), st.profile(),
                        false, 0, st.baseY(), STAIR_HEADROOM));
            }
        }
        return out;
    }

    /** Exact excavation positions for one tunnel step (stair steps include the cell the stair itself goes into). */
    public static List<Pos> excavationBlocks(TunnelStep step) {
        int h = step.clearCells();
        int w = step.profile().width();
        int rOff = -(w / 2);
        List<Pos> list = new ArrayList<>(w * h);
        for (int dw = 0; dw < w; dw++) {
            int x = step.floorX() + (rOff + dw) * step.dir().rightDx();
            int z = step.floorZ() + (rOff + dw) * step.dir().rightDz();
            for (int dy = 0; dy < h; dy++) {
                list.add(new Pos(x, step.baseY() + dy, z));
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
            list.add(new Pos(x, step.baseY() - 1, z));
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

    /** Allowlist: natural terrain, ores and fluids. Unknown or crafted blocks are never natural. */
    public static boolean isNaturalBlock(String blockId) {
        String id = normalizeBlockId(blockId);
        return NATURAL_ROCK.contains(id) || NATURAL_SOFT.contains(id) || classifyOreTier(id) != OreTier.NONE;
    }

    /**
     * Would this neighbour pop off when Dorin digs the block it touches?
     * dy: 1 = it stands on that block, -1 = it hangs below it, 0 = beside it, where only a block mounted on that very
     * side counts (mountedHere).
     */
    public static boolean popsOffWhenDug(String blockId, int dy, boolean mountedHere) {
        String id = normalizeBlockId(blockId);
        if (isNaturalBlock(id)) return false;
        boolean anySide = id.endsWith("_button") || "minecraft:lever".equals(id);
        boolean wallOnly = id.contains("wall_") || "minecraft:ladder".equals(id) || "minecraft:tripwire_hook".equals(id);
        if (dy == 0) return mountedHere && (anySide || wallOnly);
        if (wallOnly) return false;
        boolean lantern = id.endsWith("lantern") && !id.endsWith("sea_lantern") && !id.endsWith("jack_o_lantern");
        if (dy < 0) return anySide || lantern || id.endsWith("_hanging_sign") || "minecraft:bell".equals(id);
        return anySide || lantern || NEEDS_FLOOR.contains(id) || id.endsWith("rail") || id.endsWith("torch")
                || id.endsWith("_carpet") || id.endsWith("_pressure_plate") || id.endsWith("_banner") || id.endsWith("candle")
                || id.endsWith("cake") || id.endsWith("_sapling")
                || (id.endsWith("_sign") && !id.endsWith("_hanging_sign"))
                || id.endsWith("_door");
    }

    public static boolean isOwnMaterial(String blockId) {
        return OWN_MATERIAL.contains(normalizeBlockId(blockId));
    }

    /**
     * Index of the first fluid straight above the tunnel that can reach it, or -1.
     * Looks through air and sand/gravel only: whatever sits on solid ground (a pond, a field) is left alone.
     */
    public static int firstOverheadFluid(List<OverheadCell> cellsUpward) {
        for (int i = 0; i < cellsUpward.size(); i++) {
            OverheadCell cell = cellsUpward.get(i);
            if (cell == OverheadCell.FLUID) return i;
            if (cell == OverheadCell.SOLID) return -1;
        }
        return -1;
    }

    /** Vanilla mining speed of a pickaxe: tier speed plus level^2 + 1 for Efficiency; 1.0 on soil and plants. */
    public static double digSpeed(String pickaxeId, int efficiencyLevel, String blockId) {
        String block = normalizeBlockId(blockId);
        if (NATURAL_SOFT.contains(block) || "minecraft:torch".equals(block)) return 1.0;
        double tier = switch (normalizeBlockId(pickaxeId)) {
            case "minecraft:netherite_pickaxe" -> 9.0;
            case "minecraft:diamond_pickaxe" -> 8.0;
            default -> IRON_PICKAXE_SPEED;
        };
        return efficiencyLevel > 0 ? tier + efficiencyLevel * efficiencyLevel + 1.0 : tier;
    }

    /** Vanilla break time in ticks: hardness * 30 / speed, rounded up; plants and other soft things take none. */
    public static int digTicks(double hardness, double speed) {
        if (hardness <= 0.0) return 0;
        return (int) Math.ceil(hardness * 30.0 / Math.max(1.0, speed));
    }

    /** Only a pickaxe better than Dorin's own iron one is borrowed from the supply chest. */
    public static boolean isBetterPickaxe(String pickaxeId, boolean enchanted) {
        return switch (normalizeBlockId(pickaxeId)) {
            case "minecraft:netherite_pickaxe", "minecraft:diamond_pickaxe" -> true;
            case "minecraft:iron_pickaxe" -> enchanted;
            default -> false;
        };
    }

    /** Unbreaking N spends durability on 1 of N+1 blocks. roll is uniform in [0, 1). */
    public static boolean spendsDurability(int unbreakingLevel, double roll) {
        return roll < 1.0 / (Math.max(0, unbreakingLevel) + 1);
    }

    public static boolean shouldReportOre(Integer lastReportedStep, int stepIdx) {
        return lastReportedStep == null || stepIdx - lastReportedStep >= ORE_REPORT_GAP_STEPS;
    }

    /** Segment index and offset inside it for a step, or null when the step is past the end. */
    private static int[] locateStep(List<TunnelSegment> segments, int stepIdx) {
        int left = stepIdx;
        for (int i = 0; i < segments.size(); i++) {
            if (left < segments.get(i).length()) return new int[]{i, left};
            left -= segments.get(i).length();
        }
        return null;
    }

    /** Ways around a blocked step, nearest first. Empty on stairs: those wait for the owner. */
    public static List<Detour> detourOptions(List<TunnelSegment> segments, int stepIdx) {
        List<Detour> out = new ArrayList<>();
        int[] at = locateStep(segments, stepIdx);
        if (at == null || segments.get(at[0]).type() != SegmentType.HORIZONTAL) return out;
        TunnelSegment seg = segments.get(at[0]);
        int maxForward = Math.min(DETOUR_LIMIT_BLOCKS, seg.length() - at[1]);
        for (int cost = 2; cost <= 2 * DETOUR_LIMIT_BLOCKS; cost++) {
            for (int side = 1; side < cost && side <= DETOUR_LIMIT_BLOCKS; side++) {
                int forward = cost - side;
                if (forward > maxForward) continue;
                for (boolean right : new boolean[]{true, false}) {
                    out.add(new Detour(List.of(
                            new TunnelSegment(SegmentType.HORIZONTAL, turn(seg.dir(), right), side, seg.profile()),
                            new TunnelSegment(SegmentType.HORIZONTAL, seg.dir(), forward, seg.profile()),
                            new TunnelSegment(SegmentType.HORIZONTAL, turn(seg.dir(), !right), side, seg.profile())
                    ), forward));
                }
            }
        }
        return out;
    }

    private static Direction2D turn(Direction2D dir, boolean right) {
        int dx = right ? dir.rightDx() : -dir.rightDx();
        int dz = right ? dir.rightDz() : -dir.rightDz();
        for (Direction2D d : Direction2D.values()) {
            if (d.dx() == dx && d.dz() == dz) return d;
        }
        return dir;
    }

    /** The plan with the detour in place of the blocked blocks. Steps before stepIdx and the end point stay the same. */
    public static List<TunnelSegment> withDetour(List<TunnelSegment> segments, int stepIdx, Detour detour) {
        int[] at = locateStep(segments, stepIdx);
        List<TunnelSegment> out = new ArrayList<>(segments);
        if (at == null) return out;
        TunnelSegment seg = out.remove(at[0]);
        int tail = seg.length() - at[1] - detour.forward();
        int i = at[0];
        if (at[1] > 0) out.add(i++, new TunnelSegment(seg.type(), seg.dir(), at[1], seg.profile()));
        for (TunnelSegment d : detour.segments()) out.add(i++, d);
        if (tail > 0) out.add(i, new TunnelSegment(seg.type(), seg.dir(), tail, seg.profile()));
        return out;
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
