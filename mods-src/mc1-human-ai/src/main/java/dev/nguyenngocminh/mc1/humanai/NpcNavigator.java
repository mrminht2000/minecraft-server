package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.helpers.EntityPlayerActionPack;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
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
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.shapes.VoxelShape;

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
        public boolean hurry = false; // far behind: sprint jumps on straight ground
        public final NpcWaterHelper.WaterTracker waterTracker = new NpcWaterHelper.WaterTracker();
        final WayOut way = new WayOut();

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

    /** Out of a cave: the big search for a way that first leads away from the goal, then the walk along it. */
    static final class WayOut {
        private final H0NavigatorPolicy.LostMeter lost = new H0NavigatorPolicy.LostMeter();
        Runnable climber = null; // sets his own block and stands him on it; null: temporary planks
        private boolean openEnd = false; // the last short search did not get to the goal
        private PathSearch search = null;
        private List<BlockPos> route = null;
        private BlockPos seekGoal = null;
        private int routeIndex = 0;
        private double routeTop = 0.0;
        private long routeTick = 0L;
        private long seekTick = -100000L;
        private long climbTick = 0L;

        List<BlockPos> route() {
            return route;
        }

        /** Nobody else may move or teleport him now. */
        boolean busy() {
            return search != null || route != null;
        }

        /** The short search does not get there, and the big one has not said yet that there is no other way. */
        boolean undecided(long serverTick) {
            return busy() || (openEnd && serverTick - seekTick >= H0NavigatorPolicy.WAY_OUT_RETRY_TICKS);
        }

        void reset() {
            lost.reset();
            search = null;
            route = null;
            openEnd = false;
        }
    }

    enum WayStep {
        NONE,   // walk on as usual
        THINK,  // stand still, the search is running
        ROUTE,  // follow WayOut.route, no other search and no blink
        RESCUE  // nothing works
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
        final boolean noReturn; // behind a drop that nobody can jump back up

        Node(BlockPos pos, Node parent, double g, double f, int submergedSteps) {
            this.pos = pos;
            this.parent = parent;
            this.g = g;
            this.f = f;
            this.submergedSteps = submergedSteps;
            this.noReturn = parent != null && (parent.noReturn || parent.pos.getY() - pos.getY() > 1);
        }
    }

    private static final int MAX_DROP = 5; // costs an NPC one heart at most
    private static final double CLIMB_SPEED = 0.1176; // a player on a ladder, blocks per tick
    private static final int CLIMB_BLOCK_TICKS = 7;
    private static final double LOOK_AHEAD = 6.5; // how far a straight line may skip path cells

    private final H0NavigatorPolicy.TickNodeBudget globalBudget =
            new H0NavigatorPolicy.TickNodeBudget(H0NavigatorPolicy.DEFAULT_TICK_NODE_BUDGET);
    private final H0NavigatorPolicy.TickNodeBudget wayOutBudget =
            new H0NavigatorPolicy.TickNodeBudget(H0NavigatorPolicy.WAY_OUT_TICK_BUDGET);
    private long seekersTick = 0L;
    private int seekers = 0; // who runs a big search in this tick
    private int seekersBefore = 0;
    private boolean reached = false; // findPathLoadedOnly: the last path leads all the way to its goal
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

    static boolean isWalkableLoaded(ServerLevel level, BlockPos feet) {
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
        return HumanPathfinder.isSolidSafeFloor(level, feet.below()) || level.getBlockState(feet.below()).is(Blocks.MAGMA_BLOCK);
    }

    /** Height of the ground an NPC stands on in this cell. Fences, walls and closed gates reach half a block higher. */
    private static double groundTop(ServerLevel level, BlockPos feet) {
        BlockPos below = feet.below();
        VoxelShape floor = level.getBlockState(below).getCollisionShape(level, below);
        BlockState at = level.getBlockState(feet);
        boolean held = floor.isEmpty() || isClimbableBlock(at) || at.getFluidState().is(FluidTags.WATER);
        return held ? feet.getY() : below.getY() + floor.max(Direction.Axis.Y);
    }

    /** Safe ground one step from `from` in this column: level, one up or one down. Null: a wall, a fence, a pit or a danger. */
    static BlockPos groundNear(ServerLevel level, BlockPos from, BlockPos column) {
        for (int dy : new int[]{0, 1, -1}) {
            BlockPos feet = new BlockPos(column.getX(), from.getY() + dy, column.getZ());
            if (isWalkableLoaded(level, feet)) {
                boolean ok = !level.getBlockState(feet.below()).is(Blocks.MAGMA_BLOCK)
                        && H0NavigatorPolicy.canRise(groundTop(level, from), groundTop(level, feet));
                return ok ? feet : null;
            }
        }
        return null;
    }

    /** Lava, fire, cactus... right beside the feet or beside the floor. */
    private static boolean isHazardBeside(ServerLevel level, BlockPos feet) {
        for (int i = 0; i < 4; i++) {
            for (int dy = 0; dy >= -1; dy--) {
                BlockPos side = feet.offset(DIRS_8[i][0], dy, DIRS_8[i][1]);
                if (level.isLoaded(side) && HumanPathfinder.isDangerousBlock(level.getBlockState(side))) {
                    return true;
                }
            }
        }
        return false;
    }

    static BlockPos snapLoaded(ServerLevel level, BlockPos raw, int maxDy) {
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
        return findPathLoadedOnly(level, rawStart, rawGoal, maxNodes, hasWaterBreathing, avoidCell, serverTick, false);
    }

    /** onlyWalk: no jumps over gaps, no climbing down and no drop above 3, for callers that do not move with takeStep(). */
    public List<BlockPos> findPathLoadedOnly(
            ServerLevel level,
            BlockPos rawStart,
            BlockPos rawGoal,
            int maxNodes,
            boolean hasWaterBreathing,
            BlockPos avoidCell,
            long serverTick,
            boolean onlyWalk
    ) {
        reached = false;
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
        BlockPos start = standOf(level, rawStart);
        BlockPos goal = standNear(level, BlockPos.containing(sub[0], sub[1], sub[2]));
        if (start == null) {
            return List.of();
        }
        if (start.distManhattan(goal) <= 1) {
            reached = true;
            return List.of(goal);
        }
        PathSearch search = new PathSearch(level, start, goal, hasWaterBreathing, avoidCell, onlyWalk, false);
        while (search.expanded < cap) {
            if (search.expanded >= 160 && (search.expanded % 80 == 0) && !globalBudget.tryConsume(serverTick, 80)) {
                break;
            }
            if (!search.step()) {
                break;
            }
        }
        reached = search.found != null;
        return reconstruct(reached ? search.found : search.closest);
    }

    /** Where an NPC stands, also on the very edge of a block. */
    private static BlockPos standOf(ServerLevel level, BlockPos raw) {
        BlockPos start = snapLoaded(level, raw, 2);
        for (int i = 0; i < DIRS_8.length && start == null; i++) {
            BlockPos side = raw.offset(DIRS_8[i][0], 0, DIRS_8[i][1]);
            start = isWalkableLoaded(level, side) ? side : null;
        }
        return start;
    }

    private static BlockPos standNear(ServerLevel level, BlockPos raw) {
        BlockPos goal = snapLoaded(level, raw, 6);
        for (int i = 0; i < 4 && goal == null; i++) {
            goal = snapLoaded(level, raw.offset(DIRS_8[i][0], 0, DIRS_8[i][1]), 6);
        }
        return goal != null ? goal : raw; // in the air (a tower, a jump, a glider): get as close as the ground allows
    }

    /** A* that can stop after any cell and go on in a later tick. */
    private static final class PathSearch {
        private final ServerLevel level;
        private final BlockPos goal;
        private final BlockPos avoidCell;
        private final boolean hasWaterBreathing;
        private final boolean onlyWalk;
        private final boolean climbs; // may go straight up under the open sky, on blocks he sets himself
        private final PriorityQueue<Node> open = new PriorityQueue<>(Comparator.comparingDouble(n -> n.f));
        private final Map<Long, Double> bestG = new HashMap<>(1200);
        private Node closest;
        private double closestH;
        private Node found = null;
        private int expanded = 0;

        PathSearch(ServerLevel level, BlockPos start, BlockPos goal, boolean hasWaterBreathing, BlockPos avoidCell, boolean onlyWalk, boolean climbs) {
            this.level = level;
            this.goal = goal;
            this.avoidCell = avoidCell;
            this.hasWaterBreathing = hasWaterBreathing;
            this.onlyWalk = onlyWalk;
            this.climbs = climbs;
            closestH = heuristic(start, goal);
            closest = new Node(start, null, 0.0, closestH, NpcWaterHelper.isSubmergedHead(level, start) ? 1 : 0);
            open.add(closest);
            bestG.put(start.asLong(), 0.0);
        }

        /** Looks at one more cell. False when the goal is found or everything has been seen. */
        boolean step() {
            if (open.isEmpty()) {
                return false;
            }
            Node cur = open.poll();
            Double rec = bestG.get(cur.pos.asLong());
            if (rec != null && cur.g > rec + 1e-4) {
                return true;
            }
            expanded++;
            double h = heuristic(cur.pos, goal) + (cur.noReturn ? 8.0 : 0.0); // no jump into a pit just to stand a little closer
            if (h < closestH) {
                closestH = h;
                closest = cur;
            }
            if (cur.pos.distSqr(goal) <= 2.25) {
                found = cur;
                return false;
            }
            if (climbs) {
                addClimbs(cur);
            }

            // Vertical climbables (ladder, vine, scaffolding) & water swim-up
            BlockState curBs = level.getBlockState(cur.pos);
            boolean curClimb = isClimbableBlock(curBs);
            boolean curWater = curBs.getFluidState().is(FluidTags.WATER);
            BlockState floorBs = level.getBlockState(cur.pos.below());
            boolean wayDown = !onlyWalk && (curClimb || isClimbableBlock(floorBs)
                    || (floorBs.getBlock() instanceof TrapDoorBlock && isOpenablePassage(floorBs)));
            if (curClimb || curWater || wayDown) {
                for (BlockPos vert : new BlockPos[]{cur.pos.above(), cur.pos.below()}) {
                    if (!level.isLoaded(vert) || !isWalkableLoaded(level, vert)) continue;
                    if (avoidCell != null && vert.equals(avoidCell)) continue;
                    if (vert.getY() > cur.pos.getY() ? (curClimb || curWater) : wayDown) {
                        double cost = H0NavigatorPolicy.climbableStepCost(true);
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
                BlockPos next = findStepLoaded(level, cur.pos, dx, dz, diag, onlyWalk ? 3 : MAX_DROP);
                if (!onlyWalk && !diag && !curWater && (next == null || next.getY() < cur.pos.getY())) {
                    for (int gap = 1; gap <= H0NavigatorPolicy.MAX_LEAP_GAP; gap++) {
                        double cost = leapCost(level, cur.pos, dx, dz, gap);
                        if (cost < 0.0) break;
                        if (Double.isInfinite(cost)) continue;
                        BlockPos land = cur.pos.offset(dx * (gap + 1), 0, dz * (gap + 1));
                        double ng = cur.g + cost;
                        Double pg = bestG.get(land.asLong());
                        if (!land.equals(avoidCell) && (pg == null || ng + 1e-4 < pg)) {
                            bestG.put(land.asLong(), ng);
                            open.add(new Node(land, cur, ng, ng + heuristic(land, goal) * 1.05, 0));
                        }
                        break;
                    }
                }
                if (next == null) continue;
                if (avoidCell != null && next.equals(avoidCell)) continue;

                double stepCost = diag ? 1.414 : 1.0;
                int dy = next.getY() - cur.pos.getY();
                if (dy > 0) stepCost += 0.45;
                else if (dy < 0) stepCost += 0.20 * (-dy) + (dy < -3 ? 16.0 : 0.0); // more than three blocks hurt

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
                } else if (nFeet.is(Blocks.COBWEB) || level.getBlockState(next.above()).is(Blocks.COBWEB)) {
                    stepCost += 8.0; // cutting through takes as long as eight steps
                }
                if (level.getBlockState(next.below()).is(Blocks.MAGMA_BLOCK)) {
                    stepCost += 8.0; // hurts, but a few quick steps are better than no way at all
                } else if (isHazardBeside(level, next)) {
                    stepCost += 2.0;
                }

                double ng = cur.g + stepCost;
                Double pg = bestG.get(next.asLong());
                if (pg == null || ng + 1e-4 < pg) {
                    bestG.put(next.asLong(), ng);
                    open.add(new Node(next, cur, ng, ng + heuristic(next, goal) * 1.05, nextSub));
                }
            }
            return true;
        }

        private void addClimbs(Node cur) {
            BlockPos at = cur.pos;
            if (!level.getBlockState(at).isAir() || !HumanPathfinder.isSolidSafeFloor(level, at.below())
                    || level.getHeight(Heightmap.Types.MOTION_BLOCKING, at.getX(), at.getZ()) > at.getY()) {
                return;
            }
            for (int i = 0; i < 4; i++) {
                int x = at.getX() + DIRS_8[i][0];
                int z = at.getZ() + DIRS_8[i][1];
                if (!level.isLoaded(new BlockPos(x, at.getY(), z))) continue;
                BlockPos rim = new BlockPos(x, level.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, x, z), z);
                double ng = cur.g + H0NavigatorPolicy.climbCost(rim.getY() - at.getY());
                if (Double.isInfinite(ng) || !isWalkableLoaded(level, rim)) continue;
                Double pg = bestG.get(rim.asLong());
                if (pg == null || ng + 1e-4 < pg) {
                    bestG.put(rim.asLong(), ng);
                    open.add(new Node(rim, cur, ng, ng + heuristic(rim, goal) * 1.05, 0));
                }
            }
        }

        /** From the first cell to the goal; when the search ended early, up the best shaft it has seen. Empty: no way. */
        List<BlockPos> wayOut() {
            Node end = found;
            for (Node n : end == null ? open : List.<Node>of()) {
                if (n.parent != null && n.pos.getY() - n.parent.pos.getY() > 1 && (end == null || n.f < end.f)) end = n;
            }
            if (end == null) {
                return List.of();
            }
            List<BlockPos> path = reconstruct(end);
            Node first = end;
            while (first.parent != null) first = first.parent;
            path.add(0, first.pos);
            return path;
        }
    }

    static BlockPos findStepLoaded(ServerLevel level, BlockPos from, int dx, int dz, boolean diag) {
        return findStepLoaded(level, from, dx, dz, diag, 3);
    }

    private static BlockPos findStepLoaded(ServerLevel level, BlockPos from, int dx, int dz, boolean diag, int maxDrop) {
        double top = groundTop(level, from);
        BlockPos flat = from.offset(dx, 0, dz);
        if (isWalkableLoaded(level, flat)) {
            return H0NavigatorPolicy.canRise(top, groundTop(level, flat)) ? flat : null;
        }
        BlockPos up1 = flat.above();
        if (isPassableLoaded(level, from.above(2)) && isWalkableLoaded(level, up1)
                && H0NavigatorPolicy.canRise(top, groundTop(level, up1))) {
            return up1;
        }
        if (!diag && isPassableLoaded(level, flat) && isPassableLoaded(level, flat.above())) {
            for (int drop = 1; drop <= maxDrop; drop++) {
                BlockPos down = flat.below(drop);
                if (isWalkableLoaded(level, down)) {
                    boolean badLanding = drop > 1 && (isHazardBeside(level, down)
                            || level.getBlockState(down.below()).is(Blocks.POINTED_DRIPSTONE));
                    return badLanding ? null : down;
                }
                if (!isPassableLoaded(level, down)) {
                    return null; // e.g. a crust of magma over a cave
                }
            }
        }
        return null;
    }

    /** Cost of a running jump over `gap` blocks, infinite when there is nothing to land on yet, negative when the way is blocked. */
    private static double leapCost(ServerLevel level, BlockPos from, int dx, int dz, int gap) {
        BlockPos over = from.offset(dx * gap, 0, dz * gap);
        BlockPos land = over.offset(dx, 0, dz);
        if (!isPassableLoaded(level, from.above(2)) || isWalkableLoaded(level, over)
                || !isPassableLoaded(level, over) || !isPassableLoaded(level, over.above()) || !isPassableLoaded(level, over.above(2))) {
            return -1.0;
        }
        if (!isWalkableLoaded(level, land) || !isPassableLoaded(level, land.above(2))
                || groundTop(level, land) > groundTop(level, from) + 0.1) {
            return Double.POSITIVE_INFINITY;
        }
        boolean lava = isHazardBeside(level, land);
        for (int dy = 1; dy <= 4; dy++) {
            BlockPos deep = over.below(dy);
            lava |= level.isLoaded(deep) && HumanPathfinder.isDangerousBlock(level.getBlockState(deep));
        }
        double cost = H0NavigatorPolicy.leapCost(gap, lava);
        return Double.isInfinite(cost) ? -1.0 : cost;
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

    /** Opens doors, fence gates, and trapdoors ahead of the bot and queues them to be closed behind it. */
    public boolean openAndTrackDoors(ServerLevel level, ServerPlayer bot, float yawDeg, long serverTick) {
        double rad = Math.toRadians(yawDeg);
        double fx = -Math.sin(rad);
        double fz = Math.cos(rad);
        boolean opened = false;
        for (double dist : new double[]{0.9, 1.4}) {
            for (double dy : new double[]{0.2, 1.1}) {
                opened |= openPassage(level, bot, BlockPos.containing(bot.getX() + fx * dist, bot.getY() + dy, bot.getZ() + fz * dist), serverTick);
            }
        }
        return opened;
    }

    private boolean openPassage(ServerLevel level, ServerPlayer bot, BlockPos pos, long serverTick) {
        if (!level.isLoaded(pos)) return false;
        BlockState bs = level.getBlockState(pos);
        if (!isOpenablePassage(bs) || !bs.hasProperty(BlockStateProperties.OPEN) || bs.getValue(BlockStateProperties.OPEN)) {
            return false;
        }
        if (!EditGuard.mayUse(level, pos, HumanAiMod.MANAGER.employerOf(bot))) return false;
        level.setBlock(pos, bs.setValue(BlockStateProperties.OPEN, true), 10);
        doorCloses.recordOpened(level.dimension().identifier().toString(), pos.getX(), pos.getY(), pos.getZ(), serverTick);
        return true;
    }

    /**
     * Keys for the next cell of a path, shared by every NPC on foot: walks, jumps up and over gaps, climbs, slides down,
     * and slows down beside lava and in front of a drop. Returns true when a jump was started.
     */
    boolean takeStep(
            ServerPlayer bot, EntityPlayerActionPack pack, NpcWaterHelper.WaterTracker keys,
            List<BlockPos> path, int index, boolean sprint, boolean hurry, boolean swimUp, boolean jumpReady, long serverTick
    ) {
        ServerLevel level = bot.level();
        BlockPos wp = index < path.size() ? path.get(index) : null;
        double dx = wp == null ? 0.0 : wp.getX() + 0.5 - bot.getX();
        double dz = wp == null ? 0.0 : wp.getZ() + 0.5 - bot.getZ();
        double away = Math.hypot(dx, dz);
        boolean lower = wp != null && wp.getY() < bot.getY() - 0.5;
        boolean climbUp = wp != null && bot.onClimbable() && wp.getY() > bot.getY() + 0.05;
        // Down a ladder: pushing against the shaft would climb it again. Falling onto the right cell: pushing on would leave it.
        boolean swimming = bot.isInWater() || bot.isInLava();
        boolean letDown = wp != null && !swimming && !bot.onGround()
                && wp.getY() < bot.getY() - (bot.onClimbable() ? 0.1 : 1.3) && (bot.onClimbable() || away < 0.6);
        boolean careful = wp == null || isHazardBeside(level, wp) || wp.getY() <= bot.getY() - 1.9
                || (index + 1 < path.size() && path.get(index + 1).getY() <= bot.getY() - 1.9); // no plan yet: no sprint into the unknown
        if (wp != null && away < 1.6 && Math.abs(wp.getY() - bot.getY()) < 2.5) {
            openPassage(level, bot, wp, serverTick);
            if (lower && away < 0.6 && openPassage(level, bot, bot.blockPosition().below(), serverTick)) { // the trapdoor it stands on
                return false;
            }
        }

        pack.setSneaking(lower && away < 0.6 && (level.getBlockState(bot.blockPosition()).is(Blocks.SCAFFOLDING)
                || level.getBlockState(bot.blockPosition().below()).is(Blocks.SCAFFOLDING)));
        boolean noWay = wp == null && !swimming && isUnsafeGroundAhead(bot, bot.getYRot(), 3)
                && !level.getBlockState(stepAhead(bot, bot.getYRot()).below()).getFluidState().is(FluidTags.WATER);
        pack.setForward(noWay || letDown || (climbUp && away < 0.3) ? 0.0f : 1.0f);
        pack.setStrafing(0.0f);
        BlockPos from = index > 0 && index <= path.size() ? path.get(index - 1) : bot.blockPosition();
        // A long jump needs the run-up. At an edge without a way a sprint would turn the next jump into a leap down
        pack.setSprinting(!noWay && ((sprint && !careful) || (wp != null && from.distChessboard(wp) > 2)));

        NpcWaterHelper.setSwimUp(bot, pack, keys, swimUp && swimming);
        if (climbUp && !swimming) {
            Vec3 v = bot.getDeltaMovement();
            bot.setDeltaMovement(v.x, CLIMB_SPEED, v.z);
            return false;
        }
        if (swimming || !bot.onGround()) {
            return false;
        }
        boolean leap = away > 1.6 && !lower
                && isGap(level, BlockPos.containing(bot.getX() + dx / away * 0.45, bot.getY() - 0.6, bot.getZ() + dz / away * 0.45));
        boolean stepUp = wp != null && groundTop(level, wp) > bot.getY() + 0.65; // lower edges are walked up without a jump
        // Only a clear, level line lets advance() pick a cell this far away: room for a sprint jump
        boolean catchUp = hurry && sprint && !careful && !lower && !stepUp && away > 5.0 && away < LOOK_AHEAD + 1.0;
        if (leap || (jumpReady && (stepUp || catchUp || bot.horizontalCollision))) {
            pack.start(EntityPlayerActionPack.ActionType.JUMP, EntityPlayerActionPack.Action.once());
            return true;
        }
        return false;
    }

    static BlockPos stepAhead(ServerPlayer bot, double yawDeg) {
        double rad = Math.toRadians(yawDeg);
        return BlockPos.containing(bot.getX() - Math.sin(rad) * 1.25, bot.getY() + 0.1, bot.getZ() + Math.cos(rad) * 1.25);
    }

    /** Something that hurts, or no floor within {@code reach} blocks below the feet, one step ahead. */
    static boolean isUnsafeGroundAhead(ServerPlayer bot, double yawDeg, int reach) {
        ServerLevel level = bot.level();
        BlockPos ahead = stepAhead(bot, yawDeg);
        for (int dy = 0; dy <= reach; dy++) {
            BlockPos pos = ahead.below(dy);
            BlockState bs = level.getBlockState(pos);
            if (HumanPathfinder.isDangerousBlock(bs)) {
                return true;
            }
            if (!bs.getCollisionShape(level, pos).isEmpty()) {
                return false;
            }
        }
        return true;
    }

    private static boolean isGap(ServerLevel level, BlockPos floor) {
        return level.isLoaded(floor) && !HumanPathfinder.isSolidSafeFloor(level, floor);
    }

    /** False while in the air: a search from there would start in the gap below and turn the jump around. */
    /** Whose feet are on the ground: those of his horse, when he rides one. The rider himself sits a block higher. */
    static Entity walker(ServerPlayer bot) {
        return bot.getVehicle() instanceof net.minecraft.world.entity.LivingEntity mount ? mount : bot;
    }

    static boolean maySearch(ServerPlayer bot, List<BlockPos> path, int index) {
        return index >= path.size() || walker(bot).onGround() || bot.isInWater() || bot.isInLava() || bot.onClimbable();
    }

    /** Next cell to walk to: on once this one is reached (no corner is cut beside a hazard or a door), further on open ground. */
    static int advance(ServerPlayer bot, List<BlockPos> path, int index) {
        ServerLevel level = bot.level();
        Entity feet = walker(bot);
        while (index < path.size()) {
            BlockPos wp = path.get(index);
            double away = Math.hypot(wp.getX() + 0.5 - feet.getX(), wp.getZ() + 0.5 - feet.getZ());
            boolean tight = isHazardBeside(level, wp) || isOpenablePassage(level.getBlockState(wp))
                    || (index + 1 < path.size() && isOpenablePassage(level.getBlockState(path.get(index + 1))));
            if (away >= (feet != bot ? 1.0 : tight ? 0.35 : 0.75) || Math.abs(wp.getY() - feet.getY()) > 1.25
                    || (feet.onGround() && groundTop(level, wp) > feet.getY() + 0.65)) { // still below the step
                break;
            }
            index++;
        }
        int far = index + 4;
        return far < path.size() && isOpenLine(level, bot, path, index, far) ? far : index;
    }

    /** Straight, level and harmless from the NPC to a later cell: people do not follow a grid. */
    private static boolean isOpenLine(ServerLevel level, ServerPlayer bot, List<BlockPos> path, int index, int far) {
        BlockPos end = path.get(far);
        for (int i = index; i < far; i++) {
            if (path.get(i).getY() != end.getY()) return false;
        }
        double dx = end.getX() + 0.5 - bot.getX();
        double dz = end.getZ() + 0.5 - bot.getZ();
        double len = Math.hypot(dx, dz);
        if (len > LOOK_AHEAD || len < 1.0 || bot.getY() < end.getY() - 0.6 || bot.getY() > end.getY() + 1.3) return false;
        double top = groundTop(level, end);
        for (double s = 0.5; s < len; s += 0.5) {
            for (double side = -0.35; side < 0.5; side += 0.7) {
                BlockPos cell = BlockPos.containing(bot.getX() + (dx * s - dz * side) / len, end.getY(), bot.getZ() + (dz * s + dx * side) / len);
                BlockState at = level.isLoaded(cell) ? level.getBlockState(cell) : null;
                if (at == null || !at.getFluidState().isEmpty() || at.is(Blocks.COBWEB) || isOpenablePassage(at) || isClimbableBlock(at)
                        || !isWalkableLoaded(level, cell) || Math.abs(groundTop(level, cell) - top) > 0.6 || isHazardBeside(level, cell)) {
                    return false;
                }
            }
        }
        return true;
    }

    /** True while water or a ladder moves the NPC up and down; bobbing at the surface is no progress. */
    static boolean movesVertically(ServerPlayer bot) {
        return bot.onClimbable() || bot.isEyeInFluid(FluidTags.WATER);
    }

    /**
     * One tick of looking for and following the way out of a cave, for every walker. {@code path} and {@code index} are what he follows now;
     * on ROUTE he has to follow {@code way.route}.
     */
    WayStep wayOut(ServerPlayer bot, WayOut way, List<BlockPos> path, int index, Vec3 goal, int stuckTicks, long serverTick) {
        Vec3 at = bot.position();
        if (!way.openEnd) {
            way.lost.reset(); // a detour is no reason to worry while the way is known
        }
        way.lost.update(at.x, at.y, at.z, goal.x, goal.y, goal.z);
        if (way.route != null) {
            if (path == way.route && index < path.size()) {
                if (index > way.routeIndex || at.y > way.routeTop + 0.5) {
                    way.routeIndex = index;
                    way.routeTop = at.y;
                    way.routeTick = serverTick;
                }
                if (serverTick - way.routeTick <= H0NavigatorPolicy.WAY_OUT_STALL_TICKS) {
                    return WayStep.ROUTE;
                }
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] NAV_WAY {} stalled at={} step={}/{} from={} to={}", bot.getScoreboardName(),
                        bot.position(), index, path.size(), path.get(Math.max(0, index - 1)).toShortString(), path.get(index).toShortString());
            } else if (path == way.route) { // out
                way.seekTick = -100000L;
                way.lost.reset();
            }
            way.route = null;
        }
        if (way.search != null) {
            if (serverTick != seekersTick) {
                seekersBefore = seekers;
                seekers = 0;
                seekersTick = serverTick;
            }
            seekers++;
            int nodes = H0NavigatorPolicy.wayOutShare(seekersBefore, wayOutBudget.remaining(serverTick));
            boolean more = way.search.expanded < H0NavigatorPolicy.WAY_OUT_NODES
                    && serverTick - way.seekTick < H0NavigatorPolicy.WAY_OUT_THINK_TICKS;
            if (more && globalBudget.tryConsume(serverTick, nodes) && wayOutBudget.tryConsume(serverTick, nodes)) {
                for (int i = 0; i < nodes && more; i++) more = way.search.step();
            }
            if (more) {
                return WayStep.THINK;
            }
            List<BlockPos> found = way.search.wayOut();
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] NAV_WAY {} steps={} cells={} ticks={}",
                    bot.getScoreboardName(), found.size(), way.search.expanded, serverTick - way.seekTick);
            way.search = null;
            if (!found.isEmpty()) {
                way.route = found;
                way.routeIndex = 0;
                way.routeTop = at.y;
                way.routeTick = serverTick;
                return WayStep.ROUTE;
            }
        }
        if (!way.openEnd || bot.isPassenger()) {
            return WayStep.NONE;
        }
        BlockPos goalBlock = BlockPos.containing(goal);
        long sinceSeek = way.seekGoal != null && way.seekGoal.distSqr(goalBlock) > 256.0 ? Long.MAX_VALUE : serverTick - way.seekTick;
        if (H0NavigatorPolicy.shouldSeekWayOut(way.lost.ticks(), stuckTicks, sinceSeek) && maySearch(bot, path, index)) {
            BlockPos start = standOf(bot.level(), bot.blockPosition());
            way.seekTick = serverTick;
            way.seekGoal = goalBlock;
            if (start != null) {
                way.search = new PathSearch(bot.level(), start, wayOutGoal(bot.level(), start, goalBlock),
                        NpcWaterHelper.hasWaterBreathing(bot), null, false, true);
                return WayStep.THINK;
            }
        }
        return way.lost.ticks() >= H0NavigatorPolicy.LOST_RESCUE_TICKS ? WayStep.RESCUE : WayStep.NONE;
    }

    /** Notes what the short search that just ran has brought. True when its path leads all the way. */
    boolean foundWay(WayOut way, boolean onRoute) {
        if (!onRoute || reached) {
            way.openEnd = !reached;
        }
        return reached;
    }

    /** The goal itself, or for a long journey the open ground on the way there. */
    private static BlockPos wayOutGoal(ServerLevel level, BlockPos start, BlockPos goal) {
        double[] sub = H0NavigatorPolicy.computeSubGoal(start.getX(), start.getY(), start.getZ(), goal.getX(), goal.getY(), goal.getZ(),
                H0NavigatorPolicy.MAX_LEG_LEN);
        BlockPos leg = BlockPos.containing(sub[0], sub[1], sub[2]);
        if ((leg.getX() == goal.getX() && leg.getZ() == goal.getZ()) || level.dimensionType().hasCeiling()) {
            return standNear(level, leg);
        }
        return level.isLoaded(leg)
                ? new BlockPos(leg.getX(), level.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, leg.getX(), leg.getZ()), leg.getZ()) : leg;
    }

    void standStill(ServerPlayer bot, EntityPlayerActionPack pack, NpcWaterHelper.WaterTracker keys) {
        pack.setForward(0.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(false);
        NpcWaterHelper.setSwimUp(bot, pack, keys, bot.isInWater() || bot.isInLava());
    }

    /** Straight up to the next cell of the way out, block by block. True while he is at it. */
    boolean climb(ServerPlayer bot, EntityPlayerActionPack pack, NavSession sess, List<BlockPos> path, int index, HumanAiManager manager, long serverTick) {
        if (path != sess.way.route || index < 1 || index >= path.size()) {
            return false;
        }
        BlockPos base = path.get(index - 1);
        BlockPos rim = path.get(index);
        double x = base.getX() + 0.5;
        double z = base.getZ() + 0.5;
        if (rim.getY() - base.getY() < 2 || bot.getY() > rim.getY() - 0.3 || Math.hypot(x - bot.getX(), z - bot.getZ()) > 1.2) {
            return false;
        }
        standStill(bot, pack, sess.waterTracker);
        if (serverTick - sess.way.climbTick < CLIMB_BLOCK_TICKS || !(bot.onGround() || bot.onClimbable())) {
            return true;
        }
        sess.way.climbTick = serverTick;
        ServerLevel level = bot.level();
        BlockPos feet = new BlockPos(base.getX(), bot.blockPosition().getY(), base.getZ());
        if (!isPassableLoaded(level, feet.above(2))) {
            return true; // somebody closed the shaft: given up after a while
        }
        bot.setPos(x, bot.getY(), z);
        if (sess.way.climber != null) {
            sess.way.climber.run();
        } else if (manager.placeTempBlock(level, feet, Blocks.OAK_PLANKS.defaultBlockState(), 160)) {
            bot.setPos(x, feet.getY() + 1.02, z);
            bot.setDeltaMovement(Vec3.ZERO);
            bot.fallDistance = 0.0f;
            level.sendParticles(ParticleTypes.CLOUD, x, feet.getY() + 1.0, z, 4, 0.2, 0.1, 0.2, 0.02);
        }
        return true;
    }

    /** Closes what an NPC opened as soon as nobody stands in it: no monster comes in, no animal gets out. Long.MAX_VALUE: all of it now. */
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
            if (serverTick != Long.MAX_VALUE && !level.getEntitiesOfClass(net.minecraft.world.entity.LivingEntity.class,
                    new net.minecraft.world.phys.AABB(pos).inflate(0.05), net.minecraft.world.entity.LivingEntity::isAlive).isEmpty()) {
                doorCloses.postpone(dk, serverTick);
                continue;
            }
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
        boolean verticalMode = movesVertically(bot);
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
        switch (wayOut(bot, sess.way, sess.navPath, sess.navIndex, goal, effStuck, serverTick)) {
            case THINK -> {
                standStill(bot, pack, sess.waterTracker);
                return false;
            }
            case ROUTE -> {
                if (sess.navPath != sess.way.route) {
                    dismountAndRemoveTempMount(bot, sess);
                    sess.navPath = sess.way.route;
                    sess.navIndex = 0;
                    sess.lastPathGoal = BlockPos.containing(goal);
                }
                sess.resetStuck();
                effStuck = 0;
            }
            case RESCUE -> {
                if (manager.isNavBlinkReady(botKey) && rescue(bot, sess, goal, ownerLower, manager)) {
                    return false;
                }
            }
            case NONE -> {
            }
        }
        boolean onRoute = sess.navPath == sess.way.route;
        boolean blinkReady = manager.isNavBlinkReady(botKey);
        // Climbing onto a temporary block does not help at the edge of a pit or lava, it only pushes the NPC in
        boolean atEdge = effStuck >= H0NavigatorPolicy.STUCK_STEP_TICKS && bot.onGround()
                && isUnsafeGroundAhead(bot, bot.getYRot(), 3);
        H0NavigatorPolicy.UnstuckTier tier = H0NavigatorPolicy.selectUnstuckTier(effStuck, sess.unstuckTier, blinkReady, atEdge);

        if (tier != H0NavigatorPolicy.UnstuckTier.NONE) {
            if (executeUnstuckTier(bot, sess, goal, tier, ownerLower, manager, serverTick)) {
                return false;
            }
        }

        // Multi-leg chunk-loaded-only path refresh
        BlockPos goalBlock = BlockPos.containing(goal);
        boolean goalMoved = sess.lastPathGoal == null || sess.lastPathGoal.distSqr(goalBlock) > 6.25;
        boolean legDone = !sess.navPath.isEmpty() && sess.navIndex >= sess.navPath.size();
        // At the end of a leg the next search still waits a moment: an unreachable goal would search every tick
        // On the way out only a goal that has moved is worth another look, and only a path that gets there replaces the way
        if (maySearch(bot, sess.navPath, sess.navIndex) && (!onRoute || (goalMoved && serverTick % 40L == 0L)) && H0NavigatorPolicy.shouldRepath(
                sess.navPath.isEmpty(), goalMoved || legDone, serverTick - sess.lastPathTick, botKey.hashCode())) {
            List<BlockPos> found = findPathLoadedOnly(
                    level, bot.blockPosition(), goalBlock, 1000,
                    NpcWaterHelper.hasWaterBreathing(bot), sess.avoidCell, serverTick
            );
            sess.lastPathTick = serverTick; // also after an empty result, so a failing search does not repeat every tick
            if (foundWay(sess.way, onRoute) || (!onRoute && (!found.isEmpty() || legDone))) {
                sess.navPath = found;
                sess.navIndex = 0;
                sess.lastPathGoal = goalBlock;
            }
        }

        sess.navIndex = advance(bot, sess.navPath, sess.navIndex);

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

        if (climb(bot, pack, sess, sess.navPath, sess.navIndex, manager, serverTick)) {
            return false;
        }
        if (takeStep(bot, pack, sess.waterTracker, sess.navPath, sess.navIndex, sprint && dist > 4.5, sess.hurry, true,
                sess.jumpCooldownTicks == 0, serverTick)) {
            sess.jumpCooldownTicks = 7;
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
                return rescue(bot, sess, sess.rescueAnchor != null ? sess.rescueAnchor : goal, ownerLower, manager);
            }
            default -> {
                return false;
            }
        }
    }

    /** Dry ground beside the anchor, never inside the person there. */
    private static BlockPos rescueSpot(ServerLevel level, BlockPos anchor) {
        for (int[] d : DIRS_8) {
            BlockPos side = snapLoaded(level, anchor.offset(d[0], 0, d[1]), 1);
            if (side != null && HumanPathfinder.isDryWalkableStand(level, side) && !isHazardBeside(level, side)) {
                return side;
            }
        }
        BlockPos spot = snapLoaded(level, anchor, 3);
        return spot != null && HumanPathfinder.isDryWalkableStand(level, spot) ? spot : null;
    }

    boolean rescue(ServerPlayer bot, NavSession sess, Vec3 anchor, String ownerLower, HumanAiManager manager) {
        ServerLevel level = bot.level();
        dismountAndRemoveTempMount(bot, sess);
        BlockPos targetPos = rescueSpot(level, BlockPos.containing(anchor));
        if (targetPos == null || isBlockedByOwnership(level, targetPos, ownerLower, manager)) {
            targetPos = snapLoaded(level, bot.blockPosition(), 3);
        }
        if (targetPos == null || isBlockedByOwnership(level, targetPos, ownerLower, manager)) {
            return false;
        }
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
        manager.recordTeleport(bot.getScoreboardName(), HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK);
        sess.resetStuck();
        sess.resetPath();
        sess.way.reset();
        return true;
    }

    public static ServerLevel findLevel(MinecraftServer server, ResourceKey<Level> dim) {
        return server.getLevel(dim);
    }
}
