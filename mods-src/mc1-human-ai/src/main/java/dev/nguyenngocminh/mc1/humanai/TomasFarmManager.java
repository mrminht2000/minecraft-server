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
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.BonemealSource;
import net.minecraft.world.level.block.BonemealableBlock;
import net.minecraft.world.level.block.CaveVines;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.CocoaBlock;
import net.minecraft.world.level.block.CropBlock;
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

    private static final class TomasState {
        int fieldIdx = 0;
        int curX, curY, curZ;
        boolean scanActive = false;
        int plantedCount = 0;
        int matureCount = 0;
        int growingCount = 0;
        final Map<Item, Integer> plantedBySeed = new HashMap<>();
        final List<BlockPos> matureQueue = new ArrayList<>();
        final List<BlockPos> bonemealQueue = new ArrayList<>();
        final List<BlockPos> replantQueue = new ArrayList<>();
        final List<BlockPos> hoeQueue = new ArrayList<>();
        long lastCycleStartMs = 0L;
        long lastCycleDurationMs = 5L * 60_000L;
        int wakeCheckTicks = 0;
        int idleTicks = 0;
        boolean fullWarned = false;
        boolean idleLoggedOut = false;
        int workIdx = 0;
        long lastWakeEmitTick = -1000L;
        long lastStrollTick = -1000L;
        BlockPos strollTarget = null;
        final NpcNavigator.NavSession navSession = new NpcNavigator.NavSession();
    }

    private final Map<String, TomasState> states = new ConcurrentHashMap<>();
    private HumanAiManager manager;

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
        forceFieldChunks(lvl, c);
        c.hasWork = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "FIELD_ADDED id=" + c.id + " fields=" + c.farmFields.size() + " chunks=" + c.forcedChunkKeys.size();
    }

    public String clearFields(MinecraftServer server, String id) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
        manager.getWorkerManager().releaseContractForcedChunksSafely(server, c);
        c.farmFields.clear();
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
        BlockPos p1 = origin.immutable();
        BlockPos p2 = origin.east().immutable();
        if (BuilderJobManager.isProtectedBlock(lvl.getBlockState(p1)) || BuilderJobManager.isProtectedBlock(lvl.getBlockState(p2))) {
            return "ERR protected_block";
        }
        placeLabeledChest(lvl, p1, "Produce", "Nông sản");
        placeLabeledChest(lvl, p2, "Supply", "Vật tư");
        c.produceChestPos = p1;
        c.supplyChestPos = p2;
        c.produceKitPlaced = true;
        c.supplyKitPlaced = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "FARM_CHESTS_PLACED id=" + c.id;
    }

    public String setPen(MinecraftServer server, String id, BlockPos a, BlockPos b) {
        WorkerContractManager.WorkerContract c = getTomasContract(id);
        if (c == null) return "ERR not_found_or_not_tomas";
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
        forceFieldChunks(lvl, c);
        c.paused = false;
        c.pauseReason = "";
        c.unpaidSinceMs = 0L;
        c.hasWork = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        TomasState st = states.computeIfAbsent(c.id, k -> new TomasState());
        st.fullWarned = false;
        st.idleLoggedOut = false;
        st.idleTicks = 0;
        st.lastCycleStartMs = System.currentTimeMillis();
        beginFieldScan(c, st);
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
        WorkerContractManager wm = manager.getWorkerManager();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"tomas".equals(c.workerType)) continue;
            if (c.paused || c.farmFields.isEmpty()) {
                wm.releaseContractForcedChunksSafely(server, c);
            } else {
                forceFieldChunks(WorkerContractManager.resolveLevelPublic(server, c.dimId), c);
            }
        }
    }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null || manager == null) return;
        WorkerContractManager wm = manager.getWorkerManager();
        int realPlayers = countRealPlayersOnline(server);

        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"tomas".equals(c.workerType)) continue;
            if (c.paused) {
                if (!c.forcedChunkKeys.isEmpty()) {
                    wm.releaseContractForcedChunksSafely(server, c);
                }
                continue;
            }
            if (c.unpaidSinceMs != 0L && c.creditBalance <= 0 && !c.forcedChunkKeys.isEmpty()) {
                wm.releaseContractForcedChunksSafely(server, c);
            }
            if (!wm.isActiveTurnForOwner("tomas", c.ownerName)) {
                continue;
            }
            ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
            if (lvl == null) continue;
            TomasState st = states.computeIfAbsent(c.id, k -> new TomasState());
            if (!c.useBoneMeal || c.supplyChestPos == null) {
                st.bonemealQueue.clear();
            }
            ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);

            // Chunk-sliced field scan runs even while logged out to trigger WORKER_WAKE!
            if (st.scanActive) {
                tickScanSlice(lvl, c, st);
                continue;
            }
            // When bot is offline and below the wake threshold, ALWAYS keep rescanning every 60s
            // even if a few mature crops (< 30% / < 64) are already queued.
            if (bot == null && !H2TomasPolicy.shouldWakeForHarvest(st.matureCount, st.plantedCount)) {
                st.wakeCheckTicks++;
                if (st.wakeCheckTicks >= 1200 || st.lastCycleStartMs == 0L) {
                    st.wakeCheckTicks = 0;
                    beginFieldScan(c, st);
                }
                continue;
            }
            if (st.matureQueue.isEmpty() && st.replantQueue.isEmpty() && st.hoeQueue.isEmpty() && st.bonemealQueue.isEmpty()) {
                // Periodically rescan every 60s when idle/waiting (or immediately if first run)
                st.wakeCheckTicks++;
                if (st.wakeCheckTicks >= 1200 || st.lastCycleStartMs == 0L) {
                    st.wakeCheckTicks = 0;
                    beginFieldScan(c, st);
                    continue;
                }
                if (bot == null) {
                    if (H2TomasPolicy.shouldWakeForHarvest(st.matureCount, st.plantedCount)
                            && (serverTick - st.lastWakeEmitTick) >= 300L) {
                        st.lastWakeEmitTick = serverTick;
                        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} tomas", c.workerId, c.ownerName);
                    }
                    continue;
                }
                // Try feeding animals if opted-in even when crops are growing
                if (c.feedingAllowed && c.penMin != null && c.penMax != null && (serverTick % 40L == 0L)) {
                    tickAnimalFeeding(server, lvl, wm, c, st);
                }
                // Quiet rest when waiting: gently stroll only if a real player is within 32 blocks
                if (realPlayers > 0 && hasRealPlayerWithin(server, bot, 32.0)) {
                    tickQuietRestStroll(bot, c, st, serverTick);
                } else {
                    st.strollTarget = null;
                    st.navSession.resetPath();
                }
                // Decide logout vs resting quietly on field
                if (H2TomasPolicy.shouldLogoutWhenWaiting(realPlayers, st.growingCount > 0)) {
                    st.idleTicks++;
                    if (st.idleTicks >= H0WorkerPolicy.IDLE_LOGOUT_TICKS && !st.idleLoggedOut) {
                        st.idleLoggedOut = true;
                        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} tomas", c.workerId, c.ownerName);
                    }
                }
                continue;
            }

            // NEVER perform telekinetic farming/feeding when bot is offline!
            if (bot == null) {
                if (H2TomasPolicy.shouldWakeForHarvest(st.matureCount, st.plantedCount)
                        && (serverTick - st.lastWakeEmitTick) >= 300L) {
                    st.lastWakeEmitTick = serverTick;
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} tomas", c.workerId, c.ownerName);
                }
                continue;
            }

            // Flush any carried escrow into produce chest BEFORE harvesting more
            if (!c.escrow.isEmpty()) {
                if (!tryFlushEscrowToProduce(lvl, wm, c, st)) {
                    continue; // Produce chest full -> paused safely, 0 ground drops!
                }
            }

            int actions = 0;
            while (actions < WORK_ACTIONS_PER_TICK && !st.hoeQueue.isEmpty()) {
                BlockPos hp = st.hoeQueue.remove(0);
                if (lvl.isLoaded(hp) && lvl.getBlockState(hp).is(Blocks.DIRT) && lvl.getBlockState(hp.above()).isAir()) {
                    lvl.setBlockAndUpdate(hp, Blocks.FARMLAND.defaultBlockState());
                    SaveGuard.markBlock(lvl, hp);
                    actions++;
                }
            }
            while (actions < WORK_ACTIONS_PER_TICK && !st.replantQueue.isEmpty()) {
                BlockPos rp = st.replantQueue.remove(0);
                tryReplantEmptyFarmland(lvl, c, rp);
                actions++;
            }
            while (actions < WORK_ACTIONS_PER_TICK && !st.matureQueue.isEmpty()) {
                BlockPos mp = st.matureQueue.remove(0);
                if (!lvl.isLoaded(mp)) continue;
                boolean ok = harvestOneBlock(server, lvl, wm, c, st, bot, mp);
                if (!ok) {
                    return; // unpaid or produce chest full
                }
                actions++;
            }
            if (c.useBoneMeal && c.supplyChestPos != null && actions < WORK_ACTIONS_PER_TICK && !st.bonemealQueue.isEmpty()) {
                BlockPos bp = st.bonemealQueue.remove(0);
                tryApplyBoneMeal(lvl, c, bp);
                actions++;
            }
            if (st.matureQueue.isEmpty() && !c.escrow.isEmpty()) {
                tryFlushEscrowToProduce(lvl, wm, c, st);
            }
            if (st.matureQueue.isEmpty() && st.replantQueue.isEmpty() && st.hoeQueue.isEmpty() && st.bonemealQueue.isEmpty()) {
                long now = System.currentTimeMillis();
                if (st.lastCycleStartMs > 0L) {
                    st.lastCycleDurationMs = Math.max(60_000L, now - st.lastCycleStartMs);
                }
                st.lastCycleStartMs = now;
                st.wakeCheckTicks = 0;
            }
        }
    }

    private void beginFieldScan(WorkerContractManager.WorkerContract c, TomasState st) {
        st.plantedCount = 0;
        st.matureCount = 0;
        st.growingCount = 0;
        st.plantedBySeed.clear();
        st.matureQueue.clear();
        st.bonemealQueue.clear();
        st.replantQueue.clear();
        st.hoeQueue.clear();
        if (c.farmFields.isEmpty()) {
            st.scanActive = false;
            return;
        }
        st.fieldIdx = 0;
        H2TomasPolicy.FieldBox f = c.farmFields.get(0);
        st.curX = f.minX();
        st.curY = f.minY();
        st.curZ = f.minZ();
        st.scanActive = true;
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
                inspectFarmBlock(lvl, c, st, bp);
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
                            // Harvest tall plants (sugar cane, bamboo, cactus, kelp) top-down to prevent ground drops.
                            st.matureQueue.sort((a, b) -> Integer.compare(b.getY(), a.getY()));
                        }
                    }
                }
            }
        }
    }

    private void inspectFarmBlock(ServerLevel lvl, WorkerContractManager.WorkerContract c, TomasState st, BlockPos pos) {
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
            st.replantQueue.add(pos.immutable());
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
                if (c.useBoneMeal && c.supplyChestPos != null) st.bonemealQueue.add(pos.immutable());
            }
            return;
        }
        if (b == Blocks.TORCHFLOWER) {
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
                if (c.useBoneMeal && c.supplyChestPos != null) st.bonemealQueue.add(pos.immutable());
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
                if (c.useBoneMeal && c.supplyChestPos != null) st.bonemealQueue.add(pos.immutable());
            }
            return;
        }
        if (b == Blocks.MELON || b == Blocks.PUMPKIN) {
            st.matureCount++;
            st.matureQueue.add(pos.immutable());
            return;
        }
        if (isTallCuttable(b) && isTallCuttable(lvl.getBlockState(pos.below()).getBlock())) {
            st.matureCount++;
            st.matureQueue.add(pos.immutable());
            return;
        }
        if (b == Blocks.SWEET_BERRY_BUSH) {
            st.plantedCount++;
            if (bs.getValue(SweetBerryBushBlock.AGE) >= 3) {
                st.matureCount++;
                st.matureQueue.add(pos.immutable());
            } else {
                st.growingCount++;
                if (c.useBoneMeal && c.supplyChestPos != null) st.bonemealQueue.add(pos.immutable());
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
            TomasState st,
            ServerPlayer bot,
            BlockPos pos
    ) {
        BlockState bs = lvl.getBlockState(pos);
        Block b = bs.getBlock();
        List<ItemStack> drops = new ArrayList<>();
        BlockState replantState = null;
        Item replantSeed = null;

        if (b instanceof CropBlock cb && cb.isMaxAge(bs)) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            replantState = cb.getStateForAge(0);
            replantSeed = seedForCrop(b);
        } else if (b == Blocks.TORCHFLOWER) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            if (lvl.getBlockState(pos.below()).is(Blocks.FARMLAND)) {
                replantState = Blocks.TORCHFLOWER_CROP.defaultBlockState();
                replantSeed = Items.TORCHFLOWER_SEEDS;
            }
        } else if (b instanceof PitcherCropBlock && bs.getValue(PitcherCropBlock.HALF) == DoubleBlockHalf.LOWER
                && bs.getValue(PitcherCropBlock.AGE) >= PitcherCropBlock.MAX_AGE) {
            drops.addAll(Block.getDrops(bs, lvl, pos, null, bot, new ItemStack(Items.IRON_HOE)));
            BlockPos up = pos.above();
            if (lvl.getBlockState(up).getBlock() instanceof PitcherCropBlock) {
                lvl.setBlockAndUpdate(up, Blocks.AIR.defaultBlockState());
                SaveGuard.markBlock(lvl, up);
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
        } else if (b == Blocks.MELON || b == Blocks.PUMPKIN) {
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
            int base = wm.getSyncedPrice("tomas", "crops_per_emerald", 128);
            int perEm = H0WorkerPolicy.effectiveUnitsPerEmerald(base, c.priceMultiplier);
            if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
                c.paused = true;
                c.pauseReason = "unpaid";
                wm.releaseContractForcedChunksSafely(server, c);
                c.dirty = true;
                wm.markDirty();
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

        if (replantState != null) {
            lvl.setBlockAndUpdate(pos, replantState);
            SaveGuard.markBlock(lvl, pos);
        }
        for (ItemStack d : drops) {
            c.escrow.add(d);
        }
        c.paidUnitsRemaining -= 1;
        c.cropsHarvestedTotal += 1;
        c.dirty = true;
        wm.markDirty();
        return true;
    }

    private boolean tryFlushEscrowToProduce(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            TomasState st
    ) {
        if (c.escrow.isEmpty()) return true;
        BlockPos destPos = c.produceChestPos != null ? c.produceChestPos : c.payChestPos;
        if (destPos == null || !lvl.isLoaded(destPos)) return false;
        Container cont = resolveContainer(lvl, destPos);
        if (cont == null) {
            return false;
        }
        List<ItemStack> left = WorkerContractManager.depositIntoContainerPublic(cont, c.escrow.drainAll());
        SaveGuard.markBlock(lvl, destPos);
        if (!left.isEmpty()) {
            for (ItemStack rem : left) c.escrow.add(rem);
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

    private void tryReplantEmptyFarmland(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos pos) {
        if (!lvl.isLoaded(pos) || !lvl.getBlockState(pos).isAir() || !lvl.getBlockState(pos.below()).is(Blocks.FARMLAND)) {
            return;
        }
        if (c.supplyChestPos == null || !lvl.isLoaded(c.supplyChestPos)) return;
        for (Direction d : Direction.Plane.HORIZONTAL) {
            Block nb = lvl.getBlockState(pos.relative(d)).getBlock();
            if (nb instanceof CropBlock cb) {
                Item seed = seedForCrop(nb);
                if (seed != null && takeItemFromChest(lvl, c.supplyChestPos, seed, 1)) {
                    lvl.setBlockAndUpdate(pos, cb.getStateForAge(0));
                    SaveGuard.markBlock(lvl, pos);
                    return;
                }
            }
        }
    }

    private void tryApplyBoneMeal(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos pos) {
        if (!lvl.isLoaded(pos) || c.supplyChestPos == null || !lvl.isLoaded(c.supplyChestPos)) return;
        BlockState bs = lvl.getBlockState(pos);
        String id = BuiltInRegistries.BLOCK.getKey(bs.getBlock()).toString().toLowerCase(Locale.ROOT);
        if (!H2TomasPolicy.isBonemealEligibleCrop(id)) return;
        if (!(bs.getBlock() instanceof BonemealableBlock bb)) return;
        if (!bb.isValidBonemealTarget(lvl, pos, bs, BonemealSource.INTERACTION)) return;
        if (!takeItemFromChest(lvl, c.supplyChestPos, Items.BONE_MEAL, 1)) return;
        if (bb.isBonemealSuccess(lvl, lvl.getRandom(), pos, bs, BonemealSource.INTERACTION)) {
            bb.performBonemeal(lvl, lvl.getRandom(), pos, bs, BonemealSource.INTERACTION);
            SaveGuard.markBlock(lvl, pos);
        }
    }

    private void tickAnimalFeeding(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            TomasState st
    ) {
        AABB pen = new AABB(
                c.penMin.getX(), c.penMin.getY(), c.penMin.getZ(),
                c.penMax.getX() + 1, c.penMax.getY() + 1, c.penMax.getZ() + 1
        );
        Map<EntityType<?>, List<Animal>> bySpecies = new LinkedHashMap<>();
        for (Animal a : lvl.getEntitiesOfClass(Animal.class, pen)) {
            bySpecies.computeIfAbsent(a.getType(), k -> new ArrayList<>()).add(a);
        }
        BlockPos foodChest = c.produceChestPos != null ? c.produceChestPos : c.supplyChestPos;
        if (foodChest == null || !lvl.isLoaded(foodChest)) return;

        for (Map.Entry<EntityType<?>, List<Animal>> e : bySpecies.entrySet()) {
            List<Animal> list = e.getValue();
            if (!H2TomasPolicy.canFeedSpecies(c.feedingAllowed, list.size(), c.penSpeciesCap)) {
                continue;
            }
            List<Animal> ready = new ArrayList<>();
            for (Animal a : list) {
                if (!a.isBaby() && a.getAge() == 0 && a.canFallInLove() && !a.isInLove()) {
                    ready.add(a);
                }
            }
            if (ready.size() < 2) continue;
            Animal sample = ready.get(0);
            Item food = findBreedFoodInChest(lvl, foodChest, sample, st);
            if (food == null) continue;

            // Feed 1 pair at a time, charging 1 Emerald per effectiveUnitsPerEmerald(16, mult) animals fed
            for (int i = 0; i < 2; i++) {
                if (c.feedUnitsRemaining <= 0) {
                    int base = wm.getSyncedPrice("tomas", "animals_per_emerald", 16);
                    int perEm = H0WorkerPolicy.effectiveUnitsPerEmerald(base, c.priceMultiplier);
                    if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
                        return;
                    }
                    c.feedUnitsRemaining = Math.max(1, perEm);
                }
                if (!takeItemFromChest(lvl, foodChest, food, 1)) break;
                ready.get(i).setInLove(null);
                c.feedUnitsRemaining -= 1;
                c.animalsFedTotal += 1;
                c.dirty = true;
                wm.markDirty();
            }
        }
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
                SaveGuard.markBlock(lvl, pos);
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

    private static void trackSeedForCrop(TomasState st, Block b) {
        Item seed = seedForCrop(b);
        if (seed != null) st.plantedBySeed.merge(seed, 1, Integer::sum);
        if (b == Blocks.CARROTS) st.plantedBySeed.merge(Items.CARROT, 0, Integer::sum);
        if (b == Blocks.POTATOES) st.plantedBySeed.merge(Items.POTATO, 0, Integer::sum);
    }

    private static void placeLabeledChest(ServerLevel lvl, BlockPos pos, String en, String vi) {
        lvl.setBlockAndUpdate(pos, Blocks.CHEST.defaultBlockState());
        BlockPos sp = pos.above();
        if (lvl.getBlockState(sp).isAir()) {
            lvl.setBlockAndUpdate(sp, Blocks.OAK_SIGN.defaultBlockState());
            if (lvl.getBlockEntity(sp) instanceof SignBlockEntity sb) {
                List<Component> lines = List.of(
                        Component.literal(en),
                        Component.literal(vi),
                        Component.literal("Tomas"),
                        Component.empty()
                );
                sb.setText(new SignText(lines, lines, DyeColor.BLACK, false), SignTextSlot.FRONT);
                sb.setChanged();
                SaveGuard.markBlock(lvl, sp);
            }
        }
        SaveGuard.markBlock(lvl, pos);
    }

    private void forceFieldChunks(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (lvl == null) return;
        Set<Long> desired = new HashSet<>();
        for (H2TomasPolicy.FieldBox f : c.farmFields) {
            int minCx = f.minX() >> 4, maxCx = f.maxX() >> 4;
            int minCz = f.minZ() >> 4, maxCz = f.maxZ() >> 4;
            for (int cx = minCx; cx <= maxCx; cx++) {
                for (int cz = minCz; cz <= maxCz; cz++) {
                    if (desired.size() >= H2TomasPolicy.MAX_FORCED_CHUNKS) break;
                    long key = (((long) cx) << 32) ^ (cz & 0xFFFFFFFFL);
                    desired.add(key);
                }
            }
        }
        for (Long old : new ArrayList<>(c.forcedChunkKeys)) {
            if (!desired.contains(old)) {
                lvl.setChunkForced((int) (old >> 32), (int) (long) old, false);
                c.forcedChunkKeys.remove(old);
            }
        }
        for (Long k : desired) {
            if (c.forcedChunkKeys.add(k)) {
                lvl.setChunkForced((int) (k >> 32), (int) (long) k, true);
            }
        }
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
                st.strollTarget = null;
                st.navSession.resetPath();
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
