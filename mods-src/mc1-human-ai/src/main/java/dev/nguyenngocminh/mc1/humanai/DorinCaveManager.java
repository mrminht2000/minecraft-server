package dev.nguyenngocminh.mc1.humanai;

import carpet.patches.EntityPlayerMPFake;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.FluidTags;
import net.minecraft.tags.ItemTags;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.component.SwingAnimation;
import net.minecraft.world.item.enchantment.Enchantments;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.LightLayer;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.FallingBlock;
import net.minecraft.world.level.block.HorizontalDirectionalBlock;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.PriorityQueue;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Dorin walks through the caves with his employer: he lights dark spots, mines the ore he sees, marks rare veins and
 * finds or builds the way up. Paid time, torches and ore live in the contract ({@link WorkerContractManager}) and
 * survive a restart; what is kept here may be forgotten. Rules are in {@link CavePolicy}. Everything runs on the
 * server thread, looks only at loaded chunks and does one small scan per half second.
 */
public final class DorinCaveManager {

    static final String MARK_TAG = "mc1_cave_mark";
    private static final int SLICES_PER_SCAN = 3;
    private static final int SCAN_HEIGHT = 6;
    private static final int JOB_TICKS = 160;
    private static final int ORDER_TICKS = 400;
    private static final long SKIP_TICKS = 2_400L;
    private static final int SEARCH_NODES_PER_TICK = 120;
    private static final int SEARCH_NODES = 12_000;
    private static final int OVERTIME_TICKS = 10 * CavePolicy.TICKS_PER_MINUTE; // to finish leading the way up
    private static final long CALLED_WAIT_MS = 5L * 60_000L;
    private static final String PICKAXE = "minecraft:netherite_pickaxe";

    private enum Mode { FOLLOW, STAY, UP }

    private enum Kind { TORCH, ORE, ORDERED }

    private record Mark(UUID id, String dim, BlockPos from, List<BlockPos> vein, String ore, long untilTick) {
        double distSqr(ServerPlayer p) {
            return vein.get(0).distSqr(p.blockPosition());
        }
    }

    private record Node(BlockPos pos, Node parent, double g, double f) {
    }

    private static final class Job {
        final Kind kind;
        final LinkedList<BlockPos> blocks;
        BlockPos from; // where he stood when he noticed the vein; he goes back there first
        int rock = 0;
        long deadline;

        Job(Kind kind, Collection<BlockPos> blocks, long deadline) {
            this.kind = kind;
            this.blocks = new LinkedList<>(blocks);
            this.deadline = deadline;
        }
    }

    /** Runtime of one trip. */
    private static final class Trip {
        Mode mode = Mode.FOLLOW;
        final NpcNavigator.NavSession nav = new NpcNavigator.NavSession();
        Job job;
        BlockPos digAt;
        int digWait;
        final BondPolicy.Pace pace = new BondPolicy.Pace();
        int awayTicks;
        long nextCallTick;
        boolean returning;
        int slice;
        final Map<BlockPos, Long> skipUntil = new HashMap<>();
        final Map<BlockPos, Long> known = new HashMap<>(); // rare ore -> when it may be told again
        final Deque<Mark> marks = new ArrayDeque<>();
        BlockPos lastTorch;
        boolean torchTold;
        boolean fullTold;
        int crowdTicks;
        Vec3 aside;
        // the way up: search, then lead along the way, or build stairs
        int overtime;
        PriorityQueue<Node> open;
        Map<Long, Double> best;
        int searched;
        List<BlockPos> way;
        int wayIdx;
        boolean waiting;
        BlockPos stairFeet;
        H3DorinPolicy.Direction2D stairDir;
        int stairSteps;
        int fallWait;
        final Set<BlockPos> stairRoom = new HashSet<>();
        final Set<BlockPos> stairBlocks = new HashSet<>();

        void dropWork() {
            job = null;
            digAt = null;
            returning = false;
            aside = null;
        }

        void endWayUp() {
            mode = Mode.FOLLOW;
            open = null;
            best = null;
            way = null;
            waiting = false;
            stairFeet = null;
            stairDir = null;
            stairSteps = 0;
            stairRoom.clear();
            stairBlocks.clear();
        }
    }

    private final HumanAiManager manager;
    private final Map<String, Trip> trips = new HashMap<>();
    private final Set<UUID> markIds = ConcurrentHashMap.newKeySet();
    /** Contracts whose owner stood in line, was told that it is his turn, and has a few minutes to come. */
    private final Set<String> called = new HashSet<>();
    private final Map<Block, CavePolicy.Find> finds = new HashMap<>();

    public DorinCaveManager(HumanAiManager manager) {
        this.manager = manager;
    }

    public boolean isMark(UUID id) {
        return markIds.contains(id);
    }

    /** The employer when he can be served now: online, alive and in the Overworld or the Nether. Else null. */
    static ServerPlayer reachableOwner(HumanAiManager manager, MinecraftServer server, WorkerContractManager.WorkerContract c) {
        ServerPlayer p = manager.findOnlinePlayer(server, companionOf(c));
        return p != null && !p.isRemoved() && p.isAlive() && !p.isSpectator() && CavePolicy.isCaveWorld(dimOf(p)) ? p : null;
    }

    /** Whom he goes caving with: his employer, or the friend who asked him this time. */
    private static String companionOf(WorkerContractManager.WorkerContract c) {
        return c.caveWith.isEmpty() ? c.ownerName : c.caveWith;
    }

    private static String dimOf(Entity e) {
        return e.level().dimension().identifier().toString();
    }

    private ServerPlayer botOf(MinecraftServer server, WorkerContractManager.WorkerContract c) {
        return manager.findOnlinePlayer(server, c.workerId) instanceof EntityPlayerMPFake bot && bot.isAlive() ? bot : null;
    }

    private WorkerContractManager.WorkerContract contract(String id) {
        for (WorkerContractManager.WorkerContract c : manager.getWorkerManager().allContracts()) {
            if (c.id.equals(id) && "dorin".equals(c.workerType)) return c;
        }
        return null;
    }

    private static void event(WorkerContractManager.WorkerContract c, String what, String args) {
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_CAVE {} {} {} {}", c.workerId, companionOf(c), what, args);
    }

    // ------------------------------------------------------------------ orders from the director

