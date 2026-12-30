package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.helpers.EntityPlayerActionPack;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundSource;
import net.minecraft.tags.BlockTags;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntitySpawnReason;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.item.component.SwingAnimation;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.SlabBlock;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Small life signs for idle merchants and friendly patrol NPCs while a real player is near: glances, gestures, short
 * strolls, tapping nearby blocks and sitting down. Never changes the world. Decisions live in {@link NpcIdlePolicy}.
 */
public final class NpcIdleLife {

    private static final boolean ENABLED = NpcIdlePolicy.parseEnabled(System.getenv("MC1_NPC_IDLE_LIFE"));
    private static final String SEAT_TAG = "mc1_seat";
    private static final int PATH_NODES = 160;
    private static final long FORGET_TICKS = 1200L;

    private static final class Session {
        final Random rng;
        final boolean strolls;
        final NpcIdlePolicy.Cooldowns cooldowns = new NpcIdlePolicy.Cooldowns();
        ServerPlayer bot;
        long lastDriven;
        long nextDecision;
        long pausedUntil;
        long nextCheck;
        long nextScan;
        long talkUntil;
        UUID talkTo;
        boolean standStill = true;
        Vec3 home;
        double playerDist = Double.POSITIVE_INFINITY;
        UUID nearestPlayer;

        NpcIdlePolicy.Activity activity = NpcIdlePolicy.Activity.NONE;
        long actionTick;
        long endTick;
        boolean crouchGesture;
        float yaw;
        float pitch;
        List<BlockPos> path = List.of();
        int pathIndex;
        int stuckTicks;
        int jumpCooldown;
        Vec3 lastPos;
        BlockPos target;
        Entity seat;
        Vec3 standPos;
        BlockPos support;
        BlockState supportState;

        Session(String key, boolean strolls, long tick) {
            this.rng = new Random(key.hashCode());
            this.strolls = strolls;
            this.nextDecision = tick + rng.nextInt(NpcIdlePolicy.DECISION_TICKS);
        }

        boolean acting() {
            return activity != NpcIdlePolicy.Activity.NONE;
        }

        boolean walking() {
            return !path.isEmpty();
        }
    }

    private final Map<String, Session> sessions = new ConcurrentHashMap<>();

    // =========================================================================
    // Hooks
    // =========================================================================

    /** Drives idle merchants and ends the activity of every NPC that something else took over. */
    public void tick(MinecraftServer server, Set<String> merchants, Set<String> walkRequests, HumanAiManager manager, long tick) {
        if (!ENABLED) {
            return;
        }
        for (String key : merchants) {
            Session s = session(server, key, true, tick);
            if (walkRequests.contains(key)) {
                stop(s);
                s.home = null;
                s.nextDecision = tick + NpcIdlePolicy.DECISION_TICKS;
                continue;
            }
            if (!s.acting() && tick >= s.talkUntil && tick < s.nextDecision) {
                continue;
            }
            ServerPlayer bot = manager.findOnlinePlayer(server, key);
            if (bot == null || bot.isRemoved() || !bot.isAlive()) {
                stop(s);
                s.nextDecision = tick + NpcIdlePolicy.DECISION_TICKS;
                continue;
            }
            s.bot = bot;
            boolean busy = manager.getBuilderManager().isManagedBuilder(key)
                    || WorkerContractManager.isProtectedWorkerEntity(bot)
                    || manager.isWaterGuardActive(key);
            drive(s, manager, busy, tick);
        }
        for (Map.Entry<String, Session> e : sessions.entrySet()) {
            Session s = e.getValue();
            long idleFor = tick - s.lastDriven;
            if (idleFor > 1L && s.acting()) {
                finish(s, tick);
            }
            if (idleFor > FORGET_TICKS) {
                sessions.remove(e.getKey());
            }
        }
    }

    /** @return true when idle life controls this patrol NPC this tick, false to let it wander. */
    public boolean tickPatrol(ServerPlayer bot, HumanAiState state, HumanAiManager manager, long tick) {
        if (!ENABLED) {
            return false;
        }
        Session s = session(bot.level().getServer(), state.key, false, tick);
        s.bot = bot;
        boolean busy = state.duelMode
                || (tick - state.lastHitByRealPlayerTick) < NpcIdlePolicy.QUIET_AFTER_DANGER_TICKS;
        boolean held = drive(s, manager, busy, tick);
        if (held) {
            if (!s.acting()) {
                halt(bot);
            }
            state.currentYaw = bot.getYRot();
            state.currentPitch = bot.getXRot();
        }
        return held;
    }

