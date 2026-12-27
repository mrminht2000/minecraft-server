package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Container;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.animal.Animal;
import net.minecraft.world.item.DyeColor;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.BonemealSource;
import net.minecraft.world.level.block.BonemealableBlock;
import net.minecraft.world.level.block.CaveVines;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.CocoaBlock;
import net.minecraft.world.level.block.CropBlock;
import net.minecraft.world.level.block.HorizontalDirectionalBlock;
import net.minecraft.world.level.block.NetherWartBlock;
import net.minecraft.world.level.block.PitcherCropBlock;
import net.minecraft.world.level.block.SweetBerryBushBlock;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.entity.SignBlockEntity;
import net.minecraft.world.level.block.entity.SignText;
import net.minecraft.world.level.block.entity.SignTextSlot;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.DoubleBlockHalf;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Live Minecraft integration for H2 Tomas (and extra relief druid Alder) Farmhand & Herd Tender.
 *
 * Handles all 16 crop types with vanilla Block.getDrops parity, FarmlandTrampleMixin zero-trample
 * protection, bone meal from supply chest, strict opt-in animal feeding (<= 24/species cap + seed
 * reserve), chunk-forced growth tracking with startup reconciliation, full-produce-chest no-drop
 * safety, and lone-server quiet rest when 0 real players are online.
 */
public final class TomasFarmManager {

    private static final int MAX_SCAN_BLOCKS_PER_TICK = 256;
    private static final int WORK_ACTIONS_PER_TICK = 12;
    private static final int RESCAN_TICKS = 60 * 20;
    private static final int WALK_GIVE_UP_TICKS = 20 * 20;
    private static final int CHEST_SPOT_RADIUS = 4;
    /** No neighbour updates and no drops: a crop that is two blocks tall must not break its own other half. */
    private static final int REPLACE_QUIETLY = Block.UPDATE_CLIENTS | Block.UPDATE_KNOWN_SHAPE | Block.UPDATE_SUPPRESS_DROPS;

    private static final class TomasState {
        int fieldIdx = 0;
        int curX, curY, curZ;
        boolean scanActive = false;
        boolean scannedOnce = false;
        boolean workBelowThreshold = false;
        int plantedCount = 0;
        int matureCount = 0;
        int growingCount = 0;
        final Map<Item, Integer> plantedBySeed = new HashMap<>();
        final List<BlockPos> matureQueue = new ArrayList<>();
        final List<BlockPos> bonemealQueue = new ArrayList<>();
        final List<BlockPos> replantQueue = new ArrayList<>();
        final List<BlockPos> hoeQueue = new ArrayList<>();
        final Set<Item> supplyItems = new HashSet<>();
        final Map<Integer, List<BlockPos>> emptySoil = new HashMap<>(); // field index -> farmland with nothing on it
        final Set<Integer> plantedFields = new HashSet<>();
        Item sowSeed = null;
        boolean seedMissed = false;
        final Set<BlockPos> unreachable = new HashSet<>();
        BlockPos workTarget = null;
        double workTargetBestDist = 0.0;
        int workTargetTicks = 0;
        long lastCycleStartMs = 0L;
        long lastCycleDurationMs = 5L * 60_000L;
        int wakeCheckTicks = 0;
        int idleTicks = 0;
        boolean fullWarned = false;
        long lastWakeEmitTick = -1000L;
        long lastStrollTick = -1000L;
        BlockPos strollTarget = null;
        final NpcNavigator.NavSession navSession = new NpcNavigator.NavSession();

        boolean nothingQueued() {
            return matureQueue.isEmpty() && replantQueue.isEmpty() && hoeQueue.isEmpty() && bonemealQueue.isEmpty();
        }
    }

    private final Map<String, TomasState> states = new ConcurrentHashMap<>();
    private HumanAiManager manager;
    private boolean reconciledAfterLoad = false;
    /** Set by releaseAllForcedChunks (worker switched off) until someone starts Tomas again. */
    private boolean forcingSuspended = false;

    public void setManager(HumanAiManager manager) {
        this.manager = manager;
    }

