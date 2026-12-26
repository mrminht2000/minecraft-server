package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.helpers.EntityPlayerActionPack;
import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.tags.FluidTags;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntitySpawnReason;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.animal.equine.Horse;
import net.minecraft.world.entity.vehicle.boat.Boat;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.DoorBlock;
import net.minecraft.world.level.block.FenceGateBlock;
import net.minecraft.world.level.block.TrapDoorBlock;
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
import java.util.UUID;

/**
 * Shared multi-leg chunk-loaded-only Navigator for workers, merchants, and friendly roaming NPCs (H0.2).
 * Reuses HumanPathfinder predicates, NpcWaterHelper/HpSwimPolicy swimming, and HpBlinkPolicy stuck/cooldown rules.
 */
public final class NpcNavigator {

    public static final class NavSession {
        public List<BlockPos> navPath = List.of();
        public int navIndex = 0;
        public long lastPathTick = -100L;
        public BlockPos lastPathGoal = null;
        public BlockPos avoidCell = null;
        public Vec3 lastPos = null;
        public Vec3 stuckAnchorPos = null;
        public int stuckTicks = 0;
        public int anchorStuckTicks = 0;
        public int unstuckTier = 0;
        public int jumpCooldownTicks = 0;
        public int mountCooldownTicks = 0;
        public double bestLongGoalDist = Double.POSITIVE_INFINITY;
        public int noProgressTicks = 0;
        public UUID tempMountUuid = null;
        public boolean tempMountIsBoat = false;
        public Vec3 rescueAnchor = null;
        public final NpcWaterHelper.WaterTracker waterTracker = new NpcWaterHelper.WaterTracker();

        public void resetPath() {
            navPath = List.of();
            navIndex = 0;
            lastPathTick = -100L;
            lastPathGoal = null;
        }

        public void resetStuck() {
            stuckTicks = 0;
            anchorStuckTicks = 0;
            stuckAnchorPos = null;
            unstuckTier = 0;
            avoidCell = null;
        }
    }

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

    private final H0NavigatorPolicy.TickNodeBudget globalBudget =
            new H0NavigatorPolicy.TickNodeBudget(H0NavigatorPolicy.DEFAULT_TICK_NODE_BUDGET);
    private final H0NavigatorPolicy.DoorCloseTracker doorCloses =
            new H0NavigatorPolicy.DoorCloseTracker(H0NavigatorPolicy.DEFAULT_DOOR_CLOSE_DELAY_TICKS);

    public H0NavigatorPolicy.TickNodeBudget getGlobalBudget() {
        return globalBudget;
    }

    public static boolean isClimbableBlock(BlockState bs) {
        Block b = bs.getBlock();
        return b == Blocks.LADDER
                || b == Blocks.VINE
                || b == Blocks.TWISTING_VINES
                || b == Blocks.WEEPING_VINES
                || b == Blocks.SCAFFOLDING;
    }

    public static boolean isOpenablePassage(BlockState bs) {
        return HumanPathfinder.isOpenableDoorOrGate(bs)
                || (bs.getBlock() instanceof TrapDoorBlock && bs.getBlock() != Blocks.IRON_TRAPDOOR);
    }

    private static boolean isPassableLoaded(ServerLevel level, BlockPos pos) {
        if (!level.isLoaded(pos)) return false;
        BlockState bs = level.getBlockState(pos);
        if (HumanPathfinder.isDangerousBlock(bs)) return false;
        if (isClimbableBlock(bs) || isOpenablePassage(bs)) return true;
        return bs.getCollisionShape(level, pos).isEmpty();
    }

    private static boolean isWalkableLoaded(ServerLevel level, BlockPos feet) {
        if (!level.isLoaded(feet) || !level.isLoaded(feet.above()) || !level.isLoaded(feet.below())) {
            return false;
        }
        if (!isPassableLoaded(level, feet) || !isPassableLoaded(level, feet.above())) {
            return false;
        }
        BlockState feetState = level.getBlockState(feet);
        if (isClimbableBlock(feetState) || feetState.getFluidState().is(FluidTags.WATER)) {
            return !HumanPathfinder.isDangerousBlock(level.getBlockState(feet.below()));
        }
        return HumanPathfinder.isSolidSafeFloor(level, feet.below());
    }