    /** True while idle life or a conversation decides where this merchant looks. */
    public boolean ownsGaze(String key, long tick) {
        Session s = sessions.get(key);
        if (s == null) {
            return false;
        }
        return (tick < s.talkUntil && s.talkTo != null)
                || (s.acting() && s.activity != NpcIdlePolicy.Activity.SIT && s.activity != NpcIdlePolicy.Activity.GESTURE);
    }

    /** Conversation started: drop everything and, when a speaker is given, keep facing them. */
    public void noteTalk(String botName, UUID speaker, long tick) {
        Session s = sessions.get(botName.toLowerCase(Locale.ROOT));
        if (s != null) {
            stop(s);
            s.talkTo = speaker;
            s.talkUntil = tick + NpcIdlePolicy.TALK_HOLD_TICKS;
        }
    }

    /** Danger: stop at once and stay alert for a while. */
    public void interrupt(String key, long tick) {
        Session s = sessions.get(key);
        if (s != null) {
            stop(s);
            s.talkUntil = 0L;
            s.pausedUntil = tick + NpcIdlePolicy.QUIET_AFTER_DANGER_TICKS;
        }
    }

    /** The NPC leaves or dies: its seat must be gone before the player entity is saved. */
    public void release(String key) {
        Session s = sessions.remove(key);
        if (s != null) {
            stop(s);
        }
    }

    public void onServerStopping(MinecraftServer server) {
        for (String key : new ArrayList<>(sessions.keySet())) {
            release(key);
        }
        sweepSeats(server);
    }

    /** Discards seats left behind by a crash. */
    /** After a crash a bot can be restored sitting on a seat no session knows about. */
    static void leaveStraySeat(ServerPlayer bot) {
        Entity seat = bot.getVehicle();
        if (seat != null && seat.entityTags().contains(SEAT_TAG)) {
            bot.stopRiding();
            seat.discard();
        }
    }

    public void sweepSeats(MinecraftServer server) {
        List<Entity> orphans = new ArrayList<>();
        for (ServerLevel level : server.getAllLevels()) {
            for (Entity e : level.getAllEntities()) {
                if (e.entityTags().contains(SEAT_TAG) && sessions.values().stream().noneMatch(s -> s.seat == e)) {
                    orphans.add(e);
                }
            }
        }
        for (Entity e : orphans) {
            e.ejectPassengers();
            e.discard();
        }
    }

    // =========================================================================
    // State machine
    // =========================================================================

    private Session session(MinecraftServer server, String key, boolean strolls, long tick) {
        Session s = sessions.get(key);
        if (s == null) {
            sweepSeats(server);
            s = new Session(key, strolls, tick);
            sessions.put(key, s);
        }
        s.lastDriven = tick;
        return s;
    }

    /** @return true while the NPC is acting, talking or standing still because nobody is around. */
    private boolean drive(Session s, HumanAiManager manager, boolean busy, long tick) {
        ServerPlayer bot = s.bot;
        if (busy) {
            if (s.acting()) {
                finish(s, tick);
            }
            return false;
        }
        if (tick < s.talkUntil) {
            ServerPlayer speaker = s.talkTo == null ? null : bot.level().getServer().getPlayerList().getPlayer(s.talkTo);
            if (speaker != null && speaker.level() == bot.level()) {
                turnTo(bot, speaker.getEyePosition(), 20.0f);
            }
            return true;
        }
        if (s.acting()) {
            if (tick >= s.nextCheck) {
                s.nextCheck = tick + (s.walking() ? 5 : NpcIdlePolicy.DECISION_TICKS);
                findNearestPlayer(s, manager);
                if (NpcIdlePolicy.mustStop(s.walking(), situation(s))) {
                    finish(s, tick);
                    return true;
                }
            }
            if (!perform(s, tick)) {
                finish(s, tick);
            }
            return true;
        }
        if (tick < s.nextDecision) {
            return s.standStill;
        }
        s.nextDecision = tick + NpcIdlePolicy.DECISION_TICKS;
        findNearestPlayer(s, manager);
        s.standStill = !NpcIdlePolicy.isPlayerNear(s.playerDist);
        if (s.standStill || tick < s.pausedUntil || (!bot.onGround() && !bot.isPassenger())) {
            return s.standStill;
        }
        if (s.home == null || !s.strolls || bot.position().distanceTo(s.home) > NpcIdlePolicy.REHOME_DISTANCE) {
            s.home = bot.position();
        }
        NpcIdlePolicy.Activity a = NpcIdlePolicy.choose(situation(s), s.cooldowns, tick, s.rng.nextDouble());
        if (a == NpcIdlePolicy.Activity.NONE) {
            return false;
        }
        s.cooldowns.start(a, tick);
        if (!plan(s, a, manager, tick)) {
            return false;
        }
        halt(bot);
        s.activity = a;
        s.actionTick = tick;
        s.endTick = tick + (s.walking() ? NpcIdlePolicy.WALK_TIMEOUT_TICKS : NpcIdlePolicy.durationTicks(a, s.rng.nextDouble()));
        s.nextCheck = tick + 5;
        s.stuckTicks = 0;
        s.lastPos = null;
        return true;
    }

