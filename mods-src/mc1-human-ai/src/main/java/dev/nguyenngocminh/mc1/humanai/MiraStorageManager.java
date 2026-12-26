package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.component.DataComponents;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Container;
import net.minecraft.world.entity.decoration.ItemFrame;
import net.minecraft.world.item.DyeColor;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.ItemStackTemplate;
import net.minecraft.world.item.component.BundleContents;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.block.BarrelBlock;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.SignBlock;
import net.minecraft.world.level.block.WallSignBlock;
import net.minecraft.world.level.block.entity.BarrelBlockEntity;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.ChestBlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.entity.SignBlockEntity;
import net.minecraft.world.level.block.entity.SignText;
import net.minecraft.world.level.block.entity.SignTextSlot;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.ChestType;
import net.minecraft.world.level.chunk.LevelChunk;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Live Minecraft integration for H1 Mira (and extra relief clerk Isolde) Storage Sorter.
 *
 * Uses chunk-sliced scanning (<= 24 containers/tick), double-chest canonicalization with
 * SaveGuard on BOTH halves, open-container player guard before compacting/sorting,
 * full-component ItemEscrow transfers, 36-slot batching, and shared NpcNavigator.
 */
public final class MiraStorageManager {

    private static final int MAX_CONTAINERS_PER_SCAN_TICK = 24;
    private static final int MAX_OPEN_WAIT_TICKS = 6; // <= 10 ticks per chest open

    private enum Phase {
        IDLE,
        SCANNING,
        WALK_SOURCE,
        TAKE_SOURCE,
        WALK_DEST,
        DEPOSIT_DEST,
        RETURN_ESCROW
    }

    private static final class ScannedChest {
        final String id;
        final BlockPos canonPos;
        final List<BlockPos> halves;
        boolean isDrop;
        boolean isPayChest;
        boolean isMisc;
        final Set<String> exactItems = new LinkedHashSet<>();
        final Set<String> categories = new LinkedHashSet<>();
        int maxSlots = 27;
        List<H1MiraPlanner.ItemEntry> slots = new ArrayList<>();
        boolean dirty = false;

        ScannedChest(String id, BlockPos canonPos, List<BlockPos> halves) {
            this.id = id;
            this.canonPos = canonPos;
            this.halves = halves;
        }

        H1MiraPlanner.ChestRecord toRecord() {
            return new H1MiraPlanner.ChestRecord(
                    id,
                    new H1MiraPlanner.Pos(canonPos.getX(), canonPos.getY(), canonPos.getZ()),
                    isDrop, isPayChest, isMisc,
                    exactItems, categories, maxSlots, slots
            );
        }
    }

    private static final class MiraState {
        Phase phase = Phase.IDLE;
        final Deque<ChunkPos> pendingChunks = new ArrayDeque<>();
        final Deque<BlockPos> pendingChestPos = new ArrayDeque<>();
        final Map<String, ScannedChest> chests = new LinkedHashMap<>();
        final Map<String, Set<String>> frameItemsByChest = new HashMap<>();
        final Map<String, Set<String>> itemTagsCache = new HashMap<>();
        H1MiraPlanner.TripPlan currentPlan = null;
        final Deque<String> pendingSources = new ArrayDeque<>();
        final Deque<String> pendingDests = new ArrayDeque<>();
        String activeChestId = null;
        int openWaitTicks = 0;
        int idleTicks = 0;
        boolean cleanLoggedOut = false;
        long lastScanCompletedMs = 0L;
        int lastScanDurationMs = 0;
        long scanStartNs = 0L;
        int scansCompleted = 0;
        int stacksMovedTotal = 0;
        final NpcNavigator.NavSession navSession = new NpcNavigator.NavSession();
    }

    private final Map<String, MiraState> states = new ConcurrentHashMap<>();
    private volatile Map<String, Set<String>> customCategories = Map.of();
    private HumanAiManager manager;

    public void setManager(HumanAiManager manager) {
        this.manager = manager;
    }

    public void syncCategoriesJson(String json) {
        if (json == null || json.isBlank()) {
            return;
        }
        // Lightweight flat JSON object parser: {"item_id":["cat1","cat2"],...}
        Map<String, Set<String>> parsed = new HashMap<>();
        int i = 0;
        int n = json.length();
        while (i < n) {
            int k1 = json.indexOf('"', i);
            if (k1 < 0) break;
            int k2 = json.indexOf('"', k1 + 1);
            if (k2 < 0) break;
            String key = json.substring(k1 + 1, k2).toLowerCase(Locale.ROOT);
            int arr1 = json.indexOf('[', k2 + 1);
            int colon = json.indexOf(':', k2 + 1);
            if (colon < 0 || arr1 < 0 || arr1 < colon) break;
            int arr2 = json.indexOf(']', arr1 + 1);
            if (arr2 < 0) break;
            String body = json.substring(arr1 + 1, arr2);
            Set<String> cats = new LinkedHashSet<>();
            int p = 0;
            while (p < body.length()) {
                int c1 = body.indexOf('"', p);
                if (c1 < 0) break;
                int c2 = body.indexOf('"', c1 + 1);
                if (c2 < 0) break;
                String cat = H1MiraPlanner.normalizeLabel(body.substring(c1 + 1, c2));
                if (!cat.isEmpty()) cats.add(cat.replace(' ', '_'));
                p = c2 + 1;
            }
            if (!cats.isEmpty()) {
                parsed.put(key, cats);
            }
            i = arr2 + 1;
        }
        this.customCategories = parsed;
    }