    private static BlockPos snapLoaded(ServerLevel level, BlockPos raw, int maxDy) {
        if (!level.isLoaded(raw)) return null;
        if (isWalkableLoaded(level, raw)) return raw;
        for (int dy = 1; dy <= maxDy; dy++) {
            if (isWalkableLoaded(level, raw.above(dy))) return raw.above(dy);
            if (isWalkableLoaded(level, raw.below(dy))) return raw.below(dy);
        }
        return null;
    }

    /**
     * Multi-leg chunk-loaded-only 3D A* pathfinder. Never forces synchronous chunk loading.
     * Supports ladders, vines, scaffolding, trapdoors, doors, fence gates, slabs, stairs, and water.
     */
    public List<BlockPos> findPathLoadedOnly(
            ServerLevel level,
            BlockPos rawStart,
            BlockPos rawGoal,
            int maxNodes,
            boolean hasWaterBreathing,
            BlockPos avoidCell,
            long serverTick
    ) {
        if (level == null || rawStart == null || rawGoal == null) {
            return List.of();
        }
        int cap = Math.max(64, Math.min(1200, maxNodes));
        if (!globalBudget.tryConsume(serverTick, Math.min(cap, 160))) {
            return List.of();
        }
        double[] sub = H0NavigatorPolicy.computeSubGoal(
                rawStart.getX(), rawStart.getY(), rawStart.getZ(),
                rawGoal.getX(), rawGoal.getY(), rawGoal.getZ(),
                H0NavigatorPolicy.DEFAULT_LEG_LEN
        );
        BlockPos legGoal = BlockPos.containing(sub[0], sub[1], sub[2]);
        BlockPos start = snapLoaded(level, rawStart, 2);
        BlockPos goal = snapLoaded(level, legGoal, 3);
        if (goal == null) {
            goal = snapLoaded(level, legGoal, 6);
        }
        if (goal == null) {
            for (int i = 0; i < 4; i++) {
                goal = snapLoaded(level, legGoal.offset(DIRS_8[i][0], 0, DIRS_8[i][1]), 6);
                if (goal != null) break;
            }
        }
        if (start == null || goal == null) {
            return List.of();
        }
        if (start.distManhattan(goal) <= 1) {
            return List.of(goal);
        }

        PriorityQueue<Node> open = new PriorityQueue<>(Comparator.comparingDouble(n -> n.f));
        Map<Long, Double> bestG = new HashMap<>(cap);
        double startH = heuristic(start, goal);
        int startSub = NpcWaterHelper.isSubmergedHead(level, start) ? 1 : 0;
        Node startNode = new Node(start, null, 0.0, startH, startSub);
        open.add(startNode);
        bestG.put(start.asLong(), 0.0);

        Node closest = startNode;
        double closestH = startH;
        int expanded = 0;

        while (!open.isEmpty() && expanded < cap) {
            if (expanded >= 160 && (expanded % 80 == 0) && !globalBudget.tryConsume(serverTick, 80)) {
                break;
            }
            Node cur = open.poll();
            Double rec = bestG.get(cur.pos.asLong());
            if (rec != null && cur.g > rec + 1e-4) {
                continue;
            }
            expanded++;
            double h = heuristic(cur.pos, goal);
            if (h < closestH) {
                closestH = h;
                closest = cur;
            }
            if (cur.pos.distSqr(goal) <= 2.25) {
                return reconstruct(cur);
            }

            // Vertical climbables (ladder, vine, scaffolding) & water swim-up
            BlockState curBs = level.getBlockState(cur.pos);
            boolean curClimb = isClimbableBlock(curBs);
            boolean curWater = curBs.getFluidState().is(FluidTags.WATER);
            if (curClimb || curWater) {
                for (BlockPos vert : new BlockPos[]{cur.pos.above(), cur.pos.below()}) {
                    if (!level.isLoaded(vert) || !isWalkableLoaded(level, vert)) continue;
                    if (avoidCell != null && vert.equals(avoidCell)) continue;
                    if (vert.getY() > cur.pos.getY() || curClimb) {
                        double cost = curClimb ? H0NavigatorPolicy.climbableStepCost(true) : 1.35;
                        int nextSub = (level.isLoaded(vert.above()) && level.getBlockState(vert.above()).getFluidState().is(FluidTags.WATER))
                                ? (cur.submergedSteps + 1) : 0;
                        if (HpSwimPolicy.isSubmergedTooLong(nextSub, hasWaterBreathing)) continue;
                        double ng = cur.g + cost;
                        Double pg = bestG.get(vert.asLong());
                        if (pg == null || ng + 1e-4 < pg) {
                            bestG.put(vert.asLong(), ng);
                            open.add(new Node(vert, cur, ng, ng + heuristic(vert, goal) * 1.05, nextSub));
                        }
                    }
                }
            }

            for (int[] d : DIRS_8) {
                int dx = d[0], dz = d[1];
                boolean diag = (dx != 0 && dz != 0);
                if (diag) {
                    BlockPos sideA = cur.pos.offset(dx, 0, 0);
                    BlockPos sideB = cur.pos.offset(0, 0, dz);
                    if (!isPassableLoaded(level, sideA) || !isPassableLoaded(level, sideA.above())
                            || !isPassableLoaded(level, sideB) || !isPassableLoaded(level, sideB.above())) {
                        continue;
                    }
                }
                BlockPos next = findStepLoaded(level, cur.pos, dx, dz, diag);
                if (next == null) continue;
                if (avoidCell != null && next.equals(avoidCell)) continue;

                double stepCost = diag ? 1.414 : 1.0;
                int dy = next.getY() - cur.pos.getY();
                if (dy > 0) stepCost += 0.45;
                else if (dy < 0) stepCost += 0.20 * (-dy);

                BlockState nFeet = level.getBlockState(next);
                boolean feetW = nFeet.getFluidState().is(FluidTags.WATER);
                boolean headW = level.isLoaded(next.above()) && level.getBlockState(next.above()).getFluidState().is(FluidTags.WATER);
                int nextSub = headW ? (cur.submergedSteps + 1) : 0;
                if (HpSwimPolicy.isSubmergedTooLong(nextSub, hasWaterBreathing)) continue;
                if (feetW || headW) {
                    int depth = headW
                            ? NpcWaterHelper.waterDepthAbove(level, next.above(), 6)
                            : (level.isLoaded(next.below()) && level.getBlockState(next.below()).getFluidState().is(FluidTags.WATER) ? 1 : 0);
                    stepCost += HpSwimPolicy.computeWaterStepCost(feetW, headW, depth, hasWaterBreathing);
                } else if (isOpenablePassage(nFeet)) {
                    stepCost += 0.35;
                } else if (isClimbableBlock(nFeet)) {
                    stepCost += 0.35;
                }

                double ng = cur.g + stepCost;
                Double pg = bestG.get(next.asLong());
                if (pg == null || ng + 1e-4 < pg) {
                    bestG.put(next.asLong(), ng);
                    open.add(new Node(next, cur, ng, ng + heuristic(next, goal) * 1.05, nextSub));
                }
            }
        }
        return (closest != startNode) ? reconstruct(closest) : List.of();
    }

