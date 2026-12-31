package dev.nguyenngocminh.mc1.humanai;

import carpet.helpers.EntityPlayerActionPack;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.FluidTags;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.item.component.SwingAnimation;
import net.minecraft.world.item.enchantment.EnchantmentHelper;
import net.minecraft.world.item.enchantment.Enchantments;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.LeavesBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;

/**
 * Shared 20 TPS swimming, air-supply escape BFS, natural-block digging, and dry-shore
 * helper used by ALL managed NPCs (PvP roaming, friendly patrol, companions, merchants, Bram).
 */
public final class NpcWaterHelper {

    public static final class WaterTracker {
        public boolean swimUpActive = false;
        public boolean recoveringAir = false;
        public BlockPos digTargetPos = null;
        public int digProgressTicks = 0;
        public int digTotalTicks = 0;
        public int lastDigStage = -1;
        public BlockPos shoreGoal = null;
        public int shoreRefreshTicks = 0;
        public final HpSwimPolicy.ShoreProgress shoreProgress = new HpSwimPolicy.ShoreProgress();
        private int airSpotRetryTicks = 0;
        private int swimUpHeldCalls = 0;

        public void clearDig(ServerPlayer bot) {
            if (digTargetPos != null && bot != null) {
                bot.level().destroyBlockProgress(bot.getId(), digTargetPos, -1);
            }
            digTargetPos = null;
            digProgressTicks = 0;
            digTotalTicks = 0;
            lastDigStage = -1;
        }
    }

    public record AirEscapeResult(
            boolean foundAir,
            BlockPos airCell,
            BlockPos firstStep,
            boolean upwardBlocked,
            BlockPos digBlock
    ) {
    }

    /** Wait after a shore / air-spot search before scanning the area again. */
    public static final int SEARCH_RETRY_TICKS = 20;

    private static final int[][] CARDINAL_6 = {
            {0, 1, 0}, {1, 0, 0}, {-1, 0, 0}, {0, 0, 1}, {0, 0, -1}, {0, -1, 0}
    };

    private static final int[][] HORIZ_4 = {
            {1, 0}, {-1, 0}, {0, 1}, {0, -1}
    };

    private NpcWaterHelper() {
    }

    public static boolean hasWaterBreathing(ServerPlayer bot) {
        return bot != null && bot.hasEffect(MobEffects.WATER_BREATHING);
    }

    public static float getAirRatio(ServerPlayer bot) {
        if (bot == null) return 1.0f;
        int maxAir = Math.max(1, bot.getMaxAirSupply());
        return Math.max(0.0f, Math.min(1.0f, (float) bot.getAirSupply() / (float) maxAir));
    }

    /**
     * Carpet 26.4.1 verified: Action.once() has limit==1 (only jumps when onGround(), fails in water).
     * Action.continuous() has limit==-1 (calls setJumping(true) every tick, floating NPC upward smoothly).
     */
    public static void setSwimUp(ServerPlayer bot, EntityPlayerActionPack pack, WaterTracker tracker, boolean enable) {
        if (bot == null || pack == null || tracker == null) {
            return;
        }
        boolean desired = enable && (bot.isInWater() || bot.isInLava());
        // Press again once a second: other code may have called stopAll() or released the key since.
        if (desired == tracker.swimUpActive && !(desired && ++tracker.swimUpHeldCalls >= 20)) {
            return;
        }
        tracker.swimUpActive = desired;
        tracker.swimUpHeldCalls = 0;
        if (desired) {
            pack.start(EntityPlayerActionPack.ActionType.JUMP, EntityPlayerActionPack.Action.continuous());
        } else {
            pack.start(EntityPlayerActionPack.ActionType.JUMP, null);
            bot.setJumping(false);
        }
    }

    public static boolean isNaturalDiggableBlock(Block b) {
        if (b == null || b == Blocks.AIR || b == Blocks.WATER || b == Blocks.LAVA || b == Blocks.BEDROCK) {
            return false;
        }
        if (NpcCampManager.isPlayerBuiltBlock(b)) {
            return false;
        }
        if (b instanceof LeavesBlock) {
            return true;
        }
        return b == Blocks.DIRT
                || b == Blocks.COARSE_DIRT
                || b == Blocks.ROOTED_DIRT
                || b == Blocks.PODZOL
                || b == Blocks.MYCELIUM
                || b == Blocks.GRASS_BLOCK
                || b == Blocks.STONE
                || b == Blocks.DEEPSLATE
                || b == Blocks.SAND
                || b == Blocks.RED_SAND
                || b == Blocks.GRAVEL
                || b == Blocks.POWDER_SNOW
                || b == Blocks.SNOW
                || b == Blocks.SNOW_BLOCK
                || b == Blocks.COBWEB
                || b == Blocks.NETHERRACK
                || b == Blocks.END_STONE
                || b == Blocks.SOUL_SAND
                || b == Blocks.SOUL_SOIL
                || b == Blocks.BASALT
                || b == Blocks.BLACKSTONE
                // HP.1.4 expanded natural block list:
                || b == Blocks.ICE
                || b == Blocks.PACKED_ICE
                || b == Blocks.BLUE_ICE
                || b == Blocks.FROSTED_ICE
                || b == Blocks.CLAY
                || b == Blocks.ANDESITE
                || b == Blocks.DIORITE
                || b == Blocks.GRANITE
                || b == Blocks.TUFF
                || b == Blocks.CALCITE
                || b == Blocks.DRIPSTONE_BLOCK
                || b == Blocks.POINTED_DRIPSTONE
                || b == Blocks.SANDSTONE
                || b == Blocks.RED_SANDSTONE
                || b == Blocks.MUD
                || b == Blocks.PACKED_MUD
                || b == Blocks.MUDDY_MANGROVE_ROOTS;
    }

