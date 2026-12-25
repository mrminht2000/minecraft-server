package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.DoorBlock;
import net.minecraft.world.level.block.FenceGateBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.PriorityQueue;
import java.util.Set;

/**
 * Lightweight 3D Grid A* Pathfinder + Capability-Based Unstuck Engine (Climb/Pillar vs Arcane Blink vs Shadowstep).
 * Shared by ALL NPCs (Merchants, Friendly Roaming, Companions, Bandits & Bosses) at 20 TPS.
 */
public final class HumanPathfinder {

    public enum UnstuckAbility {
        CLIMB_PILLAR,
        ARCANE_BLINK,
        SHADOW_STEP
    }

    private static final Set<String> ARCANE_NPCS = Set.of(
            "lyra", "vesper", "aldric", "eldrin", "xylar", "morrigan", "vexia", "acolyte"
    );

    private static final Set<String> SHADOW_NPCS = Set.of(
            "kaelen", "duskshot", "ignis", "malrec", "valkyr", "garrett"
    );

    private static final int[][] DIRS_8 = {
            {1, 0}, {-1, 0}, {0, 1}, {0, -1},
            {1, 1}, {1, -1}, {-1, 1}, {-1, -1}
    };

    private static final class Node {
        final BlockPos pos;
        final Node parent;
        final double g;
        final double f;
        final int submergedSteps;

        Node(BlockPos pos, Node parent, double g, double f, int submergedSteps) {
            this.pos = pos;
            this.parent = parent;
            this.g = g;
            this.f = f;
            this.submergedSteps = submergedSteps;
        }
    }

    private HumanPathfinder() {
    }

    public static UnstuckAbility resolveAbility(String botName, CombatStyle style) {
        String lower = (botName == null) ? "" : botName.toLowerCase(Locale.ROOT);
        if (ARCANE_NPCS.contains(lower)) {
            return UnstuckAbility.ARCANE_BLINK;
        }
        if (SHADOW_NPCS.contains(lower)) {
            return UnstuckAbility.SHADOW_STEP;
        }
        if (style != null) {
            if (style == CombatStyle.CLERIC || style == CombatStyle.HEXBLADE) {
                return UnstuckAbility.ARCANE_BLINK;
            }
            if (style == CombatStyle.VOIDWALKER || style == CombatStyle.ROGUE) {
                return UnstuckAbility.SHADOW_STEP;
            }
        }
        return UnstuckAbility.CLIMB_PILLAR;
    }

    public static boolean isDangerousBlock(BlockState state) {
        Block b = state.getBlock();
        return b == Blocks.LAVA
                || b == Blocks.FIRE
                || b == Blocks.SOUL_FIRE
                || b == Blocks.MAGMA_BLOCK
                || b == Blocks.CACTUS
                || b == Blocks.CAMPFIRE
                || b == Blocks.SOUL_CAMPFIRE
                || b == Blocks.SWEET_BERRY_BUSH
                || b == Blocks.LAVA_CAULDRON
                || b == Blocks.WITHER_ROSE;
    }

    public static boolean isOpenableDoorOrGate(BlockState bs) {
        Block b = bs.getBlock();
        if (b instanceof DoorBlock && b != Blocks.IRON_DOOR) {
            return true;
        }
        return b instanceof FenceGateBlock;
    }

    public static boolean isPassableCell(ServerLevel level, BlockPos pos) {
        BlockState bs = level.getBlockState(pos);
        if (isDangerousBlock(bs)) {
            return false;
        }
        if (bs.getCollisionShape(level, pos).isEmpty()) {
            return true;
        }
        return isOpenableDoorOrGate(bs);
    }

    public static boolean isSolidSafeFloor(ServerLevel level, BlockPos pos) {
        BlockState bs = level.getBlockState(pos);
        if (isDangerousBlock(bs)) {
            return false;
        }
        return !bs.getCollisionShape(level, pos).isEmpty();
    }