    private static BlockPos findStepLoaded(ServerLevel level, BlockPos from, int dx, int dz, boolean diag) {
        BlockPos flat = from.offset(dx, 0, dz);
        if (isWalkableLoaded(level, flat)) return flat;
        BlockPos up1 = flat.above();
        if (isPassableLoaded(level, from.above(2)) && isWalkableLoaded(level, up1)) return up1;
        if (!diag) {
            for (int drop = 1; drop <= 3; drop++) {
                BlockPos down = flat.below(drop);
                if (isPassableLoaded(level, flat) && isPassableLoaded(level, flat.above()) && isWalkableLoaded(level, down)) {
                    return down;
                }
            }
        }
        return null;
    }

    private static double heuristic(BlockPos a, BlockPos b) {
        int dx = a.getX() - b.getX();
        int dy = a.getY() - b.getY();
        int dz = a.getZ() - b.getZ();
        return Math.sqrt(dx * dx + dy * dy + dz * dz);
    }

    private static List<BlockPos> reconstruct(Node end) {
        List<BlockPos> path = new ArrayList<>();
        Node cur = end;
        while (cur != null && cur.parent != null) {
            path.add(cur.pos);
            cur = cur.parent;
        }
        Collections.reverse(path);
        return path;
    }

    /** Opens doors, fence gates, and trapdoors ahead of the bot and queues auto-close after 20 ticks. */
    public boolean openAndTrackDoors(ServerLevel level, ServerPlayer bot, float yawDeg, long serverTick) {
        double rad = Math.toRadians(yawDeg);
        double fx = -Math.sin(rad);
        double fz = Math.cos(rad);
        String dimId = level.dimension().identifier().toString();
        boolean opened = false;
        for (double dist : new double[]{0.9, 1.4}) {
            for (double dy : new double[]{0.2, 1.1}) {
                BlockPos ahead = BlockPos.containing(bot.getX() + fx * dist, bot.getY() + dy, bot.getZ() + fz * dist);
                if (!level.isLoaded(ahead)) continue;
                BlockState bs = level.getBlockState(ahead);
                if (bs.getBlock() instanceof DoorBlock && bs.getBlock() != Blocks.IRON_DOOR
                        && bs.hasProperty(DoorBlock.OPEN) && !bs.getValue(DoorBlock.OPEN)) {
                    level.setBlock(ahead, bs.setValue(DoorBlock.OPEN, true), 10);
                    doorCloses.recordOpened(dimId, ahead.getX(), ahead.getY(), ahead.getZ(), serverTick);
                    opened = true;
                } else if (bs.getBlock() instanceof FenceGateBlock
                        && bs.hasProperty(FenceGateBlock.OPEN) && !bs.getValue(FenceGateBlock.OPEN)) {
                    level.setBlock(ahead, bs.setValue(FenceGateBlock.OPEN, true), 10);
                    doorCloses.recordOpened(dimId, ahead.getX(), ahead.getY(), ahead.getZ(), serverTick);
                    opened = true;
                } else if (bs.getBlock() instanceof TrapDoorBlock && bs.getBlock() != Blocks.IRON_TRAPDOOR
                        && bs.hasProperty(TrapDoorBlock.OPEN) && !bs.getValue(TrapDoorBlock.OPEN)) {
                    level.setBlock(ahead, bs.setValue(TrapDoorBlock.OPEN, true), 10);
                    doorCloses.recordOpened(dimId, ahead.getX(), ahead.getY(), ahead.getZ(), serverTick);
                    opened = true;
                }
            }
        }
        return opened;
    }

