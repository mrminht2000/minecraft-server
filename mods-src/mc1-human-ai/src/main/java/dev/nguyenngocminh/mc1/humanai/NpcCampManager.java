package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.BlockTags;
import net.minecraft.world.level.block.BedBlock;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.DoorBlock;
import net.minecraft.world.level.block.FenceBlock;
import net.minecraft.world.level.block.FenceGateBlock;
import net.minecraft.world.level.block.SlabBlock;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.TrapDoorBlock;
import net.minecraft.world.level.block.WallBlock;
import net.minecraft.world.Container;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.levelgen.Heightmap;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Builds authentic, compact temporary NPC camps, merchant stalls, and Herald shrines
 * strictly in open wilderness (NEVER near player-built bases!) and auto-reverts
 * 100% of placed blocks back to their exact original BlockState on NPC death or despawn.
 */
public final class NpcCampManager {

    private static final class SavedBlock {
        final BlockPos pos;
        final BlockState original;
        final Block placedBlock;

        SavedBlock(BlockPos pos, BlockState original, Block placedBlock) {
            this.pos = pos.immutable();
            this.original = original;
            this.placedBlock = placedBlock;
        }
    }

    private static final class ActiveCamp {
        final String botKey;
        final ServerLevel level;
        final BlockPos origin;
        final List<SavedBlock> blocks;
        int remainingTicks;

        ActiveCamp(String botKey, ServerLevel level, BlockPos origin, List<SavedBlock> blocks, int remainingTicks) {
            this.botKey = botKey;
            this.level = level;
            this.origin = origin.immutable();
            this.blocks = blocks;
            this.remainingTicks = remainingTicks;
        }
    }

    private final Map<String, ActiveCamp> camps = new ConcurrentHashMap<>();