    public String addField(MinecraftServer server, String id, BlockPos a, BlockPos b) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        if (!"minecraft:overworld".equals(c.dimId)) return "ERR overworld_only";
        H2TomasPolicy.FieldBox box = new H2TomasPolicy.FieldBox(
                a.getX(), a.getY(), a.getZ(), b.getX(), b.getY(), b.getZ()
        );
        if (!H2TomasPolicy.isValidFieldDims(box.sizeX(), box.sizeY(), box.sizeZ())) {
            return "ERR field_dims_max_64x16x64";
        }
        List<H2TomasPolicy.FieldBox> trial = new ArrayList<>(c.farmFields);
        trial.add(box);
        int chunksAfter = H2TomasPolicy.countDistinctChunks(trial);
        if (!H2TomasPolicy.canAddField(c.farmFields.size(), chunksAfter)) {
            return "ERR field_or_64chunk_limit";
        }
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null && BuilderJobManager.isBuildOwnershipEnabled()) {
            String other = manager.getBuilderManager().findOtherOwnerInBox(lvl, a, b, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        c.farmFields.add(box);
        forcingSuspended = false;
        forceFieldChunks(lvl, c);
        states.computeIfAbsent(c.id, k -> new TomasState()).scannedOnce = false;
        c.hasWork = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "FIELD_ADDED id=" + c.id + " fields=" + c.farmFields.size() + " chunks=" + c.forcedChunkKeys.size();
    }

    /** Stops tending the fields with this corner. What he carries stays with him; the count starts over without them. */
    boolean removeField(MinecraftServer server, WorkerContractManager.WorkerContract c, BlockPos min) {
        if (!c.farmFields.removeIf(f -> f.minX() == min.getX() && f.minY() == min.getY() && f.minZ() == min.getZ())) {
            return false;
        }
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (!c.paused && isFunded(c)) forceFieldChunks(lvl, c);
        TomasState st = states.computeIfAbsent(c.id, k -> new TomasState());
        st.workTarget = null;
        st.workBelowThreshold |= c.hasWork;
        beginFieldScan(lvl, c, st); // also empties the queues, so he takes nothing more from that field
        return true;
    }

    /** "no_seed" while a field lies bare for want of seed. */
    public String idleReason(String contractId) {
        TomasState st = states.get(contractId);
        return st != null && st.seedMissed ? "no_seed" : "";
    }

    public String clearFields(MinecraftServer server, String id) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        manager.getWorkerManager().releaseContractForcedChunksSafely(server, c);
        c.farmFields.clear();
        states.computeIfAbsent(c.id, k -> new TomasState()).scannedOnce = false;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "FIELDS_CLEARED id=" + c.id;
    }

    public String setProduceChest(MinecraftServer server, String id, BlockPos pos) {
        return setTypedChest(server, id, pos, true);
    }

    public String setSupplyChest(MinecraftServer server, String id, BlockPos pos) {
        return setTypedChest(server, id, pos, false);
    }

    private String setTypedChest(MinecraftServer server, String id, BlockPos pos, boolean produce) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null && lvl.isLoaded(pos)) {
            BlockEntity be = lvl.getBlockEntity(pos);
            if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) {
                return "ERR loot_table_chest";
            }
            if (!(be instanceof Container)) return "ERR not_container";
            if (BuilderJobManager.isBuildOwnershipEnabled()) {
                String other = manager.getBuilderManager().findOtherOwnerAt(lvl, pos, c.ownerLower);
                if (other != null) return "ERR claimed_by:" + other;
            }
        }
        if (produce) {
            c.produceChestPos = pos.immutable();
        } else {
            c.supplyChestPos = pos.immutable();
        }
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return (produce ? "PRODUCE_SET" : "SUPPLY_SET") + " id=" + c.id + " pos=" + pos.getX() + "," + pos.getY() + "," + pos.getZ();
    }

    public String placeFarmChests(MinecraftServer server, String id, BlockPos origin) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null || !lvl.isLoaded(origin)) return "ERR unloaded";
        BlockPos p1 = findChestSpot(lvl, c, origin);
        if (p1 == null) return "ERR no_free_spot";
        BlockPos p2 = p1.east();
        if (BuilderJobManager.isBuildOwnershipEnabled()) {
            String other = manager.getBuilderManager().findOtherOwnerInBox(lvl, p1, p2, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        placeLabeledChest(lvl, p1, "Produce");
        placeLabeledChest(lvl, p2, "Supply");
        c.produceChestPos = p1;
        c.supplyChestPos = p2;
        c.produceKitPlaced = true;
        c.supplyKitPlaced = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "FARM_CHESTS_PLACED id=" + c.id;
    }

    /** Nearest spot with room for two chests and their signs, on solid ground outside the fields. Nothing is replaced. */
    private static BlockPos findChestSpot(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos origin) {
        BlockPos best = null;
        for (int dx = -CHEST_SPOT_RADIUS; dx <= CHEST_SPOT_RADIUS; dx++) {
            for (int dz = -CHEST_SPOT_RADIUS; dz <= CHEST_SPOT_RADIUS; dz++) {
                for (int dy = -2; dy <= 2; dy++) {
                    BlockPos p = origin.offset(dx, dy, dz);
                    if (best != null && p.distSqr(origin) >= best.distSqr(origin)) continue;
                    if (isFreeChestSpot(lvl, c, p) && isFreeChestSpot(lvl, c, p.east())) best = p;
                }
            }
        }
        return best;
    }

    private static boolean isFreeChestSpot(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos pos) {
        if (!lvl.isLoaded(pos) || !lvl.getBlockState(pos).isAir() || !lvl.getBlockState(pos.above()).isAir()) return false;
        BlockPos floor = pos.below();
        if (!lvl.getBlockState(floor).isFaceSturdy(lvl, floor, Direction.UP)) return false;
        for (H2TomasPolicy.FieldBox f : c.farmFields) {
            if (f.contains(pos.getX(), pos.getY(), pos.getZ())) return false;
        }
        return true;
    }

    public String setPen(MinecraftServer server, String id, BlockPos a, BlockPos b) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        if (!"minecraft:overworld".equals(c.dimId)) return "ERR overworld_only";
        H2TomasPolicy.FieldBox box = new H2TomasPolicy.FieldBox(
                a.getX(), a.getY(), a.getZ(), b.getX(), b.getY(), b.getZ()
        );
        if (!H2TomasPolicy.isValidFieldDims(box.sizeX(), box.sizeY(), box.sizeZ())) {
            return "ERR pen_dims_max_64x16x64";
        }
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null && BuilderJobManager.isBuildOwnershipEnabled()) {
            String other = manager.getBuilderManager().findOtherOwnerInBox(lvl, a, b, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        c.penMin = new BlockPos(Math.min(a.getX(), b.getX()), Math.min(a.getY(), b.getY()), Math.min(a.getZ(), b.getZ()));
        c.penMax = new BlockPos(Math.max(a.getX(), b.getX()), Math.max(a.getY(), b.getY()), Math.max(a.getZ(), b.getZ()));
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "PEN_SET id=" + c.id;
    }

    public String setFeeding(String id, boolean allowed, int cap) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        c.feedingAllowed = allowed;
        c.penSpeciesCap = H2TomasPolicy.clampPenCap(cap);
        states.computeIfAbsent(c.id, k -> new TomasState()).scannedOnce = false;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "FEEDING id=" + c.id + " allowed=" + allowed + " cap=" + c.penSpeciesCap;
    }

    public String setBoneMeal(String id, boolean allowed) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        c.useBoneMeal = allowed;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "BONEMEAL id=" + c.id + " allowed=" + allowed;
    }

    public String startContract(MinecraftServer server, String id) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        if (c.farmFields.isEmpty() && c.penMin == null) return "ERR no_field_or_pen";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        forcingSuspended = false;
        c.paused = false;
        c.pauseReason = "";
        c.unpaidSinceMs = 0L;
        forceFieldChunks(lvl, c);
        c.hasWork = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        TomasState st = states.computeIfAbsent(c.id, k -> new TomasState());
        st.fullWarned = false;
        st.lastCycleStartMs = System.currentTimeMillis();
        st.workBelowThreshold = true;
        st.unreachable.clear();
        beginFieldScan(lvl, c, st);
        return "TOMAS_STARTED id=" + c.id + " forced=" + c.forcedChunkKeys.size();
    }

    public String statusLine(String id) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        TomasState st = states.get(c.id);
        int planted = st == null ? 0 : st.plantedCount;
        int mature = st == null ? 0 : st.matureCount;
        int eta = H2TomasPolicy.estimateNextWakeMinutes(st == null ? 5L * 60_000L : st.lastCycleDurationMs);
        return String.format(
                Locale.ROOT,
                "TOMAS id=%s fields=%d forced=%d planted=%d mature=%d harvested=%d fed=%d wages=%d escrow=%d feeding=%s cap=%d bonemeal=%s paused=%s reason=%s scan=%s turn=%s unpaid=%d etaMin=%d",
                c.id, c.farmFields.size(), c.forcedChunkKeys.size(), planted, mature,
                c.cropsHarvestedTotal, c.animalsFedTotal, c.wagesPaid, c.escrow.auditTotalCount(),
                c.feedingAllowed, c.penSpeciesCap, c.useBoneMeal, c.paused,
                c.pauseReason.isEmpty() ? "none" : c.pauseReason,
                st != null && st.scanActive,
                manager.getWorkerManager().isActiveTurnForOwner("tomas", c.ownerName),
                c.unpaidSinceMs,
                eta
        );
    }

    public int countAllForcedChunks() {
        int total = 0;
        for (WorkerContractManager.WorkerContract c : manager.getWorkerManager().allContracts()) {
            if ("tomas".equals(c.workerType)) total += c.forcedChunkKeys.size();
        }
        return total;
    }

    public int releaseAllForcedChunks(MinecraftServer server) {
        forcingSuspended = true;
        int released = 0;
        WorkerContractManager wm = manager.getWorkerManager();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if ("tomas".equals(c.workerType) && !c.forcedChunkKeys.isEmpty()) {
                released += c.forcedChunkKeys.size();
                wm.releaseContractForcedChunksSafely(server, c);
            }
        }
        wm.markDirty();
        return released;
    }

    public void reconcileForcedChunks(MinecraftServer server) {
        if (server == null || manager == null) return;
        forcingSuspended = false;
        WorkerContractManager wm = manager.getWorkerManager();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"tomas".equals(c.workerType)) continue;
            if (c.paused || !isFunded(c) || c.farmFields.isEmpty()) {
                wm.releaseContractForcedChunksSafely(server, c);
            } else {
                forceFieldChunks(WorkerContractManager.resolveLevelPublic(server, c.dimId), c);
            }
        }
    }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null || manager == null) return;
        if (!reconciledAfterLoad) {
            // The contract file is read on the first server tick, after onServerStarted
            reconciledAfterLoad = true;
            reconcileForcedChunks(server);
        }
        WorkerContractManager wm = manager.getWorkerManager();
        Collection<WorkerContractManager.WorkerContract> contracts = wm.allContracts();
        states.keySet().removeIf(id -> wm.getContract(id) == null);
        Set<String> busyWorkers = new HashSet<>();
        for (WorkerContractManager.WorkerContract c : contracts) {
            if ("tomas".equals(c.workerType) && wm.runGuarded(c, () -> tickContract(server, wm, c, serverTick))) {
                busyWorkers.add(c.workerId);
            }
        }
        // Paused, unpaid and waiting contracts have no turn, so idling is judged per worker after all contracts.
        for (WorkerContractManager.WorkerContract c : contracts) {
            if (!"tomas".equals(c.workerType)) continue;
            TomasState st = states.computeIfAbsent(c.id, k -> new TomasState());
            ServerPlayer bot = busyWorkers.add(c.workerId) ? manager.findOnlinePlayer(server, c.workerId) : null;
            if (bot == null) {
                st.idleTicks = 0;
                continue;
            }
            // Quiet rest when waiting: gently stroll only if a real player is within 32 blocks
            if (!c.paused && hasRealPlayerWithin(server, bot, 32.0)) {
                tickQuietRestStroll(bot, c, st, serverTick);
            } else {
                standStill(bot, c, st, serverTick);
            }
            if (mustStayOnline(server, c.workerId) || manager.getWorkerManager().isSettlingIn(c.workerId)) {
                st.idleTicks = 0;
            } else if (++st.idleTicks >= H0WorkerPolicy.IDLE_LOGOUT_TICKS) {
                st.idleTicks = 0;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} tomas", c.workerId, c.ownerName);
            }
        }
    }

    /** Alone on the server with crops still growing he stays, because an empty server stops its clock (H0.3). */
    public boolean mustStayOnline(MinecraftServer server, String workerId) {
        boolean growing = false;
        for (WorkerContractManager.WorkerContract c : manager.getWorkerManager().allContracts()) {
            TomasState st = states.get(c.id);
            growing |= !c.paused && st != null && st.growingCount > 0 && c.workerId.equals(workerId);
        }
        return !H2TomasPolicy.shouldLogoutWhenWaiting(countRealPlayersOnline(server), growing);
    }

    /** Counts crops for every contract, and works the one whose turn it is. True while the worker is needed there. */
    private boolean tickContract(
            MinecraftServer server,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            long serverTick
    ) {
        if (c.paused || !isFunded(c)) {
            wm.releaseContractForcedChunksSafely(server, c);
            if (c.paused) return false;
        }
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null) return false;
        TomasState st = states.computeIfAbsent(c.id, k -> new TomasState());
        ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
        if (bot != null && bot.level() != lvl) return false;
        if (!c.useBoneMeal || c.supplyChestPos == null) {
            st.bonemealQueue.clear();
        }

        // Chunk-sliced field scan runs even while logged out, every 60s, and decides whether Tomas is needed
        if (st.scanActive) {
            tickScanSlice(lvl, c, st);
            if (!st.scanActive) finishFieldScan(server, lvl, wm, c, st, bot);
            return false;
        }
        boolean working = c.hasWork && bot != null;
        if (!st.scannedOnce || (!working && ++st.wakeCheckTicks >= RESCAN_TICKS)) {
            // New field, new pen setting or server restart: finish what was already under way
            if (!st.scannedOnce) st.workBelowThreshold |= c.hasWork;
            if (isFunded(c)) forceFieldChunks(lvl, c);
            beginFieldScan(lvl, c, st);
            return false;
        }
        if (!c.hasWork || !wm.isActiveTurnForOwner("tomas", c.ownerName)) {
            st.workTarget = null;
            return false;
        }

        // NEVER perform telekinetic farming/feeding when bot is offline!
        if (bot == null) {
            if ((serverTick - st.lastWakeEmitTick) >= 300L) {
                st.lastWakeEmitTick = serverTick;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} tomas", c.workerId, c.ownerName);
            }
            return false;
        }
        tickWork(server, lvl, wm, c, st, bot, serverTick);
        return true;
    }

    private static boolean isFunded(WorkerContractManager.WorkerContract c) {
        return c.unpaidSinceMs == 0L || c.creditBalance > 0;
    }

    private void tickWork(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            TomasState st,
            ServerPlayer bot,
            long serverTick
    ) {
        if (st.strollTarget != null) standStill(bot, c, st, serverTick);
        // Flush any carried escrow into produce chest BEFORE harvesting more
        if (!c.escrow.isEmpty() && !tryFlushEscrowToProduce(lvl, wm, c, st)) {
            return; // Produce chest full -> paused safely, 0 ground drops!
        }

        int actions = 0;
        for (BlockPos hp : takeInReach(st.hoeQueue, bot, WORK_ACTIONS_PER_TICK)) {
            if (lvl.isLoaded(hp) && lvl.getBlockState(hp).is(Blocks.DIRT) && lvl.getBlockState(hp.above()).isAir()) {
                lvl.setBlockAndUpdate(hp, Blocks.FARMLAND.defaultBlockState());
                SaveGuard.markBlock(lvl, hp);
            }
            actions++;
        }
        for (BlockPos rp : takeInReach(st.replantQueue, bot, WORK_ACTIONS_PER_TICK - actions)) {
            tryReplantEmptyFarmland(lvl, c, st, rp);
            actions++;
        }
        List<BlockPos> ripe = takeInReach(st.matureQueue, bot, WORK_ACTIONS_PER_TICK - actions);
        int done = 0;
        while (done < ripe.size() && actions < WORK_ACTIONS_PER_TICK) {
            BlockPos mp = ripe.get(done);
            BlockPos cutAt = lvl.isLoaded(mp) ? topOfPlant(lvl, mp) : mp;
            if (lvl.isLoaded(mp) && !harvestOneBlock(server, lvl, wm, c, bot, cutAt)) break; // unpaid
            actions++;
            if (cutAt.equals(mp)) done++;
        }
        st.matureQueue.addAll(ripe.subList(done, ripe.size()));
        if (c.paused) return;
        for (BlockPos bp : takeInReach(st.bonemealQueue, bot, actions < WORK_ACTIONS_PER_TICK ? 1 : 0)) {
            tryApplyBoneMeal(lvl, c, st, bp);
            actions++;
        }

        if (actions > 0) {
            standStill(bot, c, st, serverTick);
            return;
        }
        if (!st.nothingQueued()) {
            walkToNearestWork(bot, c, st, serverTick);
            return;
        }
        if (!c.escrow.isEmpty()) return;
        if (c.feedingAllowed && c.penMin != null && c.penMax != null) {
            if (serverTick % 40L != 0L) return;
            if (feedAnimals(server, lvl, wm, c, st, false)) return;
        }
        long now = System.currentTimeMillis();
        if (st.lastCycleStartMs > 0L) {
            st.lastCycleDurationMs = Math.max(60_000L, now - st.lastCycleStartMs);
        }
        st.lastCycleStartMs = now;
        st.wakeCheckTicks = 0;
        setHasWork(wm, c, false);
    }

    private static void setHasWork(WorkerContractManager wm, WorkerContractManager.WorkerContract c, boolean hasWork) {
        if (c.hasWork == hasWork) return;
        c.hasWork = hasWork;
        c.dirty = true;
        wm.markDirty();
    }

    private static boolean inReach(ServerPlayer bot, BlockPos pos) {
        return H2TomasPolicy.inReach(bot.getX(), bot.getEyeY(), bot.getZ(), pos.getX(), pos.getY(), pos.getZ());
    }

    /** Removes and returns up to {@code max} queued blocks Tomas can touch from where he stands. */
    private static List<BlockPos> takeInReach(List<BlockPos> queue, ServerPlayer bot, int max) {
        List<BlockPos> out = new ArrayList<>();
        if (max > 0) queue.removeIf(p -> out.size() < max && inReach(bot, p) && out.add(p));
        return out;
    }

    private void walkToNearestWork(ServerPlayer bot, WorkerContractManager.WorkerContract c, TomasState st, long serverTick) {
        if (st.workTarget == null) {
            double best = Double.MAX_VALUE;
            for (List<BlockPos> queue : List.of(st.matureQueue, st.replantQueue, st.hoeQueue, st.bonemealQueue)) {
                for (BlockPos p : queue) {
                    double d = bot.blockPosition().distSqr(p);
                    if (d < best) {
                        best = d;
                        st.workTarget = p;
                    }
                }
            }
            st.workTargetBestDist = Double.MAX_VALUE;
            st.workTargetTicks = 0;
        }
        Vec3 goal = Vec3.atCenterOf(st.workTarget);
        double dist = bot.position().distanceTo(goal);
        if (dist < st.workTargetBestDist - 1.0) {
            st.workTargetBestDist = dist;
            st.workTargetTicks = 0;
        } else if (++st.workTargetTicks > WALK_GIVE_UP_TICKS) {
            // No way there: leave this patch alone until the owner starts Tomas again
            BlockPos lost = st.workTarget;
            for (List<BlockPos> queue : List.of(st.matureQueue, st.replantQueue, st.hoeQueue, st.bonemealQueue)) {
                for (BlockPos p : queue) {
                    if (p.distSqr(lost) <= 16.0) st.unreachable.add(p);
                }
                queue.removeAll(st.unreachable);
            }
            standStill(bot, c, st, serverTick);
            return;
        }
        if (manager.getNavigator().stepToward(bot, st.navSession, goal, 2.0, false, false, c.ownerLower, manager, serverTick)) {
            st.workTarget = null;
        }
    }

    /** Drops any walking target; walking to where he already stands releases the movement keys. */
    private void standStill(ServerPlayer bot, WorkerContractManager.WorkerContract c, TomasState st, long serverTick) {
        if (st.workTarget == null && st.strollTarget == null) return;
        st.workTarget = null;
        st.strollTarget = null;
        manager.getNavigator().stepToward(
                bot, st.navSession, bot.position(), 1.0, false, false, c.ownerLower, manager, serverTick
        );
        st.navSession.resetPath();
        st.navSession.resetStuck();
    }

    private void beginFieldScan(ServerLevel lvl, WorkerContractManager.WorkerContract c, TomasState st) {
        st.plantedCount = 0;
        st.matureCount = 0;
        st.growingCount = 0;
        st.wakeCheckTicks = 0;
        st.scannedOnce = true;
        st.plantedBySeed.clear();
        st.matureQueue.clear();
        st.bonemealQueue.clear();
        st.replantQueue.clear();
        st.hoeQueue.clear();
        st.supplyItems.clear();
        st.emptySoil.clear();
        st.plantedFields.clear();
        st.sowSeed = null;
        Container supply = resolveContainer(lvl, c.supplyChestPos);
        for (int i = 0; supply != null && i < supply.getContainerSize(); i++) {
            ItemStack is = supply.getItem(i);
            if (is.isEmpty()) continue;
            st.supplyItems.add(is.getItem());
            if (st.sowSeed == null && H2TomasPolicy.isSowable(BuiltInRegistries.ITEM.getKey(is.getItem()).toString())) {
                st.sowSeed = is.getItem();
            }
        }
        st.fieldIdx = 0;
        if (!c.farmFields.isEmpty()) {
            H2TomasPolicy.FieldBox f = c.farmFields.get(0);
            st.curX = f.minX();
            st.curY = f.minY();
            st.curZ = f.minZ();
        }
        st.scanActive = true;
    }

    /** Below the wake threshold Tomas is left alone, unless he was just told to start or is already there to help. */
    private void finishFieldScan(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            TomasState st,
            ServerPlayer bot
    ) {
        boolean bareField = false;
        for (Map.Entry<Integer, List<BlockPos>> e : st.emptySoil.entrySet()) {
            if (st.plantedFields.contains(e.getKey())) continue;
            bareField = true;
            if (st.sowSeed != null) st.replantQueue.addAll(e.getValue());
        }
        boolean seedMissing = bareField && st.sowSeed == null && (c.supplyChestPos == null || lvl.isLoaded(c.supplyChestPos));
        if (seedMissing && !st.seedMissed) wm.reportReason(c, "no_seed", null);
        st.seedMissed = seedMissing;
        boolean upkeep = !st.replantQueue.isEmpty() || !st.bonemealQueue.isEmpty();
        boolean needed = H2TomasPolicy.hasWork(
                st.matureCount, st.plantedCount, !st.matureQueue.isEmpty(), upkeep, st.workBelowThreshold, bot != null
        );
        st.workBelowThreshold = false;
        setHasWork(wm, c, needed || (bareField && st.sowSeed != null) || !c.escrow.isEmpty() || feedAnimals(server, lvl, wm, c, st, true));
    }

    private void tickScanSlice(ServerLevel lvl, WorkerContractManager.WorkerContract c, TomasState st) {
        int scanned = 0;
        while (scanned < MAX_SCAN_BLOCKS_PER_TICK && st.scanActive) {
            if (st.fieldIdx >= c.farmFields.size()) {
                st.scanActive = false;
                return;
            }
            H2TomasPolicy.FieldBox f = c.farmFields.get(st.fieldIdx);
            BlockPos bp = new BlockPos(st.curX, st.curY, st.curZ);
            if (lvl.isLoaded(bp)) {
                int before = st.plantedCount;
                inspectFarmBlock(lvl, c, st, bp);
                if (st.plantedCount > before) st.plantedFields.add(st.fieldIdx);
            }
            scanned++;
            st.curX++;
            if (st.curX > f.maxX()) {
                st.curX = f.minX();
                st.curZ++;
                if (st.curZ > f.maxZ()) {
                    st.curZ = f.minZ();
                    st.curY++;
                    if (st.curY > f.maxY()) {
                        st.fieldIdx++;
                        if (st.fieldIdx < c.farmFields.size()) {
                            H2TomasPolicy.FieldBox nf = c.farmFields.get(st.fieldIdx);
                            st.curX = nf.minX();
                            st.curY = nf.minY();
                            st.curZ = nf.minZ();
                        } else {
                            st.scanActive = false;
                        }
                    }
                }
            }
        }
    }

    private void inspectFarmBlock(ServerLevel lvl, WorkerContractManager.WorkerContract c, TomasState st, BlockPos pos) {
        if (st.unreachable.contains(pos)) return;
        BlockState bs = lvl.getBlockState(pos);
        Block b = bs.getBlock();
        if (b == Blocks.DIRT && lvl.getBlockState(pos.above()).isAir()) {
            int adjFarm = 0;
            for (Direction d : Direction.Plane.HORIZONTAL) {
                if (lvl.getBlockState(pos.relative(d)).is(Blocks.FARMLAND)) adjFarm++;
            }
            if (adjFarm >= 2) st.hoeQueue.add(pos.immutable());
            return;
        }
        if (bs.isAir() && lvl.getBlockState(pos.below()).is(Blocks.FARMLAND)) {
            st.emptySoil.computeIfAbsent(st.fieldIdx, k -> new ArrayList<>()).add(pos.immutable());
            for (Direction d : Direction.Plane.HORIZONTAL) {
                Block side = lvl.getBlockState(pos.relative(d)).getBlock();
                if (side instanceof CropBlock && st.supplyItems.contains(seedForCrop(side))) {
                    st.replantQueue.add(pos.immutable());
                    break;
                }
            }
            return;
        }
        if (b instanceof CropBlock cb) {
            st.plantedCount++;
            trackSeedForCrop(st, b);
            if (cb.isMaxAge(bs)) {
                st.matureCount++;
                st.matureQueue.add(pos.immutable());
            } else {
                st.growingCount++;
                if (canUseBoneMeal(lvl, c, st, pos, bs)) st.bonemealQueue.add(pos.immutable());
            }
            return;
        }
        if (isFarmedTorchflower(lvl, pos, b)) {
            st.plantedCount++;
            st.matureCount++;
            st.matureQueue.add(pos.immutable());
            return;
        }
        if (b instanceof PitcherCropBlock && bs.getValue(PitcherCropBlock.HALF) == DoubleBlockHalf.LOWER) {
            st.plantedCount++;
            if (bs.getValue(PitcherCropBlock.AGE) >= PitcherCropBlock.MAX_AGE) {
                st.matureCount++;
                st.matureQueue.add(pos.immutable());
            } else {
                st.growingCount++;
                if (canUseBoneMeal(lvl, c, st, pos, bs)) st.bonemealQueue.add(pos.immutable());
            }
            return;
        }
        if (b == Blocks.NETHER_WART) {
            st.plantedCount++;
            st.plantedBySeed.merge(Items.NETHER_WART, 1, Integer::sum);
            if (bs.getValue(NetherWartBlock.AGE) >= NetherWartBlock.MAX_AGE) {
                st.matureCount++;
                st.matureQueue.add(pos.immutable());
            } else {
                st.growingCount++;
            }
            return;
        }
        if (b == Blocks.COCOA) {
            st.plantedCount++;
            if (bs.getValue(CocoaBlock.AGE) >= CocoaBlock.MAX_AGE) {
                st.matureCount++;
                st.matureQueue.add(pos.immutable());
            } else {
                st.growingCount++;
                if (canUseBoneMeal(lvl, c, st, pos, bs)) st.bonemealQueue.add(pos.immutable());
            }
            return;
        }
        if (isFruitOnStem(lvl, pos, b)) {
            st.matureCount++;
            st.matureQueue.add(pos.immutable());
            return;
        }
        String path = BuiltInRegistries.BLOCK.getKey(b).getPath();
        if (path.endsWith("melon_stem") || path.endsWith("pumpkin_stem")) {
            st.plantedCount++;
            if (!path.startsWith("attached_")) st.growingCount++;
            return;
        }
        if (isTallCuttable(b)) {
            BlockPos below = pos.below();
            if (!isTallCuttable(lvl.getBlockState(below).getBlock())) {
                st.plantedCount++;
                st.growingCount++;
                return;
            }
            // One entry per plant, at its lowest cut; the segments above come off first
            if (pos.getY() == c.farmFields.get(st.fieldIdx).minY() || !isTallCuttable(lvl.getBlockState(below.below()).getBlock())) {
                st.matureCount += topOfPlant(lvl, pos).getY() - pos.getY() + 1;
                st.matureQueue.add(pos.immutable());
            }
            return;
        }
        if (b == Blocks.SWEET_BERRY_BUSH) {
            st.plantedCount++;
            if (bs.getValue(SweetBerryBushBlock.AGE) >= 3) {
                st.matureCount++;
                st.matureQueue.add(pos.immutable());
            } else {
                st.growingCount++;
                if (canUseBoneMeal(lvl, c, st, pos, bs)) st.bonemealQueue.add(pos.immutable());
            }
            return;
        }
        if ((b == Blocks.CAVE_VINES || b == Blocks.CAVE_VINES_PLANT) && bs.hasProperty(CaveVines.BERRIES)) {
            st.plantedCount++;
            if (bs.getValue(CaveVines.BERRIES)) {
                st.matureCount++;
                st.matureQueue.add(pos.immutable());
            } else {
                st.growingCount++;
            }
        }
    }

    private boolean harvestOneBlock(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            ServerPlayer bot,
            BlockPos pos
    ) {
        BlockState bs = lvl.getBlockState(pos);
        Block b = bs.getBlock();
        List<ItemStack> drops = new ArrayList<>();
        BlockState replantState;
        Item replantSeed = null;
        BlockPos otherHalf = null;

        if (b instanceof CropBlock cb && cb.isMaxAge(bs)) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            replantState = cb.getStateForAge(0);
            replantSeed = seedForCrop(b);
        } else if (isFarmedTorchflower(lvl, pos, b)) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            replantState = Blocks.TORCHFLOWER_CROP.defaultBlockState();
            replantSeed = Items.TORCHFLOWER_SEEDS;
        } else if (b instanceof PitcherCropBlock && bs.getValue(PitcherCropBlock.HALF) == DoubleBlockHalf.LOWER
                && bs.getValue(PitcherCropBlock.AGE) >= PitcherCropBlock.MAX_AGE) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            if (lvl.getBlockState(pos.above()).getBlock() instanceof PitcherCropBlock) {
                otherHalf = pos.above();
            }
            replantState = bs.setValue(PitcherCropBlock.AGE, 0).setValue(PitcherCropBlock.HALF, DoubleBlockHalf.LOWER);
            replantSeed = Items.PITCHER_POD;
        } else if (b == Blocks.NETHER_WART && bs.getValue(NetherWartBlock.AGE) >= NetherWartBlock.MAX_AGE) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            replantState = bs.setValue(NetherWartBlock.AGE, 0);
            replantSeed = Items.NETHER_WART;
        } else if (b == Blocks.COCOA && bs.getValue(CocoaBlock.AGE) >= CocoaBlock.MAX_AGE) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            replantState = bs.setValue(CocoaBlock.AGE, 0);
            replantSeed = Items.COCOA_BEANS;
        } else if (isFruitOnStem(lvl, pos, b)) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            replantState = Blocks.AIR.defaultBlockState();
        } else if (isTallCuttable(b) && isTallCuttable(lvl.getBlockState(pos.below()).getBlock())) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            if (b == Blocks.KELP || b == Blocks.KELP_PLANT) {
                boolean enclosed = true;
                for (Direction d : Direction.Plane.HORIZONTAL) {
                    if (lvl.getBlockState(pos.relative(d)).isAir()) {
                        enclosed = false;
                        break;
                    }
                }
                replantState = (enclosed || lvl.getBlockState(pos.above()).getFluidState().isSource())
                        ? Blocks.WATER.defaultBlockState()
                        : Blocks.AIR.defaultBlockState();
            } else {
                replantState = Blocks.AIR.defaultBlockState();
            }
        } else if (b == Blocks.SWEET_BERRY_BUSH && bs.getValue(SweetBerryBushBlock.AGE) >= 3) {
            int qty = 2 + lvl.getRandom().nextInt(2);
            drops.add(new ItemStack(Items.SWEET_BERRIES, qty));
            replantState = bs.setValue(SweetBerryBushBlock.AGE, 1);
        } else if ((b == Blocks.CAVE_VINES || b == Blocks.CAVE_VINES_PLANT)
                && bs.hasProperty(CaveVines.BERRIES) && bs.getValue(CaveVines.BERRIES)) {
            drops.add(new ItemStack(Items.GLOW_BERRIES, 1));
            replantState = bs.setValue(CaveVines.BERRIES, false);
        } else {
            return true;
        }

        // Charge 1 Emerald per effectiveUnitsPerEmerald(128, mult) crops strictly BEFORE mutating!
        if (c.paidUnitsRemaining <= 0) {
            int base = wm.getSyncedPrice(c, "crops_per_emerald", 128);
            int perEm = H0WorkerPolicy.effectiveUnitsPerEmerald(base, c.priceMultiplier);
            if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
                pauseUnpaid(server, wm, c);
                return false;
            }
            c.paidUnitsRemaining = Math.max(1, perEm);
        }

        // Consume 1 seed/item from harvest drops (or supply chest) to replant
        if (replantSeed != null) {
            boolean took = consumeOneFromList(drops, replantSeed);
            if (!took && c.supplyChestPos != null && lvl.isLoaded(c.supplyChestPos)) {
                took = takeItemFromChest(lvl, c.supplyChestPos, replantSeed, 1);
            }
            if (!took) {
                replantState = Blocks.AIR.defaultBlockState();
            }
        }

        if (otherHalf != null) {
            lvl.setBlock(pos, replantState, REPLACE_QUIETLY);
            lvl.setBlock(otherHalf, Blocks.AIR.defaultBlockState(), REPLACE_QUIETLY);
            SaveGuard.markBlock(lvl, otherHalf);
        } else {
            lvl.setBlockAndUpdate(pos, replantState);
        }
        SaveGuard.markBlock(lvl, pos);
        for (ItemStack d : drops) {
            c.escrow.add(d);
        }
        c.paidUnitsRemaining -= 1;
        c.cropsHarvestedTotal += 1;
        c.dirty = true;
        wm.markDirty();
        return true;
    }

    private static void pauseUnpaid(MinecraftServer server, WorkerContractManager wm, WorkerContractManager.WorkerContract c) {
        wm.stopWithReason(c, "unpaid", null);
        wm.releaseContractForcedChunksSafely(server, c);
    }

    /** A torchflower planted elsewhere is decoration: it is not a crop and is left alone. */
    private static boolean isFarmedTorchflower(ServerLevel lvl, BlockPos pos, Block b) {
        return b == Blocks.TORCHFLOWER && lvl.getBlockState(pos.below()).is(Blocks.FARMLAND);
    }

    /** Only fruit still attached to its stem; melons and pumpkins used for building stay where they are. */
    private static boolean isFruitOnStem(ServerLevel lvl, BlockPos pos, Block b) {
        if (b != Blocks.MELON && b != Blocks.PUMPKIN) return false;
        String stem = "attached_" + BuiltInRegistries.BLOCK.getKey(b).getPath() + "_stem";
        for (Direction d : Direction.Plane.HORIZONTAL) {
            BlockState side = lvl.getBlockState(pos.relative(d));
            if (BuiltInRegistries.BLOCK.getKey(side.getBlock()).getPath().equals(stem)
                    && side.hasProperty(HorizontalDirectionalBlock.FACING)
                    && side.getValue(HorizontalDirectionalBlock.FACING) == d.getOpposite()) {
                return true;
            }
        }
        return false;
    }

    /** Highest segment of the sugar cane, bamboo, cactus or kelp at pos: cutting from the top leaves nothing on the ground. */
    private static BlockPos topOfPlant(ServerLevel lvl, BlockPos pos) {
        BlockPos top = pos;
        while (isTallCuttable(lvl.getBlockState(top).getBlock()) && isTallCuttable(lvl.getBlockState(top.above()).getBlock())) {
            top = top.above();
        }
        return top;
    }

    private boolean tryFlushEscrowToProduce(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            TomasState st
    ) {
        if (c.escrow.isEmpty()) return true;
        BlockPos destPos = c.produceChestPos != null ? c.produceChestPos : c.payChestPos;
        if (destPos != null && !lvl.isLoaded(destPos)) return false;
        Container cont = resolveContainer(lvl, destPos);
        if (cont == null) {
            wm.stopWithReason(c, "produce_missing", destPos);
            return false;
        }
        markContainer(lvl, destPos);
        WorkerContractManager.depositEscrow(c.escrow, cont);
        if (!c.escrow.isEmpty()) {
            c.paused = true;
            c.pauseReason = "produce_full";
            c.dirty = true;
            wm.markDirty();
            if (!st.fullWarned) {
                st.fullWarned = true;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_PRODUCE_FULL {} {}", c.workerId, c.ownerName);
            }
            return false;
        }
        st.fullWarned = false;
        c.dirty = true;
        wm.markDirty();
        return true;
    }

    private void tryReplantEmptyFarmland(ServerLevel lvl, WorkerContractManager.WorkerContract c, TomasState st, BlockPos pos) {
        if (!lvl.isLoaded(pos) || !lvl.getBlockState(pos).isAir() || !lvl.getBlockState(pos.below()).is(Blocks.FARMLAND)) {
            return;
        }
        if (c.supplyChestPos == null || !lvl.isLoaded(c.supplyChestPos)) return;
        boolean besideCrop = false;
        for (Direction d : Direction.Plane.HORIZONTAL) {
            Block nb = lvl.getBlockState(pos.relative(d)).getBlock();
            if (nb instanceof CropBlock cb) {
                besideCrop = true;
                Item seed = seedForCrop(nb);
                if (seed != null && takeItemFromChest(lvl, c.supplyChestPos, seed, 1)) {
                    lvl.setBlockAndUpdate(pos, cb.getStateForAge(0));
                    SaveGuard.markBlock(lvl, pos);
                    return;
                }
            }
        }
        // First plant of a bare field
        Block crop = besideCrop ? null : cropForSeed(st.sowSeed);
        if (crop != null && takeItemFromChest(lvl, c.supplyChestPos, st.sowSeed, 1)) {
            lvl.setBlockAndUpdate(pos, crop.defaultBlockState());
            SaveGuard.markBlock(lvl, pos);
        }
    }

    private static boolean canUseBoneMeal(
            ServerLevel lvl, WorkerContractManager.WorkerContract c, TomasState st, BlockPos pos, BlockState bs
    ) {
        return c.useBoneMeal && st.supplyItems.contains(Items.BONE_MEAL)
                && bs.getBlock() instanceof BonemealableBlock bb
                && bb.isValidBonemealTarget(lvl, pos, bs, BonemealSource.INTERACTION);
    }

    private void tryApplyBoneMeal(ServerLevel lvl, WorkerContractManager.WorkerContract c, TomasState st, BlockPos pos) {
        if (!lvl.isLoaded(pos) || c.supplyChestPos == null || !lvl.isLoaded(c.supplyChestPos)) return;
        BlockState bs = lvl.getBlockState(pos);
        String id = BuiltInRegistries.BLOCK.getKey(bs.getBlock()).toString().toLowerCase(Locale.ROOT);
        if (!H2TomasPolicy.isBonemealEligibleCrop(id)) return;
        if (!(bs.getBlock() instanceof BonemealableBlock bb)) return;
        if (!bb.isValidBonemealTarget(lvl, pos, bs, BonemealSource.INTERACTION)) return;
        if (!takeItemFromChest(lvl, c.supplyChestPos, Items.BONE_MEAL, 1)) {
            st.bonemealQueue.clear(); // none left: do not walk the whole field for nothing
            return;
        }
        if (bb.isBonemealSuccess(lvl, lvl.getRandom(), pos, bs, BonemealSource.INTERACTION)) {
            bb.performBonemeal(lvl, lvl.getRandom(), pos, bs, BonemealSource.INTERACTION);
            SaveGuard.markBlock(lvl, pos);
        }
    }

    /** Feeds one pair per species. True when something was fed, or could be with {@code checkOnly}. */
    private boolean feedAnimals(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            TomasState st,
            boolean checkOnly
    ) {
        if (!c.feedingAllowed || c.penMin == null || c.penMax == null) return false;
        AABB pen = new AABB(
                c.penMin.getX(), c.penMin.getY(), c.penMin.getZ(),
                c.penMax.getX() + 1, c.penMax.getY() + 1, c.penMax.getZ() + 1
        );
        Map<EntityType<?>, List<Animal>> bySpecies = new LinkedHashMap<>();
        for (Animal a : lvl.getEntitiesOfClass(Animal.class, pen)) {
            bySpecies.computeIfAbsent(a.getType(), k -> new ArrayList<>()).add(a);
        }
        BlockPos foodChest = c.produceChestPos != null ? c.produceChestPos : c.supplyChestPos;
        if (foodChest == null || !lvl.isLoaded(foodChest)) return false;

        boolean fed = false;
        for (Map.Entry<EntityType<?>, List<Animal>> e : bySpecies.entrySet()) {
            List<Animal> list = e.getValue();
            int inLove = 0;
            List<Animal> ready = new ArrayList<>();
            for (Animal a : list) {
                if (a.isInLove()) inLove++;
                if (!a.isBaby() && a.getAge() == 0 && a.canFallInLove() && !a.isInLove()) {
                    ready.add(a);
                }
            }
            if (ready.size() < 2
                    || !H2TomasPolicy.canFeedSpecies(c.feedingAllowed, list.size(), inLove, c.penSpeciesCap)) continue;
            Animal sample = ready.get(0);
            Item food = findBreedFoodInChest(lvl, foodChest, sample, st);
            if (food == null) continue;
            if (checkOnly) return true;

            // Feed 1 pair at a time, charging 1 Emerald per effectiveUnitsPerEmerald(16, mult) animals fed
            for (int i = 0; i < 2; i++) {
                if (c.feedUnitsRemaining <= 0) {
                    int base = wm.getSyncedPrice(c, "animals_per_emerald", 16);
                    int perEm = H0WorkerPolicy.effectiveUnitsPerEmerald(base, c.priceMultiplier);
                    if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
                        pauseUnpaid(server, wm, c);
                        return fed;
                    }
                    c.feedUnitsRemaining = Math.max(1, perEm);
                }
                if (!takeItemFromChest(lvl, foodChest, food, 1)) break;
                ready.get(i).setInLove(null);
                fed = true;
                c.feedUnitsRemaining -= 1;
                c.animalsFedTotal += 1;
                c.dirty = true;
                wm.markDirty();
            }
        }
        return fed;
    }

    private Item findBreedFoodInChest(ServerLevel lvl, BlockPos chestPos, Animal animal, TomasState st) {
        Container cont = resolveContainer(lvl, chestPos);
        if (cont == null) {
            return null;
        }
        Map<Item, Integer> totals = new HashMap<>();
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack is = cont.getItem(i);
            if (!is.isEmpty() && animal.isFood(is)) {
                totals.merge(is.getItem(), is.getCount(), Integer::sum);
            }
        }
        for (Map.Entry<Item, Integer> e : totals.entrySet()) {
            int planted = st.plantedBySeed.getOrDefault(e.getKey(), 0);
            if (H2TomasPolicy.feedableFoodAvailable(e.getValue(), planted) >= 2) {
                return e.getKey();
            }
        }
        return null;
    }

    private static Container resolveContainer(ServerLevel lvl, BlockPos pos) {
        if (lvl == null || pos == null || !lvl.isLoaded(pos)) return null;
        BlockEntity be = lvl.getBlockEntity(pos);
        if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) {
            return null;
        }
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof ChestBlock cb) {
            return ChestBlock.getContainer(cb, bs, lvl, pos, true);
        }
        return (be instanceof Container cont) ? cont : null;
    }

    /** Both halves of a double chest hold part of its contents. */
    private static void markContainer(ServerLevel lvl, BlockPos pos) {
        for (BlockPos half : MiraStorageManager.getContainerHalves(lvl, pos, lvl.getBlockState(pos))) {
            SaveGuard.markBlock(lvl, half);
        }
    }

    private static boolean takeItemFromChest(ServerLevel lvl, BlockPos pos, Item item, int count) {
        Container cont = resolveContainer(lvl, pos);
        if (cont == null) {
            return false;
        }
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack is = cont.getItem(i);
            if (!is.isEmpty() && is.is(item) && is.getCount() >= count) {
                is.shrink(count);
                if (is.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
                cont.setChanged();
                markContainer(lvl, pos);
                return true;
            }
        }
        return false;
    }

    private static boolean consumeOneFromList(List<ItemStack> drops, Item seed) {
        for (ItemStack is : drops) {
            if (!is.isEmpty() && is.is(seed) && is.getCount() >= 1) {
                is.shrink(1);
                return true;
            }
        }
        return false;
    }

    private static boolean isTallCuttable(Block b) {
        return b == Blocks.SUGAR_CANE || b == Blocks.BAMBOO || b == Blocks.CACTUS
                || b == Blocks.KELP || b == Blocks.KELP_PLANT;
    }

    private static Item seedForCrop(Block b) {
        if (b == Blocks.WHEAT) return Items.WHEAT_SEEDS;
        if (b == Blocks.CARROTS) return Items.CARROT;
        if (b == Blocks.POTATOES) return Items.POTATO;
        if (b == Blocks.BEETROOTS) return Items.BEETROOT_SEEDS;
        if (b == Blocks.TORCHFLOWER_CROP || b == Blocks.TORCHFLOWER) return Items.TORCHFLOWER_SEEDS;
        if (b == Blocks.PITCHER_CROP) return Items.PITCHER_POD;
        return null;
    }

    private static Block cropForSeed(Item seed) {
        if (seed == Items.WHEAT_SEEDS) return Blocks.WHEAT;
        if (seed == Items.CARROT) return Blocks.CARROTS;
        if (seed == Items.POTATO) return Blocks.POTATOES;
        if (seed == Items.BEETROOT_SEEDS) return Blocks.BEETROOTS;
        return null;
    }

    private static void trackSeedForCrop(TomasState st, Block b) {
        Item seed = seedForCrop(b);
        if (seed != null) st.plantedBySeed.merge(seed, 1, Integer::sum);
        if (b == Blocks.CARROTS) st.plantedBySeed.merge(Items.CARROT, 0, Integer::sum);
        if (b == Blocks.POTATOES) st.plantedBySeed.merge(Items.POTATO, 0, Integer::sum);
    }

    private static void placeLabeledChest(ServerLevel lvl, BlockPos pos, String label) {
        lvl.setBlockAndUpdate(pos, Blocks.CHEST.defaultBlockState());
        BlockPos sp = pos.above();
        if (lvl.getBlockState(sp).isAir()) {
            lvl.setBlockAndUpdate(sp, Blocks.OAK_SIGN.defaultBlockState());
            if (lvl.getBlockEntity(sp) instanceof SignBlockEntity sb) {
                List<Component> lines = List.of(
                        Component.literal(label),
                        Component.literal("Tomas"),
                        Component.empty(),
                        Component.empty()
                );
                sb.setText(new SignText(lines, lines, DyeColor.BLACK, false), SignTextSlot.FRONT);
                sb.setChanged();
                SaveGuard.markBlock(lvl, sp);
            }
        }
        SaveGuard.markBlock(lvl, pos);
    }

    /** Keeps the fields (and the chests beside them) loaded. A chunk someone else keeps loaded is used but never claimed. */
    private void forceFieldChunks(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (lvl == null || forcingSuspended) return;
        List<Long> chestChunks = new ArrayList<>();
        for (BlockPos chest : new BlockPos[]{c.payChestPos, c.produceChestPos, c.supplyChestPos}) {
            if (chest != null) chestChunks.add(H2TomasPolicy.chunkKey(chest.getX() >> 4, chest.getZ() >> 4));
        }
        List<Long> wanted = H2TomasPolicy.chunksToHold(c.farmFields, chestChunks);

        for (Long old : new ArrayList<>(c.forcedChunkKeys)) {
            if (!wanted.contains(old)) {
                if (!heldByOtherContract(c, old)) lvl.setChunkForced((int) (old >> 32), (int) (long) old, false);
                c.forcedChunkKeys.remove(old);
            }
        }
        var alreadyForced = lvl.getForceLoadedChunks();
        for (Long k : wanted) {
            int cx = (int) (k >> 32);
            int cz = (int) (long) k;
            boolean forced = alreadyForced.contains(new ChunkPos(cx, cz).pack());
            boolean ours = c.forcedChunkKeys.contains(k) || heldByOtherContract(c, k)
                    || manager.getWorkerManager().isLoadedForLook(c.dimId, k);
            if (!H2TomasPolicy.mayClaimChunk(forced, ours)) continue;
            c.forcedChunkKeys.add(k);
            if (!forced) lvl.setChunkForced(cx, cz, true);
        }
    }

    private boolean heldByOtherContract(WorkerContractManager.WorkerContract c, Long key) {
        for (WorkerContractManager.WorkerContract other : manager.getWorkerManager().allContracts()) {
            if (other != c && !other.paused && other.dimId.equals(c.dimId) && other.forcedChunkKeys.contains(key)) return true;
        }
        return false;
    }

    private boolean hasRealPlayerWithin(MinecraftServer server, ServerPlayer bot, double radius) {
        double rSq = radius * radius;
        for (ServerPlayer sp : server.getPlayerList().getPlayers()) {
            if (sp == bot || (manager != null && manager.isFakeOrManagedPlayer(sp))) continue;
            if (sp.level() == bot.level() && sp.distanceToSqr(bot) <= rSq) {
                return true;
            }
        }
        return false;
    }

    private void tickQuietRestStroll(
            ServerPlayer bot,
            WorkerContractManager.WorkerContract c,
            TomasState st,
            long serverTick
    ) {
        if (c.farmFields.isEmpty()) return;
        if (st.strollTarget != null) {
            if (serverTick - st.lastStrollTick > 200L) {
                standStill(bot, c, st, serverTick);
                return;
            }
            boolean arrived = manager.getNavigator().stepToward(
                    bot,
                    st.navSession,
                    Vec3.atCenterOf(st.strollTarget),
                    2.5,
                    false,
                    false,
                    c.ownerLower,
                    manager,
                    serverTick
            );
            if (arrived) {
                st.strollTarget = null;
                st.navSession.resetPath();
                st.navSession.resetStuck();
            }
            return;
        }
        if ((serverTick - st.lastStrollTick) < 600L) return;
        H2TomasPolicy.FieldBox f = c.farmFields.get(0);
        int spanX = Math.max(1, Math.min(15, f.sizeX()));
        int spanZ = Math.max(1, Math.min(15, f.sizeZ()));
        int tx = f.minX() + (int) (Math.floorMod(serverTick / 600L, spanX));
        int tz = f.minZ() + (int) (Math.floorMod((serverTick / 600L) * 7L + 3L, spanZ));
        st.strollTarget = new BlockPos(tx, f.minY(), tz);
        st.lastStrollTick = serverTick;
        st.navSession.resetPath();
        st.navSession.resetStuck();
    }

    private int countRealPlayersOnline(MinecraftServer server) {
        int count = 0;
        for (ServerPlayer sp : server.getPlayerList().getPlayers()) {
            if (manager != null && manager.isFakeOrManagedPlayer(sp)) continue;
            count++;
        }
        return count;
    }

    private WorkerContractManager.WorkerContract getTomasContract(String id) {
        if (manager == null || id == null) return null;
        WorkerContractManager.WorkerContract c = manager.getWorkerManager().getContract(id);
        return (c != null && "tomas".equals(c.workerType)) ? c : null;
    }
}