    private static NpcIdlePolicy.Situation situation(Session s) {
        double homeDist = s.home == null ? 0.0 : s.bot.position().distanceTo(s.home);
        boolean mounted = s.bot.isPassenger() && s.bot.getVehicle() != s.seat;
        return new NpcIdlePolicy.Situation(s.playerDist, homeDist, false, false, s.strolls, mounted);
    }

    private static void findNearestPlayer(Session s, HumanAiManager manager) {
        s.playerDist = Double.POSITIVE_INFINITY;
        s.nearestPlayer = null;
        for (ServerPlayer p : s.bot.level().players()) {
            if (p.isSpectator() || !p.isAlive() || manager.isFakeOrManagedPlayer(p)) {
                continue;
            }
            double d = s.bot.distanceTo(p);
            if (d < s.playerDist) {
                s.playerDist = d;
                s.nearestPlayer = p.getUUID();
            }
        }
    }

    /** Prepares path and target; false when there is nothing suitable nearby. */
    private boolean plan(Session s, NpcIdlePolicy.Activity a, HumanAiManager manager, long tick) {
        ServerPlayer bot = s.bot;
        ServerLevel level = bot.level();
        s.path = List.of();
        s.pathIndex = 0;
        s.target = null;
        switch (a) {
            case GLANCE -> {
                s.yaw = bot.getYRot() + (s.rng.nextFloat() - 0.5f) * 160.0f;
                s.pitch = (s.rng.nextFloat() - 0.5f) * 30.0f;
                return true;
            }
            case GESTURE -> {
                s.crouchGesture = s.rng.nextBoolean();
                return true;
            }
            case STROLL -> {
                for (int i = 0; i < 4; i++) {
                    double[] off = NpcIdlePolicy.strollOffset(s.rng.nextDouble(), s.rng.nextDouble());
                    BlockPos goal = BlockPos.containing(s.home.x + off[0], s.home.y, s.home.z + off[1]);
                    if (isWalkCell(level, goal)) {
                        return walkTo(s, goal, manager, tick);
                    }
                }
                return false;
            }
            case RETURN_HOME -> {
                return walkTo(s, BlockPos.containing(s.home), manager, tick);
            }
            case INTERACT -> {
                s.target = scan(s, false, tick);
                return s.target != null && approach(s, manager, tick);
            }
            case SIT -> {
                s.target = scan(s, true, tick);
                if (s.target != null && approach(s, manager, tick)) {
                    return true;
                }
                s.target = null;
                BlockPos feet = bot.blockPosition();
                return isWalkCell(level, feet) && (!isNarrow(level, feet) || isAtHome(s, feet));
            }
            default -> {
                return true;
            }
        }
    }