    public static boolean isBreathableCell(ServerLevel level, BlockPos pos) {
        BlockState bs = level.getBlockState(pos);
        if (bs.getFluidState().is(FluidTags.WATER) || bs.getFluidState().is(FluidTags.LAVA)) {
            return false;
        }
        if (HumanPathfinder.isDangerousBlock(bs)) {
            return false;
        }
        return bs.getCollisionShape(level, pos).isEmpty() || HumanPathfinder.isOpenableDoorOrGate(bs);
    }

    public static int waterDepthAbove(ServerLevel level, BlockPos headPos, int maxCheck) {
        int depth = 0;
        for (int dy = 1; dy <= maxCheck; dy++) {
            BlockState bs = level.getBlockState(headPos.above(dy));
            if (bs.getFluidState().is(FluidTags.WATER)) {
                depth++;
            } else {
                break;
            }
        }
        return depth;
    }

    public static boolean isTargetDeepUnderwater(ServerLevel level, ServerPlayer target) {
        if (level == null || target == null) {
            return false;
        }
        if (!target.isEyeInFluid(FluidTags.WATER)) {
            return false;
        }
        BlockPos head = BlockPos.containing(target.getX(), target.getEyeY(), target.getZ());
        return waterDepthAbove(level, head, 4) >= 2;
    }

    /**
     * Bounded BFS (max 400 cells, max radius 16) from NPC head position to locate the nearest
     * breathable air pocket AND detect whether upward swimming is blocked by ice/stone ceiling.
     */
    public static AirEscapeResult findAirEscape(
            ServerLevel level,
            BlockPos headPos,
            HumanAiManager manager,
            int maxCells,
            int maxRadius
    ) {
        boolean blockedUp = !level.getBlockState(headPos.above()).getCollisionShape(level, headPos.above()).isEmpty();
        BlockPos start = headPos.immutable();

        if (isBreathableCell(level, start)) {
            return new AirEscapeResult(true, start, start, blockedUp, null);
        }

        // Fast BFS through passable water/air cells to find nearest breathable cell
        ArrayDeque<BlockPos> queue = new ArrayDeque<>();
        java.util.Map<BlockPos, BlockPos> parent = new java.util.HashMap<>();
        queue.add(start);
        parent.put(start, null);
        int visited = 0;
        BlockPos found = null;

        while (!queue.isEmpty() && visited < maxCells) {
            BlockPos cur = queue.poll();
            visited++;
            if (!cur.equals(start) && isBreathableCell(level, cur)) {
                found = cur;
                break;
            }
            for (int[] d : CARDINAL_6) {
                BlockPos nxt = cur.offset(d[0], d[1], d[2]);
                if (Math.abs(nxt.getX() - start.getX()) > maxRadius
                        || Math.abs(nxt.getY() - start.getY()) > maxRadius
                        || Math.abs(nxt.getZ() - start.getZ()) > maxRadius) {
                    continue;
                }
                if (parent.containsKey(nxt)) {
                    continue;
                }
                BlockState nbs = level.getBlockState(nxt);
                if (nbs.getFluidState().is(FluidTags.LAVA) || HumanPathfinder.isDangerousBlock(nbs)) {
                    continue;
                }
                boolean passable = nbs.getCollisionShape(level, nxt).isEmpty()
                        || HumanPathfinder.isOpenableDoorOrGate(nbs);
                if (!passable) {
                    continue;
                }
                parent.put(nxt, cur);
                queue.add(nxt);
            }
        }

        if (found != null) {
            BlockPos step = found;
            BlockPos p = parent.get(step);
            while (p != null && !p.equals(start)) {
                step = p;
                p = parent.get(step);
            }
            return new AirEscapeResult(true, found, step, blockedUp, null);
        }

        // No open water path to air within 400 cells: pick best natural diggable block upward or laterally
        BlockPos dig = findNaturalDigBlockTowardAir(level, start, manager);
        return new AirEscapeResult(false, null, null, true, dig);
    }