    public boolean buildCampNear(ServerPlayer bot, String campType) {
        if (bot == null || bot.isRemoved() || !bot.isAlive()) {
            return false;
        }
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        teardownCamp(key);

        ServerLevel level = bot.level();
        BlockPos origin = bot.blockPosition().offset(2, 0, 2);

        // Safety Check #1: Never build within 12 blocks of any player-built structure!
        if (hasPlayerBuiltBlocksNearby(level, origin, 12)) {
            return false;
        }

        // Safety Check #2: Must have solid natural ground directly under origin
        BlockPos ground = findGround(level, origin);
        if (ground == null) {
            return false;
        }

        // Safety Check #3: every plan fits into this box, and nobody ordered a camp in a claim
        for (BlockPos p : BlockPos.betweenClosed(ground.offset(-1, 0, -1), ground.offset(2, 3, 1))) {
            if (!EditGuard.mayEdit(level, p, null)) {
                return false;
            }
        }

        List<SavedBlock> placed = new ArrayList<>();
        String type = (campType == null) ? "bandit" : campType.trim().toLowerCase(Locale.ROOT);
        switch (type) {
            case "merchant" -> buildMerchantStall(level, ground, placed);
            case "herald" -> buildHeraldShrine(level, ground, placed);
            default -> buildBanditCamp(level, ground, placed);
        }

        if (placed.isEmpty()) {
            return false;
        }

        camps.put(key, new ActiveCamp(key, level, ground, placed, 48000));
        level.sendParticles(ParticleTypes.CLOUD, ground.getX() + 0.5, ground.getY() + 1.0, ground.getZ() + 0.5, 14, 1.2, 0.6, 1.2, 0.02);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] CAMP_BUILT {} type={} blocks={} at ({},{},{})",
                bot.getScoreboardName(), type, placed.size(), ground.getX(), ground.getY(), ground.getZ());
        return true;
    }

    public void teardownCamp(String botName) {
        if (botName == null || botName.isBlank()) {
            return;
        }
        ActiveCamp camp = camps.remove(botName.toLowerCase(Locale.ROOT));
        if (camp == null) {
            return;
        }
        restoreCamp(camp);
    }

    public void teardownAll() {
        for (String key : new ArrayList<>(camps.keySet())) {
            ActiveCamp camp = camps.remove(key);
            if (camp != null) {
                restoreCamp(camp);
            }
        }
    }

    public void tick() {
        if (camps.isEmpty()) {
            return;
        }
        for (String key : new ArrayList<>(camps.keySet())) {
            ActiveCamp camp = camps.get(key);
            if (camp == null) continue;
            camp.remainingTicks--;
            if (camp.remainingTicks <= 0) {
                camps.remove(key);
                restoreCamp(camp);
            }
        }
    }

    /**
     * Takes down every camp, stall and shrine that stands at least partly in this box, also one left over from a server
     * that crashed: nobody remembers that one, so it is known by its shape. Returns how many went.
     */
    public int clearInside(ServerLevel level, BlockPos a, BlockPos b, String asker) {
        BlockPos min = BlockPos.min(a, b), max = BlockPos.max(a, b);
        int gone = 0;
        for (ActiveCamp camp : new ArrayList<>(camps.values())) {
            if (camp.level != level || camp.blocks.stream().noneMatch(sb -> isInside(sb.pos, min, max))) continue;
            camps.remove(camp.botKey);
            restoreCamp(camp);
            gone++;
        }
        for (int x = min.getX() - 2; x <= max.getX() + 2; x++) {
            for (int z = min.getZ() - 2; z <= max.getZ() + 2; z++) {
                if (!level.isLoaded(new BlockPos(x, min.getY(), z))) continue;
                int top = level.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, x, z);
                for (int y = Math.min(top, max.getY() + 1); y >= Math.max(top - 5, min.getY() - 3); y--) {
                    ActiveCamp left = leftover(level, new BlockPos(x, y, z), camps.values());
                    if (left == null || left.blocks.stream().noneMatch(sb -> isInside(sb.pos, min, max))
                            || !left.blocks.stream().allMatch(sb -> EditGuard.mayEdit(level, sb.pos, asker))) continue;
                    restoreCamp(left);
                    gone++;
                }
            }
        }
        if (gone > 0) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] CAMP_CLEARED {} between ({},{},{}) and ({},{},{})", gone,
                    min.getX(), min.getY(), min.getZ(), max.getX(), max.getY(), max.getZ());
        }
        return gone;
    }

    private static boolean isInside(BlockPos p, BlockPos min, BlockPos max) {
        return p.getX() >= min.getX() && p.getX() <= max.getX() && p.getY() >= min.getY() && p.getY() <= max.getY()
                && p.getZ() >= min.getZ() && p.getZ() <= max.getZ();
    }

    /** The three plans as they are built, relative to the ground: the same code writes them down when there is no level. */
    private static final List<List<SavedBlock>> PLANS = new ArrayList<>();
    static {
        for (int i = 0; i < 3; i++) PLANS.add(new ArrayList<>());
        buildBanditCamp(null, BlockPos.ZERO, PLANS.get(0));
        buildMerchantStall(null, BlockPos.ZERO, PLANS.get(1));
        buildHeraldShrine(null, BlockPos.ZERO, PLANS.get(2));
    }

    /** A camp whose first block is at pos and of which four fifths still stand; null when there is none or an NPC still has it. */
    private static ActiveCamp leftover(ServerLevel level, BlockPos pos, java.util.Collection<ActiveCamp> owned) {
        BlockState first = level.getBlockState(pos);
        if (first.isAir()) return null;
        for (List<SavedBlock> plan : PLANS) {
            if (!first.is(plan.get(0).placedBlock)) continue;
            BlockPos base = pos.subtract(plan.get(0).pos);
            List<SavedBlock> found = new ArrayList<>();
            for (SavedBlock part : plan) {
                BlockPos at = base.offset(part.pos);
                if (level.getBlockState(at).is(part.placedBlock)) found.add(new SavedBlock(at, part.original, part.placedBlock));
            }
            if (found.size() * 5 < plan.size() * 4) continue;
            if (owned.stream().anyMatch(c -> c.level == level && c.blocks.stream().anyMatch(sb -> sb.pos.equals(pos)))) continue;
            // Somebody keeps things in it: then it is his by now
            if (level.getBlockEntity(pos) instanceof Container cont && !cont.isEmpty()) continue;
            return new ActiveCamp("", level, base, found, 0);
        }
        return null;
    }

    private void restoreCamp(ActiveCamp camp) {
        // Restore in reverse order (top blocks first so lanterns/banners/torches don't pop as items!)
        for (int i = camp.blocks.size() - 1; i >= 0; i--) {
            SavedBlock sb = camp.blocks.get(i);
            try {
                BlockState cur = camp.level.getBlockState(sb.pos);
                if (cur.is(sb.placedBlock)) {
                    camp.level.setBlockAndUpdate(sb.pos, sb.original);
                }
            } catch (Exception ignored) {
            }
        }
        try {
            camp.level.sendParticles(
                    ParticleTypes.CLOUD,
                    camp.origin.getX() + 0.5, camp.origin.getY() + 1.0, camp.origin.getZ() + 0.5,
                    12, 1.0, 0.6, 1.0, 0.02
            );
        } catch (Exception ignored) {
        }
    }

    private static void buildBanditCamp(ServerLevel level, BlockPos base, List<SavedBlock> placed) {
        // Cozy outlaw campfire + oak log seat + fence post + lantern + hay bale
        tryPlace(level, base, Blocks.CAMPFIRE.defaultBlockState(), placed);
        tryPlace(level, base.offset(1, 0, 1), Blocks.OAK_LOG.defaultBlockState(), placed);
        tryPlace(level, base.offset(-1, 0, 1), Blocks.HAY_BLOCK.defaultBlockState(), placed);
        if (tryPlace(level, base.offset(-1, 0, -1), Blocks.OAK_FENCE.defaultBlockState(), placed)) {
            if (tryPlace(level, base.offset(-1, 1, -1), Blocks.OAK_FENCE.defaultBlockState(), placed)) {
                tryPlace(level, base.offset(-1, 2, -1), Blocks.LANTERN.defaultBlockState(), placed);
            }
        }
    }

    private static void buildMerchantStall(ServerLevel level, BlockPos base, List<SavedBlock> placed) {
        // Medieval wooden trading stall: 2 posts + striped canopy + counter barrel + lantern
        tryPlace(level, base.offset(0, 0, -1), Blocks.BARREL.defaultBlockState(), placed);
        tryPlace(level, base.offset(1, 0, -1), Blocks.CRAFTING_TABLE.defaultBlockState(), placed);
        boolean leftPost = tryPlace(level, base.offset(-1, 0, -1), Blocks.OAK_FENCE.defaultBlockState(), placed)
                && tryPlace(level, base.offset(-1, 1, -1), Blocks.OAK_FENCE.defaultBlockState(), placed);
        boolean rightPost = tryPlace(level, base.offset(2, 0, -1), Blocks.OAK_FENCE.defaultBlockState(), placed)
                && tryPlace(level, base.offset(2, 1, -1), Blocks.OAK_FENCE.defaultBlockState(), placed);
        if (leftPost && rightPost) {
            tryPlace(level, base.offset(-1, 2, -1), Blocks.SPRUCE_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(0, 2, -1), Blocks.OAK_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(1, 2, -1), Blocks.SPRUCE_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(2, 2, -1), Blocks.OAK_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(-1, 2, 0), Blocks.OAK_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(0, 2, 0), Blocks.SPRUCE_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(1, 2, 0), Blocks.OAK_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(2, 2, 0), Blocks.SPRUCE_PLANKS.defaultBlockState(), placed);
            tryPlace(level, base.offset(0, 3, -1), Blocks.LANTERN.defaultBlockState(), placed);
        }
    }

    private static void buildHeraldShrine(ServerLevel level, BlockPos base, List<SavedBlock> placed) {
        // Radiant Trial Herald pedestal (chiseled quartz + decorative yellow terracotta + soul lantern)
        if (tryPlace(level, base, Blocks.CHISELED_QUARTZ_BLOCK.defaultBlockState(), placed)) {
            if (tryPlace(level, base.above(), Blocks.CHISELED_SANDSTONE.defaultBlockState(), placed)) {
                tryPlace(level, base.above(2), Blocks.SOUL_LANTERN.defaultBlockState(), placed);
            }
        }
        tryPlace(level, base.offset(1, 0, 1), Blocks.QUARTZ_PILLAR.defaultBlockState(), placed);
        tryPlace(level, base.offset(-1, 0, -1), Blocks.QUARTZ_PILLAR.defaultBlockState(), placed);
    }

    private static boolean tryPlace(ServerLevel level, BlockPos pos, BlockState state, List<SavedBlock> placed) {
        if (level == null) return placed.add(new SavedBlock(pos, Blocks.AIR.defaultBlockState(), state.getBlock()));
        BlockState existing = level.getBlockState(pos);
        if (!existing.isAir() && !existing.is(Blocks.SHORT_GRASS) && !existing.is(Blocks.TALL_GRASS) && !existing.is(Blocks.SNOW)) {
            return false;
        }
        // Only place ground-level blocks if supported beneath
        if (placed.isEmpty() && level.getBlockState(pos.below()).getCollisionShape(level, pos.below()).isEmpty()) {
            return false;
        }
        if (level.setBlockAndUpdate(pos, state)) {
            placed.add(new SavedBlock(pos, existing, state.getBlock()));
            return true;
        }
        return false;
    }

    private static BlockPos findGround(ServerLevel level, BlockPos start) {
        for (int dy = 2; dy >= -3; dy--) {
            BlockPos cand = start.offset(0, dy, 0);
            if (HumanPathfinder.isWalkableStand(level, cand)
                    && !level.getBlockState(cand).is(Blocks.WATER)
                    && !isPlayerBuiltBlock(level.getBlockState(cand.below()).getBlock())) {
                return cand;
            }
        }
        return null;
    }

    private static boolean hasPlayerBuiltBlocksNearby(ServerLevel level, BlockPos center, int radius) {
        for (int dx = -radius; dx <= radius; dx += 2) {
            for (int dz = -radius; dz <= radius; dz += 2) {
                for (int dy = -3; dy <= 5; dy += 2) {
                    Block b = level.getBlockState(center.offset(dx, dy, dz)).getBlock();
                    if (isPlayerBuiltBlock(b)) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    public static boolean isPlayerBuiltBlock(Block b) {
        if (b == Blocks.AIR || b == Blocks.CAVE_AIR || b == Blocks.GRASS_BLOCK || b == Blocks.DIRT
                || b == Blocks.STONE || b == Blocks.DEEPSLATE || b == Blocks.SAND || b == Blocks.GRAVEL
                || b == Blocks.WATER || b == Blocks.LAVA || b == Blocks.NETHERRACK || b == Blocks.END_STONE
                || b == Blocks.SHORT_GRASS || b == Blocks.GRANITE || b == Blocks.DIORITE || b == Blocks.ANDESITE
                || b == Blocks.TUFF || b == Blocks.CALCITE || b == Blocks.BASALT || b == Blocks.BLACKSTONE) {
            return false;
        }
        net.minecraft.world.level.block.state.BlockState def = b.defaultBlockState();
        if (def.is(BlockTags.PLANKS) || def.is(BlockTags.WOOL)
                || def.is(BlockTags.TERRACOTTA) || def.is(BlockTags.DOORS) || def.is(BlockTags.TRAPDOORS)
                || def.is(BlockTags.FENCES) || def.is(BlockTags.FENCE_GATES) || def.is(BlockTags.SLABS)
                || def.is(BlockTags.STAIRS) || def.is(BlockTags.WALLS) || def.is(BlockTags.BEDS)
                || def.is(BlockTags.SHULKER_BOXES)) {
            return true;
        }
        return b instanceof ChestBlock
                || b instanceof BedBlock
                || b instanceof DoorBlock
                || b instanceof TrapDoorBlock
                || b instanceof FenceBlock
                || b instanceof FenceGateBlock
                || b instanceof SlabBlock
                || b instanceof StairBlock
                || b instanceof WallBlock
                || b == Blocks.CRAFTING_TABLE
                || b == Blocks.FURNACE
                || b == Blocks.BLAST_FURNACE
                || b == Blocks.SMOKER
                || b == Blocks.BARREL
                || b == Blocks.ANVIL
                || b == Blocks.CHIPPED_ANVIL
                || b == Blocks.DAMAGED_ANVIL
                || b == Blocks.ENCHANTING_TABLE
                || b == Blocks.BOOKSHELF
                || b == Blocks.BEACON
                || b == Blocks.BELL
                || b == Blocks.SPAWNER
                || b == Blocks.TRIAL_SPAWNER
                || b == Blocks.TORCH
                || b == Blocks.WALL_TORCH
                || b == Blocks.LANTERN
                || b == Blocks.SOUL_LANTERN
                || b == Blocks.IRON_BARS
                || b == Blocks.GLASS
                || b == Blocks.GLASS_PANE
                || b == Blocks.COBBLESTONE
                || b == Blocks.MOSSY_COBBLESTONE
                || b == Blocks.STONE_BRICKS
                || b == Blocks.MOSSY_STONE_BRICKS
                || b == Blocks.CRACKED_STONE_BRICKS
                || b == Blocks.CHISELED_STONE_BRICKS
                || b == Blocks.DEEPSLATE_BRICKS
                || b == Blocks.DEEPSLATE_TILES
                || b == Blocks.POLISHED_DEEPSLATE
                || b == Blocks.BRICKS
                || b == Blocks.QUARTZ_BLOCK
                || b == Blocks.SMOOTH_STONE
                || b == Blocks.OBSIDIAN;
    }
}