    public static boolean isWalkableStand(ServerLevel level, BlockPos feet) {
        if (!isPassableCell(level, feet) || !isPassableCell(level, feet.above())) {
            return false;
        }
        BlockState feetState = level.getBlockState(feet);
        if (feetState.getFluidState().is(net.minecraft.tags.FluidTags.WATER)) {
            return !isDangerousBlock(level.getBlockState(feet.below()));
        }
        return isSolidSafeFloor(level, feet.below());
    }

    public static boolean isDryWalkableStand(ServerLevel level, BlockPos feet) {
        if (!isPassableCell(level, feet) || !isPassableCell(level, feet.above())) {
            return false;
        }
        BlockState feetState = level.getBlockState(feet);
        BlockState headState = level.getBlockState(feet.above());
        BlockState belowState = level.getBlockState(feet.below());
        if (feetState.getFluidState().is(net.minecraft.tags.FluidTags.WATER)
                || headState.getFluidState().is(net.minecraft.tags.FluidTags.WATER)
                || belowState.getFluidState().is(net.minecraft.tags.FluidTags.WATER)) {
            return false;
        }
        return isSolidSafeFloor(level, feet.below());
    }

    /** Opens closed wooden doors / fence gates directly ahead of the NPC. */
    public static boolean tryOpenDoorOrGate(ServerLevel level, ServerPlayer bot, float yawDeg) {
        double rad = Math.toRadians(yawDeg);
        double fx = -Math.sin(rad);
        double fz = Math.cos(rad);
        boolean opened = false;
        for (double dist : new double[]{0.9, 1.4}) {
            for (double dy : new double[]{0.2, 1.1}) {
                BlockPos ahead = BlockPos.containing(bot.getX() + fx * dist, bot.getY() + dy, bot.getZ() + fz * dist);
                BlockState bs = level.getBlockState(ahead);
                if (bs.getBlock() instanceof DoorBlock && bs.getBlock() != Blocks.IRON_DOOR
                        && bs.hasProperty(DoorBlock.OPEN) && !bs.getValue(DoorBlock.OPEN)) {
                    level.setBlock(ahead, bs.setValue(DoorBlock.OPEN, true), 10);
                    opened = true;
                } else if (bs.getBlock() instanceof FenceGateBlock
                        && bs.hasProperty(FenceGateBlock.OPEN) && !bs.getValue(FenceGateBlock.OPEN)) {
                    level.setBlock(ahead, bs.setValue(FenceGateBlock.OPEN, true), 10);
                    opened = true;
                }
            }
        }
        return opened;
    }

    /**
     * Bounded 3D Grid A* search around walls, trees, fences, houses, rivers & cliffs.
     * If exact goal is unreachable (e.g. target on a high wall), returns path to closest reachable tile.
     */
    public static List<BlockPos> findPath(ServerLevel level, BlockPos rawStart, BlockPos rawGoal, int maxNodes) {
        return findPath(level, rawStart, rawGoal, maxNodes, false);
    }