    /** Closes doors / fence gates / trapdoors previously opened by NPCs so livestock cannot escape. */
    public void tickDoorClosures(MinecraftServer server, long serverTick) {
        if (server == null) return;
        List<H0NavigatorPolicy.DoorKey> due = doorCloses.drainDue(serverTick);
        if (due.isEmpty()) return;
        for (H0NavigatorPolicy.DoorKey dk : due) {
            ServerLevel level = null;
            for (ServerLevel lvl : server.getAllLevels()) {
                if (lvl.dimension().identifier().toString().equals(dk.dim())) {
                    level = lvl;
                    break;
                }
            }
            if (level == null) continue;
            BlockPos pos = new BlockPos(dk.x(), dk.y(), dk.z());
            if (!level.isLoaded(pos)) continue;
            BlockState bs = level.getBlockState(pos);
            if (bs.getBlock() instanceof DoorBlock && bs.hasProperty(DoorBlock.OPEN) && bs.getValue(DoorBlock.OPEN)) {
                level.setBlock(pos, bs.setValue(DoorBlock.OPEN, false), 10);
            } else if (bs.getBlock() instanceof FenceGateBlock && bs.hasProperty(FenceGateBlock.OPEN) && bs.getValue(FenceGateBlock.OPEN)) {
                level.setBlock(pos, bs.setValue(FenceGateBlock.OPEN, false), 10);
            } else if (bs.getBlock() instanceof TrapDoorBlock && bs.hasProperty(TrapDoorBlock.OPEN) && bs.getValue(TrapDoorBlock.OPEN)) {
                level.setBlock(pos, bs.setValue(TrapDoorBlock.OPEN, false), 10);
            }
        }
    }