    public String startSorting(MinecraftServer server, String contractId) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        if (c.zoneMin == null || c.zoneMax == null) return "ERR no_zone";
        int dx = c.zoneMax.getX() - c.zoneMin.getX() + 1;
        int dy = c.zoneMax.getY() - c.zoneMin.getY() + 1;
        int dz = c.zoneMax.getZ() - c.zoneMin.getZ() + 1;
        if (!H1MiraPlanner.isValidMiraZone(dx, dy, dz)) return "ERR zone_too_large";
        c.hasWork = true;
        c.paused = false;
        c.pauseReason = "";
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        MiraState st = states.computeIfAbsent(c.id, k -> new MiraState());
        st.idleTicks = 0;
        st.cleanLoggedOut = false;
        beginScan(server, c, st);
        return "MIRA_STARTED id=" + c.id + " chunks=" + st.pendingChunks.size();
    }

    public String rescan(MinecraftServer server, String contractId) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        if (c.zoneMin == null || c.zoneMax == null) return "ERR no_zone";
        MiraState st = states.computeIfAbsent(c.id, k -> new MiraState());
        beginScan(server, c, st);
        return "MIRA_RESCAN id=" + c.id + " chunks=" + st.pendingChunks.size();
    }

    public String statusLine(String contractId) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        MiraState st = states.get(c.id);
        String phase = st == null ? "NONE" : st.phase.name();
        int chests = st == null ? 0 : st.chests.size();
        int moved = st == null ? 0 : st.stacksMovedTotal;
        int scans = st == null ? 0 : st.scansCompleted;
        int scanMs = st == null ? 0 : st.lastScanDurationMs;
        return String.format(
                Locale.ROOT,
                "MIRA id=%s phase=%s chests=%d moved=%d paidUnits=%d totalUnits=%d wages=%d escrow=%d scans=%d scanMs=%d hasWork=%s paused=%s",
                c.id, phase, chests, moved, c.paidUnitsRemaining, c.totalUnitsDone,
                c.wagesPaid, c.escrow.auditTotalCount(), scans, scanMs, c.hasWork, c.paused
        );
    }

    public String labelLookedAtChest(MinecraftServer server, String contractId, String playerName, String labelText) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        ServerPlayer sp = manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR player_offline";
        HitResult hr = sp.pick(6.0, 0.0f, false);
        if (!(hr instanceof BlockHitResult bhr) || hr.getType() != HitResult.Type.BLOCK) {
            return "ERR no_chest_in_sight";
        }
        return labelChestAt(server, contractId, bhr.getBlockPos(), labelText);
    }

    public String labelChestAt(MinecraftServer server, String contractId, BlockPos targetPos, String labelText) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null || !lvl.isLoaded(targetPos)) return "ERR unloaded";
        if (c.zoneMin == null || c.zoneMax == null || !isInsideBox(targetPos, c.zoneMin, c.zoneMax)) {
            return "ERR outside_zone";
        }
        BlockState bs = lvl.getBlockState(targetPos);
        if (!isAllowedContainer(bs)) return "ERR not_allowed_container";
        if (BuilderJobManager.isBuildOwnershipEnabled()) {
            String other = manager.getBuilderManager().findOtherOwnerAt(lvl, targetPos, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        // Check for existing sign above or attached on a side; otherwise place standing sign above if air
        SignBlockEntity signBe = findSignForPos(lvl, targetPos);
        BlockPos placedPos = null;
        if (signBe != null) {
            placedPos = signBe.getBlockPos();
        } else {
            BlockPos above = targetPos.above();
            if (lvl.getBlockState(above).isAir()) {
                lvl.setBlockAndUpdate(above, Blocks.OAK_SIGN.defaultBlockState());
                if (lvl.getBlockEntity(above) instanceof SignBlockEntity sb) {
                    signBe = sb;
                    placedPos = above;
                }
            }
        }
        if (signBe == null) return "ERR no_space_for_sign";
        List<String> rawLines = splitSignLines(labelText);
        List<Component> comps = List.of(
                Component.literal(rawLines.get(0)),
                Component.literal(rawLines.get(1)),
                Component.literal(rawLines.get(2)),
                Component.literal(rawLines.get(3))
        );
        signBe.setText(new SignText(comps, comps, DyeColor.BLACK, false), SignTextSlot.FRONT);
        signBe.setChanged();
        SaveGuard.markBlock(lvl, placedPos);
        H1MiraPlanner.SignRule rule = H1MiraPlanner.parseSignLabels(rawLines);
        if (rule.isDropChest()) {
            manager.getWorkerManager().addDropChest(server, c.id, targetPos);
        }
        MiraState st = states.computeIfAbsent(c.id, k -> new MiraState());
        st.chests.clear();
        if (c.zoneMin != null && c.zoneMax != null) {
            beginScan(server, c, st);
        }
        return "LABELED id=" + c.id + " pos=" + targetPos.getX() + "," + targetPos.getY() + "," + targetPos.getZ()
                + " drop=" + rule.isDropChest() + " misc=" + rule.isMisc() + " cats=" + String.join(",", rule.categories());
    }

    public String proposeLayout(MinecraftServer server, String contractId) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null || c.zoneMin == null || c.zoneMax == null) return "ERR no_zone";
        MiraState st = states.computeIfAbsent(c.id, k -> new MiraState());
        if (st.chests.isEmpty()) {
            scanImmediateBounded(lvl, c, st, 256);
        }
        List<String> proposals = new ArrayList<>();
        for (ScannedChest sc : st.chests.values()) {
            if (sc.isDrop || sc.isPayChest || sc.isMisc || !sc.exactItems.isEmpty() || !sc.categories.isEmpty()) {
                continue;
            }
            String cat = H1MiraPlanner.suggestCategoryForChest(sc.toRecord(), st.itemTagsCache, customCategories);
            proposals.add(sc.canonPos.getX() + "," + sc.canonPos.getY() + "," + sc.canonPos.getZ() + "=" + cat);
            if (proposals.size() >= 12) break;
        }
        return "PROPOSAL " + String.join(";", proposals);
    }

    /** Exact `(itemId, componentPatch)` conservation audit across all allowed containers in zone + escrow. */
    public String auditWarehouse(MinecraftServer server, String contractId) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null || c.zoneMin == null || c.zoneMax == null) return "ERR no_zone";
        Map<String, Integer> counts = new LinkedHashMap<>();
        int totalStacks = 0;
        int totalItems = 0;
        int chestsSeen = 0;
        Set<String> seenCanon = new HashSet<>();

        int minCx = c.zoneMin.getX() >> 4, maxCx = c.zoneMax.getX() >> 4;
        int minCz = c.zoneMin.getZ() >> 4, maxCz = c.zoneMax.getZ() >> 4;
        for (int cx = minCx; cx <= maxCx; cx++) {
            for (int cz = minCz; cz <= maxCz; cz++) {
                if (!lvl.hasChunk(cx, cz)) continue;
                LevelChunk chunk = lvl.getChunk(cx, cz);
                for (Map.Entry<BlockPos, BlockEntity> e : chunk.getBlockEntities().entrySet()) {
                    BlockPos bp = e.getKey();
                    if (!isInsideBox(bp, c.zoneMin, c.zoneMax)) continue;
                    BlockState bs = lvl.getBlockState(bp);
                    if (!isAllowedContainer(bs)) continue;
                    List<BlockPos> halves = getContainerHalves(lvl, bp, bs);
                    BlockPos canon = halves.get(0);
                    String key = posKey(canon);
                    if (!seenCanon.add(key)) continue;
                    if (isPayChestHalves(c, halves)) continue;
                    Container cont = openContainer(lvl, canon);
                    if (cont == null) continue;
                    chestsSeen++;
                    for (int s = 0; s < cont.getContainerSize(); s++) {
                        ItemStack is = cont.getItem(s);
                        if (is.isEmpty()) continue;
                        String k = itemIdentityKey(is);
                        counts.put(k, counts.getOrDefault(k, 0) + is.getCount());
                        totalStacks++;
                        totalItems += is.getCount();
                    }
                }
            }
        }
        int escrowItems = 0;
        for (ItemStack is : c.escrow.snapshot()) {
            if (is.isEmpty()) continue;
            String k = itemIdentityKey(is);
            counts.put(k, counts.getOrDefault(k, 0) + is.getCount());
            totalStacks++;
            totalItems += is.getCount();
            escrowItems += is.getCount();
        }
        String hash = sha256Counts(counts);
        return String.format(
                Locale.ROOT,
                "AUDIT id=%s chests=%d stacks=%d items=%d escrowItems=%d hash=%s",
                c.id, chestsSeen, totalStacks, totalItems, escrowItems, hash
        );
    }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null || manager == null) return;
        WorkerContractManager wm = manager.getWorkerManager();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"mira".equals(c.workerType) || c.paused || c.zoneMin == null || c.zoneMax == null) {
                continue;
            }
            if (!wm.isActiveTurnForOwner("mira", c.ownerName)) {
                continue;
            }
            MiraState st = states.computeIfAbsent(c.id, k -> new MiraState());
            ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
            boolean quiet = (bot == null) || wm.isQuietDistance(bot);
            if (quiet && st.phase != Phase.SCANNING && (serverTick % 5L != 0L)) {
                continue;
            }
            ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
            if (lvl == null) continue;

            if (st.phase == Phase.SCANNING) {
                tickScanSlice(lvl, c, st);
                continue;
            }
            // H1: Never perform telekinetic chest transfers while the worker bot is offline.
            if (bot == null) {
                continue;
            }
            if (!c.escrow.isEmpty() && (st.phase == Phase.IDLE || st.phase == Phase.RETURN_ESCROW)) {
                tickReturnEscrow(lvl, c, st, bot);
                continue;
            }
            if (st.phase == Phase.IDLE) {
                if (st.lastScanCompletedMs == 0L) {
                    beginScan(server, c, st);
                    continue;
                }
                if (c.hasWork) {
                    planOrFinishIdle(lvl, c, st, bot);
                } else {
                    st.idleTicks += (quiet ? 5 : 1);
                    if (st.idleTicks >= H0WorkerPolicy.IDLE_LOGOUT_TICKS && !st.cleanLoggedOut) {
                        st.cleanLoggedOut = true;
                        HumanAiManager.LOGGER.info(
                                "[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} mira", c.workerId, c.ownerName
                        );
                    }
                }
                continue;
            }
            if (st.phase == Phase.WALK_SOURCE) {
                tickWalkToActiveChest(lvl, c, st, bot, Phase.TAKE_SOURCE, serverTick);
            } else if (st.phase == Phase.TAKE_SOURCE) {
                tickTakeFromSource(server, lvl, wm, c, st);
            } else if (st.phase == Phase.WALK_DEST) {
                tickWalkToActiveChest(lvl, c, st, bot, Phase.DEPOSIT_DEST, serverTick);
            } else if (st.phase == Phase.DEPOSIT_DEST) {
                tickDepositAtDest(lvl, wm, c, st);
            }
        }
    }

    private void beginScan(MinecraftServer server, WorkerContractManager.WorkerContract c, MiraState st) {
        st.pendingChunks.clear();
        st.pendingChestPos.clear();
        st.chests.clear();
        st.frameItemsByChest.clear();
        st.scanStartNs = System.nanoTime();
        st.phase = Phase.SCANNING;

        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null && c.zoneMin != null && c.zoneMax != null) {
            AABB box = new AABB(
                    c.zoneMin.getX() - 1, c.zoneMin.getY() - 1, c.zoneMin.getZ() - 1,
                    c.zoneMax.getX() + 2, c.zoneMax.getY() + 2, c.zoneMax.getZ() + 2
            );
            for (ItemFrame frame : lvl.getEntitiesOfClass(ItemFrame.class, box)) {
                ItemStack held = frame.getItem();
                if (held.isEmpty()) continue;
                BlockPos attached = frame.blockPosition().relative(frame.getDirection().getOpposite());
                if (!lvl.isLoaded(attached)) continue;
                BlockState abs = lvl.getBlockState(attached);
                if (!isAllowedContainer(abs)) continue;
                BlockPos canon = getContainerHalves(lvl, attached, abs).get(0);
                Set<String> set = st.frameItemsByChest.computeIfAbsent(posKey(canon), k -> new LinkedHashSet<>());
                BundleContents bc = held.get(DataComponents.BUNDLE_CONTENTS);
                if (bc != null && !bc.isEmpty()) {
                    for (ItemStackTemplate tmpl : bc.items()) {
                        ItemStack inner = tmpl.create();
                        if (!inner.isEmpty()) {
                            set.add(BuiltInRegistries.ITEM.getKey(inner.getItem()).toString().toLowerCase(Locale.ROOT));
                        }
                    }
                } else {
                    set.add(BuiltInRegistries.ITEM.getKey(held.getItem()).toString().toLowerCase(Locale.ROOT));
                }
            }
            int minCx = c.zoneMin.getX() >> 4, maxCx = c.zoneMax.getX() >> 4;
            int minCz = c.zoneMin.getZ() >> 4, maxCz = c.zoneMax.getZ() >> 4;
            for (int cx = minCx; cx <= maxCx; cx++) {
                for (int cz = minCz; cz <= maxCz; cz++) {
                    st.pendingChunks.add(new ChunkPos(cx, cz));
                }
            }
        }
    }

    private void tickScanSlice(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st) {
        int processed = 0;
        while (processed < MAX_CONTAINERS_PER_SCAN_TICK) {
            if (st.pendingChestPos.isEmpty()) {
                if (st.pendingChunks.isEmpty()) {
                    st.lastScanCompletedMs = System.currentTimeMillis();
                    st.lastScanDurationMs = (int) ((System.nanoTime() - st.scanStartNs) / 1_000_000L);
                    st.scansCompleted++;
                    st.phase = Phase.IDLE;
                    return;
                }
                ChunkPos cp = st.pendingChunks.poll();
                if (!lvl.hasChunk(cp.x(), cp.z())) {
                    continue;
                }
                LevelChunk chunk = lvl.getChunk(cp.x(), cp.z());
                for (Map.Entry<BlockPos, BlockEntity> e : chunk.getBlockEntities().entrySet()) {
                    BlockPos bp = e.getKey();
                    if (!isInsideBox(bp, c.zoneMin, c.zoneMax)) continue;
                    if (isAllowedContainer(lvl.getBlockState(bp))) {
                        st.pendingChestPos.add(bp.immutable());
                    }
                }
                if (st.pendingChestPos.isEmpty()) {
                    continue;
                }
            }
            BlockPos bp = st.pendingChestPos.poll();
            if (!lvl.isLoaded(bp)) {
                continue;
            }
            scanSingleContainer(lvl, c, st, bp);
            processed++;
        }
    }

    private void scanImmediateBounded(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st, int maxChests) {
        beginScan(lvl.getServer(), c, st);
        int safety = 0;
        while (st.phase == Phase.SCANNING && safety++ < maxChests) {
            tickScanSlice(lvl, c, st);
        }
    }

    private void scanSingleContainer(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st, BlockPos bp) {
        BlockState bs = lvl.getBlockState(bp);
        if (!isAllowedContainer(bs)) return;
        List<BlockPos> halves = getContainerHalves(lvl, bp, bs);
        BlockPos canon = halves.get(0);
        String key = posKey(canon);
        if (st.chests.containsKey(key) && !st.chests.get(key).dirty) {
            return;
        }
        Container cont = openContainer(lvl, canon);
        if (cont == null) return;
        ScannedChest sc = new ScannedChest(key, canon, halves);
        sc.isPayChest = isPayChestHalves(c, halves);
        for (BlockPos h : halves) {
            if (c.dropChests.contains(h)) {
                sc.isDrop = true;
            }
        }
        Set<String> frameItems = st.frameItemsByChest.get(key);
        if (frameItems != null) sc.exactItems.addAll(frameItems);
        for (BlockPos h : halves) {
            SignBlockEntity sb = findSignForPos(lvl, h);
            if (sb != null) {
                List<String> lines = new ArrayList<>();
                for (Component comp : sb.getText(SignTextSlot.FRONT).getMessages(false)) {
                    lines.add(comp.getString());
                }
                H1MiraPlanner.SignRule rule = H1MiraPlanner.parseSignLabels(lines);
                if (rule.isDropChest()) sc.isDrop = true;
                if (rule.isMisc()) sc.isMisc = true;
                sc.categories.addAll(rule.categories());
            }
        }
        sc.maxSlots = cont.getContainerSize();
        List<H1MiraPlanner.ItemEntry> entries = new ArrayList<>();
        for (int i = 0; i < sc.maxSlots; i++) {
            ItemStack is = cont.getItem(i);
            if (is.isEmpty()) continue;
            String itemId = BuiltInRegistries.ITEM.getKey(is.getItem()).toString().toLowerCase(Locale.ROOT);
            cacheItemTags(st, itemId, is);
            entries.add(new H1MiraPlanner.ItemEntry(itemId, is.getComponentsPatch().toString(), is.getCount(), is.getMaxStackSize()));
        }
        sc.slots = entries;
        sc.dirty = false;
        st.chests.put(key, sc);
    }

    private void planOrFinishIdle(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st, ServerPlayer bot) {
        List<H1MiraPlanner.ChestRecord> records = new ArrayList<>(st.chests.size());
        for (ScannedChest sc : st.chests.values()) {
            records.add(sc.toRecord());
        }
        H1MiraPlanner.Pos botPos = bot != null
                ? new H1MiraPlanner.Pos(bot.getBlockX(), bot.getBlockY(), bot.getBlockZ())
                : new H1MiraPlanner.Pos(c.zoneMin.getX(), c.zoneMin.getY(), c.zoneMin.getZ());

        H1MiraPlanner.TripPlan plan = H1MiraPlanner.planNextTrip(
                botPos, records, H1MiraPlanner.MAX_CARRY_SLOTS, st.itemTagsCache, customCategories
        );
        if (plan.picks().isEmpty()) {
            if ((System.currentTimeMillis() - st.lastScanCompletedMs) > 30_000L) {
                beginScan(lvl.getServer(), c, st);
                return;
            }
            c.hasWork = false;
            c.dirty = true;
            manager.getWorkerManager().markDirty();
            st.phase = Phase.IDLE;
            st.idleTicks = 0;
            return;
        }
        st.currentPlan = plan;
        st.pendingSources.clear();
        Set<String> srcSeen = new LinkedHashSet<>();
        for (H1MiraPlanner.PickOp op : plan.picks()) {
            if (srcSeen.add(op.sourceChestId())) {
                st.pendingSources.add(op.sourceChestId());
            }
        }
        st.pendingDests.clear();
        st.pendingDests.addAll(plan.visitChestOrder());
        st.activeChestId = st.pendingSources.poll();
        st.openWaitTicks = 0;
        st.phase = Phase.WALK_SOURCE;
    }

    private void tickWalkToActiveChest(
            ServerLevel lvl,
            WorkerContractManager.WorkerContract c,
            MiraState st,
            ServerPlayer bot,
            Phase nextPhase,
            long serverTick
    ) {
        ScannedChest sc = st.activeChestId != null ? st.chests.get(st.activeChestId) : null;
        if (sc == null) {
            st.phase = Phase.IDLE;
            return;
        }
        if (bot == null) {
            return;
        }
        double distSq = bot.blockPosition().distSqr(sc.canonPos);
        if (distSq <= H1MiraPlanner.DEFAULT_REACH_BLOCKS * H1MiraPlanner.DEFAULT_REACH_BLOCKS) {
            st.navSession.resetPath();
            st.navSession.resetStuck();
            st.phase = nextPhase;
            st.openWaitTicks = 0;
            return;
        }
        boolean arrived = manager.getNavigator().stepToward(
                bot,
                st.navSession,
                Vec3.atCenterOf(sc.canonPos),
                H1MiraPlanner.DEFAULT_REACH_BLOCKS,
                false,
                false,
                c.ownerLower,
                manager,
                serverTick
        );
        if (arrived) {
            st.navSession.resetPath();
            st.navSession.resetStuck();
            st.phase = nextPhase;
            st.openWaitTicks = 0;
        }
    }

    private void tickTakeFromSource(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            MiraState st
    ) {
        if (st.openWaitTicks++ < 1 && st.openWaitTicks < MAX_OPEN_WAIT_TICKS) {
            return;
        }
        ScannedChest sc = st.activeChestId != null ? st.chests.get(st.activeChestId) : null;
        if (sc != null && lvl.isLoaded(sc.canonPos)) {
            Container cont = openContainer(lvl, sc.canonPos);
            if (cont != null) {
                // Collect distinct item keys scheduled from this source chest
                int wantCount = 0;
                Set<String> wantKeys = new HashSet<>();
                if (st.currentPlan != null) {
                    for (H1MiraPlanner.PickOp op : st.currentPlan.picks()) {
                        if (op.sourceChestId().equals(sc.id)) {
                            wantKeys.add(op.item().key());
                            wantCount++;
                        }
                    }
                }
                int movedHere = 0;
                for (int slot = 0; slot < cont.getContainerSize() && movedHere < wantCount && c.escrow.stackCount() < H1MiraPlanner.MAX_CARRY_SLOTS; slot++) {
                    ItemStack live = cont.getItem(slot);
                    if (live.isEmpty()) continue;
                    String liveKey = itemIdentityKey(live);
                    if (!wantKeys.contains(liveKey)) continue;
                    // Pay-per-unit strictly BEFORE taking item! Never charges when nothing moves.
                    if (c.paidUnitsRemaining <= 0) {
                        int baseRate = wm.getSyncedPrice("mira", "stacks_per_emerald", 54);
                        int unitsPerEm = H0WorkerPolicy.effectiveUnitsPerEmerald(baseRate, c.priceMultiplier);
                        if (!wm.deductOneEmeraldUnit(server, c.id, Math.max(1.0, unitsPerEm))) {
                            c.paused = true;
                            c.pauseReason = "unpaid";
                            c.dirty = true;
                            wm.markDirty();
                            st.phase = c.escrow.isEmpty() ? Phase.IDLE : Phase.RETURN_ESCROW;
                            return;
                        }
                        c.paidUnitsRemaining = Math.max(1, unitsPerEm);
                    }
                    c.escrow.add(live.copy());
                    cont.setItem(slot, ItemStack.EMPTY);
                    c.paidUnitsRemaining -= 1;
                    c.totalUnitsDone += 1;
                    movedHere++;
                    st.stacksMovedTotal++;
                }
                if (movedHere > 0) {
                    cont.setChanged();
                    for (BlockPos h : sc.halves) SaveGuard.markBlock(lvl, h);
                    sc.dirty = true;
                    c.dirty = true;
                    wm.markDirty();
                }
            }
        }
        if (!st.pendingSources.isEmpty()) {
            st.activeChestId = st.pendingSources.poll();
            st.openWaitTicks = 0;
            st.phase = Phase.WALK_SOURCE;
        } else if (!c.escrow.isEmpty() && !st.pendingDests.isEmpty()) {
            st.activeChestId = st.pendingDests.poll();
            st.openWaitTicks = 0;
            st.phase = Phase.WALK_DEST;
        } else if (!c.escrow.isEmpty()) {
            st.phase = Phase.RETURN_ESCROW;
        } else {
            st.phase = Phase.IDLE;
        }
    }

    private void tickDepositAtDest(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            MiraState st
    ) {
        if (st.openWaitTicks++ < 1 && st.openWaitTicks < MAX_OPEN_WAIT_TICKS) {
            return;
        }
        ScannedChest sc = st.activeChestId != null ? st.chests.get(st.activeChestId) : null;
        if (sc != null && lvl.isLoaded(sc.canonPos) && !c.escrow.isEmpty()) {
            // Deposit into this chest + any other reachable planned destination within 4.5 blocks
            List<ScannedChest> cluster = new ArrayList<>();
            cluster.add(sc);
            IteratorHelper.collectReachablePlannedDests(st, sc, cluster);
            for (ScannedChest dst : cluster) {
                if (!lvl.isLoaded(dst.canonPos) || c.escrow.isEmpty()) continue;
                Container cont = openContainer(lvl, dst.canonPos);
                if (cont == null) continue;
                List<ItemStack> all = c.escrow.drainAll();
                List<ItemStack> forThis = new ArrayList<>();
                List<ItemStack> keep = new ArrayList<>();
                for (ItemStack item : all) {
                    if (matchesChestLive(st, dst, item)) {
                        forThis.add(item);
                    } else {
                        keep.add(item);
                    }
                }
                boolean changed = false;
                if (!forThis.isEmpty()) {
                    List<ItemStack> overflow = WorkerContractManager.depositIntoContainerPublic(cont, forThis);
                    keep.addAll(overflow);
                    changed = true;
                }
                for (ItemStack k : keep) c.escrow.add(k);
                // Compact & sort ONLY when NO player currently has the container open!
                if (!isContainerOpenByPlayer(lvl, dst)) {
                    compactContainerIfChanged(cont);
                    changed = true;
                }
                if (changed) {
                    cont.setChanged();
                    for (BlockPos h : dst.halves) SaveGuard.markBlock(lvl, h);
                    dst.dirty = true;
                    c.dirty = true;
                    wm.markDirty();
                }
            }
        }
        if (!c.escrow.isEmpty() && !st.pendingDests.isEmpty()) {
            st.activeChestId = st.pendingDests.poll();
            st.openWaitTicks = 0;
            st.phase = Phase.WALK_DEST;
        } else if (!c.escrow.isEmpty()) {
            st.phase = Phase.RETURN_ESCROW;
        } else {
            st.currentPlan = null;
            rescanDirtyChests(lvl, c, st);
            st.phase = Phase.IDLE;
        }
    }

    /** Re-scans only chests modified during the last trip plus drop chests (spec H1 speed optimization). */
    private void rescanDirtyChests(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st) {
        List<BlockPos> toRefresh = new ArrayList<>();
        for (ScannedChest sc : st.chests.values()) {
            if (sc.dirty || sc.isDrop) {
                sc.dirty = true;
                toRefresh.add(sc.canonPos);
            }
        }
        for (BlockPos bp : toRefresh) {
            if (lvl.isLoaded(bp)) {
                scanSingleContainer(lvl, c, st, bp);
            }
        }
    }

    private void tickReturnEscrow(
            ServerLevel lvl,
            WorkerContractManager.WorkerContract c,
            MiraState st,
            ServerPlayer bot
    ) {
        if (c.escrow.isEmpty()) {
            st.phase = Phase.IDLE;
            return;
        }
        List<BlockPos> targets = new ArrayList<>(c.dropChests);
        if (c.payChestPos != null && !targets.contains(c.payChestPos)) {
            targets.add(c.payChestPos);
        }
        for (BlockPos dp : targets) {
            if (!lvl.isLoaded(dp)) continue;
            BlockState bs = lvl.getBlockState(dp);
            if (!isAllowedContainer(bs)) continue;
            Container cont = openContainer(lvl, dp);
            if (cont == null) continue;
            List<ItemStack> left = WorkerContractManager.depositIntoContainerPublic(cont, c.escrow.drainAll());
            for (ItemStack rem : left) c.escrow.add(rem);
            for (BlockPos h : getContainerHalves(lvl, dp, bs)) SaveGuard.markBlock(lvl, h);
            c.dirty = true;
            manager.getWorkerManager().markDirty();
            if (c.escrow.isEmpty()) break;
        }
        st.phase = Phase.IDLE;
    }

    private static final class IteratorHelper {
        static void collectReachablePlannedDests(MiraState st, ScannedChest anchor, List<ScannedChest> out) {
            if (st.pendingDests.isEmpty()) return;
            List<String> stillPending = new ArrayList<>();
            while (!st.pendingDests.isEmpty()) {
                String nid = st.pendingDests.poll();
                ScannedChest cand = st.chests.get(nid);
                if (cand != null && cand.canonPos.distSqr(anchor.canonPos) <= H1MiraPlanner.DEFAULT_REACH_BLOCKS * H1MiraPlanner.DEFAULT_REACH_BLOCKS) {
                    out.add(cand);
                } else {
                    stillPending.add(nid);
                }
            }
            st.pendingDests.addAll(stillPending);
        }
    }

    private boolean matchesChestLive(MiraState st, ScannedChest dst, ItemStack stack) {
        String itemId = BuiltInRegistries.ITEM.getKey(stack.getItem()).toString().toLowerCase(Locale.ROOT);
        if (dst.exactItems.contains(itemId)) return true;
        Set<String> cats = H1MiraPlanner.resolveItemCategories(itemId, st.itemTagsCache.getOrDefault(itemId, Set.of()), customCategories);
        for (String cat : dst.categories) {
            if (cats.contains(cat)) return true;
        }
        return dst.isMisc;
    }

    private void compactContainerIfChanged(Container cont) {
        List<ItemStack> nonEmpty = new ArrayList<>();
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack is = cont.getItem(i);
            if (!is.isEmpty()) nonEmpty.add(is.copy());
        }
        List<ItemStack> merged = new ArrayList<>();
        for (ItemStack raw : nonEmpty) {
            ItemStack rem = raw.copy();
            for (ItemStack ex : merged) {
                if (ItemStack.isSameItemSameComponents(ex, rem) && ex.getCount() < ex.getMaxStackSize()) {
                    int add = Math.min(ex.getMaxStackSize() - ex.getCount(), rem.getCount());
                    ex.grow(add);
                    rem.shrink(add);
                    if (rem.isEmpty()) break;
                }
            }
            while (!rem.isEmpty()) {
                int put = Math.min(rem.getMaxStackSize(), rem.getCount());
                merged.add(rem.copyWithCount(put));
                rem.shrink(put);
            }
        }
        merged.sort(Comparator.comparing(MiraStorageManager::itemIdentityKey));
        for (int i = 0; i < cont.getContainerSize(); i++) {
            cont.setItem(i, i < merged.size() ? merged.get(i) : ItemStack.EMPTY);
        }
    }

    private WorkerContractManager.WorkerContract getMiraContract(String id) {
        if (manager == null || id == null) return null;
        WorkerContractManager.WorkerContract c = manager.getWorkerManager().getContract(id);
        return (c != null && "mira".equals(c.workerType)) ? c : null;
    }

    private static boolean isAllowedContainer(BlockState bs) {
        Block b = bs.getBlock();
        return b == Blocks.CHEST || b == Blocks.TRAPPED_CHEST || b == Blocks.BARREL;
    }

    private static List<BlockPos> getContainerHalves(ServerLevel lvl, BlockPos pos, BlockState bs) {
        if (bs.getBlock() instanceof ChestBlock && bs.hasProperty(ChestBlock.TYPE)) {
            ChestType type = bs.getValue(ChestBlock.TYPE);
            if (type != ChestType.SINGLE) {
                Direction conn = ChestBlock.getConnectedDirection(bs);
                BlockPos other = pos.relative(conn);
                if (lvl.isLoaded(other) && lvl.getBlockState(other).is(bs.getBlock())) {
                    if (comparePos(pos, other) <= 0) {
                        return List.of(pos.immutable(), other.immutable());
                    }
                    return List.of(other.immutable(), pos.immutable());
                }
            }
        }
        return List.of(pos.immutable());
    }

    private static int comparePos(BlockPos a, BlockPos b) {
        int c = Integer.compare(a.getX(), b.getX());
        if (c != 0) return c;
        c = Integer.compare(a.getY(), b.getY());
        if (c != 0) return c;
        return Integer.compare(a.getZ(), b.getZ());
    }

    private static Container openContainer(ServerLevel lvl, BlockPos pos) {
        BlockEntity be = lvl.getBlockEntity(pos);
        if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) {
            return null;
        }
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof ChestBlock cb) {
            return ChestBlock.getContainer(cb, bs, lvl, pos, false);
        }
        if (be instanceof BarrelBlockEntity barrel && bs.getBlock() instanceof BarrelBlock) {
            return barrel;
        }
        return null;
    }

    private static boolean isContainerOpenByPlayer(ServerLevel lvl, ScannedChest sc) {
        for (BlockPos h : sc.halves) {
            BlockEntity be = lvl.getBlockEntity(h);
            if (be instanceof ChestBlockEntity cbe && !cbe.getEntitiesWithContainerOpen().isEmpty()) {
                return true;
            }
            if (be instanceof BarrelBlockEntity bbe && !bbe.getEntitiesWithContainerOpen().isEmpty()) {
                return true;
            }
        }
        return false;
    }

    private static SignBlockEntity findSignForPos(ServerLevel lvl, BlockPos pos) {
        BlockPos above = pos.above();
        if (lvl.isLoaded(above)) {
            BlockState abs = lvl.getBlockState(above);
            if (abs.getBlock() instanceof SignBlock && !(abs.getBlock() instanceof WallSignBlock)
                    && lvl.getBlockEntity(above) instanceof SignBlockEntity sb) {
                return sb;
            }
        }
        for (Direction dir : Direction.Plane.HORIZONTAL) {
            BlockPos side = pos.relative(dir);
            if (!lvl.isLoaded(side)) continue;
            BlockState sbs = lvl.getBlockState(side);
            if (sbs.getBlock() instanceof WallSignBlock && sbs.hasProperty(WallSignBlock.FACING)
                    && sbs.getValue(WallSignBlock.FACING) == dir
                    && lvl.getBlockEntity(side) instanceof SignBlockEntity sb) {
                return sb;
            }
        }
        return null;
    }

    private static boolean isPayChestHalves(WorkerContractManager.WorkerContract c, List<BlockPos> halves) {
        if (c.payChestPos == null) return false;
        for (BlockPos h : halves) {
            if (h.equals(c.payChestPos)) return true;
        }
        return false;
    }

    private static boolean isInsideBox(BlockPos p, BlockPos min, BlockPos max) {
        return p.getX() >= min.getX() && p.getX() <= max.getX()
                && p.getY() >= min.getY() && p.getY() <= max.getY()
                && p.getZ() >= min.getZ() && p.getZ() <= max.getZ();
    }

    private static String posKey(BlockPos p) {
        return p.getX() + "," + p.getY() + "," + p.getZ();
    }

    private static void cacheItemTags(MiraState st, String itemId, ItemStack stack) {
        if (st.itemTagsCache.containsKey(itemId)) return;
        Set<String> tags = new HashSet<>();
        stack.typeHolder().tags().forEach(tk -> tags.add(tk.location().toString().toLowerCase(Locale.ROOT)));
        st.itemTagsCache.put(itemId, tags);
    }

    private static String itemIdentityKey(ItemStack stack) {
        String id = BuiltInRegistries.ITEM.getKey(stack.getItem()).toString().toLowerCase(Locale.ROOT);
        return id + "|" + stack.getComponentsPatch().toString();
    }

    private static List<String> splitSignLines(String raw) {
        String clean = raw == null ? "" : raw.trim();
        String[] parts = clean.split("\\|");
        List<String> out = new ArrayList<>(4);
        for (int i = 0; i < 4; i++) {
            String line = i < parts.length ? parts[i].trim() : "";
            out.add(line.length() > 15 ? line.substring(0, 15) : line);
        }
        return out;
    }

    private static String sha256Counts(Map<String, Integer> counts) {
        try {
            List<String> keys = new ArrayList<>(counts.keySet());
            keys.sort(Comparator.naturalOrder());
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            for (String k : keys) {
                md.update((k + "=" + counts.get(k) + ";").getBytes(StandardCharsets.UTF_8));
            }
            byte[] dig = md.digest();
            StringBuilder sb = new StringBuilder(16);
            for (int i = 0; i < 8; i++) {
                sb.append(String.format("%02x", dig[i] & 0xFF));
            }
            return sb.toString();
        } catch (Exception ex) {
            return "err";
        }
    }
}
