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
 * Uses chunk-sliced scanning (<= 24 containers/tick) and time-sliced planning, double-chest canonicalization with
 * SaveGuard on BOTH halves, open-container player guard before compacting/sorting,
 * full-component ItemEscrow transfers, 36-slot batching, and shared NpcNavigator.
 */
public final class MiraStorageManager {

    private static final int MAX_CONTAINERS_PER_SCAN_TICK = 24;
    private static final int MAX_OPEN_WAIT_TICKS = 6; // <= 10 ticks per chest open
    private static final long SCAN_AND_PLAN_NANOS_PER_TICK = 2_500_000L;
    private static final int DROP_WATCH_TICKS = 60 * 20;
    private static final int DROP_WATCH_READY_TICKS = 5 * 20; // she stands there with nothing to do: new goods are noticed soon
    private static final int RETURN_RETRY_TICKS = 100;
    private static final int FAR_CHEST_WAIT_TICKS = 100; // a chest outside her zone takes a moment to load

    private enum Phase {
        IDLE,
        SCANNING,
        PLANNING,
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
        H1MiraPlanner.TripPlanner planner = null;
        H1MiraPlanner.TripPlan currentPlan = null;
        final H1MiraPlanner.TripLedger ledger = new H1MiraPlanner.TripLedger();
        final Deque<String> pendingSources = new ArrayDeque<>();
        final Deque<String> pendingDests = new ArrayDeque<>();
        String activeChestId = null;
        int openWaitTicks = 0;
        int idleTicks = 0;
        int dropWatchTicks = 0;
        boolean returnRefunded = false;
        boolean fullScan = false;
        boolean scanSkippedChunks = false;
        boolean permitMissed = false;
        int farWaitTicks = 0;
        long lastFullScanMs = 0L;
        int lastScanDurationMs = 0;
        long scanStartNs = 0L;
        int scansCompleted = 0;
        int stacksMovedTotal = 0;
        int markedChests = -1; // not counted yet
        Map<BlockPos, String> labels = Map.of(); // of the last complete scan
        String reportedIdle = "";
        final NpcNavigator.NavSession navSession = new NpcNavigator.NavSession();
    }

    private final Map<String, MiraState> states = new ConcurrentHashMap<>();
    private volatile Map<String, Set<String>> customCategories = Map.of();
    private HumanAiManager manager;

    public void setManager(HumanAiManager manager) {
        this.manager = manager;
    }

    /** Adds to the known categories so a long list can be sent in several commands; "{}" clears it first. */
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
        if (!parsed.isEmpty()) {
            Map<String, Set<String>> merged = new HashMap<>(this.customCategories);
            merged.putAll(parsed);
            parsed = merged;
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
        if (!EditGuard.mayUse(sp.level(), bhr.getBlockPos(), sp.getScoreboardName())) return "ERR no_permit";
        return labelChestAt(server, contractId, bhr.getBlockPos(), labelText);
    }