    /** Spawns a disposable tagged mc1_mount (boat or horse) for long out-of-combat travel. */
    public boolean maybeBoardTempMount(ServerPlayer bot, NavSession sess, Vec3 dest, boolean hasMountUnlocked, boolean inCombat) {
        if (inCombat || bot.isPassenger() || sess.mountCooldownTicks > 0) {
            return false;
        }
        ServerLevel level = bot.level();
        double dist = bot.position().distanceTo(dest);
        boolean inWater = bot.isInWater();
        boolean openWater = inWater && level.isLoaded(bot.blockPosition().above())
                && level.getBlockState(bot.blockPosition().above()).isAir();
        boolean flat = !inWater && bot.onGround();
        H0NavigatorPolicy.TransportMode mode = H0NavigatorPolicy.chooseTransport(
                dist, inWater, openWater, flat, hasMountUnlocked, false, false, false, false
        );
        if (mode == H0NavigatorPolicy.TransportMode.BOAT) {
            Boat boat = EntityTypes.OAK_BOAT.create(level, EntitySpawnReason.COMMAND);
            if (boat == null) return false;
            boat.setPos(bot.getX(), bot.getY() + 0.1, bot.getZ());
            boat.setPermanentlyInvulnerable(true);
            boat.addTag(H0NavigatorPolicy.TEMP_MOUNT_TAG);
            level.addFreshEntity(boat);
            if (bot.startRiding(boat, true, false)) {
                sess.tempMountUuid = boat.getUUID();
                sess.tempMountIsBoat = true;
                return true;
            }
            boat.discard();
        } else if (mode == H0NavigatorPolicy.TransportMode.HORSE) {
            if (!isPassableLoaded(level, bot.blockPosition().above(2)) || bot.horizontalCollision) {
                return false;
            }
            Horse horse = EntityTypes.HORSE.create(level, EntitySpawnReason.COMMAND);
            if (horse == null) return false;
            horse.setPos(bot.getX(), bot.getY(), bot.getZ());
            horse.setTamed(true);
            horse.setPermanentlyInvulnerable(true);
            horse.addTag(H0NavigatorPolicy.TEMP_MOUNT_TAG);
            level.addFreshEntity(horse);
            if (bot.startRiding(horse, true, false)) {
                sess.tempMountUuid = horse.getUUID();
                sess.tempMountIsBoat = false;
                return true;
            }
            horse.discard();
        }
        return false;
    }

    public void dismountAndRemoveTempMount(ServerPlayer bot, NavSession sess) {
        if (sess != null && sess.tempMountUuid != null && bot != null) {
            ServerLevel level = bot.level();
            Entity veh = level.getEntity(sess.tempMountUuid);
            if (bot.isPassenger() && bot.getVehicle() != null && bot.getVehicle().getUUID().equals(sess.tempMountUuid)) {
                bot.stopRiding();
            }
            if (veh != null && veh.entityTags().contains(H0NavigatorPolicy.TEMP_MOUNT_TAG)) {
                veh.discard();
            }
            sess.tempMountUuid = null;
            sess.tempMountIsBoat = false;
            sess.mountCooldownTicks = 40;
        }
    }

    /** Sweeps any orphaned temporary mc1_mount entities (startup / shutdown hygiene). */
    public static int cleanupTempMounts(MinecraftServer server, boolean onlyUnmanned) {
        if (server == null) return 0;
        int removed = 0;
        for (ServerLevel level : server.getAllLevels()) {
            List<Entity> toRemove = new ArrayList<>();
            for (Entity e : level.getAllEntities()) {
                if (!e.entityTags().contains(H0NavigatorPolicy.TEMP_MOUNT_TAG)) continue;
                if (onlyUnmanned && e.isVehicle()) continue;
                if (e instanceof Boat || e instanceof Horse || e instanceof LivingEntity) {
                    toRemove.add(e);
                }
            }
            for (Entity e : toRemove) {
                e.ejectPassengers();
                e.discard();
                removed++;
            }
        }
        return removed;
    }