    public static List<BlockPos> findPath(
            ServerLevel level,
            BlockPos rawStart,
            BlockPos rawGoal,
            int maxNodes,
            boolean hasWaterBreathing
    ) {
        BlockPos start = snapToWalkable(level, rawStart, 2);
        BlockPos goal = snapToWalkable(level, rawGoal, 3);
        if (start == null || goal == null) {
            return List.of();
        }
        if (start.distManhattan(goal) <= 1) {
            return List.of(goal);
        }

        PriorityQueue<Node> open = new PriorityQueue<>(Comparator.comparingDouble(n -> n.f));
        Map<Long, Double> bestG = new HashMap<>(maxNodes);

        double startH = heuristic(start, goal);
        int startSub = NpcWaterHelper.isSubmergedHead(level, start) ? 1 : 0;
        Node startNode = new Node(start, null, 0.0, startH, startSub);
        open.add(startNode);
        bestG.put(start.asLong(), 0.0);

        Node closestNode = startNode;
        double closestH = startH;
        int expanded = 0;

        while (!open.isEmpty() && expanded < maxNodes) {
            Node cur = open.poll();
            long curKey = cur.pos.asLong();
            Double recorded = bestG.get(curKey);
            if (recorded != null && cur.g > recorded + 1e-4) {
                continue;
            }
            expanded++;

            double curH = heuristic(cur.pos, goal);
            if (curH < closestH) {
                closestH = curH;
                closestNode = cur;
            }
            if (cur.pos.distSqr(goal) <= 2.25) {
                return reconstructPath(cur);
            }

            // HP.1: allow straight swim-up step when inside water!
            boolean curInWater = level.getBlockState(cur.pos).getFluidState().is(net.minecraft.tags.FluidTags.WATER);
            if (curInWater) {
                BlockPos swimUp = cur.pos.above();
                if (isWalkableStand(level, swimUp)) {
                    boolean nFeetW = level.getBlockState(swimUp).getFluidState().is(net.minecraft.tags.FluidTags.WATER);
                    boolean nHeadW = level.getBlockState(swimUp.above()).getFluidState().is(net.minecraft.tags.FluidTags.WATER);
                    int nextSub = nHeadW ? (cur.submergedSteps + 1) : 0;
                    if (!HpSwimPolicy.isSubmergedTooLong(nextSub, hasWaterBreathing)) {
                        double depth = nHeadW ? NpcWaterHelper.waterDepthAbove(level, swimUp.above(), 6) : 0;
                        double ng = cur.g + 1.0 + HpSwimPolicy.computeWaterStepCost(nFeetW, nHeadW, (int) depth, hasWaterBreathing) * 0.25;
                        long nKey = swimUp.asLong();
                        Double prevG = bestG.get(nKey);
                        if (prevG == null || ng + 1e-4 < prevG) {
                            bestG.put(nKey, ng);
                            open.add(new Node(swimUp, cur, ng, ng + heuristic(swimUp, goal) * 1.15, nextSub));
                        }
                    }
                }
            }

            for (int[] d : DIRS_8) {
                int dx = d[0];
                int dz = d[1];
                boolean diag = (dx != 0 && dz != 0);

                // Prevent corner-cutting through solid diagonal walls/fences!
                if (diag) {
                    BlockPos sideA = cur.pos.offset(dx, 0, 0);
                    BlockPos sideB = cur.pos.offset(0, 0, dz);
                    if (!isPassableCell(level, sideA) || !isPassableCell(level, sideA.above())
                            || !isPassableCell(level, sideB) || !isPassableCell(level, sideB.above())) {
                        continue;
                    }
                }

                BlockPos next = findStepCandidate(level, cur.pos, dx, dz, diag);
                if (next == null) {
                    continue;
                }

                double stepCost = diag ? 1.414 : 1.0;
                int dy = next.getY() - cur.pos.getY();
                if (dy > 0) {
                    stepCost += 0.45; // 1-block jump-up
                } else if (dy < 0) {
                    stepCost += 0.20 * (-dy); // safe 1-3 block drop
                }
                BlockState nextFeet = level.getBlockState(next);
                boolean feetWater = nextFeet.getFluidState().is(net.minecraft.tags.FluidTags.WATER);
                boolean headWater = level.getBlockState(next.above()).getFluidState().is(net.minecraft.tags.FluidTags.WATER);
                int nextSub = headWater ? (cur.submergedSteps + 1) : 0;
                if (HpSwimPolicy.isSubmergedTooLong(nextSub, hasWaterBreathing)) {
                    continue; // HP.1.5: never plan a route staying submerged > ~8s without Water Breathing
                }
                if (feetWater || headWater) {
                    int depth = headWater
                            ? NpcWaterHelper.waterDepthAbove(level, next.above(), 6)
                            : (level.getBlockState(next.below()).getFluidState().is(net.minecraft.tags.FluidTags.WATER) ? 1 : 0);
                    stepCost += HpSwimPolicy.computeWaterStepCost(feetWater, headWater, depth, hasWaterBreathing);
                } else if (isOpenableDoorOrGate(nextFeet)) {
                    stepCost += 0.35;
                }

                double ng = cur.g + stepCost;
                long nKey = next.asLong();
                Double prevG = bestG.get(nKey);
                if (prevG == null || ng + 1e-4 < prevG) {
                    bestG.put(nKey, ng);
                    double nf = ng + heuristic(next, goal) * 1.15;
                    open.add(new Node(next, cur, ng, nf, nextSub));
                }
            }
        }

        if (closestNode != startNode) {
            return reconstructPath(closestNode);
        }
        return List.of();
    }