    /** One tick of the current activity; false when it is over. */
    private boolean perform(Session s, long tick) {
        ServerPlayer bot = s.bot;
        if (tick >= s.endTick) {
            return false;
        }
        if (s.walking()) {
            if (s.pathIndex < s.path.size()) {
                return stepAlongPath(s);
            }
            if (s.activity == NpcIdlePolicy.Activity.STROLL || s.activity == NpcIdlePolicy.Activity.RETURN_HOME) {
                return false;
            }
            s.path = List.of();
            halt(bot);
            s.actionTick = tick;
            s.endTick = tick + NpcIdlePolicy.durationTicks(s.activity, s.rng.nextDouble());
        }
        long age = tick - s.actionTick;
        switch (s.activity) {
            case GLANCE -> turn(bot, s.yaw, s.pitch, 8.0f);
            case LOOK_PLAYER -> {
                ServerPlayer p = s.nearestPlayer == null ? null : bot.level().getServer().getPlayerList().getPlayer(s.nearestPlayer);
                if (p == null || p.level() != bot.level()) {
                    return false;
                }
                turnTo(bot, p.getEyePosition(), 10.0f);
            }
            case GESTURE -> {
                if (s.crouchGesture) {
                    sneak(bot, (age / 6) % 2 == 0);
                } else if (age == 1 || age == 13) {
                    bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                }
            }
            case INTERACT -> {
                turnTo(bot, Vec3.atCenterOf(s.target), 12.0f);
                if (age == 15) {
                    BlockState bs = bot.level().getBlockState(s.target);
                    if (!NpcIdlePolicy.isInteresting(blockPath(bs))) {
                        return false;
                    }
                    bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                    bs.getSounds(bot.level()).hitSound().ifPresent(sound ->
                            bot.level().playSound(null, s.target, sound.value(), SoundSource.BLOCKS, 0.25f, 0.9f));
                }
            }
            case SIT -> {
                return rest(s, age);
            }
            default -> {
                return false;
            }
        }
        return true;
    }

    private void finish(Session s, long tick) {
        stop(s);
        s.pausedUntil = tick + NpcIdlePolicy.pauseTicks(s.strolls, s.rng.nextDouble());
    }

    /** Ends the activity: stand up, remove the seat, release all movement input. */
    private static void stop(Session s) {
        if (!s.acting()) {
            return;
        }
        s.activity = NpcIdlePolicy.Activity.NONE;
        s.path = List.of();
        s.target = null;
        s.support = null;
        if (s.seat != null) {
            if (s.bot.getVehicle() == s.seat) {
                s.bot.stopRiding();
                s.bot.setPos(s.standPos.x, s.standPos.y, s.standPos.z);
                s.bot.setDeltaMovement(Vec3.ZERO);
                s.bot.fallDistance = 0.0f;
            }
            s.seat.discard();
            s.seat = null;
        }
        halt(s.bot);
    }

    private static void halt(ServerPlayer bot) {
        if (bot instanceof ServerPlayerInterface spi) {
            EntityPlayerActionPack pack = spi.getActionPack();
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            pack.setSneaking(false);
        }
    }

    private static void sneak(ServerPlayer bot, boolean on) {
        if (bot instanceof ServerPlayerInterface spi) {
            HumanAiController.crouch(bot, spi.getActionPack(), on);
        }
    }

    // =========================================================================
    // Sitting
    // =========================================================================

    private static boolean rest(Session s, long age) {
        ServerPlayer bot = s.bot;
        if (s.support == null && !sitDown(s)) {
            return false;
        }
        if (age % NpcIdlePolicy.DECISION_TICKS == 0 && !bot.level().getBlockState(s.support).equals(s.supportState)) {
            return false;
        }
        if (s.seat == null) {
            sneak(bot, true);
            return true;
        }
        return !s.seat.isRemoved() && bot.getVehicle() == s.seat;
    }

    /** Puts the NPC on an invisible seat; if the server refuses the ride, it rests crouching instead. */
    private static boolean sitDown(Session s) {
        ServerPlayer bot = s.bot;
        ServerLevel level = bot.level();
        Vec3 spot = bot.position();
        if (s.target != null) {
            BlockState bs = level.getBlockState(s.target);
            if (!isSeatBlock(level, s.target, bs)) {
                return false;
            }
            spot = new Vec3(s.target.getX() + 0.5, s.target.getY() + 0.5, s.target.getZ() + 0.5);
        }
        s.standPos = bot.position();
        s.support = s.target != null ? s.target : BlockPos.containing(spot.x, spot.y - 0.05, spot.z);
        s.supportState = level.getBlockState(s.support);
        Entity seat = EntityTypes.ITEM_DISPLAY.create(level, EntitySpawnReason.COMMAND);
        if (seat == null) {
            return true;
        }
        seat.setPos(spot.x, spot.y, spot.z);
        seat.setInvisible(true);
        seat.setPermanentlyInvulnerable(true);
        seat.addTag(SEAT_TAG);
        seat.addTag(H0NavigatorPolicy.TEMP_MOUNT_TAG); // the Anti-Trap rule leaves mc1_mount vehicles alone
        level.addFreshEntity(seat);
        if (bot.startRiding(seat, true, false)) {
            s.seat = seat;
        } else {
            seat.discard();
        }
        return true;
    }