    public static BlockPos findNaturalDigBlockTowardAir(ServerLevel level, BlockPos headPos, HumanAiManager manager) {
        if (manager != null && manager.isNearSanctuaryBell(level, headPos, 24)) {
            return null; // D6: NEVER break blocks inside a Sanctuary Bell zone!
        }
        // Check directly above head first (thickness 1..3), then immediate ceiling neighbors
        for (int dy = 1; dy <= 3; dy++) {
            BlockPos cand = headPos.above(dy);
            BlockState bs = level.getBlockState(cand);
            if (!bs.getCollisionShape(level, cand).isEmpty()) {
                if (canSafelyDigNatural(level, cand, bs, manager)) {
                    return cand;
                }
                break;
            }
        }
        // Check horizontal neighbors at head + 1 and head level (e.g. cave wall next to air)
        for (int dy : new int[]{1, 0}) {
            for (int[] d : HORIZ_4) {
                BlockPos cand = headPos.offset(d[0], dy, d[1]);
                BlockState bs = level.getBlockState(cand);
                if (!bs.getCollisionShape(level, cand).isEmpty() && canSafelyDigNatural(level, cand, bs, manager)) {
                    return cand;
                }
            }
        }
        return null;
    }

    public static boolean canSafelyDigNatural(ServerLevel level, BlockPos pos, BlockState bs, HumanAiManager manager) {
        if (bs.isAir() || bs.hasBlockEntity()) {
            return false;
        }
        if (TrialArena.holds(level, pos) || manager != null && manager.isNearSanctuaryBell(level, pos, 24)) {
            return false;
        }
        float speed = bs.getDestroySpeed(level, pos);
        if (speed < 0.0f || speed >= 50.0f) {
            return false;
        }
        return isNaturalDiggableBlock(bs.getBlock()) && EditGuard.mayEdit(level, pos, null);
    }

    public static boolean canSafelyDigCombatBlock(
            ServerLevel level,
            BlockPos pos,
            BlockState bs,
            HumanAiManager manager,
            Set<BlockPos> combatPlacedBlocks
    ) {
        if (bs.isAir() || bs.hasBlockEntity()) {
            return false;
        }
        if (TrialArena.holds(level, pos) || manager != null && manager.isNearSanctuaryBell(level, pos, 24)) {
            return false; // D6: NEVER break blocks inside Sanctuary Bell zone!
        }
        float speed = bs.getDestroySpeed(level, pos);
        if (speed < 0.0f || speed >= 50.0f) {
            return false;
        }
        return (isNaturalDiggableBlock(bs.getBlock()) || (combatPlacedBlocks != null && combatPlacedBlocks.contains(pos)))
                && EditGuard.mayEdit(level, pos, null);
    }

    private static boolean hasAquaAffinity(ServerPlayer bot) {
        try {
            var helmet = bot.getInventory().getItem(39);
            if (helmet.isEmpty()) return false;
            var reg = bot.level().registryAccess().lookupOrThrow(net.minecraft.core.registries.Registries.ENCHANTMENT);
            var aa = reg.get(Enchantments.AQUA_AFFINITY);
            return aa.isPresent() && EnchantmentHelper.getItemEnchantmentLevel(aa.get(), helmet) > 0;
        } catch (Exception ignored) {
            return false;
        }
    }

    /**
     * Advances progressive block breaking at authentic player speed (including ~5x underwater penalty
     * without Aqua Affinity). Returns true on the tick the block breaks.
     */
    public static boolean tickProgressiveDig(
            ServerPlayer bot,
            ServerLevel level,
            BlockPos targetPos,
            WaterTracker tracker,
            HumanAiManager manager,
            Set<BlockPos> combatPlacedBlocks
    ) {
        if (targetPos == null || bot == null || level == null || tracker == null) {
            if (tracker != null) tracker.clearDig(bot);
            return false;
        }
        BlockState bs = level.getBlockState(targetPos);
        boolean allowed = (combatPlacedBlocks != null)
                ? canSafelyDigCombatBlock(level, targetPos, bs, manager, combatPlacedBlocks)
                : canSafelyDigNatural(level, targetPos, bs, manager);
        if (!allowed) {
            tracker.clearDig(bot);
            return false;
        }

        if (!targetPos.equals(tracker.digTargetPos)) {
            tracker.clearDig(bot);
            tracker.digTargetPos = targetPos.immutable();
            boolean inWaterEye = bot.isEyeInFluid(FluidTags.WATER);
            int total = bs.is(Blocks.COBWEB)
                    ? HpSwimPolicy.COBWEB_CUT_TICKS
                    : HpSwimPolicy.computeDigTicks(bs.getDestroySpeed(level, targetPos), inWaterEye, hasAquaAffinity(bot));
            if (total <= 0) {
                tracker.clearDig(bot);
                return false;
            }
            tracker.digTotalTicks = total;
            tracker.digProgressTicks = 0;
        }

        tracker.digProgressTicks++;
        if (tracker.digProgressTicks % 5 == 1) {
            bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        }
        int stage = Math.min(9, (tracker.digProgressTicks * 10) / Math.max(1, tracker.digTotalTicks));
        if (stage != tracker.lastDigStage) {
            tracker.lastDigStage = stage;
            level.destroyBlockProgress(bot.getId(), targetPos, stage);
        }

        if (tracker.digProgressTicks >= tracker.digTotalTicks) {
            boolean broke = level.destroyBlock(targetPos, true, bot);
            tracker.clearDig(bot);
            return broke;
        }
        return false;
    }