    private static BlockPos findStepCandidate(ServerLevel level, BlockPos cur, int dx, int dz, boolean diag) {
        BlockPos flat = cur.offset(dx, 0, dz);
        if (isWalkableStand(level, flat)) {
            return flat;
        }
        // Try 1-block jump up (cardinal or diagonal with clear headroom)
        BlockPos up = cur.offset(dx, 1, dz);
        if (!diag && isPassableCell(level, cur.above(2)) && isWalkableStand(level, up)) {
            return up;
        }
        // Try safe 1..3 block step-down
        if (isPassableCell(level, flat) && isPassableCell(level, flat.above())) {
            for (int drop = 1; drop <= 3; drop++) {
                BlockPos down = cur.offset(dx, -drop, dz);
                if (isDangerousBlock(level.getBlockState(down)) || isDangerousBlock(level.getBlockState(down.below()))) {
                    return null;
                }
                if (isWalkableStand(level, down)) {
                    return down;
                }
                if (!isPassableCell(level, down)) {
                    return null;
                }
            }
        }
        return null;
    }

    private static BlockPos snapToWalkable(ServerLevel level, BlockPos pos, int yRange) {
        if (isWalkableStand(level, pos)) {
            return pos;
        }
        for (int dy = 1; dy <= yRange; dy++) {
            BlockPos down = pos.below(dy);
            if (isWalkableStand(level, down)) return down;
            BlockPos up = pos.above(dy);
            if (isWalkableStand(level, up)) return up;
        }
        for (int[] d : DIRS_8) {
            BlockPos adj = pos.offset(d[0], 0, d[1]);
            if (isWalkableStand(level, adj)) return adj;
            if (isWalkableStand(level, adj.below())) return adj.below();
            if (isWalkableStand(level, adj.above())) return adj.above();
        }
        return pos;
    }

    private static double heuristic(BlockPos a, BlockPos b) {
        double dx = Math.abs(a.getX() - b.getX());
        double dy = Math.abs(a.getY() - b.getY());
        double dz = Math.abs(a.getZ() - b.getZ());
        return Math.sqrt(dx * dx + dz * dz) + dy * 1.4;
    }

    private static List<BlockPos> reconstructPath(Node end) {
        List<BlockPos> raw = new ArrayList<>();
        Node cur = end;
        while (cur != null && cur.parent != null) {
            raw.add(cur.pos);
            cur = cur.parent;
        }
        Collections.reverse(raw);
        return raw;
    }