    public String labelChestAt(MinecraftServer server, String contractId, BlockPos targetPos, String labelText) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null || !lvl.isLoaded(targetPos)) return "ERR unloaded";
        if (c.zoneMin == null || c.zoneMax == null) return "ERR no_zone";
        boolean outside = !isInsideBox(targetPos, c.zoneMin, c.zoneMax);
        BlockState bs = lvl.getBlockState(targetPos);
        if (!isAllowedContainer(bs)) return "ERR not_allowed_container";
        if (!EditGuard.mayUse(lvl, targetPos, c.ownerName) || !EditGuard.mayEdit(lvl, targetPos.above(), c.ownerName)) return "ERR no_permit";
        if (manager.getWorkerManager().isPayChest(getContainerHalves(lvl, targetPos, bs))) return "ERR same_as_pay";
        List<String> labels = H1MiraPlanner.extractLabels(labelText);
        if (labels.isEmpty()) return "ERR no_label";
        if (BuilderJobManager.isBuildOwnershipEnabled()) {
            String other = manager.getBuilderManager().findOtherOwnerAt(lvl, targetPos, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        String problem = outside ? manager.getWorkerManager().farChestProblem(lvl, c, targetPos) : null;
        if (problem != null) return problem;
        // Check for existing sign above or attached on a side; otherwise place standing sign above if air
        SignBlockEntity signBe = findSignForPos(lvl, targetPos);
        BlockPos placedPos = null;
        if (signBe != null) {
            if (!H1MiraPlanner.mayRewriteSign(frontLines(signBe))) return "ERR sign_in_use";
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
        List<String> rawLines = H1MiraPlanner.signLines(labels);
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
        } else if (outside) {
            manager.getWorkerManager().addFarChest(lvl, c, targetPos);
        }
        beginScan(server, c, states.computeIfAbsent(c.id, k -> new MiraState()));
        return "LABELED id=" + c.id + " pos=" + targetPos.getX() + "," + targetPos.getY() + "," + targetPos.getZ()
                + " drop=" + rule.isDropChest() + " misc=" + rule.isMisc() + " cats=" + String.join(",", rule.categories());
    }

    /** Blanks her label on the chest the player looks at. The sign itself stays. */
    public String unlabelLookedAtChest(MinecraftServer server, String contractId, String playerName) {
        WorkerContractManager.WorkerContract c = getMiraContract(contractId);
        if (c == null) return "ERR not_found_or_not_mira";
        ServerPlayer sp = manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR player_offline";
        HitResult hr = sp.pick(6.0, 0.0f, false);
        if (!(hr instanceof BlockHitResult bhr) || hr.getType() != HitResult.Type.BLOCK) return "ERR no_chest_in_sight";
        ServerLevel lvl = sp.level();
        if (!lvl.dimension().identifier().toString().equals(c.dimId)) return "ERR overworld_only";
        BlockPos pos = chestBehind(lvl, bhr.getBlockPos());
        if (!isAllowedContainer(lvl.getBlockState(pos))) return "ERR no_chest_in_sight";
        if (!EditGuard.mayUse(lvl, pos, sp.getScoreboardName())) return "ERR no_permit";
        List<BlockPos> far = c.moreChests.get(WorkerContractManager.FAR);
        boolean known = far != null && far.removeIf(getContainerHalves(lvl, pos, lvl.getBlockState(pos))::contains);
        if (!known && (c.zoneMin == null || !isInsideBox(pos, c.zoneMin, c.zoneMax))) return "ERR outside_zone";
        if (known) {
            c.dirty = true;
            manager.getWorkerManager().markDirty();
            recount(server, c);
        }
        return clearLabel(server, c, lvl, pos) || known ? "UNLABELED id=" + c.id : "ERR no_label_there";
    }

    /** The chest a sign belongs to, or the block itself when it is no sign. */
    static BlockPos chestBehind(ServerLevel lvl, BlockPos pos) {
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof WallSignBlock) return pos.relative(bs.getValue(WallSignBlock.FACING).getOpposite());
        return bs.getBlock() instanceof SignBlock ? pos.below() : pos;
    }

    /** False when no sign at this chest is a label. Signs with other words are left alone. */
    boolean clearLabel(MinecraftServer server, WorkerContractManager.WorkerContract c, ServerLevel lvl, BlockPos pos) {
        boolean cleared = false;
        MiraState known = states.get(c.id);
        if (known != null && known.labels.containsKey(getContainerHalves(lvl, pos, lvl.getBlockState(pos)).get(0))) {
            known.labels = new LinkedHashMap<>(known.labels);
            known.labels.remove(getContainerHalves(lvl, pos, lvl.getBlockState(pos)).get(0));
        }
        for (BlockPos half : getContainerHalves(lvl, pos, lvl.getBlockState(pos))) {
            SignBlockEntity sign = findSignForPos(lvl, half);
            if (sign == null) continue;
            List<String> lines = frontLines(sign);
            if (lines.stream().allMatch(String::isBlank) || !H1MiraPlanner.mayRewriteSign(lines)) continue;
            List<Component> blank = List.of(Component.empty(), Component.empty(), Component.empty(), Component.empty());
            sign.setText(new SignText(blank, blank, DyeColor.BLACK, false), SignTextSlot.FRONT);
            sign.setChanged();
            SaveGuard.markBlock(lvl, sign.getBlockPos());
            cleared = true;
        }
        if (cleared) recount(server, c);
        return cleared;
    }

    /** Chests changed: look at them again. A load she carries is handed back first, as after a new label. */
    void recount(MinecraftServer server, WorkerContractManager.WorkerContract c) {
        if (c.zoneMin != null && !c.paused) beginScan(server, c, states.computeIfAbsent(c.id, k -> new MiraState()));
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
            SignBlockEntity sign = findSignForPos(lvl, sc.canonPos);
            if (sign != null && !H1MiraPlanner.mayRewriteSign(frontLines(sign))) continue;
            String cat = H1MiraPlanner.suggestCategoryForChest(sc.toRecord(), st.itemTagsCache, customCategories);
            proposals.add(sc.canonPos.getX() + "," + sc.canonPos.getY() + "," + sc.canonPos.getZ() + "=" + cat);
            if (proposals.size() >= 12) break;
        }
        return "PROPOSAL " + String.join(";", proposals);
    }

    /** What the labels say, for the chests seen by the last complete scan, always in the same order. */
    Map<BlockPos, String> labelled(String contractId) {
        MiraState st = states.get(contractId);
        return st == null ? Map.of() : st.labels;
    }

    private static Map<BlockPos, String> readLabels(MiraState st) {
        Map<BlockPos, String> out = new LinkedHashMap<>();
        st.chests.values().stream().filter(sc -> sc.toRecord().isMarkedDestination())
                .sorted((a, b) -> comparePos(a.canonPos, b.canonPos)).forEach(sc -> {
            List<String> words = new ArrayList<>(sc.categories);
            sc.exactItems.forEach(item -> words.add(item.substring(item.indexOf(':') + 1)));
            if (sc.isMisc) words.add("everything else");
            String text = String.join(", ", words.subList(0, Math.min(3, words.size()))).replace('_', ' ');
            out.put(sc.canonPos, text.substring(0, 1).toUpperCase(Locale.ROOT) + text.substring(1) + (words.size() > 3 ? " ..." : ""));
        });
        return out;
    }

    /** Labelled chests seen by the last complete scan; -1 before the first one. */
    public int markedChests(String contractId) {
        MiraState st = states.get(contractId);
        return st == null ? -1 : st.markedChests;
    }

    /** Why goods stay in the shared chest, "" when none do. */
    public String idleReason(String contractId) {
        MiraState st = states.get(contractId);
        return st == null ? "" : st.reportedIdle;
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
                    if (manager.getWorkerManager().isPayChest(halves)) continue;
                    Container cont = openContainer(lvl, canon, c.ownerName);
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
        Collection<WorkerContractManager.WorkerContract> contracts = wm.allContracts();
        // A stopped contract must not leave its trip behind for a new contract with the same id
        states.keySet().removeIf(id -> wm.getContract(id) == null);
        long deadline = System.nanoTime() + SCAN_AND_PLAN_NANOS_PER_TICK;
        Set<String> busyWorkers = new HashSet<>();
        for (WorkerContractManager.WorkerContract c : contracts) {
            if ("mira".equals(c.workerType) && tickContract(server, wm, c, serverTick, deadline)) {
                busyWorkers.add(c.workerId);
            }
        }
        // Paused, unpaid and finished contracts have no turn, so idling is judged per worker after all contracts.
        for (WorkerContractManager.WorkerContract c : contracts) {
            if (!"mira".equals(c.workerType)) continue;
            MiraState st = states.computeIfAbsent(c.id, k -> new MiraState());
            if (!busyWorkers.add(c.workerId) || manager.findOnlinePlayer(server, c.workerId) == null) {
                st.idleTicks = 0;
                continue;
            }
            if (++st.idleTicks == 1) stopWalking(manager.findOnlinePlayer(server, c.workerId), c, st, serverTick);
            if (st.idleTicks >= H0WorkerPolicy.IDLE_LOGOUT_TICKS && !wm.isSettlingIn(c.workerId)) {
                st.idleTicks = 0;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} mira", c.workerId, c.ownerName);
            }
        }
    }

    /** Returns true while the worker is needed in the world for this contract. */
    private boolean tickContract(
            MinecraftServer server,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            long serverTick,
            long deadline
    ) {
        if ((c.zoneMin == null || c.zoneMax == null) && !c.paused) return false;
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null) return false;
        MiraState st = states.computeIfAbsent(c.id, k -> new MiraState());
        ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
        if (bot != null && bot.level() != lvl) bot = null;

        if (c.paused) {
            // Hand the load back before leaving; everything else waits for the owner
            if (bot != null && !c.escrow.isEmpty()) {
                if (st.phase != Phase.RETURN_ESCROW) beginReturn(c, st);
                tickReturnEscrow(lvl, c, st);
            }
            return false;
        }
        if (!wm.mayUseChests(lvl, c)) return false;
        if (st.phase == Phase.SCANNING) {
            tickScanSlice(lvl, c, st, deadline);
            return false;
        }
        if (st.phase == Phase.PLANNING) {
            tickPlanSlice(lvl, c, st, bot, deadline);
            return false;
        }
        if (!c.hasWork && c.escrow.isEmpty()) {
            // What fitted nowhere last time is looked at once a minute only
            if (++st.dropWatchTicks >= (bot != null && st.reportedIdle.isEmpty() ? DROP_WATCH_READY_TICKS : DROP_WATCH_TICKS)) {
                st.dropWatchTicks = 0;
                if (anyDropChestHasItems(lvl, c, st)) beginScan(server, c, st);
            }
            return false;
        }
        if (!c.hasWork) setHasWork(c, true);
        if (!wm.isActiveTurnForOwner("mira", c.ownerName)) return false;
        // H1: Never perform telekinetic chest transfers while the worker bot is offline.
        if (bot == null) return false;
        wm.setBondPace(bot, c);
        // Nobody near: she steers less often, but never walks farther without looking than at her usual pace
        if (wm.isQuietDistance(bot) && serverTick % (wm.bondLevel(c) > 0 ? 3L : 5L) != 0L) return true;

        switch (st.phase) {
            case IDLE -> {
                if (c.escrow.isEmpty()) beginScan(server, c, st);
                else beginReturn(c, st);
            }
            case WALK_SOURCE -> tickWalkToActiveChest(lvl, c, st, bot, Phase.TAKE_SOURCE, serverTick);
            case TAKE_SOURCE -> tickTakeFromSource(server, lvl, wm, c, st);
            case WALK_DEST -> tickWalkToActiveChest(lvl, c, st, bot, Phase.DEPOSIT_DEST, serverTick);
            case DEPOSIT_DEST -> tickDepositAtDest(lvl, wm, c, st);
            case RETURN_ESCROW -> tickReturnEscrow(lvl, c, st);
            default -> {
            }
        }
        return true;
    }

    private void setHasWork(WorkerContractManager.WorkerContract c, boolean hasWork) {
        if (c.hasWork == hasWork) return;
        c.hasWork = hasWork;
        if (hasWork) c.lastWakeMs = 0L; // new work: do not wait out the gap since the last wake-up
        c.dirty = true;
        manager.getWorkerManager().markDirty();
    }

    private static List<BlockPos> dropPositions(WorkerContractManager.WorkerContract c, MiraState st) {
        Set<BlockPos> out = new LinkedHashSet<>(c.dropChests);
        for (ScannedChest sc : st.chests.values()) {
            if (sc.isDrop) out.add(sc.canonPos);
        }
        return new ArrayList<>(out);
    }

    private static boolean anyDropChestHasItems(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st) {
        for (BlockPos dp : dropPositions(c, st)) {
            if (!lvl.isLoaded(dp) || !isAllowedContainer(lvl.getBlockState(dp))) continue;
            Container cont = openContainer(lvl, dp, c.ownerName);
            if (cont != null && !cont.isEmpty()) return true;
        }
        return false;
    }

    private void beginScan(MinecraftServer server, WorkerContractManager.WorkerContract c, MiraState st) {
        st.pendingChunks.clear();
        st.pendingChestPos.clear();
        st.chests.clear();
        st.frameItemsByChest.clear();
        st.scanStartNs = System.nanoTime();
        st.fullScan = true;
        st.scanSkippedChunks = false;
        st.farWaitTicks = 0;
        st.phase = Phase.SCANNING;

        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null && c.zoneMin != null && c.zoneMax != null) {
            AABB box = new AABB(
                    c.zoneMin.getX() - 1, c.zoneMin.getY() - 1, c.zoneMin.getZ() - 1,
                    c.zoneMax.getX() + 2, c.zoneMax.getY() + 2, c.zoneMax.getZ() + 2
            );
            noteFrames(lvl, st, box);
            if (manager.findOnlinePlayer(server, c.workerId) != null) manager.getWorkerManager().holdChestChunks(server, lvl, c);
            c.allChests().stream().filter(p -> isOutsideChest(c, p)).forEach(st.pendingChestPos::add);
            int minCx = c.zoneMin.getX() >> 4, maxCx = c.zoneMax.getX() >> 4;
            int minCz = c.zoneMin.getZ() >> 4, maxCz = c.zoneMax.getZ() >> 4;
            for (int cx = minCx; cx <= maxCx; cx++) {
                for (int cz = minCz; cz <= maxCz; cz++) {
                    st.pendingChunks.add(new ChunkPos(cx, cz));
                }
            }
        }
    }

    /** A shared or labelled chest she walks to beyond her zone. */
    private static boolean isOutsideChest(WorkerContractManager.WorkerContract c, BlockPos p) {
        return (c.dropChests.contains(p) || c.chests(WorkerContractManager.FAR).contains(p)) && !isInsideBox(p, c.zoneMin, c.zoneMax);
    }

    private static void noteFrames(ServerLevel lvl, MiraState st, AABB box) {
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
    }

    private void tickScanSlice(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st, long deadline) {
        int processed = 0;
        while (processed < MAX_CONTAINERS_PER_SCAN_TICK && (processed == 0 || System.nanoTime() - deadline < 0L)) {
            if (st.pendingChestPos.isEmpty()) {
                if (st.pendingChunks.isEmpty()) {
                    if (st.fullScan) st.lastFullScanMs = System.currentTimeMillis();
                    st.lastScanDurationMs = (int) ((System.nanoTime() - st.scanStartNs) / 1_000_000L);
                    st.scansCompleted++;
                    st.markedChests = (int) st.chests.values().stream().filter(sc -> sc.toRecord().isMarkedDestination()).count();
                    st.labels = readLabels(st);
                    st.planner = null;
                    st.phase = c.escrow.isEmpty() ? Phase.PLANNING : Phase.IDLE;
                    return;
                }
                ChunkPos cp = st.pendingChunks.poll();
                if (!lvl.hasChunk(cp.x(), cp.z())) {
                    st.scanSkippedChunks = true;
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
            boolean outside = isOutsideChest(c, bp);
            if (!lvl.isLoaded(bp)) {
                if (!outside) continue;
                if (manager.findOnlinePlayer(lvl.getServer(), c.workerId) != null && st.farWaitTicks++ < FAR_CHEST_WAIT_TICKS) {
                    st.pendingChestPos.add(bp); // its chunk is held for her and comes in a moment
                    return;
                }
                st.scanSkippedChunks = true;
                continue;
            }
            if (outside) noteFrames(lvl, st, new AABB(bp).inflate(2.0));
            scanSingleContainer(lvl, c, st, bp);
            processed++;
        }
    }

    private void scanImmediateBounded(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st, int maxChests) {
        beginScan(lvl.getServer(), c, st);
        int safety = 0;
        while (st.phase == Phase.SCANNING && safety++ < maxChests) {
            tickScanSlice(lvl, c, st, System.nanoTime() + 1_000_000_000L);
        }
    }

    private void scanSingleContainer(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st, BlockPos bp) {
        BlockState bs = lvl.getBlockState(bp);
        boolean allowed = isAllowedContainer(bs);
        List<BlockPos> halves = allowed ? getContainerHalves(lvl, bp, bs) : List.of(bp);
        BlockPos canon = halves.get(0);
        String key = posKey(canon);
        if (!canon.equals(bp)) st.chests.remove(posKey(bp)); // it was a single chest at the last scan
        if (st.chests.containsKey(key) && !st.chests.get(key).dirty) {
            return;
        }
        Container cont = allowed ? openContainer(lvl, canon, c.ownerName) : null;
        if (cont == null) {
            st.chests.remove(key); // gone or locked since the last scan: stop planning trips to it
            if (allowed && !st.permitMissed && !EditGuard.mayUse(lvl, canon, c.ownerName)) {
                st.permitMissed = true; // told once
                manager.getWorkerManager().reportReason(c, "no_permit", canon);
            }
            return;
        }
        ScannedChest sc = new ScannedChest(key, canon, halves);
        sc.isPayChest = manager.getWorkerManager().isPayChest(halves);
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
                H1MiraPlanner.SignRule rule = H1MiraPlanner.parseSignLabels(frontLines(sb));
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
            H1MiraPlanner.ItemEntry entry = toEntry(is);
            cacheItemTags(st, entry.itemId(), is);
            entries.add(entry);
        }
        sc.slots = entries;
        sc.dirty = false;
        st.chests.put(key, sc);
    }

    /** Plans the next trip a few milliseconds at a time; without anything to move the contract goes idle. */
    private void tickPlanSlice(
            ServerLevel lvl,
            WorkerContractManager.WorkerContract c,
            MiraState st,
            ServerPlayer bot,
            long deadline
    ) {
        if (st.planner == null) {
            List<H1MiraPlanner.ChestRecord> records = new ArrayList<>(st.chests.size());
            for (ScannedChest sc : st.chests.values()) {
                records.add(sc.toRecord());
            }
            H1MiraPlanner.Pos botPos = bot != null
                    ? new H1MiraPlanner.Pos(bot.getBlockX(), bot.getBlockY(), bot.getBlockZ())
                    : new H1MiraPlanner.Pos(c.zoneMin.getX(), c.zoneMin.getY(), c.zoneMin.getZ());
            st.planner = new H1MiraPlanner.TripPlanner(
                    botPos, records, H1MiraPlanner.MAX_CARRY_SLOTS, st.itemTagsCache, customCategories
            );
        }
        if (!st.planner.advance(deadline)) return;
        H1MiraPlanner.TripPlan plan = st.planner.plan();
        st.planner = null;
        if (plan.picks().isEmpty()) {
            if ((System.currentTimeMillis() - st.lastFullScanMs) > 30_000L) {
                beginScan(lvl.getServer(), c, st);
                return;
            }
            st.phase = Phase.IDLE;
            // Part of the warehouse was not loaded: only a visit can tell whether there is work
            if (bot != null || !st.scanSkippedChunks) {
                setHasWork(c, false);
                String why = H1MiraPlanner.idleReason(st.markedChests, anyDropChestHasItems(lvl, c, st));
                if (!why.isEmpty() && !why.equals(st.reportedIdle)) manager.getWorkerManager().reportReason(c, why, null);
                st.reportedIdle = why;
            } else if (st.reportedIdle.isEmpty() && anyDropChestHasItems(lvl, c, st)) {
                setHasWork(c, true); // goods wait, and the chests for them are out of sight from here
            }
            return;
        }
        st.reportedIdle = "";
        setHasWork(c, true);
        st.currentPlan = plan;
        st.ledger.clear();
        Set<String> sources = new LinkedHashSet<>();
        for (H1MiraPlanner.PickOp op : plan.picks()) {
            sources.add(op.sourceChestId());
        }
        st.pendingSources.clear();
        st.pendingSources.addAll(sources);
        st.pendingDests.clear();
        st.pendingDests.addAll(plan.visitChestOrder());
        st.activeChestId = st.pendingSources.poll();
        st.openWaitTicks = 0;
        st.phase = Phase.WALK_SOURCE;
    }

    /** Next source, then every destination that is still owed something, then hand back whatever did not fit. */
    private void nextStop(WorkerContractManager.WorkerContract c, MiraState st) {
        st.openWaitTicks = 0;
        if (!st.pendingSources.isEmpty()) {
            st.activeChestId = st.pendingSources.poll();
            st.phase = Phase.WALK_SOURCE;
            return;
        }
        if (c.escrow.isEmpty()) {
            finishTrip(st);
            return;
        }
        while (!st.pendingDests.isEmpty()) {
            st.activeChestId = st.pendingDests.poll();
            if (st.ledger.hasDue(st.activeChestId)) {
                st.phase = Phase.WALK_DEST;
                return;
            }
        }
        beginReturn(c, st);
    }

    /** Re-reads the chests this trip touched plus the drop chests, then plans the next trip from what is really there. */
    private void finishTrip(MiraState st) {
        st.currentPlan = null;
        st.ledger.clear();
        st.activeChestId = null;
        st.pendingChunks.clear();
        st.pendingChestPos.clear();
        for (ScannedChest sc : st.chests.values()) {
            if (sc.dirty || sc.isDrop) {
                sc.dirty = true;
                st.pendingChestPos.add(sc.canonPos);
            }
        }
        st.scanStartNs = System.nanoTime();
        st.fullScan = false;
        st.phase = Phase.SCANNING;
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
            nextStop(c, st);
            return;
        }
        double distSq = bot.blockPosition().distSqr(sc.canonPos);
        if (distSq <= H1MiraPlanner.DEFAULT_REACH_BLOCKS * H1MiraPlanner.DEFAULT_REACH_BLOCKS) {
            stopWalking(bot, c, st, serverTick);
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

    /** Walking to where she already stands releases the movement keys. */
    private void stopWalking(ServerPlayer bot, WorkerContractManager.WorkerContract c, MiraState st, long serverTick) {
        manager.getNavigator().stepToward(
                bot, st.navSession, bot.position(), 1.0, false, false, c.ownerLower, manager, serverTick
        );
        st.navSession.resetPath();
        st.navSession.resetStuck();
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
        Container cont = sc != null && lvl.isLoaded(sc.canonPos) ? openContainer(lvl, sc.canonPos, c.ownerName) : null;
        if (sc != null) sc.dirty = true; // even when nothing is left in it, so it is not planned again blindly
        if (cont != null && st.currentPlan != null) {
            List<H1MiraPlanner.ItemEntry> live = new ArrayList<>(cont.getContainerSize());
            for (int slot = 0; slot < cont.getContainerSize(); slot++) {
                live.add(toEntry(cont.getItem(slot)));
            }
            boolean moved = false;
            for (H1MiraPlanner.PickOp op : st.currentPlan.picks()) {
                if (!op.sourceChestId().equals(sc.id)) continue;
                int slot = H1MiraPlanner.findLiveSlot(live, op.item());
                if (slot < 0) continue; // a player took it meanwhile
                // Pay-per-unit strictly BEFORE taking item! Never charges when nothing moves.
                if (c.paidUnitsRemaining <= 0) {
                    int unitsPerEm = wm.unitsPerEmerald(c, "stacks_per_emerald", 54);
                    if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
                        st.pendingSources.clear();
                        if (c.escrow.isEmpty()) wm.stopWithReason(c, "unpaid", null);
                        break; // stacks already paid for are still delivered
                    }
                    c.paidUnitsRemaining = unitsPerEm;
                }
                // Never more than planned: only that much room was put aside at the destination
                ItemStack stack = cont.getItem(slot);
                int take = Math.min(stack.getCount(), op.item().count());
                c.escrow.add(stack.copyWithCount(take));
                st.ledger.took(op.destChestId(), op.item().key(), take);
                stack.shrink(take);
                if (stack.isEmpty()) cont.setItem(slot, ItemStack.EMPTY);
                live.set(slot, toEntry(cont.getItem(slot)));
                c.paidUnitsRemaining -= 1;
                c.totalUnitsDone += 1;
                st.stacksMovedTotal++;
                moved = true;
            }
            if (moved) {
                cont.setChanged();
                for (BlockPos h : sc.halves) SaveGuard.markBlock(lvl, h);
                c.dirty = true;
                wm.markDirty();
            }
        }
        nextStop(c, st);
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
                dst.dirty = true;
                if (!lvl.isLoaded(dst.canonPos) || c.escrow.isEmpty()) continue;
                Container cont = openContainer(lvl, dst.canonPos, c.ownerName);
                if (cont == null) continue;
                List<ItemStack> forThis = new ArrayList<>();
                List<ItemStack> keep = new ArrayList<>();
                for (ItemStack item : c.escrow.drainAll()) {
                    int here = st.ledger.claim(dst.id, itemIdentityKey(item), item.getCount());
                    if (here > 0) forThis.add(item.copyWithCount(here));
                    item.shrink(here);
                    keep.add(item);
                }
                boolean changed = !forThis.isEmpty();
                for (ItemStack over : WorkerContractManager.depositIntoContainerPublic(cont, forThis)) {
                    st.ledger.notDelivered(dst.id, itemIdentityKey(over), over.getCount());
                    keep.add(over);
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
                    c.dirty = true;
                    wm.markDirty();
                }
            }
        }
        nextStop(c, st);
    }

    /** Carries undelivered stacks back to a drop chest. They were not sorted, so their fee is credited once. */
    private void beginReturn(WorkerContractManager.WorkerContract c, MiraState st) {
        if (!st.returnRefunded) {
            st.returnRefunded = true;
            int back = st.ledger.isEmpty() ? c.escrow.stackCount() : st.ledger.openStacks();
            c.paidUnitsRemaining += back;
            c.totalUnitsDone = Math.max(0, c.totalUnitsDone - back);
            st.stacksMovedTotal = Math.max(0, st.stacksMovedTotal - back);
            c.dirty = true;
            manager.getWorkerManager().markDirty();
        }
        st.ledger.clear();
        st.pendingSources.clear();
        st.pendingDests.clear();
        st.openWaitTicks = 0;
        st.phase = Phase.RETURN_ESCROW;
    }

    private void tickReturnEscrow(ServerLevel lvl, WorkerContractManager.WorkerContract c, MiraState st) {
        if (st.openWaitTicks > 0) {
            st.openWaitTicks--;
            return;
        }
        List<BlockPos> targets = dropPositions(c, st);
        if (c.payChestPos != null && !targets.contains(c.payChestPos)) {
            targets.add(c.payChestPos);
        }
        for (BlockPos dp : targets) {
            if (c.escrow.isEmpty()) break;
            if (!lvl.isLoaded(dp)) continue;
            BlockState bs = lvl.getBlockState(dp);
            if (!isAllowedContainer(bs)) continue;
            Container cont = openContainer(lvl, dp, c.ownerName);
            if (cont == null) continue;
            int before = c.escrow.auditTotalCount();
            List<ItemStack> left = WorkerContractManager.depositIntoContainerPublic(cont, c.escrow.drainAll());
            for (ItemStack rem : left) c.escrow.add(rem);
            if (c.escrow.auditTotalCount() == before) continue;
            for (BlockPos h : getContainerHalves(lvl, dp, bs)) SaveGuard.markBlock(lvl, h);
            c.dirty = true;
            manager.getWorkerManager().markDirty();
        }
        if (c.escrow.isEmpty()) {
            st.returnRefunded = false;
            finishTrip(st);
        } else {
            st.openWaitTicks = RETURN_RETRY_TICKS; // every drop chest is full: keep holding the items
        }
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

    static List<BlockPos> getContainerHalves(ServerLevel lvl, BlockPos pos, BlockState bs) {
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

    private static Container openContainer(ServerLevel lvl, BlockPos pos, String ownerName) {
        if (!EditGuard.mayUse(lvl, pos, ownerName)) return null;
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

    private static List<String> frontLines(SignBlockEntity sign) {
        List<String> lines = new ArrayList<>();
        for (Component comp : sign.getText(SignTextSlot.FRONT).getMessages(false)) {
            lines.add(comp.getString());
        }
        return lines;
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

    /** Null for an empty slot. */
    private static H1MiraPlanner.ItemEntry toEntry(ItemStack stack) {
        if (stack.isEmpty()) return null;
        String id = BuiltInRegistries.ITEM.getKey(stack.getItem()).toString().toLowerCase(Locale.ROOT);
        return new H1MiraPlanner.ItemEntry(id, stack.getComponentsPatch().toString(), stack.getCount(), stack.getMaxStackSize());
    }

    private static String itemIdentityKey(ItemStack stack) {
        return toEntry(stack).key();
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