    /** Dry, upright, straight stairs and bottom slabs with free space above. */
    private static boolean isSeatBlock(ServerLevel level, BlockPos pos, BlockState bs) {
        BlockState plain = bs.getBlock().defaultBlockState();
        if (bs.getBlock() instanceof StairBlock) {
            plain = plain.setValue(StairBlock.FACING, bs.getValue(StairBlock.FACING));
        } else if (!(bs.getBlock() instanceof SlabBlock)) {
            return false;
        }
        return bs.equals(plain) && level.getBlockState(pos.above()).isAir() && level.getBlockState(pos.above(2)).isAir();
    }

    // =========================================================================
    // Surroundings and walking
    // =========================================================================

    private static String blockPath(BlockState bs) {
        return BuiltInRegistries.BLOCK.getKey(bs.getBlock()).getPath();
    }

    /** One 9x3x9 look around for a seat or an interesting block, at most every 5 s. */
    private BlockPos scan(Session s, boolean seats, long tick) {
        if (tick < s.nextScan) {
            return null;
        }
        s.nextScan = tick + NpcIdlePolicy.SCAN_COOLDOWN_TICKS;
        ServerLevel level = s.bot.level();
        BlockPos origin = s.bot.blockPosition();
        BlockPos pick = null;
        int seen = 0;
        int r = NpcIdlePolicy.SCAN_RADIUS_XZ;
        for (int dy = -NpcIdlePolicy.SCAN_RADIUS_Y; dy <= NpcIdlePolicy.SCAN_RADIUS_Y; dy++) {
            for (int dx = -r; dx <= r; dx++) {
                for (int dz = -r; dz <= r; dz++) {
                    BlockPos pos = origin.offset(dx, dy, dz);
                    if (!level.isLoaded(pos)) {
                        continue;
                    }
                    BlockState bs = level.getBlockState(pos);
                    if (bs.isAir() || !(seats ? isSeatBlock(level, pos, bs) : NpcIdlePolicy.isInteresting(blockPath(bs)))) {
                        continue;
                    }
                    if (s.rng.nextInt(++seen) == 0) {
                        pick = pos;
                    }
                }
            }
        }
        BlockPos chosen = pick;
        boolean taken = chosen != null && sessions.values().stream().anyMatch(o -> o != s && chosen.equals(o.target));
        return taken ? null : chosen;
    }

    /** Walks to the free cell next to the target: the front of a stair, otherwise the closest side. */
    private boolean approach(Session s, HumanAiManager manager, long tick) {
        ServerLevel level = s.bot.level();
        BlockState bs = level.getBlockState(s.target);
        BlockPos feet = s.bot.blockPosition();
        BlockPos best = null;
        for (Direction d : Direction.Plane.HORIZONTAL) {
            if (bs.getBlock() instanceof StairBlock && d != bs.getValue(StairBlock.FACING).getOpposite()) {
                continue;
            }
            BlockPos side = s.target.relative(d);
            if (isWalkCell(level, side) && (best == null || side.distSqr(feet) < best.distSqr(feet))) {
                best = side;
            }
        }
        return best != null && (best.equals(feet) || walkTo(s, best, manager, tick));
    }

    /** Plans one short path with the shared navigator and rejects it unless every step is harmless. */
    private boolean walkTo(Session s, BlockPos goal, HumanAiManager manager, long tick) {
        ServerLevel level = s.bot.level();
        BlockPos prev = s.bot.blockPosition();
        List<BlockPos> path = new ArrayList<>(manager.getNavigator().findPathLoadedOnly(
                level, prev, goal, PATH_NODES, false, null, tick, true
        ));
        if (path.isEmpty()) {
            return false;
        }
        // The navigator stops one cell short of its goal
        BlockPos last = path.get(path.size() - 1);
        if (!last.equals(goal) && last.distManhattan(goal) == 1) {
            path.add(goal);
        }
        if (path.get(path.size() - 1).distSqr(goal) > 2.25) {
            return false;
        }
        double startDist = Math.hypot(s.bot.getX() - s.home.x, s.bot.getZ() - s.home.z);
        for (BlockPos cell : path) {
            if (cell.distChessboard(prev) > 1 // a drop, or a jump over a gap
                    || !isWalkCell(level, cell)
                    || !NpcIdlePolicy.isWithinHome(cell.getX() + 0.5 - s.home.x, cell.getZ() + 0.5 - s.home.z, startDist)
                    || (isNarrow(level, cell) && !isAtHome(s, cell))) {
                return false;
            }
            prev = cell;
        }
        s.path = path;
        return true;
    }