    /** Finds a valid, non-dangerous solid standing spot near `target` (bounded within `maxRange` from `origin`). */
    public static Vec3 findSafeStandNear(ServerLevel level, Vec3 target, Vec3 origin, double maxRange) {
        Vec3 diff = target.subtract(origin);
        double dist = diff.length();
        Vec3 ideal;
        if (dist <= maxRange) {
            double hDist = Math.hypot(diff.x, diff.z);
            if (hDist > 2.2) {
                double scale = (hDist - 2.0) / hDist;
                ideal = new Vec3(origin.x + diff.x * scale, target.y, origin.z + diff.z * scale);
            } else {
                ideal = target;
            }
        } else {
            double scale = maxRange / Math.max(0.01, dist);
            ideal = new Vec3(origin.x + diff.x * scale, origin.y + diff.y * scale, origin.z + diff.z * scale);
        }

        BlockPos center = BlockPos.containing(ideal.x, ideal.y, ideal.z);
        for (int r = 0; r <= 3; r++) {
            for (int dx = -r; dx <= r; dx++) {
                for (int dz = -r; dz <= r; dz++) {
                    if (r > 0 && Math.abs(dx) != r && Math.abs(dz) != r) continue;
                    for (int dy = 0; dy <= 5; dy++) {
                        BlockPos cUp = center.offset(dx, dy, dz);
                        if (isWalkableStand(level, cUp)) {
                            return new Vec3(cUp.getX() + 0.5, cUp.getY() + 0.05, cUp.getZ() + 0.5);
                        }
                        if (dy > 0 && dy <= 4) {
                            BlockPos cDn = center.offset(dx, -dy, dz);
                            if (isWalkableStand(level, cDn)) {
                                return new Vec3(cDn.getX() + 0.5, cDn.getY() + 0.05, cDn.getZ() + 0.5);
                            }
                        }
                    }
                }
            }
        }
        return null;
    }