    /**
     * Drives one tick of out-of-combat navigation toward `goal` with multi-leg A*, terrain traversal,
     * door auto-close, temp mounts, and 5-tier stuck escalation (<= 10s cap).
     * Returns true when `bot` has arrived within `stopDist`.
     */
    public boolean stepToward(
            ServerPlayer bot,
            NavSession sess,
            Vec3 goal,
            double stopDist,
            boolean sprint,
            boolean hasMountUnlocked,
            String ownerLower,
            HumanAiManager manager,
            long serverTick
    ) {
        if (bot == null || sess == null || goal == null || !(bot instanceof ServerPlayerInterface spi)) {
            return false;
        }
        manager.noteWalking(bot);
        EntityPlayerActionPack pack = spi.getActionPack();
        ServerLevel level = bot.level();
        if (sess.jumpCooldownTicks > 0) sess.jumpCooldownTicks--;
        if (sess.mountCooldownTicks > 0) sess.mountCooldownTicks--;
        if (sess.rescueAnchor == null) sess.rescueAnchor = goal;

        double dist = bot.position().distanceTo(goal);
        if (dist <= stopDist) {
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            dismountAndRemoveTempMount(bot, sess);
            sess.resetStuck();
            return true;
        }

        // Verify temporary mount still exists; if broken/stuck, drop cleanly to foot
        if (sess.tempMountUuid != null && (!bot.isPassenger() || level.getEntity(sess.tempMountUuid) == null)) {
            dismountAndRemoveTempMount(bot, sess);
        }
        if (dist > 16.0 && !bot.isPassenger()) {
            maybeBoardTempMount(bot, sess, goal, hasMountUnlocked, false);
        }

        // Stuck tracking reusing HpBlinkPolicy predicates
        Vec3 curPos = bot.position();
        boolean verticalMode = bot.isInWater() || bot.onClimbable();
        if (sess.lastPos != null && HpBlinkPolicy.isStuckStep(
                curPos.x - sess.lastPos.x, curPos.y - sess.lastPos.y, curPos.z - sess.lastPos.z, verticalMode)) {
            sess.stuckTicks++;
        } else {
            sess.stuckTicks = 0;
        }
        if (sess.stuckAnchorPos == null || !HpBlinkPolicy.isWithinStuckAnchor(
                curPos.x - sess.stuckAnchorPos.x, curPos.y - sess.stuckAnchorPos.y, curPos.z - sess.stuckAnchorPos.z, verticalMode)) {
            sess.stuckAnchorPos = curPos;
            sess.anchorStuckTicks = 0;
            sess.unstuckTier = 0;
            sess.avoidCell = null;
        } else {
            sess.anchorStuckTicks++;
        }
        sess.lastPos = curPos;

        int effStuck = Math.max(sess.stuckTicks, sess.anchorStuckTicks);
        String botKey = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        boolean blinkReady = manager.isNavBlinkReady(botKey);
        H0NavigatorPolicy.UnstuckTier tier = H0NavigatorPolicy.selectUnstuckTier(effStuck, sess.unstuckTier, blinkReady, false);

        if (tier != H0NavigatorPolicy.UnstuckTier.NONE) {
            if (executeUnstuckTier(bot, sess, goal, tier, ownerLower, manager, serverTick)) {
                return false;
            }
        }

        // Multi-leg chunk-loaded-only path refresh
        BlockPos goalBlock = BlockPos.containing(goal);
        boolean goalMoved = sess.lastPathGoal == null || sess.lastPathGoal.distSqr(goalBlock) > 6.25;
        boolean legDone = !sess.navPath.isEmpty() && sess.navIndex >= sess.navPath.size();
        if (legDone || H0NavigatorPolicy.shouldRepath(
                sess.navPath.isEmpty(), goalMoved, serverTick - sess.lastPathTick, botKey.hashCode())) {
            List<BlockPos> found = findPathLoadedOnly(
                    level, bot.blockPosition(), goalBlock, 1000,
                    NpcWaterHelper.hasWaterBreathing(bot), sess.avoidCell, serverTick
            );
            sess.lastPathTick = serverTick; // also after an empty result, so a failing search does not repeat every tick
            if (!found.isEmpty() || legDone) {
                sess.navPath = found;
                sess.navIndex = 0;
                sess.lastPathGoal = goalBlock;
            }
        }

        while (sess.navIndex < sess.navPath.size()) {
            BlockPos wp = sess.navPath.get(sess.navIndex);
            double hDist = Math.hypot((wp.getX() + 0.5) - bot.getX(), (wp.getZ() + 0.5) - bot.getZ());
            if (hDist < 0.75 && Math.abs(wp.getY() - bot.getY()) <= 1.25) {
                sess.navIndex++;
            } else {
                break;
            }
        }

        Vec3 steerTarget = (sess.navIndex < sess.navPath.size())
                ? new Vec3(sess.navPath.get(sess.navIndex).getX() + 0.5, sess.navPath.get(sess.navIndex).getY() + 1.1, sess.navPath.get(sess.navIndex).getZ() + 0.5)
                : new Vec3(goal.x, goal.y + 1.1, goal.z);

        HumanAiManager.facePoint(bot, steerTarget.x, steerTarget.y, steerTarget.z);
        if (bot.isPassenger() && sess.tempMountUuid != null && bot.getVehicle() != null
                && bot.getVehicle().getUUID().equals(sess.tempMountUuid)) {
            if (bot.getVehicle() instanceof Boat boat) {
                Vec3 boatGoal = goal;
                double bdx = boatGoal.x - boat.getX();
                double bdz = boatGoal.z - boat.getZ();
                double bh = Math.hypot(bdx, bdz);
                boolean inW = boat.isInWater() || level.getBlockState(boat.blockPosition().below()).getFluidState().is(FluidTags.WATER);
                BlockPos ahead = bh > 0.3
                        ? BlockPos.containing(boat.getX() + (bdx / bh) * 1.4, boat.getY(), boat.getZ() + (bdz / bh) * 1.4)
                        : boat.blockPosition();
                boolean hitLand = boat.horizontalCollision
                        || (!level.getBlockState(ahead).isAir() && !level.getBlockState(ahead).getFluidState().is(FluidTags.WATER));
                if (!inW || hitLand) {
                    dismountAndRemoveTempMount(bot, sess);
                    if (bot.isInWater()) {
                        double denom = Math.max(0.3, bh);
                        bot.setDeltaMovement((bdx / denom) * 0.25, 0.42, (bdz / denom) * 0.25);
                    }
                } else {
                    if (bh > 0.3) {
                        float yaw = (float) (Math.toDegrees(Math.atan2(bdz, bdx)) - 90.0);
                        boat.setYRot(yaw);
                        boat.setDeltaMovement((bdx / bh) * 0.38, Math.max(0.0, boat.getDeltaMovement().y), (bdz / bh) * 0.38);
                    }
                    pack.setForward(0.0f);
                    pack.setStrafing(0.0f);
                    return false;
                }
            } else if (bot.getVehicle() instanceof Horse horse) {
                if (horse.isInWater() || bot.isInWater() || !isPassableLoaded(level, horse.blockPosition().above(2))) {
                    dismountAndRemoveTempMount(bot, sess);
                } else {
                    double hdx = steerTarget.x - horse.getX();
                    double hdz = steerTarget.z - horse.getZ();
                    double hh = Math.hypot(hdx, hdz);
                    if (hh > 0.3) {
                        float yaw = (float) (Math.toDegrees(Math.atan2(hdz, hdx)) - 90.0);
                        horse.setYRot(yaw);
                        horse.setYHeadRot(yaw);
                        boolean stepUp = (sess.navIndex < sess.navPath.size()) && (sess.navPath.get(sess.navIndex).getY() > horse.getY() + 0.35);
                        double speed = (sprint && dist > 4.5) ? 0.40 : 0.24;
                        double vy = horse.getDeltaMovement().y;
                        if (horse.onGround() && (horse.horizontalCollision || stepUp)) {
                            vy = 0.58;
                        }
                        horse.setDeltaMovement((hdx / hh) * speed, vy, (hdz / hh) * speed);
                    }
                    pack.setForward(0.0f);
                    pack.setStrafing(0.0f);
                    return false;
                }
            }
        }
        if ((serverTick % 4L) == 0L) {
            openAndTrackDoors(level, bot, bot.getYRot(), serverTick);
        }

        pack.setSneaking(false);
        pack.setForward(1.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(sprint && dist > 4.5);

        boolean stepUp = (sess.navIndex < sess.navPath.size()) && (sess.navPath.get(sess.navIndex).getY() > bot.getY() + 0.35);
        if (bot.isInWater() || bot.isInLava()) {
            NpcWaterHelper.setSwimUp(bot, pack, sess.waterTracker, true);
        } else {
            NpcWaterHelper.setSwimUp(bot, pack, sess.waterTracker, false);
            if ((bot.onGround() || bot.onClimbable()) && sess.jumpCooldownTicks == 0 && (stepUp || bot.horizontalCollision || bot.onClimbable())) {
                pack.start(EntityPlayerActionPack.ActionType.JUMP, EntityPlayerActionPack.Action.once());
                sess.jumpCooldownTicks = 7;
            }
        }
        return false;
    }

    private boolean isBlockedByOwnership(ServerLevel level, BlockPos pos, String ownerLower, HumanAiManager manager) {
        if (!BuilderJobManager.isBuildOwnershipEnabled() || manager == null) return false;
        String actor = (ownerLower == null) ? "" : ownerLower.toLowerCase(Locale.ROOT);
        return manager.getBuilderManager().findOtherOwnerAt(level, pos, actor) != null;
    }

    private boolean executeUnstuckTier(
            ServerPlayer bot,
            NavSession sess,
            Vec3 goal,
            H0NavigatorPolicy.UnstuckTier tier,
            String ownerLower,
            HumanAiManager manager,
            long serverTick
    ) {
        ServerLevel level = bot.level();
        String botKey = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        switch (tier) {
            case REPATH_AVOID -> {
                sess.unstuckTier = 1;
                sess.avoidCell = bot.blockPosition();
                sess.resetPath();
                return false;
            }
            case JUMP_OPEN_DOOR -> {
                sess.unstuckTier = 2;
                dismountAndRemoveTempMount(bot, sess);
                openAndTrackDoors(level, bot, bot.getYRot(), serverTick);
                if (bot instanceof ServerPlayerInterface spi) {
                    EntityPlayerActionPack pack = spi.getActionPack();
                    pack.start(EntityPlayerActionPack.ActionType.JUMP, EntityPlayerActionPack.Action.once());
                    pack.setStrafing((serverTick % 2L == 0L) ? 0.8f : -0.8f);
                }
                return false;
            }
            case TEMP_BLOCK -> {
                sess.unstuckTier = 3;
                HumanPathfinder.UnstuckPlan plan = new HumanPathfinder.UnstuckPlan(
                        HpBlinkPolicy.TeleportMove.PILLAR_CLIMB,
                        new Vec3(bot.getX(), bot.getY() + 1.04, bot.getZ()),
                        bot.blockPosition()
                );
                if (HumanPathfinder.isPassableCell(level, bot.blockPosition().above(2))) {
                    HpBlinkPolicy.TeleportMove applied = HumanPathfinder.applyUnstuckPlan(bot, goal, plan, manager, false);
                    if (applied == HpBlinkPolicy.TeleportMove.PILLAR_CLIMB) {
                        sess.resetPath();
                        return true;
                    }
                }
                return false;
            }
            case PATH_BLINK -> {
                sess.unstuckTier = 4;
                dismountAndRemoveTempMount(bot, sess);
                HumanPathfinder.UnstuckAbility ability = HumanPathfinder.resolveAbility(bot.getScoreboardName(), null);
                HumanPathfinder.UnstuckPlan plan = HumanPathfinder.planUnstuck(
                        bot, goal, ability, false, null, sess.navPath, true, true
                );
                if (plan.landing() != null && isBlockedByOwnership(level, BlockPos.containing(plan.landing()), ownerLower, manager)) {
                    return false;
                }
                HpBlinkPolicy.TeleportMove applied = HumanPathfinder.applyUnstuckPlan(bot, goal, plan, manager, false);
                if (applied != HpBlinkPolicy.TeleportMove.NONE) {
                    if (applied != HpBlinkPolicy.TeleportMove.PILLAR_CLIMB) {
                        manager.recordTeleport(botKey, applied);
                    }
                    sess.resetStuck();
                    sess.resetPath();
                    return true;
                }
                return false;
            }
            case RESCUE_BLINK -> {
                sess.unstuckTier = 5;
                dismountAndRemoveTempMount(bot, sess);
                Vec3 anchor = (sess.rescueAnchor != null) ? sess.rescueAnchor : goal;
                BlockPos targetPos = snapLoaded(level, BlockPos.containing(anchor), 3);
                if (targetPos == null || isBlockedByOwnership(level, targetPos, ownerLower, manager)) {
                    targetPos = snapLoaded(level, bot.blockPosition(), 3);
                }
                if (targetPos != null && !isBlockedByOwnership(level, targetPos, ownerLower, manager)) {
                    level.sendParticles(ParticleTypes.END_ROD, bot.getX(), bot.getY() + 1.0, bot.getZ(), 10, 0.3, 0.5, 0.3, 0.02);
                    bot.setPos(targetPos.getX() + 0.5, targetPos.getY() + 0.05, targetPos.getZ() + 0.5);
                    bot.setDeltaMovement(Vec3.ZERO);
                    bot.fallDistance = 0.0f;
                    level.playSound(null, targetPos.getX(), targetPos.getY(), targetPos.getZ(),
                            SoundEvents.ENDERMAN_TELEPORT, SoundSource.PLAYERS, 0.55f, 1.15f);
                    HumanAiManager.LOGGER.info(String.format(
                            Locale.ROOT,
                            "[MC1-HUMAN-AI] NAV_RESCUE %s x=%d y=%d z=%d dim=%s",
                            bot.getScoreboardName(), targetPos.getX(), targetPos.getY(), targetPos.getZ(),
                            level.dimension().identifier()
                    ));
                    manager.recordTeleport(botKey, HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK);
                    sess.resetStuck();
                    sess.resetPath();
                    return true;
                }
                return false;
            }
            default -> {
                return false;
            }
        }
    }

    public static ServerLevel findLevel(MinecraftServer server, ResourceKey<Level> dim) {
        return server.getLevel(dim);
    }
}