    /** Dry, loaded, solid ground without doors, gates, ladders, farmland, fence tops or anything that triggers. */
    private static boolean isWalkCell(ServerLevel level, BlockPos feet) {
        if (!level.isLoaded(feet) || !HumanPathfinder.isDryWalkableStand(level, feet)
                || !isPlainCell(level.getBlockState(feet)) || !isPlainCell(level.getBlockState(feet.above()))) {
            return false;
        }
        BlockState floor = level.getBlockState(feet.below());
        return !floor.is(Blocks.FARMLAND) && !floor.is(BlockTags.FENCES) && !floor.is(BlockTags.WALLS)
                && !NpcNavigator.isOpenablePassage(floor);
    }

    private static boolean isPlainCell(BlockState bs) {
        return bs.isAir() || (!NpcNavigator.isOpenablePassage(bs) && !NpcNavigator.isClimbableBlock(bs)
                && !NpcIdlePolicy.isTriggerBlock(blockPath(bs)));
    }

    /** One block wide between two obstacles: an NPC stopping here would block the way. */
    private static boolean isNarrow(ServerLevel level, BlockPos feet) {
        return (isBlocked(level, feet.offset(1, 0, 0)) && isBlocked(level, feet.offset(-1, 0, 0)))
                || (isBlocked(level, feet.offset(0, 0, 1)) && isBlocked(level, feet.offset(0, 0, -1)));
    }

    private static boolean isBlocked(ServerLevel level, BlockPos pos) {
        return !level.isLoaded(pos) || !HumanPathfinder.isPassableCell(level, pos);
    }

    private static boolean isAtHome(Session s, BlockPos cell) {
        return Vec3.atCenterOf(cell).distanceTo(s.home) <= NpcIdlePolicy.AT_HOME_DISTANCE;
    }

    /** One O(1) walking step; false when the way is blocked. */
    private static boolean stepAlongPath(Session s) {
        ServerPlayer bot = s.bot;
        if (!(bot instanceof ServerPlayerInterface spi)) {
            return false;
        }
        BlockPos wp = s.path.get(s.pathIndex);
        double dist = Math.hypot(wp.getX() + 0.5 - bot.getX(), wp.getZ() + 0.5 - bot.getZ());
        if (dist < 0.45 && Math.abs(wp.getY() - bot.getY()) <= 1.25) {
            s.pathIndex++;
            return s.pathIndex >= s.path.size() || isWalkCell(bot.level(), s.path.get(s.pathIndex));
        }
        boolean moved = s.lastPos == null
                || Math.hypot(bot.getX() - s.lastPos.x, bot.getZ() - s.lastPos.z) > 0.02;
        s.stuckTicks = moved ? 0 : s.stuckTicks + 1;
        s.lastPos = bot.position();
        if (dist > 3.0 || s.stuckTicks > 30) {
            return false;
        }
        turnTo(bot, new Vec3(wp.getX() + 0.5, bot.getEyeY(), wp.getZ() + 0.5), 45.0f);
        EntityPlayerActionPack pack = spi.getActionPack();
        pack.setForward(0.6f);
        if (s.jumpCooldown > 0) {
            s.jumpCooldown--;
        } else if (bot.onGround() && wp.getY() > bot.getY() + 0.6) {
            pack.start(EntityPlayerActionPack.ActionType.JUMP, EntityPlayerActionPack.Action.once());
            s.jumpCooldown = 7;
        }
        return true;
    }

    private static void turnTo(ServerPlayer bot, Vec3 p, float maxDeg) {
        double dx = p.x - bot.getX();
        double dy = p.y - bot.getEyeY();
        double dz = p.z - bot.getZ();
        float yaw = (float) Math.toDegrees(Math.atan2(-dx, dz));
        float pitch = (float) Math.clamp(-Math.toDegrees(Math.atan2(dy, Math.max(0.01, Math.hypot(dx, dz)))), -45.0, 45.0);
        turn(bot, yaw, pitch, maxDeg);
    }

    private static void turn(ServerPlayer bot, float yaw, float pitch, float maxDeg) {
        float dYaw = (float) Math.clamp(Math.IEEEremainder(yaw - bot.getYRot(), 360.0), -maxDeg, maxDeg);
        float dPitch = Math.clamp(pitch - bot.getXRot(), -maxDeg, maxDeg);
        bot.setYRot(bot.getYRot() + dYaw);
        bot.setYHeadRot(bot.getYRot());
        bot.setXRot(bot.getXRot() + dPitch);
    }
}