    /**
     * Capability-based unstuck action when an NPC is blocked by walls, pits, fences, or cliffs:
     * - ARCANE_BLINK: Mage/Alchemist/Cleric teleports over/past obstacle with arcane particles.
     * - SHADOW_STEP: Assassin/Void/High-tier Raider shadowsteps over obstacle with smoke/soulfire.
     * - CLIMB_PILLAR: Warrior/Ranger/Craftsman physically pillars up with temporary auto-vanishing blocks
     *   or parkour-vaults onto a nearby higher ledge (with emergency safe step if deeply boxed in).
     */
    public static boolean executeUnstuck(
            ServerPlayer bot,
            Vec3 dest,
            UnstuckAbility ability,
            HumanAiManager manager,
            boolean severeStuck
    ) {
        ServerLevel level = bot.level();
        Vec3 from = bot.position();

        if (ability == UnstuckAbility.ARCANE_BLINK || ability == UnstuckAbility.SHADOW_STEP || severeStuck) {
            double maxJump = (ability == UnstuckAbility.ARCANE_BLINK) ? 14.0 : 12.0;
            Vec3 landing = findSafeStandNear(level, dest, from, maxJump);
            if (landing != null && landing.distanceToSqr(from) > 1.5) {
                if (ability == UnstuckAbility.ARCANE_BLINK) {
                    level.sendParticles(ParticleTypes.WITCH, from.x, from.y + 1.0, from.z, 18, 0.35, 0.6, 0.35, 0.05);
                    level.sendParticles(ParticleTypes.ENCHANT, landing.x, landing.y + 1.0, landing.z, 22, 0.4, 0.6, 0.4, 0.2);
                    level.playSound(null, from.x, from.y, from.z, SoundEvents.ENDERMAN_TELEPORT, SoundSource.PLAYERS, 0.65f, 1.25f);
                } else {
                    level.sendParticles(ParticleTypes.SMOKE, from.x, from.y + 0.9, from.z, 18, 0.35, 0.5, 0.35, 0.04);
                    level.sendParticles(ParticleTypes.SOUL_FIRE_FLAME, landing.x, landing.y + 0.9, landing.z, 14, 0.35, 0.5, 0.35, 0.03);
                    level.playSound(null, from.x, from.y, from.z, SoundEvents.ENDERMAN_TELEPORT, SoundSource.PLAYERS, 0.65f, 0.78f);
                }
                bot.setPos(landing.x, landing.y, landing.z);
                bot.setDeltaMovement(Vec3.ZERO);
                bot.fallDistance = 0.0f;
                // Telegraphed notice so nearby players clearly see the blink escape (with cooldown)!
                String verb = (ability == UnstuckAbility.ARCANE_BLINK) ? "arcane-blinked"
                        : (ability == UnstuckAbility.SHADOW_STEP ? "shadow-stepped" : "blinked free");
                net.minecraft.network.chat.Component msg = net.minecraft.network.chat.Component.literal(
                        "✦ " + bot.getScoreboardName() + " " + verb + " past an obstacle!"
                ).withStyle(net.minecraft.ChatFormatting.DARK_AQUA);
                for (ServerPlayer near : level.players()) {
                    if (near != bot && near.distanceToSqr(landing.x, landing.y, landing.z) <= 576.0) {
                        near.sendSystemMessage(msg, true);
                    }
                }
                return true;
            }
        }

        // CLIMB_PILLAR (or fallback if blink had no landing spot):
        // 1. Try physical temporary-block pillar climb when climbing out of pits/ledges/walls!
        BlockPos feet = bot.blockPosition();
        double dx = dest.x - bot.getX();
        double dz = dest.z - bot.getZ();
        double hNorm = Math.max(0.01, Math.hypot(dx, dz));
        double nx = dx / hNorm;
        double nz = dz / hNorm;

        boolean needUp = (dest.y > bot.getY() + 0.65) || bot.horizontalCollision;
        if (needUp && isPassableCell(level, feet.above(2)) && isPassableCell(level, feet.above(1))) {
            // Check if a climbable ledge exists 1-2 blocks higher ahead
            BlockPos frontLedge = BlockPos.containing(bot.getX() + nx * 1.1, bot.getY() + 1.0, bot.getZ() + nz * 1.1);
            boolean ledgeAbove = isWalkableStand(level, frontLedge.above()) || isWalkableStand(level, frontLedge);
            if (ledgeAbove || dest.y > bot.getY() + 0.8) {
                boolean placed = manager.placeTempBlock(level, feet, Blocks.OAK_PLANKS.defaultBlockState(), 120);
                if (placed) {
                    bot.setPos(feet.getX() + 0.5, feet.getY() + 1.04, feet.getZ() + 0.5);
                    bot.setDeltaMovement(nx * 0.24, 0.36, nz * 0.24);
                    bot.fallDistance = 0.0f;
                    level.sendParticles(ParticleTypes.CLOUD, bot.getX(), bot.getY(), bot.getZ(), 6, 0.25, 0.1, 0.25, 0.02);
                    return true;
                }
            }
        }

        // 2. Parkour vault / ledge boost onto a reachable open block within 4 blocks toward dest
        Vec3 vaultSpot = findSafeStandNear(level, dest, from, severeStuck ? 7.5 : 4.2);
        if (vaultSpot != null && vaultSpot.distanceToSqr(from) > 1.2) {
            if (vaultSpot.distanceToSqr(from) <= 12.25 && vaultSpot.y <= from.y + 2.2) {
                // Nimble parkour vault
                level.sendParticles(ParticleTypes.CLOUD, from.x, from.y + 0.2, from.z, 8, 0.25, 0.15, 0.25, 0.04);
                bot.setPos(vaultSpot.x, vaultSpot.y, vaultSpot.z);
                bot.setDeltaMovement(nx * 0.18, 0.22, nz * 0.18);
                bot.fallDistance = 0.0f;
                return true;
            } else if (severeStuck) {
                // Deeply trapped recovery (e.g. deep hole / closed fence pen)
                level.sendParticles(ParticleTypes.CLOUD, from.x, from.y + 0.5, from.z, 10, 0.3, 0.3, 0.3, 0.03);
                bot.setPos(vaultSpot.x, vaultSpot.y, vaultSpot.z);
                bot.setDeltaMovement(Vec3.ZERO);
                bot.fallDistance = 0.0f;
                return true;
            }
        }
        return false;
    }
}