    /** Finds nearest breathable air stand spot (water surface or dry ground) for <=10% air emergency blink. */
    public static Vec3 findEmergencyAirSpot(ServerLevel level, BlockPos origin, int maxRadius) {
        // 1. Prefer dry walkable land nearby first
        Vec3 dry = findNearestDryShore(level, origin, maxRadius);
        if (dry != null) {
            return dry;
        }
        // 2. Otherwise search outward for water surface where head is in open air
        for (int r = 0; r <= maxRadius; r++) {
            for (int dx = -r; dx <= r; dx++) {
                for (int dz = -r; dz <= r; dz++) {
                    if (r > 0 && Math.abs(dx) != r && Math.abs(dz) != r) continue;
                    int x = origin.getX() + dx;
                    int z = origin.getZ() + dz;
                    for (int y = origin.getY(); y <= origin.getY() + maxRadius; y++) {
                        BlockPos bp = new BlockPos(x, y, z);
                        if (isBreathableCell(level, bp) && isBreathableCell(level, bp.above())
                                && !HumanPathfinder.isDangerousBlock(level.getBlockState(bp.below()))) {
                            BlockState below = level.getBlockState(bp.below());
                            if (below.getFluidState().is(FluidTags.WATER)
                                    || HumanPathfinder.isSolidSafeFloor(level, bp.below())) {
                                return new Vec3(bp.getX() + 0.5, bp.getY() + 0.05, bp.getZ() + 0.5);
                            }
                        }
                    }
                }
            }
        }
        return null;
    }

    /** Same search, but after finding nothing it waits SEARCH_RETRY_TICKS instead of rescanning every tick. */
    public static Vec3 findEmergencyAirSpot(ServerLevel level, BlockPos origin, int maxRadius, WaterTracker tracker) {
        if (tracker.airSpotRetryTicks > 0) {
            tracker.airSpotRetryTicks--;
            return null;
        }
        Vec3 spot = findEmergencyAirSpot(level, origin, maxRadius);
        if (spot == null) {
            tracker.airSpotRetryTicks = SEARCH_RETRY_TICKS;
        }
        return spot;
    }

    /** Finds nearest dry walkable ground tile around origin (used by non-combat water guard). */
    public static Vec3 findNearestDryShore(ServerLevel level, BlockPos origin, int maxRadius) {
        // Radial shell search prioritizing closest horizontal distance and reasonable elevation
        Vec3 best = null;
        double bestDistSq = Double.MAX_VALUE;
        for (int r = 1; r <= maxRadius; r++) {
            for (int dx = -r; dx <= r; dx++) {
                for (int dz = -r; dz <= r; dz++) {
                    if (Math.abs(dx) != r && Math.abs(dz) != r) continue;
                    for (int dy = -2; dy <= Math.min(14, maxRadius); dy++) {
                        BlockPos cand = origin.offset(dx, dy, dz);
                        if (HumanPathfinder.isDryWalkableStand(level, cand)) {
                            double dSq = cand.distSqr(origin);
                            if (dSq < bestDistSq) {
                                bestDistSq = dSq;
                                best = new Vec3(cand.getX() + 0.5, cand.getY() + 0.05, cand.getZ() + 0.5);
                            }
                            break;
                        }
                    }
                }
            }
            if (best != null && r >= 2) {
                return best;
            }
        }
        return best;
    }

    /** Simple check for whether a cell is submerged in water (head/eye underwater). */
    public static boolean isSubmergedHead(ServerLevel level, BlockPos feet) {
        return level.getBlockState(feet.above()).getFluidState().is(FluidTags.WATER);
    }

    /** Reusable helper for clearing water-recovery state when a bot leaves water. */
    public static Set<BlockPos> emptyCombatBlocks() {
        return new HashSet<>();
    }
}