    /** Charges the fee and starts or extends the trip in one tick. */
    public String start(MinecraftServer server, String id, int minutes, int fee, boolean paid, String with) {
        WorkerContractManager wm = manager.getWorkerManager();
        WorkerContractManager.WorkerContract c = contract(id);
        if (c == null) return "ERR not_found";
        if (!CavePolicy.validMinutes(minutes) || fee < 1) return "ERR cave_bad_time";
        if (!CavePolicy.fitsLimit(c.caveTicksLeft, minutes)) return "ERR cave_too_long";
        if ("traitor".equals(c.pauseReason)) return "ERR traitor";
        String friend = with == null || PlayTogether.keepsApart(c.ownerName, with) || with.equalsIgnoreCase(c.ownerName) ? "" : with;
        if (c.caveTicksLeft > 0 && !friend.equalsIgnoreCase(c.caveWith)) return "ERR cave_busy"; // out with somebody else
        ServerPlayer owner = manager.findOnlinePlayer(server, friend.isEmpty() ? c.ownerName : friend);
        if (owner == null) return "ERR player_offline";
        if (!CavePolicy.isCaveWorld(dimOf(owner))) return "ERR cave_world";
        if (c.caveTicksLeft <= 0 && wm.servesAnother(c)) return "ERR cave_busy";
        if (paid) {
            c.wagesPaid += fee;
        } else {
            boolean paused = c.paused; // a resting tunnel does not keep the pay chest shut
            c.paused = false;
            String res;
            try {
                res = wm.chargeFlatFee(server, id, fee);
            } finally {
                c.paused = paused;
            }
            if (res.startsWith("ERR")) return res;
        }
        if (c.caveTicksLeft <= 0) {
            c.caveWith = friend;
            c.caveDim = "";
            c.caveEntry = null;
            wm.waitForCave(c, 0L);
            if (wm.fortunePoints(c) >= CavePolicy.FORTUNE_BOND) event(c, "fortune", "-");
        }
        c.caveTicksLeft += minutes * CavePolicy.TICKS_PER_MINUTE;
        c.cavePaidMinutes += minutes;
        c.caveFee += fee;
        c.caveTorches += CavePolicy.torchesFor(minutes);
        c.dirty = true;
        wm.markDirty();
        return "CAVE_STARTED id=" + c.id + " minutes=" + CavePolicy.minutesLeft(c.caveTicksLeft);
    }

    public String order(MinecraftServer server, String id, String order) {
        WorkerContractManager wm = manager.getWorkerManager();
        WorkerContractManager.WorkerContract c = contract(id);
        if (c == null) return "ERR not_found";
        if ("wait".equals(order)) {
            wm.waitForCave(c, 2L * 3_600_000L);
            return "CAVE_WAITS id=" + c.id;
        }
        ServerPlayer owner = reachableOwner(manager, server, c);
        ServerPlayer bot = botOf(server, c);
        boolean together = owner != null && bot != null && bot.level() == owner.level();
        if ("give".equals(order) || "giveall".equals(order)) {
            if (!together || bot.distanceTo(owner) > 8.0f) return "ERR cave_far";
            emptyPack(c, bot);
            int given = handOver(c, owner, "giveall".equals(order), false);
            return "CAVE_GAVE n=" + given + " left=" + countOre(c);
        }
        if (c.caveTicksLeft <= 0) return "ERR cave_none";
        Trip t = trips.computeIfAbsent(c.id, k -> new Trip());
        switch (order) {
            case "stay" -> {
                t.dropWork();
                t.endWayUp();
                t.mode = Mode.STAY;
            }
            case "follow" -> {
                t.dropWork();
                t.endWayUp();
            }
            case "halt" -> { // stops what he does now; only when that is nothing special he stands still
                boolean special = t.mode == Mode.UP || (t.job != null && t.job.kind == Kind.ORDERED);
                t.dropWork();
                t.endWayUp();
                t.mode = special ? Mode.FOLLOW : Mode.STAY;
            }
            case "up" -> {
                t.dropWork();
                t.endWayUp();
                t.mode = Mode.UP;
            }
            case "dig" -> {
                if (!together) return "ERR cave_far";
                Mark mark = t.marks.stream().min(Comparator.comparingDouble(m -> m.distSqr(owner))).orElse(null);
                if (mark == null) return "ERR cave_no_mark";
                if (mark.distSqr(owner) > CavePolicy.WORK_BLOCKS * CavePolicy.WORK_BLOCKS) return "ERR cave_mark_far";
                t.dropWork();
                t.endWayUp();
                t.job = new Job(Kind.ORDERED, mark.vein(), manager.getServerTick() + ORDER_TICKS);
                t.job.from = mark.from();
            }
            case "end" -> {
                return "CAVE_ENDED " + finish(server, c);
            }
            default -> {
                return "ERR bad_order";
            }
        }
        return "CAVE_MODE mode=" + t.mode.name().toLowerCase(Locale.ROOT);
    }

    public String statusLine(MinecraftServer server, String id) {
        WorkerContractManager wm = manager.getWorkerManager();
        WorkerContractManager.WorkerContract c = contract(id);
        if (c == null) return "ERR not_found";
        return String.format(Locale.ROOT, "CAVE id=%s minutes=%d torches=%d ore=%d bond=%d need=%d free=%s",
                c.id, CavePolicy.minutesLeft(c.caveTicksLeft), torchCount(c), countOre(c),
                wm.fortunePoints(c), CavePolicy.FORTUNE_BOND, c.caveTicksLeft > 0 || !wm.servesAnother(c));
    }

    // ------------------------------------------------------------------ the end of a trip

    /** Hands over what fits when they stand together, then settles. Returns "refund=.. gave=.. left=..". */
    private String finish(MinecraftServer server, WorkerContractManager.WorkerContract c) {
        ServerPlayer owner = reachableOwner(manager, server, c);
        ServerPlayer bot = botOf(server, c);
        if (bot != null) emptyPack(c, bot);
        boolean near = owner != null && bot != null && bot.level() == owner.level() && bot.distanceTo(owner) <= 8.0f;
        int gave = near ? handOver(c, owner, false, true) : 0;
        return "refund=" + settle(server, c) + " gave=" + gave + " left=" + countOre(c);
    }

    /** Ends the trip wherever it stands. Unused full minutes become credit of the contract, exactly once. */
    int settle(MinecraftServer server, WorkerContractManager.WorkerContract c) {
        Trip t = trips.remove(c.id);
        if (t != null) t.marks.forEach(m -> removeMark(server, m));
        if (c.caveTicksLeft <= 0) return 0;
        ServerPlayer bot = server == null ? null : botOf(server, c);
        if (bot != null) {
            emptyPack(c, bot);
            if (t != null) manager.getNavigator().dismountAndRemoveTempMount(bot, t.nav);
            KestrelScoutManager.standStill(bot);
        }
        int refund = CavePolicy.refund(c.caveFee, c.cavePaidMinutes, c.caveTicksLeft);
        c.creditBalance += refund;
        c.wagesPaid = Math.max(0, c.wagesPaid - refund);
        manager.getWorkerManager().countPaid(c, c.caveFee - refund); // only now: what may still go back brings no level
        c.caveTicksLeft = 0;
        c.cavePaidMinutes = 0;
        c.caveFee = 0;
        c.caveTorches = 0;
        c.caveDim = "";
        c.caveEntry = null;
        c.caveOreOwed = countOre(c) > 0;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return refund;
    }

    /** Ore that did not fit or was left when the employer was away: to the output chest, else into his pack. */
    private boolean bringOwedOre(MinecraftServer server, WorkerContractManager.WorkerContract c) {
        WorkerContractManager wm = manager.getWorkerManager();
        if (!wm.isWaitingForCave(c)) {
            called.remove(c.id);
        } else if (!wm.servesAnother(c) && called.add(c.id)) {
            wm.waitForCave(c, CALLED_WAIT_MS);
            event(c, "turn", "-");
        }
        if (!c.caveOreOwed) return true;
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        WorkerContractManager.putAway(lvl, c.chests("output"), c.escrow, c.ownerName);
        ServerPlayer owner = reachableOwner(manager, server, c);
        int given = owner == null ? 0 : handOver(c, owner, false, true);
        if (given > 0) event(c, "gave", String.valueOf(given));
        c.caveOreOwed = countOre(c) > 0;
        c.dirty = true;
        wm.markDirty();
        return true;
    }

    // ------------------------------------------------------------------ tick

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null) return;
        WorkerContractManager wm = manager.getWorkerManager();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"dorin".equals(c.workerType)) continue;
            if (c.caveTicksLeft > 0) wm.runGuarded(c, () -> tickTrip(server, c, serverTick));
            else if (serverTick % 200L == 0L) wm.runGuarded(c, () -> bringOwedOre(server, c));
        }
    }

    private boolean tickTrip(MinecraftServer server, WorkerContractManager.WorkerContract c, long tick) {
        WorkerContractManager wm = manager.getWorkerManager();
        Trip t = trips.computeIfAbsent(c.id, k -> new Trip());
        ServerPlayer owner = reachableOwner(manager, server, c);
        ServerPlayer bot = botOf(server, c);
        if (owner == null || bot == null || bot.level() != owner.level()) {
            t.dropWork();
            if (bot != null) KestrelScoutManager.standStill(bot);
            if (owner != null && tick >= t.nextCallTick && (bot == null || t.mode != Mode.STAY)) {
                t.nextCallTick = tick + (bot == null ? 400L : 60L);
                if (bot != null) emptyPack(c, bot);
                wm.fetchWorker(server, c);
            }
            if (++t.awayTicks >= CavePolicy.AWAY_LIMIT_TICKS) event(c, "over", "away " + finish(server, c));
            return true;
        }
        t.awayTicks = 0; // paid time runs only while they are together
        ServerLevel lvl = bot.level();
        if (!dimOf(owner).equals(c.caveDim)) {
            c.caveDim = dimOf(owner);
            c.caveEntry = owner.blockPosition();
            t.dropWork();
            t.endWayUp();
            t.marks.forEach(m -> removeMark(server, m));
            t.marks.clear();
            t.known.clear();
            t.skipUntil.clear();
            t.lastTorch = null;
        }
        if (!passTime(server, wm, c, t)) return true;
        if (tick % 20L == 0L) {
            wm.markDirty();
            emptyPack(c, bot);
            t.marks.removeIf(m -> isMarkOver(server, lvl, m, tick));
        }
        if (tick % 100L == 0L) {
            bot.addEffect(new MobEffectInstance(MobEffects.FIRE_RESISTANCE, 300, 0, true, false));
            lookAfterStores(server, c, t, owner, bot);
        }
        if (manager.isWaterGuardActive(bot.getScoreboardName())) return true;
        if (t.mode == Mode.STAY) {
            KestrelScoutManager.standStill(bot);
            return true;
        }
        double dist = bot.distanceTo(owner);
        if (CavePolicy.isLost(dist)) {
            catchUp(t, bot, owner, tick);
            return true;
        }
        if (t.digAt != null) {
            tickDig(lvl, c, t, bot, tick);
            return true;
        }
        if (t.mode == Mode.UP) {
            tickWayUp(lvl, c, t, bot, owner, dist, tick);
            return true;
        }
        t.returning = CavePolicy.returns(dist, t.returning);
        if (t.returning) {
            if (t.job != null) giveUp(c, t, bot.blockPosition(), "far", tick);
            walk(t, c, bot, owner, owner.position(), 3.5, dist > 8.0, tick);
            return true;
        }
        if (t.job == null && tick % 10L == 0L) lookAround(server, lvl, c, t, bot, owner, tick);
        if (t.job != null) tickJob(lvl, c, t, bot, owner, tick);
        else stayClose(lvl, c, t, bot, owner, dist, tick);
        return true;
    }

    /** False when the trip is over. While he leads the way up he does not walk off in the middle of it. */
    private boolean passTime(MinecraftServer server, WorkerContractManager wm, WorkerContractManager.WorkerContract c, Trip t) {
        if (c.caveTicksLeft > 1 || t.mode != Mode.UP || ++t.overtime > OVERTIME_TICKS) c.caveTicksLeft--;
        if (c.caveTicksLeft <= 0) {
            c.caveTicksLeft = 1; // settle() ends a trip only once
            event(c, "over", "time " + finish(server, c));
            return false;
        }
        if (c.caveTicksLeft % CavePolicy.TICKS_PER_MINUTE == 0) {
            wm.raiseFortune(c);
            if (wm.fortunePoints(c) == CavePolicy.FORTUNE_BOND) event(c, "fortune", "-");
            if (c.caveTicksLeft == CavePolicy.WARN_TICKS) event(c, "ending", "-");
        }
        return true;
    }

    /** Torches run out, or he carries much ore. */
    private void lookAfterStores(MinecraftServer server, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer owner, ServerPlayer bot) {
        if (torchCount(c) == 0) {
            ServerLevel home = WorkerContractManager.resolveLevelPublic(server, c.dimId);
            List<BlockPos> supply = c.chests("supply");
            supply.removeIf(p -> !home.isLoaded(p) || !EditGuard.mayUse(home, p, c.ownerName));
            for (int i = 0; i < 16 && DorinMinerManager.takeOne(home, supply, st -> st.is(Items.TORCH)); i++) {
                c.escrow.add(new ItemStack(Items.TORCH));
            }
        }
        boolean none = torchCount(c) == 0;
        if (none && !t.torchTold) event(c, "no_torches", "-");
        t.torchTold = none;
        if (countOre(c) < CavePolicy.MUCH_ORE || bot.distanceTo(owner) > 6.0f) return;
        int given = handOver(c, owner, false, false);
        if (given > 0) event(c, "gave", String.valueOf(given));
        else if (!t.fullTold) event(c, "full", "-");
        t.fullTold = given == 0;
    }

    // ------------------------------------------------------------------ what he carries

    /** Fake players pick up whatever lies at their feet: torches thrown to him, but also things the player dropped. */
    private void emptyPack(WorkerContractManager.WorkerContract c, ServerPlayer bot) {
        var pack = bot.getInventory();
        for (int i = 0; i < 36; i++) {
            ItemStack st = pack.getItem(i);
            if (st.isEmpty() || (i == pack.getSelectedSlot() && st.is(ItemTags.PICKAXES))) continue;
            c.escrow.add(st);
            pack.setItem(i, ItemStack.EMPTY);
            c.dirty = true;
        }
        ItemStack light = bot.getOffhandItem(); // torches thrown to him join the one he holds
        if (light.getCount() > 1) {
            c.escrow.add(light.split(light.getCount() - 1));
            c.dirty = true;
        }
    }

    private static String itemId(ItemStack st) {
        return BuiltInRegistries.ITEM.getKey(st.getItem()).toString();
    }

    private static int countOre(WorkerContractManager.WorkerContract c) {
        int n = 0;
        for (ItemStack st : c.escrow.snapshot()) {
            if (!st.is(Items.TORCH) && !CavePolicy.isRubble(itemId(st))) n += st.getCount();
        }
        return n;
    }

    private static int torchCount(WorkerContractManager.WorkerContract c) {
        int n = c.caveTorches;
        for (ItemStack st : c.escrow.snapshot()) {
            if (st.is(Items.TORCH)) n += st.getCount();
        }
        return n;
    }

    private static int fillCount(WorkerContractManager.WorkerContract c) {
        int n = 0;
        for (ItemStack st : c.escrow.snapshot()) {
            if (CavePolicy.isFill(itemId(st))) n += st.getCount();
        }
        return n;
    }

    /** Gives what fits into the pack; the rest stays with him. With `all` also the stone, except a stack to build with. */
    private int handOver(WorkerContractManager.WorkerContract c, ServerPlayer owner, boolean all, boolean torches) {
        if (!owner.isAlive() || owner.isCreative() || owner.isSpectator()) return 0;
        int given = 0;
        int stone = 0;
        List<ItemStack> held = c.escrow.drainAll();
        try {
            for (ItemStack st : held) {
                if (st.is(Items.TORCH) && !torches) continue;
                if (CavePolicy.isRubble(itemId(st))) {
                    if (!all) continue;
                    if (DorinMinerManager.isCobble(st) && stone < CavePolicy.KEPT_STONE) {
                        stone += st.getCount();
                        continue;
                    }
                }
                int before = st.getCount();
                owner.getInventory().add(st); // shrinks st by the part that fitted
                given += before - st.getCount();
            }
        } finally {
            for (ItemStack st : held) c.escrow.add(st);
        }
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return given;
    }

    // ------------------------------------------------------------------ walking

    private void walk(
            Trip t, WorkerContractManager.WorkerContract c, ServerPlayer bot, ServerPlayer owner,
            Vec3 goal, double stop, boolean sprint, long tick
    ) {
        t.nav.rescueAnchor = owner.position(); // stuck for long: the navigator brings him back to his employer
        manager.getNavigator().stepToward(bot, t.nav, goal, stop, sprint, false, c.ownerLower, manager, tick);
    }

    /** Too far behind to walk. */
    private void catchUp(Trip t, ServerPlayer bot, ServerPlayer owner, long tick) {
        boolean leading = t.mode == Mode.UP;
        t.dropWork();
        t.endWayUp();
        if (leading) t.mode = Mode.UP; // starts again from where the player is
        manager.getNavigator().dismountAndRemoveTempMount(bot, t.nav); // a boat would pull him back
        KestrelScoutManager.standStill(bot);
        if (tick % 20L != 0L) return;
        Vec3 spot = HumanPathfinder.findSafeStandNear(bot.level(), owner.position(), owner.position(), 4.0, 1.2, owner.position(), true);
        if (spot == null) return; // he swims, flies or falls: try again in a second
        bot.setPos(spot.x, spot.y, spot.z);
        bot.setDeltaMovement(Vec3.ZERO);
        bot.fallDistance = 0.0f;
        t.nav.resetPath();
        t.nav.resetStuck();
    }

    private void stayClose(
            ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, ServerPlayer owner, double dist, long tick
    ) {
        if (t.aside != null && dist < 2.5) {
            walk(t, c, bot, owner, t.aside, 0.6, false, tick);
            return;
        }
        t.aside = null;
        if (dist > 5.0) {
            walk(t, c, bot, owner, owner.position(), 3.5, dist > 8.0, tick);
            return;
        }
        KestrelScoutManager.standStill(bot);
        t.crowdTicks = dist < 1.5 ? t.crowdTicks + 1 : 0;
        if (t.crowdTicks > 30) {
            t.crowdTicks = 0;
            t.aside = HumanPathfinder.findSafeStandNear(lvl, owner.position(), owner.position(), 4.0, 2.6, owner.position(), true);
        }
    }

    // ------------------------------------------------------------------ dark spots and ore

    private CavePolicy.Find findOf(BlockState bs) {
        return finds.computeIfAbsent(bs.getBlock(), b -> CavePolicy.find(DorinMinerManager.blockId(bs)));
    }

    private static boolean isExposed(ServerLevel lvl, BlockPos p) {
        for (Direction d : Direction.values()) {
            BlockPos nb = p.relative(d);
            if (lvl.isLoaded(nb) && lvl.getBlockState(nb).isAir()) return true;
        }
        return false;
    }

    /** The first block in the way from his eyes to the middle of p, or null when nothing is. */
    private static BlockPos blockInView(ServerPlayer bot, BlockPos p) {
        BlockHitResult hit = bot.level().clip(new ClipContext(
                bot.getEyePosition(), Vec3.atCenterOf(p), ClipContext.Block.COLLIDER, ClipContext.Fluid.NONE, bot));
        return hit.getType() == HitResult.Type.MISS ? null : hit.getBlockPos();
    }

    private boolean isDark(ServerLevel lvl, Trip t, BlockPos p) {
        double gap = t.lastTorch == null ? Double.MAX_VALUE : Math.sqrt(p.distSqr(t.lastTorch));
        return lvl.getBlockState(p).isAir()
                && CavePolicy.needsTorch(lvl.getBrightness(LightLayer.BLOCK, p), lvl.getBrightness(LightLayer.SKY, p), gap);
    }

    private boolean isTorchFloor(ServerLevel lvl, BlockPos floor) {
        if (!lvl.isLoaded(floor)) return false;
        BlockState bs = lvl.getBlockState(floor);
        return bs.isFaceSturdy(lvl, floor, Direction.UP) && findOf(bs) == CavePolicy.Find.NONE
                && CavePolicy.isNatural(DorinMinerManager.blockId(bs));
    }

    /** One part of the surroundings per call; the whole of it takes about four seconds. */
    private void lookAround(
            MinecraftServer server, ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t,
            ServerPlayer bot, ServerPlayer owner, long tick
    ) {
        final int r = CavePolicy.SIGHT_BLOCKS;
        final double work = CavePolicy.WORK_BLOCKS * CavePolicy.WORK_BLOCKS;
        boolean torches = torchCount(c) > 0;
        if (t.skipUntil.size() > 1_000) t.skipUntil.clear();
        BlockPos at = bot.blockPosition();
        BlockPos best = null;
        Kind kind = null;
        for (int i = 0; i < SLICES_PER_SCAN; i++) {
            t.slice = (t.slice + 1) % (2 * r + 1);
            for (int dz = -r; dz <= r; dz++) {
                for (int dy = -SCAN_HEIGHT; dy <= SCAN_HEIGHT; dy++) {
                    BlockPos p = at.offset(t.slice - r, dy, dz);
                    if (!lvl.isLoaded(p)) continue;
                    BlockState bs = lvl.getBlockState(p);
                    double d = p.distSqr(at);
                    boolean nearest = (best == null || d < best.distSqr(at)) && p.distSqr(owner.blockPosition()) <= work
                            && tick >= t.skipUntil.getOrDefault(p, 0L);
                    if (bs.isAir()) {
                        if (nearest && torches && isDark(lvl, t, p) && isTorchFloor(lvl, p.below()) && blockInView(bot, p) == null) {
                            best = p;
                            kind = Kind.TORCH;
                        }
                        continue;
                    }
                    CavePolicy.Find find = findOf(bs);
                    if (find == CavePolicy.Find.NONE || (find == CavePolicy.Find.ORE ? !nearest : tick < t.known.getOrDefault(p, 0L))) continue;
                    boolean seen = isExposed(lvl, p) && p.equals(blockInView(bot, p));
                    if (find == CavePolicy.Find.ORE) {
                        if (!seen) continue;
                        best = p;
                        kind = Kind.ORE;
                    } else if (seen || (d <= CavePolicy.HEARING_BLOCKS * CavePolicy.HEARING_BLOCKS
                            && CavePolicy.isHeard(DorinMinerManager.blockId(bs)))) {
                        mark(server, lvl, c, t, bot, owner, p, bs, seen, tick);
                    }
                }
            }
        }
        if (best != null) t.job = new Job(kind, kind == Kind.TORCH ? List.of(best) : vein(lvl, best), tick + JOB_TICKS);
    }

    /** The connected ore of one kind, nearest to seed first. */
    private static List<BlockPos> vein(ServerLevel lvl, BlockPos seed) {
        String kind = CavePolicy.veinKind(DorinMinerManager.blockId(lvl.getBlockState(seed)));
        List<BlockPos> out = new ArrayList<>(List.of(seed));
        if (CavePolicy.find(kind) == CavePolicy.Find.NONE) return out;
        Set<BlockPos> seen = new HashSet<>(out);
        for (int i = 0; i < out.size(); i++) {
            for (int[] o : H0WorkerPolicy.nearestOffsets(1, 1)) {
                BlockPos nb = out.get(i).offset(o[0], o[1], o[2]);
                if (out.size() < H3DorinPolicy.MAX_VEIN_BLOCKS && seen.add(nb) && lvl.isLoaded(nb)
                        && CavePolicy.veinKind(DorinMinerManager.blockId(lvl.getBlockState(nb))).equals(kind)) {
                    out.add(nb);
                }
            }
        }
        return out;
    }

    private void tickJob(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, ServerPlayer owner, long tick) {
        Job job = t.job;
        boolean ordered = job.kind == Kind.ORDERED;
        while (job.kind != Kind.TORCH && !job.blocks.isEmpty() && lvl.isLoaded(job.blocks.peek())
                && findOf(lvl.getBlockState(job.blocks.peek())) == CavePolicy.Find.NONE) {
            job.blocks.poll();
            job.deadline = tick + (ordered ? ORDER_TICKS : JOB_TICKS);
        }
        BlockPos p = job.blocks.peek();
        if (p == null) {
            t.job = null;
            if (ordered) event(c, "dug", "-");
            return;
        }
        if (tick > job.deadline) {
            giveUp(c, t, p, "reach", tick);
            return;
        }
        if (job.from != null) {
            if (bot.position().distanceTo(Vec3.atBottomCenterOf(job.from)) > 1.5) {
                walk(t, c, bot, owner, Vec3.atBottomCenterOf(job.from), 1.2, false, tick);
                return;
            }
            job.from = null;
        }
        double reach = bot.getEyePosition().distanceTo(Vec3.atCenterOf(p));
        BlockPos inView = blockInView(bot, p);
        if (job.kind == Kind.TORCH) {
            if (reach > 4.5 || inView != null) {
                walk(t, c, bot, owner, Vec3.atBottomCenterOf(p), 1.2, false, tick);
                return;
            }
            KestrelScoutManager.standStill(bot);
            t.job = null;
            t.skipUntil.put(p, tick + SKIP_TICKS); // never twice in one spot
            if (isDark(lvl, t, p) && isTorchFloor(lvl, p.below())
                    && manager.getDorinManager().detectObstacle(lvl, c, false, CavePolicy::isNatural, p) == null) {
                placeTorch(lvl, c, t, bot, p, Blocks.TORCH.defaultBlockState());
            }
            return;
        }
        if (reach > (ordered ? 6.5 : 4.5)) { // he hears rich stone up to five blocks away and digs his way to it
            walk(t, c, bot, owner, Vec3.atBottomCenterOf(p), 2.0, false, tick);
            return;
        }
        KestrelScoutManager.standStill(bot);
        BlockPos target = inView == null ? p : inView;
        boolean rock = !job.blocks.contains(target);
        if (rock && job.rock >= (ordered ? 12 : 2)) {
            giveUp(c, t, p, "reach", tick);
            return;
        }
        String why = makeSafe(lvl, c, bot, target, ordered);
        if ("wait".equals(why)) return; // somebody stands on it; the deadline limits the patience
        if (why != null) {
            if (rock || ordered) {
                giveUp(c, t, p, why, tick);
            } else {
                job.blocks.remove(target);
                t.skipUntil.put(target, tick + SKIP_TICKS);
            }
            return;
        }
        if (rock) job.rock++;
        startDig(lvl, c, t, target);
    }

    private void giveUp(WorkerContractManager.WorkerContract c, Trip t, BlockPos at, String why, long tick) {
        if (!"far".equals(why)) t.job.blocks.forEach(p -> t.skipUntil.put(p, tick + SKIP_TICKS));
        if (t.job.kind == Kind.ORDERED) event(c, "dig_failed", why + " " + at.getX() + "," + at.getY() + "," + at.getZ());
        t.job = null;
    }

    // ------------------------------------------------------------------ digging and placing

    /** Any real player around whose feet p lies. */
    private boolean isAtSomeonesFeet(ServerLevel lvl, BlockPos p) {
        for (ServerPlayer sp : lvl.players()) {
            BlockPos feet = sp.blockPosition();
            if (!manager.isFakeOrManagedPlayer(sp)
                    && CavePolicy.isAtFeet(p.getX() - feet.getX(), p.getY() - feet.getY(), p.getZ() - feet.getZ())) return true;
        }
        return false;
    }

    private boolean isOverSomeone(ServerLevel lvl, BlockPos p) {
        for (ServerPlayer sp : lvl.players()) {
            BlockPos feet = sp.blockPosition();
            if (!manager.isFakeOrManagedPlayer(sp) && p.getY() > feet.getY()
                    && Math.abs(p.getX() - feet.getX()) <= 1 && Math.abs(p.getZ() - feet.getZ()) <= 1) return true;
        }
        return false;
    }

    /** Sand or gravel on top of p that would let a fluid follow. */
    private static boolean isFluidAbove(ServerLevel lvl, BlockPos p) {
        List<H3DorinPolicy.OverheadCell> up = new ArrayList<>();
        for (int dy = 1; dy <= 12 && lvl.isLoaded(p.above(dy)); dy++) up.add(DorinMinerManager.overheadCell(lvl.getBlockState(p.above(dy))));
        return !up.isEmpty() && up.get(0) == H3DorinPolicy.OverheadCell.FALLING && H3DorinPolicy.firstOverheadFluid(up) >= 0;
    }

    /**
     * Null when p may be dug now, "wait" while a player stands on it, else why not. With `seal` he first plugs fluids
     * behind it with stone he carries; without, such a block is left alone, and so is one that holds up sand or gravel.
     */
    private String makeSafe(ServerLevel lvl, WorkerContractManager.WorkerContract c, ServerPlayer bot, BlockPos p, boolean seal) {
        if (isAtSomeonesFeet(lvl, p)) return "wait";
        String why = manager.getDorinManager().detectObstacle(lvl, c, true, CavePolicy::isNatural, p);
        if (why != null) return why;
        if (DorinMinerManager.findAttachedBlock(lvl, c, p, Set.of()) != null) return "player_built";
        if (isFluidAbove(lvl, p)) return "liquid";
        if (lvl.getBlockState(p.above()).getBlock() instanceof FallingBlock) {
            if (!seal) return "loose";
            if (isOverSomeone(lvl, p)) return "wait";
        }
        for (Direction d : Direction.values()) {
            BlockPos nb = p.relative(d);
            if (!lvl.isLoaded(nb)) return "reach";
            if (!DorinMinerManager.isFluid(lvl.getBlockState(nb))) continue;
            if (!seal || manager.getDorinManager().detectObstacle(lvl, c, true, CavePolicy::isNatural, nb) != null
                    || !placeFill(lvl, c, nb)) return "liquid";
        }
        return null;
    }

    private boolean placeFill(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos p) {
        ItemStack st = c.escrow.consumeOne(s -> CavePolicy.isFill(itemId(s)));
        if (st.isEmpty() || !(st.getItem() instanceof BlockItem item)) return false;
        DorinMinerManager.putOwnBlock(lvl, manager.getWorkerManager(), c, p, item.getBlock().defaultBlockState());
        return true;
    }

    private void placeTorch(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, BlockPos p, BlockState torch) {
        if (!torch.canSurvive(lvl, p)) return;
        if (c.caveTorches > 0) c.caveTorches--;
        else if (c.escrow.consumeOne(st -> st.is(Items.TORCH)).isEmpty()) return;
        HumanAiManager.facePoint(bot, p.getX() + 0.5, p.getY() + 0.5, p.getZ() + 0.5);
        bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        lvl.setBlock(p, torch, Block.UPDATE_ALL);
        SaveGuard.markBlock(lvl, p);
        t.lastTorch = p.immutable();
        c.dirty = true;
        manager.getWorkerManager().markDirty();
    }

    private void startDig(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, BlockPos p) {
        BlockState bs = lvl.getBlockState(p);
        t.digAt = p.immutable();
        int bond = manager.getWorkerManager().bondLevel(c);
        String id = DorinMinerManager.blockId(bs);
        double speed = Math.max(BondPolicy.pickaxeSpeed(bond, id), H3DorinPolicy.digSpeed(PICKAXE, 0, id));
        t.digWait = Math.max(1, t.pace.ticks(H3DorinPolicy.digTicks(bs.getDestroySpeed(lvl, p), speed), bond));
    }

    private void tickDig(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, long tick) {
        BlockPos p = t.digAt;
        KestrelScoutManager.standStill(bot);
        HumanAiManager.facePoint(bot, p.getX() + 0.5, p.getY() + 0.5, p.getZ() + 0.5);
        if (tick % 5L == 0L) bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        if (--t.digWait > 0) return;
        t.digAt = null;
        boolean seal = t.mode == Mode.UP || (t.job != null && t.job.kind == Kind.ORDERED);
        // The world may have changed while he swung; whoever ordered the dig looks at the block again next tick
        if (!lvl.isLoaded(p) || lvl.getBlockState(p).isAir() || makeSafe(lvl, c, bot, p, seal) != null) return;
        BlockState bs = lvl.getBlockState(p);
        List<ItemStack> drops = Block.getDrops(bs, lvl, p, lvl.getBlockEntity(p), bot, pickaxe(lvl, c));
        lvl.setBlock(p, Blocks.AIR.defaultBlockState(), Block.UPDATE_ALL);
        SaveGuard.markBlock(lvl, p);
        for (ItemStack drop : drops) c.escrow.add(drop);
        c.dorinBlocksMinedTotal++;
        c.totalUnitsDone++;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
    }

    /** His own pickaxe exists only while he strikes: it cannot be dropped, given away or worn out. */
    private ItemStack pickaxe(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        ItemStack pick = new ItemStack(Items.NETHERITE_PICKAXE);
        if (manager.getWorkerManager().fortunePoints(c) >= CavePolicy.FORTUNE_BOND) {
            HumanAiManager.applyEnchantLvl(pick, lvl.registryAccess().lookupOrThrow(Registries.ENCHANTMENT), Enchantments.FORTUNE, 3);
        }
        return pick;
    }

    // ------------------------------------------------------------------ rare veins

    /** Tells the director once per vein and shows a glowing copy of the block through the rock. */
    private void mark(
            MinecraftServer server, ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, ServerPlayer owner,
            BlockPos p, BlockState bs, boolean seen, long tick
    ) {
        List<BlockPos> vein = vein(lvl, p);
        for (BlockPos v : vein) t.known.put(v, tick + CavePolicy.MARK_TICKS);
        if (t.marks.size() >= CavePolicy.MAX_MARKS) removeMark(server, t.marks.poll());
        UUID id = UUID.randomUUID();
        String ore = DorinMinerManager.blockId(bs);
        markIds.add(id); // before the entity loads, or it would be taken for a leftover
        t.marks.add(new Mark(id, dimOf(bot), bot.blockPosition(), vein, CavePolicy.veinKind(ore), tick + CavePolicy.MARK_TICKS));
        long hi = id.getMostSignificantBits(), lo = id.getLeastSignificantBits();
        server.getCommands().performPrefixedCommand(
                server.createCommandSourceStack().withSuppressedOutput(),
                String.format(Locale.ROOT, "execute in %s run summon minecraft:block_display %d.0 %d.0 %d.0 {UUID:[I;%d,%d,%d,%d],"
                                + "Tags:[\"mc1_npc\",\"mc1_probe\",\"%s\"],Glowing:1b,block_state:{id:\"%s\"},brightness:{sky:15,block:15}}",
                        dimOf(bot), p.getX(), p.getY(), p.getZ(), (int) (hi >> 32), (int) hi, (int) (lo >> 32), (int) lo, MARK_TAG, ore)
        );
        BlockPos o = owner.blockPosition();
        event(c, seen ? "found" : "heard", String.format(Locale.ROOT, "%s %d,%d,%d %s %d",
                CavePolicy.veinKind(ore).replace("minecraft:", ""), p.getX(), p.getY(), p.getZ(),
                CavePolicy.direction(p.getX() - o.getX(), p.getY() - o.getY(), p.getZ() - o.getZ()), (int) Math.round(Math.sqrt(p.distSqr(o)))));
    }

    /** Over after five minutes, or when nothing of the vein is left; removes the glowing block then. */
    private boolean isMarkOver(MinecraftServer server, ServerLevel lvl, Mark m, long tick) {
        if (tick < m.untilTick() && m.vein().stream().anyMatch(p -> !lvl.isLoaded(p)
                || CavePolicy.veinKind(DorinMinerManager.blockId(lvl.getBlockState(p))).equals(m.ore()))) return false;
        removeMark(server, m);
        return true;
    }

    /** In a chunk that is not loaded now the block goes when it loads, see NpcSpawnControl.entityLoaded. */
    private void removeMark(MinecraftServer server, Mark m) {
        markIds.remove(m.id());
        ServerLevel lvl = server == null ? null : WorkerContractManager.resolveLevelPublic(server, m.dim());
        Entity e = lvl == null ? null : lvl.getEntity(m.id());
        if (e != null) e.discard();
    }

    // ------------------------------------------------------------------ the way up

    /** In the Nether "out" is where they came in, elsewhere the open sky. */
    private static boolean isOutAt(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos p) {
        if ("minecraft:the_nether".equals(c.caveDim)) return c.caveEntry != null && p.distSqr(c.caveEntry) <= 9.0;
        return CavePolicy.isOut(lvl.canSeeSky(p), p.getY(), lvl.getSeaLevel());
    }

    private void tickWayUp(
            ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, ServerPlayer owner, double dist, long tick
    ) {
        if (isOutAt(lvl, c, owner.blockPosition())) {
            event(c, "up_done", "-");
            t.endWayUp();
            return;
        }
        if (t.stairFeet != null) {
            tickStairs(lvl, c, t, bot, owner, dist);
            return;
        }
        if (t.way == null) {
            KestrelScoutManager.standStill(bot);
            searchWay(lvl, c, t, bot, owner, tick);
            return;
        }
        BlockPos end = t.way.get(t.way.size() - 1);
        t.waiting = CavePolicy.leaderWaits(dist, t.waiting);
        if (t.waiting || bot.blockPosition().distSqr(end) <= 2.0) {
            KestrelScoutManager.standStill(bot);
            HumanAiManager.facePoint(bot, owner.getX(), owner.getEyeY(), owner.getZ());
            if (!t.waiting && dist <= 4.0) { // the last step is his own
                event(c, "up_done", "-");
                t.endWayUp();
            }
            return;
        }
        while (t.wayIdx < t.way.size() - 1 && t.way.get(t.wayIdx).distSqr(bot.blockPosition()) <= 9.0) t.wayIdx++;
        walk(t, c, bot, owner, Vec3.atBottomCenterOf(t.way.get(t.wayIdx)), 0.8, false, tick);
    }

    /** A* from the player over what somebody on foot can walk, a few cells per tick within the navigator's budget. */
    private void searchWay(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, ServerPlayer owner, long tick) {
        if (t.open == null) {
            BlockPos start = NpcNavigator.snapLoaded(lvl, owner.blockPosition(), 2);
            if (start == null) start = NpcNavigator.snapLoaded(lvl, bot.blockPosition(), 2);
            if (start == null) return; // both hang in the air
            t.open = new PriorityQueue<>(Comparator.comparingDouble(Node::f));
            t.best = new HashMap<>();
            t.searched = 0;
            t.open.add(new Node(start, null, 0.0, 0.0));
            t.best.put(start.asLong(), 0.0);
        }
        if (!manager.getNavigator().getGlobalBudget().tryConsume(tick, SEARCH_NODES_PER_TICK)) return;
        for (int i = 0; i < SEARCH_NODES_PER_TICK; i++) {
            Node cur = t.open.poll();
            if (cur == null || ++t.searched > SEARCH_NODES) {
                t.open = null;
                t.best = null;
                noWalkableWay(lvl, c, t, bot);
                return;
            }
            if (cur.g() > t.best.getOrDefault(cur.pos().asLong(), Double.MAX_VALUE)) continue;
            if (isOutAt(lvl, c, cur.pos())) {
                List<BlockPos> way = new ArrayList<>();
                for (Node n = cur; n != null; n = n.parent()) way.add(0, n.pos());
                t.way = way;
                t.wayIdx = 0;
                t.open = null;
                t.best = null;
                return;
            }
            List<BlockPos> next = new ArrayList<>(6);
            for (Direction d : Direction.Plane.HORIZONTAL) {
                BlockPos n = NpcNavigator.findStepLoaded(lvl, cur.pos(), d.getStepX(), d.getStepZ(), false);
                if (n != null) next.add(n);
            }
            BlockState here = lvl.getBlockState(cur.pos());
            if (NpcNavigator.isClimbableBlock(here) || here.getFluidState().is(FluidTags.WATER)) {
                if (NpcNavigator.isWalkableLoaded(lvl, cur.pos().above())) next.add(cur.pos().above());
                if (NpcNavigator.isWalkableLoaded(lvl, cur.pos().below())) next.add(cur.pos().below());
            }
            for (BlockPos n : next) {
                if (!lvl.getBlockState(n.above()).getFluidState().isEmpty()) continue; // no diving
                if (lvl.getBlockState(n.below()).is(Blocks.MAGMA_BLOCK)) continue;
                double g = cur.g() + 1.0 + (lvl.getBlockState(n).getFluidState().isEmpty() ? 0.0 : 3.0);
                if (g >= t.best.getOrDefault(n.asLong(), Double.MAX_VALUE)) continue;
                t.best.put(n.asLong(), g);
                double left = "minecraft:the_nether".equals(c.caveDim)
                        ? Math.sqrt(n.distSqr(c.caveEntry)) : Math.max(0, lvl.getSeaLevel() - n.getY()) * 1.5;
                t.open.add(new Node(n, cur, g, g + left));
            }
        }
    }

    private void noWalkableWay(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot) {
        BlockPos feet = NpcNavigator.snapLoaded(lvl, bot.blockPosition(), 2);
        if ("minecraft:the_nether".equals(c.caveDim) || feet == null) {
            BlockPos at = c.caveEntry == null ? bot.blockPosition() : c.caveEntry;
            event(c, "up_lost", at.getX() + "," + at.getY() + "," + at.getZ());
            t.endWayUp();
            return;
        }
        event(c, "up_stairs", "-");
        t.stairFeet = feet;
        t.stairBlocks.add(feet.below());
    }

    private static List<BlockPos> stairCells(BlockPos feet, H3DorinPolicy.Direction2D dir) {
        List<BlockPos> out = new ArrayList<>(4);
        for (H3DorinPolicy.Pos p : CavePolicy.stairCells(new H3DorinPolicy.Pos(feet.getX(), feet.getY(), feet.getZ()), dir)) {
            out.add(new BlockPos(p.x(), p.y(), p.z()));
        }
        return out;
    }

    /** Why there can be no step this way, or null. Looks only; the leaks are counted against the stone he carries. */
    private String stairProblem(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, List<BlockPos> cells) {
        BlockPos base = cells.get(3);
        if (t.stairRoom.contains(base)) return "reach";
        int leaks = 0;
        for (BlockPos p : cells) {
            if (!lvl.isLoaded(p) || (t.stairBlocks.contains(p) && !p.equals(base))) return "reach";
            BlockState bs = lvl.getBlockState(p);
            if (DorinMinerManager.isFluid(bs)) return "liquid";
            String why = manager.getDorinManager().detectObstacle(lvl, c, true, CavePolicy::isNatural, p);
            if (why != null) return why;
            if (DorinMinerManager.findAttachedBlock(lvl, c, p, Set.copyOf(cells)) != null) return "player_built";
            for (Direction d : Direction.values()) {
                BlockPos nb = p.relative(d);
                if (!lvl.isLoaded(nb)) return "reach";
                if (!cells.contains(nb) && DorinMinerManager.isFluid(lvl.getBlockState(nb))) leaks++;
            }
        }
        if (isFluidAbove(lvl, cells.get(0)) || leaks > fillCount(c)) return "liquid";
        boolean gap = lvl.getBlockState(base).getCollisionShape(lvl, base).isEmpty();
        return gap && leaks >= fillCount(c) ? "no_cobble" : null;
    }

    /** One step at a time: clear three blocks of room, lay the stair, stand on it, wait for the player. */
    private void tickStairs(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, ServerPlayer owner, double dist) {
        t.waiting = CavePolicy.leaderWaits(dist, t.waiting);
        if (t.waiting || isOutAt(lvl, c, t.stairFeet)) {
            KestrelScoutManager.standStill(bot);
            if (!t.waiting && dist <= 4.0) {
                event(c, "up_done", "-");
                t.endWayUp();
            }
            return;
        }
        BlockPos head = t.stairFeet.above(2);
        if (t.stairSteps == 0 && !lvl.getBlockState(head).getCollisionShape(lvl, head).isEmpty()) {
            String why = makeSafe(lvl, c, bot, head, true); // a passage two blocks high: nobody could step up from here
            if ("wait".equals(why)) waitForRoom(c, t, bot);
            else if (why != null) stairsFailed(c, t, why);
            else startDig(lvl, c, t, head);
            return;
        }
        List<BlockPos> cells = null;
        String problem = null;
        boolean needsStone = false;
        for (H3DorinPolicy.Direction2D dir : CavePolicy.stairDirections(t.stairDir)) {
            List<BlockPos> tryCells = stairCells(t.stairFeet, dir);
            String why = stairProblem(lvl, c, t, tryCells);
            if (why == null) {
                cells = tryCells;
                t.stairDir = dir;
                break;
            }
            if (problem == null) problem = why;
            needsStone |= "no_cobble".equals(why);
        }
        BlockPos rock = cells == null && needsStone ? rockWithinReach(lvl, c, t, bot) : null;
        if (rock != null) { // he stands between walls of stone: a piece of them fills the gap
            startDig(lvl, c, t, rock);
            return;
        }
        if (cells == null) {
            stairsFailed(c, t, problem);
            return;
        }
        if (cells.stream().anyMatch(p -> isAtSomeonesFeet(lvl, p))) {
            waitForRoom(c, t, bot);
            return;
        }
        BlockPos base = cells.get(3);
        for (BlockPos p : cells) {
            BlockState bs = lvl.getBlockState(p);
            boolean solid = !bs.getCollisionShape(lvl, p).isEmpty();
            if (!p.equals(base)) {
                if (!solid) continue;
            } else if (solid && (bs.getBlock() instanceof StairBlock || !hasStone(c))) {
                continue; // laid already, or a plain step because he has no stone for a stair
            }
            if (solid) {
                String why = makeSafe(lvl, c, bot, p, true);
                if ("wait".equals(why)) {
                    waitForRoom(c, t, bot);
                } else if (why != null) {
                    stairsFailed(c, t, why);
                } else {
                    t.crowdTicks = 0;
                    startDig(lvl, c, t, p);
                }
                return;
            }
            layStep(lvl, c, base, t.stairDir);
            return;
        }
        // Loose sand comes down in a moment; what still hangs after two seconds hangs for good
        if (lvl.getBlockState(cells.get(0).above()).getBlock() instanceof FallingBlock && ++t.fallWait < 40) return;
        t.fallWait = 0;
        t.stairRoom.addAll(cells.subList(0, 3));
        t.stairRoom.add(t.stairFeet);
        t.stairRoom.add(t.stairFeet.above());
        t.stairBlocks.add(base);
        t.stairFeet = base.above();
        bot.setPos(t.stairFeet.getX() + 0.5, t.stairFeet.getY(), t.stairFeet.getZ() + 0.5);
        bot.setDeltaMovement(Vec3.ZERO);
        if (++t.stairSteps % 6 == 0 && torchCount(c) > 0) hangTorch(lvl, c, t, bot, t.stairFeet.above());
    }

    /** The nearest bare stone of a wall or ceiling around him that may be dug and gives something to build with, or null. */
    private BlockPos rockWithinReach(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot) {
        BlockPos feet = t.stairFeet;
        BlockPos best = null;
        for (BlockPos p : BlockPos.betweenClosed(feet.offset(-4, 0, -4), feet.offset(4, 3, 4))) {
            if (!lvl.isLoaded(p) || t.stairBlocks.contains(p) || (best != null && p.distSqr(feet) >= best.distSqr(feet))) continue;
            BlockState bs = lvl.getBlockState(p);
            if (!CavePolicy.givesFill(DorinMinerManager.blockId(bs))) continue;
            boolean bare = false;
            for (Direction d : Direction.values()) bare |= lvl.isLoaded(p.relative(d)) && lvl.getBlockState(p.relative(d)).isAir();
            if (bare && makeSafe(lvl, c, bot, p, false) == null) best = p.immutable();
        }
        return best;
    }

    private static void stairsFailed(WorkerContractManager.WorkerContract c, Trip t, String why) {
        event(c, "up_failed", why + " " + t.stairFeet.getX() + "," + t.stairFeet.getY() + "," + t.stairFeet.getZ());
        t.endWayUp();
    }

    private static void waitForRoom(WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot) {
        KestrelScoutManager.standStill(bot);
        if (++t.crowdTicks == 100) event(c, "crowded", "-");
    }

    private static boolean hasStone(WorkerContractManager.WorkerContract c) {
        return c.escrow.snapshot().stream().anyMatch(DorinMinerManager::isCobble);
    }

    private void layStep(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos base, H3DorinPolicy.Direction2D dir) {
        if (c.escrow.consumeOne(DorinMinerManager::isCobble).isEmpty()) {
            placeFill(lvl, c, base);
            return;
        }
        DorinMinerManager.putOwnBlock(lvl, manager.getWorkerManager(), c, base,
                Blocks.COBBLESTONE_STAIRS.defaultBlockState().setValue(StairBlock.FACING, DorinMinerManager.toMcDir(dir)));
    }

    private void hangTorch(ServerLevel lvl, WorkerContractManager.WorkerContract c, Trip t, ServerPlayer bot, BlockPos p) {
        for (Direction away : Direction.Plane.HORIZONTAL) {
            BlockState torch = Blocks.WALL_TORCH.defaultBlockState().setValue(HorizontalDirectionalBlock.FACING, away);
            BlockPos wall = p.relative(away.getOpposite());
            if (!lvl.getBlockState(p).isAir() || t.stairRoom.contains(wall) || !torch.canSurvive(lvl, p)
                    || away == DorinMinerManager.toMcDir(t.stairDir).getOpposite()) continue; // the wall ahead is dug next
            placeTorch(lvl, c, t, bot, p, torch);
            return;
        }
    }
}
