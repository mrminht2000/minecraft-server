package dev.nguyenngocminh.mc1.humanai;

import carpet.patches.EntityPlayerMPFake;
import net.minecraft.core.BlockPos;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ClientInformation;
import net.minecraft.server.level.ParticleStatus;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.stats.Stats;
import net.minecraft.world.Container;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.HumanoidArm;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.player.ChatVisiblity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.entity.SignBlockEntity;
import net.minecraft.world.level.block.entity.SignTextSlot;
import net.minecraft.world.level.storage.LevelResource;

import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Java-authoritative contract store, pay-chest wage deduction, scheduler, and worker laws (H0.3 / H0.4).
 * Persisted atomically to `mc1-worker-contracts.nbt` at AFTER_SAVE alongside BuilderJobManager & SaveGuard.
 */
public final class WorkerContractManager {

    private static final String LEDGER_FILENAME = "mc1-worker-contracts.nbt";
    private static final Set<String> REGISTERED_WORKER_NAMES = ConcurrentHashMap.newKeySet();
    private static final Set<String> PROTECTED_WORKER_NAMES = ConcurrentHashMap.newKeySet();
    private static final Set<String> RELEASED_WORKER_NAMES = ConcurrentHashMap.newKeySet();

    public static final class WorkerContract {
        public final String id;
        public String workerType;       // mira, tomas, odette, dorin, kestrel, bram
        public String workerId;         // e.g. mira, isolde
        public String ownerLower;
        public String ownerName;
        public boolean isExtra;
        public String dimId = "minecraft:overworld";
        public BlockPos zoneMin = null;
        public BlockPos zoneMax = null;
        public BlockPos payChestPos = null;
        public boolean kitChestPlaced = false;
        public int creditBalance = 0;
        public int wagesPaid = 0;
        public boolean lowBalanceWarned = false;
        public long unpaidSinceMs = 0L;
        public boolean paused = false;
        public String pauseReason = "";
        public double priceMultiplier = 1.0;
        public boolean hasWork = true;
        public long idleSinceTick = -1L;
        public long lastWakeMs = 0L;
        public long lastActiveMs = 0L;
        public boolean dirty = false;
        public int paidUnitsRemaining = 0;
        public int totalUnitsDone = 0;
        public final List<BlockPos> dropChests = new ArrayList<>();
        public boolean dropChestKitPlaced = false;
        // H2 Tomas persisted fields
        public final List<H2TomasPolicy.FieldBox> farmFields = new ArrayList<>();
        public BlockPos penMin = null;
        public BlockPos penMax = null;
        public BlockPos produceChestPos = null;
        public BlockPos supplyChestPos = null;
        public boolean produceKitPlaced = false;
        public boolean supplyKitPlaced = false;
        public boolean useBoneMeal = true;
        public boolean feedingAllowed = false;
        public int penSpeciesCap = H2TomasPolicy.MAX_PEN_SPECIES_CAP;
        public int feedUnitsRemaining = 0;
        public int cropsHarvestedTotal = 0;
        public int animalsFedTotal = 0;
        public final Set<Long> forcedChunkKeys = ConcurrentHashMap.newKeySet();
        // HO Odette persisted fields
        public final List<BlockPos> odetteStockChests = new ArrayList<>();
        public final Map<String, Integer> odetteAllowlist = new ConcurrentHashMap<>();
        public int odetteMaxPricePct = HoOdettePolicy.DEFAULT_MAX_PRICE_PCT;
        public long odetteLastSaleMs = 0L;
        public String ownerUuid = "";
        // H3 Dorin persisted fields
        public BlockPos dorinStartPos = null;
        public final List<H3DorinPolicy.TunnelSegment> dorinSegments = new ArrayList<>();
        public int dorinStepIdx = 0;
        public boolean dorinMineOres = false;
        public boolean dorinDiscardCobble = false;
        public boolean dorinBellApproved = false;
        public BlockPos dorinOutputChest = null;
        public int dorinBlocksMinedTotal = 0;
        public int dorinBlocksBuiltTotal = 0;
        public int dorinOresCommonTotal = 0;
        public int dorinOresMidTotal = 0;
        public int dorinOresRareTotal = 0;
        public int dorinCommonCredits = 0;
        public int dorinMidCredits = 0;
        public int dorinRareCredits = 0;
        public int dorinOreWagesPaid = 0;
        public int dorinPickaxeReturns = 0;
        public boolean dorinTorchWarned = false;
        public int dorinSealsPlaced = 0;
        public final Set<BlockPos> dorinSelfPlaced = ConcurrentHashMap.newKeySet();
        public ItemStack dorinActivePick = ItemStack.EMPTY;
        public final ItemEscrow escrow = new ItemEscrow();

        public WorkerContract(String id, String workerType, String workerId, String ownerName) {
            this.id = id;
            this.workerType = workerType.toLowerCase(Locale.ROOT);
            this.workerId = workerId.toLowerCase(Locale.ROOT);
            this.ownerName = ownerName;
            this.ownerLower = ownerName.toLowerCase(Locale.ROOT);
            this.lastActiveMs = System.currentTimeMillis();
        }
    }

    // Live configurable runtime parameters (pushed from Python / env H0.6)
    private volatile String workerMode = "rotate";
    private volatile int rotateMinutes = 30;
    private volatile int maxPerType = 2;
    private volatile int maxOnline = 6;
    private volatile int extraPricePercent = 50;
    private volatile double extraMaxMspt = 35.0;
    private volatile String lastPricesJson = "{}";

    private final Map<String, WorkerContract> contracts = new LinkedHashMap<>();
    private final Map<String, H0WorkerPolicy.RotateScheduler> schedulers = new ConcurrentHashMap<>();
    private final Map<String, Integer> payChestKitsToday = new ConcurrentHashMap<>();
    private static final Set<String> VIEW_DISTANCE_APPLIED = ConcurrentHashMap.newKeySet();
    private volatile String kitDayUtc = LocalDate.now(ZoneOffset.UTC).toString();
    private volatile boolean dirty = false;
    private volatile boolean loaded = false;
    private long msptHighSinceMs = 0L;
    private boolean brakePaused = false;
    private HumanAiManager manager;

    public void setManager(HumanAiManager manager) {
        this.manager = manager;
    }

    public static boolean isRegisteredWorkerName(String name) {
        return name != null && REGISTERED_WORKER_NAMES.contains(name.trim().toLowerCase(Locale.ROOT));
    }

    public static List<String> registeredWorkerNames() {
        return new ArrayList<>(REGISTERED_WORKER_NAMES);
    }

    public static boolean isProtectedWorkerEntity(LivingEntity entity) {
        if (!(entity instanceof EntityPlayerMPFake bot)) {
            return false;
        }
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        return PROTECTED_WORKER_NAMES.contains(key);
    }

    public static void registerWorkerIdentity(String mcName) {
        if (mcName == null || mcName.isBlank()) return;
        String key = mcName.trim().toLowerCase(Locale.ROOT);
        REGISTERED_WORKER_NAMES.add(key);
        PROTECTED_WORKER_NAMES.add(key);
        RELEASED_WORKER_NAMES.remove(key);
    }

    public static void unregisterWorkerIdentity(String mcName) {
        if (mcName == null || mcName.isBlank()) return;
        String key = mcName.trim().toLowerCase(Locale.ROOT);
        REGISTERED_WORKER_NAMES.remove(key);
        if (PROTECTED_WORKER_NAMES.remove(key)) {
            RELEASED_WORKER_NAMES.add(key); // tick() takes the invulnerability back
        }
        VIEW_DISTANCE_APPLIED.remove(key);
    }

    private static void restoreNormalState(ServerPlayer player) {
        if (player.isPermanentlyInvulnerable()) {
            player.setPermanentlyInvulnerable(false);
        }
        if (player.getAbilities().invulnerable && !player.isCreative() && !player.isSpectator()) {
            player.getAbilities().invulnerable = false;
            player.onUpdateAbilities();
        }
    }

    public int countOnlineWorkers(MinecraftServer server) {
        if (server == null || manager == null) {
            return 0;
        }
        int count = 0;
        for (String name : REGISTERED_WORKER_NAMES) {
            if (manager.findOnlinePlayer(server, name) != null) {
                count++;
            }
        }
        return count;
    }

    /** D11 shared helper: mob damage dealt by workers drops zero XP and no player-only loot. */
    public static void damageMobNoXp(ServerLevel level, LivingEntity mob, float dmg) {
        if (level == null || mob == null || dmg <= 0.0f) {
            return;
        }
        mob.hurtServer(level, level.damageSources().generic(), dmg);
    }

    public String getWorkerMode() {
        return workerMode;
    }

    public int getMaxOnline() {
        return maxOnline;
    }

    public int getExtraPricePercent() {
        return extraPricePercent;
    }

    public double getExtraMaxMspt() {
        return extraMaxMspt;
    }

    public String getLastPricesJson() {
        return lastPricesJson;
    }

    public void markDirty() {
        this.dirty = true;
    }

    public synchronized WorkerContract getContract(String id) {
        return contracts.get(id);
    }

    public synchronized Collection<WorkerContract> allContracts() {
        return new ArrayList<>(contracts.values());
    }

    public synchronized boolean isActiveTurnForOwner(String workerType, String ownerName) {
        String typeKey = workerType == null ? "" : workerType.toLowerCase(Locale.ROOT);
        if ("multiple".equals(workerMode)) {
            return true;
        }
        List<H0WorkerPolicy.RotateSlot> slots = buildSlots(typeKey);
        if (slots.isEmpty()) return false;
        H0WorkerPolicy.RotateScheduler sched = schedulers.computeIfAbsent(
                typeKey, k -> new H0WorkerPolicy.RotateScheduler(rotateMinutes * 60_000L)
        );
        String active = sched.pickActive(slots, System.currentTimeMillis());
        return active != null && active.equalsIgnoreCase(ownerName);
    }

    public int getSyncedPrice(String workerType, String field, int fallback) {
        String raw = this.lastPricesJson;
        if (raw == null || raw.isBlank() || workerType == null || field == null) {
            return fallback;
        }
        String wtKey = "\"" + workerType.toLowerCase(Locale.ROOT) + "\":{";
        int wtIdx = raw.indexOf(wtKey);
        if (wtIdx < 0) return fallback;
        int endIdx = raw.indexOf('}', wtIdx);
        String slice = endIdx > wtIdx ? raw.substring(wtIdx, endIdx) : raw.substring(wtIdx);
        String fKey = "\"" + field + "\":";
        int fIdx = slice.indexOf(fKey);
        if (fIdx < 0) return fallback;
        int p = fIdx + fKey.length();
        while (p < slice.length() && Character.isWhitespace(slice.charAt(p))) p++;
        int start = p;
        while (p < slice.length() && Character.isDigit(slice.charAt(p))) p++;
        if (p == start) return fallback;
        try {
            int val = Integer.parseInt(slice.substring(start, p));
            return val >= 1 ? val : fallback;
        } catch (NumberFormatException ignored) {
            return fallback;
        }
    }

    public synchronized String addDropChest(MinecraftServer server, String id, BlockPos pos) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl != null && lvl.isLoaded(pos)) {
            BlockEntity be = lvl.getBlockEntity(pos);
            if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) {
                return "ERR loot_table_chest";
            }
            if (!(be instanceof Container)) {
                return "ERR not_container";
            }
            if (BuilderJobManager.isBuildOwnershipEnabled() && manager != null) {
                String other = manager.getBuilderManager().findOtherOwnerAt(lvl, pos, c.ownerLower);
                if (other != null) return "ERR claimed_by:" + other;
            }
        }
        BlockPos imm = pos.immutable();
        if (!c.dropChests.contains(imm)) {
            c.dropChests.add(imm);
        }
        c.hasWork = true;
        c.dirty = true;
        this.dirty = true;
        return "DROPCHEST_ADDED id=" + id + " count=" + c.dropChests.size();
    }

    public synchronized String placeDropChestKit(MinecraftServer server, String id, BlockPos pos) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        String today = LocalDate.now(ZoneOffset.UTC).toString();
        if (!today.equals(kitDayUtc)) {
            kitDayUtc = today;
            payChestKitsToday.clear();
        }
        int used = payChestKitsToday.getOrDefault(c.ownerLower, 0);
        if (!H0WorkerPolicy.canIssuePayChestKit(used)) {
            return "ERR kit_limit_3_per_day";
        }
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl == null || !lvl.isLoaded(pos)) return "ERR unloaded";
        if (BuilderJobManager.isBuildOwnershipEnabled() && manager != null) {
            String other = manager.getBuilderManager().findOtherOwnerAt(lvl, pos, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        if (BuilderJobManager.isProtectedBlock(lvl.getBlockState(pos))) {
            return "ERR protected_block";
        }
        lvl.setBlockAndUpdate(pos, Blocks.CHEST.defaultBlockState());
        BlockPos signPos = pos.above();
        if (lvl.getBlockState(signPos).isAir()) {
            lvl.setBlockAndUpdate(signPos, Blocks.OAK_SIGN.defaultBlockState());
            BlockEntity sbe = lvl.getBlockEntity(signPos);
            if (sbe instanceof SignBlockEntity sign) {
                List<Component> lines = List.of(
                        Component.literal("Drop Chest"),
                        Component.literal("Đồ chung"),
                        Component.literal(c.workerId.toUpperCase(Locale.ROOT)),
                        Component.empty()
                );
                sign.setText(new net.minecraft.world.level.block.entity.SignText(
                        lines, lines, net.minecraft.world.item.DyeColor.BLACK, false
                ), SignTextSlot.FRONT);
                sign.setChanged();
            }
        }
        payChestKitsToday.put(c.ownerLower, used + 1);
        BlockPos imm = pos.immutable();
        if (!c.dropChests.contains(imm)) {
            c.dropChests.add(0, imm);
        }
        c.dropChestKitPlaced = true;
        c.hasWork = true;
        c.dirty = true;
        this.dirty = true;
        SaveGuard.markBlock(lvl, pos);
        SaveGuard.markBlock(lvl, signPos);
        return "DROP_KIT_PLACED id=" + id + " used=" + (used + 1);
    }

    public synchronized int countPayChestEmeralds(MinecraftServer server, String id) {
        WorkerContract c = contracts.get(id);
        if (c == null) return 0;
        int total = c.creditBalance;
        if (c.payChestPos != null && server != null) {
            ServerLevel lvl = resolveLevel(server, c.dimId);
            if (lvl != null && lvl.isLoaded(c.payChestPos)) {
                BlockEntity be = lvl.getBlockEntity(c.payChestPos);
                if (be instanceof Container cont) {
                    for (int i = 0; i < cont.getContainerSize(); i++) {
                        ItemStack is = cont.getItem(i);
                        if (is.is(Items.EMERALD)) total += is.getCount();
                        else if (is.is(Items.EMERALD_BLOCK)) total += is.getCount() * 9;
                    }
                }
            }
        }
        return total;
    }

    public static ServerLevel resolveLevelPublic(MinecraftServer server, String dimId) {
        return resolveLevel(server, dimId);
    }

    public static List<ItemStack> depositIntoContainerPublic(Container cont, Collection<ItemStack> items) {
        return depositIntoContainer(cont, items);
    }

    public void applyConfig(String mode, int rotMin, int perType, int onlineCap, int extraPct, double extraMspt) {
        String norm = "multiple".equalsIgnoreCase(mode) ? "multiple" : "rotate";
        String prev = this.workerMode;
        this.workerMode = norm;
        this.rotateMinutes = H0WorkerPolicy.clampRotateMinutes(rotMin);
        this.maxPerType = Math.max(1, perType);
        this.maxOnline = Math.max(1, onlineCap);
        this.extraPricePercent = H0WorkerPolicy.clampExtraPercent(extraPct);
        this.extraMaxMspt = Math.max(10.0, Math.min(50.0, extraMspt));
        this.schedulers.clear();
        // H0.6: live switch multiple -> rotate resets multipliers to 1.0 without losing balances/escrow/contracts!
        if (!prev.equals(norm) && "rotate".equals(norm)) {
            for (WorkerContract c : contracts.values()) {
                c.priceMultiplier = H0WorkerPolicy.multiplierAfterModeSwitch(norm, c.priceMultiplier);
                c.isExtra = false;
                c.dirty = true;
            }
            this.dirty = true;
        }
    }

    public void syncPricesJson(String json) {
        this.lastPricesJson = (json == null || json.isBlank()) ? "{}" : json;
    }

    public synchronized String createContract(
            String workerType,
            String workerId,
            String ownerName,
            double avgMspt1m,
            boolean ownerHasTraitorTag,
            int activeOnlineWorkers
    ) {
        if (ownerHasTraitorTag) {
            return "ERR traitor";
        }
        String typeKey = workerType.toLowerCase(Locale.ROOT);
        String ownerKey = ownerName.toLowerCase(Locale.ROOT);
        String id = H0WorkerPolicy.contractId(typeKey, ownerKey);
        if (contracts.containsKey(id)) {
            return "ERR exists id=" + id;
        }
        int existingOfType = 0;
        for (WorkerContract existing : contracts.values()) {
            if (existing.workerType.equals(typeKey)) {
                existingOfType++;
            }
        }
        boolean isExtra = false;
        double mult = 1.0;
        if ("multiple".equals(workerMode) && existingOfType > 0) {
            if (H0WorkerPolicy.canSpawnExtraWorker(avgMspt1m, extraMaxMspt, existingOfType, maxPerType, activeOnlineWorkers, maxOnline)) {
                isExtra = true;
                mult = H0WorkerPolicy.priceMultiplier(existingOfType, extraPricePercent);
            } else {
                // H0.6: NEVER reject due to cap/MSPT — gracefully queue into rotate at 1.0x price!
                isExtra = false;
                mult = 1.0;
            }
        }
        WorkerContract c = new WorkerContract(id, typeKey, workerId, ownerName);
        c.isExtra = isExtra;
        c.priceMultiplier = mult;
        c.dirty = true;
        contracts.put(id, c);
        this.dirty = true;
        return String.format(Locale.ROOT, "CREATED id=%s extra=%s mult=%.2f", id, isExtra, mult);
    }

    public synchronized String stopContract(MinecraftServer server, String id) {
        WorkerContract c = contracts.remove(id);
        if (c == null) {
            return "ERR not_found";
        }
        this.dirty = true;
        // Drop escrow items safely into first drop chest, then pay chest if loaded
        if (server != null) {
            releaseContractForcedChunksSafely(server, c);
            ServerLevel lvl = resolveLevel(server, c.dimId);
            if (lvl != null && !c.escrow.isEmpty()) {
                for (BlockPos dp : c.dropChests) {
                    if (!lvl.isLoaded(dp)) continue;
                    BlockEntity dbe = lvl.getBlockEntity(dp);
                    if (dbe instanceof Container dcont && !(dbe instanceof RandomizableContainerBlockEntity dr && dr.getLootTable() != null)) {
                        List<ItemStack> left = depositIntoContainer(dcont, c.escrow.drainAll());
                        for (ItemStack rem : left) c.escrow.add(rem);
                        SaveGuard.markBlock(lvl, dp);
                        if (c.escrow.isEmpty()) break;
                    }
                }
            }
            if (lvl != null && c.produceChestPos != null && !c.escrow.isEmpty() && lvl.isLoaded(c.produceChestPos)) {
                BlockEntity pbe = lvl.getBlockEntity(c.produceChestPos);
                if (pbe instanceof Container pcont && !(pbe instanceof RandomizableContainerBlockEntity pr && pr.getLootTable() != null)) {
                    List<ItemStack> left = depositIntoContainer(pcont, c.escrow.drainAll());
                    for (ItemStack rem : left) c.escrow.add(rem);
                    SaveGuard.markBlock(lvl, c.produceChestPos);
                }
            }
            removeKitChestIfEmpty(lvl, c.produceChestPos, c.produceKitPlaced);
            removeKitChestIfEmpty(lvl, c.supplyChestPos, c.supplyKitPlaced);
            if (lvl != null && c.dropChestKitPlaced && !c.dropChests.isEmpty()) {
                BlockPos dp0 = c.dropChests.get(0);
                if (lvl.isLoaded(dp0)) {
                    BlockEntity dbe = lvl.getBlockEntity(dp0);
                    if (dbe instanceof Container dcont && dcont.isEmpty()) {
                        BlockPos sp0 = dp0.above();
                        lvl.setBlockAndUpdate(dp0, Blocks.AIR.defaultBlockState());
                        SaveGuard.markBlock(lvl, dp0);
                        if (lvl.isLoaded(sp0) && lvl.getBlockState(sp0).is(Blocks.OAK_SIGN)) {
                            lvl.setBlockAndUpdate(sp0, Blocks.AIR.defaultBlockState());
                            SaveGuard.markBlock(lvl, sp0);
                        }
                    }
                }
            }
        }
        if (server != null && c.payChestPos != null) {
            ServerLevel lvl = resolveLevel(server, c.dimId);
            if (lvl != null && lvl.isLoaded(c.payChestPos)) {
                BlockEntity be = lvl.getBlockEntity(c.payChestPos);
                if (be instanceof Container cont && !(be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null)) {
                    if (!c.escrow.isEmpty()) {
                        List<ItemStack> left = depositIntoContainer(cont, c.escrow.drainAll());
                        for (ItemStack rem : left) {
                            c.escrow.add(rem);
                        }
                        SaveGuard.markBlock(lvl, c.payChestPos);
                    }
                    // H0.3: Remove mod-supplied pay-chest kit ONLY when completely empty
                    if (c.kitChestPlaced && cont.isEmpty()) {
                        BlockPos signPos = c.payChestPos.above();
                        lvl.setBlockAndUpdate(c.payChestPos, Blocks.AIR.defaultBlockState());
                        SaveGuard.markBlock(lvl, c.payChestPos);
                        if (lvl.isLoaded(signPos) && lvl.getBlockState(signPos).is(Blocks.OAK_SIGN)) {
                            lvl.setBlockAndUpdate(signPos, Blocks.AIR.defaultBlockState());
                            SaveGuard.markBlock(lvl, signPos);
                        }
                    }
                }
            }
        }
        // Recalculate remaining same-type contract multipliers downward-only
        recalculateTypeMultipliersDownward(c.workerType);
        return String.format(Locale.ROOT, "STOPPED id=%s refund=%d escrow_left=%d",
                c.id, c.creditBalance, c.escrow.auditTotalCount());
    }

    private void recalculateTypeMultipliersDownward(String workerType) {
        int idx = 0;
        for (WorkerContract c : contracts.values()) {
            if (!c.workerType.equals(workerType)) continue;
            double target = "multiple".equals(workerMode)
                    ? H0WorkerPolicy.priceMultiplier(idx, extraPricePercent)
                    : 1.0;
            c.priceMultiplier = H0WorkerPolicy.recalcDownwardOnly(c.priceMultiplier, target);
            c.dirty = true;
            idx++;
        }
    }

    public synchronized void releaseContractForcedChunksSafely(MinecraftServer server, WorkerContract c) {
        if (server == null || c == null || c.forcedChunkKeys.isEmpty()) return;
        Set<Long> stillNeeded = new java.util.HashSet<>();
        for (WorkerContract other : contracts.values()) {
            if (other == c || other.id.equals(c.id)) continue;
            if (!other.paused && c.dimId.equals(other.dimId)) {
                stillNeeded.addAll(other.forcedChunkKeys);
            }
        }
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl != null) {
            for (Long key : new ArrayList<>(c.forcedChunkKeys)) {
                if (stillNeeded.contains(key)) continue;
                int cx = (int) (key >> 32);
                int cz = (int) (long) key;
                lvl.setChunkForced(cx, cz, false);
            }
        }
        c.forcedChunkKeys.clear();
        c.dirty = true;
        this.dirty = true;
    }

    public static void releaseContractForcedChunks(MinecraftServer server, WorkerContract c) {
        if (server == null || c == null || c.forcedChunkKeys.isEmpty()) return;
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl != null) {
            for (Long key : new ArrayList<>(c.forcedChunkKeys)) {
                int cx = (int) (key >> 32);
                int cz = (int) (long) key;
                lvl.setChunkForced(cx, cz, false);
            }
        }
        c.forcedChunkKeys.clear();
        c.dirty = true;
    }

    private static void removeKitChestIfEmpty(ServerLevel lvl, BlockPos pos, boolean isKit) {
        if (lvl == null || pos == null || !isKit || !lvl.isLoaded(pos)) return;
        BlockEntity be = lvl.getBlockEntity(pos);
        if (be instanceof Container cont && cont.isEmpty()) {
            BlockPos sp = pos.above();
            lvl.setBlockAndUpdate(pos, Blocks.AIR.defaultBlockState());
            SaveGuard.markBlock(lvl, pos);
            if (lvl.isLoaded(sp) && lvl.getBlockState(sp).is(Blocks.OAK_SIGN)) {
                lvl.setBlockAndUpdate(sp, Blocks.AIR.defaultBlockState());
                SaveGuard.markBlock(lvl, sp);
            }
        }
    }

    public synchronized String pauseContract(String id, String reason) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        c.paused = true;
        c.pauseReason = (reason == null) ? "manual" : reason;
        c.dirty = true;
        this.dirty = true;
        return "PAUSED id=" + id + " reason=" + c.pauseReason;
    }

    public synchronized String resumeContract(String id) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        c.paused = false;
        c.pauseReason = "";
        c.unpaidSinceMs = 0L;
        c.dirty = true;
        this.dirty = true;
        return "RESUMED id=" + id;
    }

    public synchronized String setZone(MinecraftServer server, String id, String dimId, BlockPos a, BlockPos b) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        if (!"kestrel".equals(c.workerType) && !"minecraft:overworld".equals(dimId)) {
            return "ERR overworld_only";
        }
        ServerLevel lvl = resolveLevel(server, dimId);
        if (lvl != null && BuilderJobManager.isBuildOwnershipEnabled() && manager != null) {
            String other = manager.getBuilderManager().findOtherOwnerInBox(lvl, a, b, c.ownerLower);
            if (other != null) {
                return "ERR claimed_by:" + other;
            }
        }
        c.dimId = dimId;
        c.zoneMin = new BlockPos(Math.min(a.getX(), b.getX()), Math.min(a.getY(), b.getY()), Math.min(a.getZ(), b.getZ()));
        c.zoneMax = new BlockPos(Math.max(a.getX(), b.getX()), Math.max(a.getY(), b.getY()), Math.max(a.getZ(), b.getZ()));
        c.dirty = true;
        this.dirty = true;
        return "ZONE_SET id=" + id;
    }

    public synchronized String setPayChest(MinecraftServer server, String id, String dimId, BlockPos pos) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        ServerLevel lvl = resolveLevel(server, dimId);
        if (lvl != null && lvl.isLoaded(pos)) {
            BlockEntity be = lvl.getBlockEntity(pos);
            if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) {
                return "ERR loot_table_chest";
            }
            if (!(be instanceof Container)) {
                return "ERR not_container";
            }
            if (BuilderJobManager.isBuildOwnershipEnabled() && manager != null) {
                String other = manager.getBuilderManager().findOtherOwnerAt(lvl, pos, c.ownerLower);
                if (other != null) {
                    return "ERR claimed_by:" + other;
                }
            }
        }
        c.dimId = dimId;
        c.payChestPos = pos.immutable();
        c.dirty = true;
        this.dirty = true;
        return "PAYCHEST_SET id=" + id + " pos=" + pos.getX() + "," + pos.getY() + "," + pos.getZ();
    }

    /** Places a free chest + name sign (capped at 3 kits/player/UTC day per H0.3). */
    public synchronized String placePayChestKit(MinecraftServer server, String id, BlockPos pos) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        String today = LocalDate.now(ZoneOffset.UTC).toString();
        if (!today.equals(kitDayUtc)) {
            kitDayUtc = today;
            payChestKitsToday.clear();
        }
        int used = payChestKitsToday.getOrDefault(c.ownerLower, 0);
        if (!H0WorkerPolicy.canIssuePayChestKit(used)) {
            return "ERR kit_limit_3_per_day";
        }
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl == null || !lvl.isLoaded(pos)) {
            return "ERR unloaded";
        }
        if (BuilderJobManager.isBuildOwnershipEnabled() && manager != null) {
            String other = manager.getBuilderManager().findOtherOwnerAt(lvl, pos, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        if (BuilderJobManager.isProtectedBlock(lvl.getBlockState(pos))) {
            return "ERR protected_block";
        }
        lvl.setBlockAndUpdate(pos, Blocks.CHEST.defaultBlockState());
        BlockPos signPos = pos.above();
        if (lvl.getBlockState(signPos).isAir()) {
            lvl.setBlockAndUpdate(signPos, Blocks.OAK_SIGN.defaultBlockState());
            BlockEntity sbe = lvl.getBlockEntity(signPos);
            if (sbe instanceof SignBlockEntity sign) {
                List<Component> lines = List.of(
                        Component.literal(c.workerId.toUpperCase(Locale.ROOT)),
                        Component.literal("Pay Chest"),
                        Component.literal(c.ownerName),
                        Component.empty()
                );
                sign.setText(new net.minecraft.world.level.block.entity.SignText(
                        lines, lines, net.minecraft.world.item.DyeColor.BLACK, false
                ), SignTextSlot.FRONT);
                sign.setChanged();
            }
        }
        payChestKitsToday.put(c.ownerLower, used + 1);
        c.payChestPos = pos.immutable();
        c.kitChestPlaced = true;
        c.dirty = true;
        this.dirty = true;
        SaveGuard.markBlock(lvl, pos);
        SaveGuard.markBlock(lvl, signPos);
        return "KIT_PLACED id=" + id + " used=" + (used + 1);
    }

    /**
     * Single-tick atomic Emerald wage deduction reading the live pay chest directly (H0.3).
     * Never deducts when paused or unpaid; marks the chest chunk with SaveGuard before returning.
     */
    public synchronized boolean deductOneEmeraldUnit(MinecraftServer server, String id, double estUnitsPerMin) {
        WorkerContract c = contracts.get(id);
        if (c == null || c.paused) {
            return false;
        }
        if (c.creditBalance > 0) {
            c.creditBalance -= 1;
            c.wagesPaid += 1;
            c.unpaidSinceMs = 0L;
            c.dirty = true;
            this.dirty = true;
            checkLowBalance(c, 0, estUnitsPerMin);
            return true;
        }
        if (server == null || c.payChestPos == null) {
            markUnpaid(c);
            return false;
        }
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl == null || !lvl.isLoaded(c.payChestPos)) {
            return false;
        }
        BlockEntity be = lvl.getBlockEntity(c.payChestPos);
        if (!(be instanceof Container cont)) {
            markUnpaid(c);
            return false;
        }
        if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) {
            markUnpaid(c);
            return false;
        }
        int looseSlot = -1;
        int blockSlot = -1;
        int looseCount = 0;
        int blockCount = 0;
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack st = cont.getItem(i);
            if (st.is(Items.EMERALD)) {
                looseCount += st.getCount();
                if (looseSlot < 0) looseSlot = i;
            } else if (st.is(Items.EMERALD_BLOCK)) {
                blockCount += st.getCount();
                if (blockSlot < 0) blockSlot = i;
            }
        }
        H0WorkerPolicy.ChestInv snap = new H0WorkerPolicy.ChestInv(looseCount, blockCount);
        H0WorkerPolicy.PayState pay = new H0WorkerPolicy.PayState(c.creditBalance, c.wagesPaid, c.lowBalanceWarned ? 1 : 0);
        int prevLoose = looseCount;
        int prevBlock = blockCount;
        if (!H0WorkerPolicy.deductOneEmerald(snap, pay)) {
            markUnpaid(c);
            return false;
        }
        // Apply exact removed item (1 Emerald OR 1 Emerald Block) in the SAME server tick!
        if (snap.looseEmeralds < prevLoose && looseSlot >= 0) {
            ItemStack st = cont.getItem(looseSlot);
            st.shrink(1);
            if (st.isEmpty()) cont.setItem(looseSlot, ItemStack.EMPTY);
        } else if (snap.emeraldBlocks < prevBlock && blockSlot >= 0) {
            ItemStack st = cont.getItem(blockSlot);
            st.shrink(1);
            if (st.isEmpty()) cont.setItem(blockSlot, ItemStack.EMPTY);
        }
        cont.setChanged();
        c.creditBalance = pay.creditBalance;
        c.wagesPaid = pay.wagesPaid;
        c.unpaidSinceMs = 0L;
        if (!H0WorkerPolicy.shouldWarnLowBalance(c.creditBalance + snap.totalEmeralds(), estUnitsPerMin, false)) {
            c.lowBalanceWarned = false;
        }
        c.dirty = true;
        this.dirty = true;
        SaveGuard.markBlock(lvl, c.payChestPos);
        checkLowBalance(c, snap.totalEmeralds(), estUnitsPerMin);
        return true;
    }

    public synchronized String chargeFlatFee(MinecraftServer server, String id, int fee) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        if (c.paused) return "ERR paused";
        if (fee <= 0) return "PAID fee=0 credit=" + c.creditBalance;
        if (c.creditBalance >= fee) {
            c.creditBalance -= fee;
            c.wagesPaid += fee;
            c.unpaidSinceMs = 0L;
            c.dirty = true;
            this.dirty = true;
            return "PAID fee=" + fee + " credit=" + c.creditBalance;
        }
        if (server == null || c.payChestPos == null) return "ERR no_paychest";
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl == null || !lvl.isLoaded(c.payChestPos)) return "ERR unloaded";
        BlockEntity be = lvl.getBlockEntity(c.payChestPos);
        if (!(be instanceof Container cont)
                || (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null)) {
            return "ERR no_paychest";
        }
        int looseCount = 0;
        int blockCount = 0;
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack st = cont.getItem(i);
            if (st.is(Items.EMERALD)) looseCount += st.getCount();
            else if (st.is(Items.EMERALD_BLOCK)) blockCount += st.getCount();
        }
        int prevLoose = looseCount;
        int prevBlocks = blockCount;
        H0WorkerPolicy.ChestInv snap = new H0WorkerPolicy.ChestInv(looseCount, blockCount);
        H0WorkerPolicy.PayState pay = new H0WorkerPolicy.PayState(c.creditBalance, c.wagesPaid, c.lowBalanceWarned ? 1 : 0);
        if (!H6BramPolicy.deductFlatFeeFromChest(snap, pay, fee)) {
            return "ERR insufficient_funds need=" + fee + " have=" + (c.creditBalance + prevLoose + prevBlocks * 9);
        }
        int takeLoose = prevLoose - snap.looseEmeralds;
        int takeBlocks = prevBlocks - snap.emeraldBlocks;
        for (int i = 0; i < cont.getContainerSize() && (takeLoose > 0 || takeBlocks > 0); i++) {
            ItemStack st = cont.getItem(i);
            if (takeLoose > 0 && st.is(Items.EMERALD)) {
                int take = Math.min(st.getCount(), takeLoose);
                st.shrink(take);
                takeLoose -= take;
                if (st.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
            } else if (takeBlocks > 0 && st.is(Items.EMERALD_BLOCK)) {
                int take = Math.min(st.getCount(), takeBlocks);
                st.shrink(take);
                takeBlocks -= take;
                if (st.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
            }
        }
        cont.setChanged();
        c.creditBalance = pay.creditBalance;
        c.wagesPaid = pay.wagesPaid;
        c.unpaidSinceMs = 0L;
        c.dirty = true;
        this.dirty = true;
        SaveGuard.markBlock(lvl, c.payChestPos);
        return "PAID fee=" + fee + " credit=" + c.creditBalance;
    }

    public synchronized String refundFlatFee(String id, int fee) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        if (fee <= 0) return "REFUNDED fee=0 credit=" + c.creditBalance;
        H0WorkerPolicy.PayState pay = new H0WorkerPolicy.PayState(c.creditBalance, c.wagesPaid, c.lowBalanceWarned ? 1 : 0);
        H6BramPolicy.refundFlatFee(pay, fee);
        c.creditBalance = pay.creditBalance;
        c.wagesPaid = pay.wagesPaid;
        c.dirty = true;
        this.dirty = true;
        return "REFUNDED fee=" + fee + " credit=" + c.creditBalance;
    }

    private void checkLowBalance(WorkerContract c, int chestEmeralds, double estUnitsPerMin) {
        int remaining = c.creditBalance + chestEmeralds;
        if (H0WorkerPolicy.shouldWarnLowBalance(remaining, estUnitsPerMin, c.lowBalanceWarned)) {
            c.lowBalanceWarned = true;
            HumanAiManager.LOGGER.info(
                    "[MC1-HUMAN-AI] WORKER_LOW_PAY {} {} remaining={}", c.workerId, c.ownerName, remaining
            );
        }
    }

    private void markUnpaid(WorkerContract c) {
        long now = System.currentTimeMillis();
        if (c.unpaidSinceMs == 0L) {
            c.unpaidSinceMs = now;
            c.dirty = true;
            this.dirty = true;
        }
    }

    public synchronized String statusLine(String id) {
        if (id == null || id.isBlank() || "all".equalsIgnoreCase(id)) {
            return String.format(
                    Locale.ROOT,
                    "WORKERS mode=%s count=%d rotateMin=%d maxPerType=%d maxOnline=%d extraPct=%d extraMaxMspt=%.1f",
                    workerMode, contracts.size(), rotateMinutes, maxPerType, maxOnline, extraPricePercent, extraMaxMspt
            );
        }
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        return String.format(
                Locale.ROOT,
                "WORKER id=%s type=%s worker=%s owner=%s extra=%s mult=%.2f credit=%d wages=%d escrow=%d paused=%s",
                c.id, c.workerType, c.workerId, c.ownerName, c.isExtra, c.priceMultiplier,
                c.creditBalance, c.wagesPaid, c.escrow.auditTotalCount(), c.paused
        );
    }

    public synchronized String queueStatus(String workerType, String ownerName) {
        String typeKey = workerType.toLowerCase(Locale.ROOT);
        List<H0WorkerPolicy.RotateSlot> slots = buildSlots(typeKey);
        H0WorkerPolicy.RotateScheduler sched = schedulers.computeIfAbsent(
                typeKey, k -> new H0WorkerPolicy.RotateScheduler(rotateMinutes * 60_000L)
        );
        long now = System.currentTimeMillis();
        sched.pickActive(slots, now);
        int pos = sched.queuePosition(slots, ownerName);
        int eta = sched.etaMinutes(slots, ownerName, now);
        return String.format(Locale.ROOT, "QUEUE type=%s owner=%s pos=%d etaMin=%d", typeKey, ownerName, pos, eta);
    }

    public synchronized int escrowAudit(String id) {
        WorkerContract c = contracts.get(id);
        return c == null ? 0 : c.escrow.auditTotalCount();
    }

    private List<H0WorkerPolicy.RotateSlot> buildSlots(String typeKey) {
        List<H0WorkerPolicy.RotateSlot> slots = new ArrayList<>();
        for (WorkerContract c : contracts.values()) {
            if (!c.workerType.equals(typeKey)) continue;
            boolean hasFunds = (c.creditBalance > 0 || c.unpaidSinceMs == 0L);
            slots.add(new H0WorkerPolicy.RotateSlot(c.ownerLower, hasFunds, c.hasWork && !c.paused));
        }
        return slots;
    }

    public boolean isQuietDistance(ServerPlayer bot) {
        if (bot == null) return true;
        double maxSq = H0WorkerPolicy.QUIET_DISTANCE_BLOCKS * H0WorkerPolicy.QUIET_DISTANCE_BLOCKS;
        for (ServerPlayer sp : bot.level().players()) {
            if (sp == bot || (manager != null && manager.isFakeOrManagedPlayer(sp)) || sp.isSpectator()) {
                continue;
            }
            if (sp.distanceToSqr(bot) <= maxSq) {
                return false;
            }
        }
        return true;
    }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null) return;
        if (!loaded) {
            loadContracts(server);
            loaded = true;
        }
        // Apply worker invulnerability, T3 phantom-stat reset, and T4 reduced view distance (2)
        if (serverTick % 20L == 0L) {
            for (String wName : new ArrayList<>(PROTECTED_WORKER_NAMES)) {
                ServerPlayer bot = (manager != null) ? manager.findOnlinePlayer(server, wName) : null;
                if (bot == null) {
                    VIEW_DISTANCE_APPLIED.remove(wName);
                    continue;
                }
                if (!(bot instanceof EntityPlayerMPFake)) {
                    // A real player uses this name: drop the worker identity so they stay mortal and visible.
                    HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Worker name {} belongs to a real player, not protecting it", wName);
                    unregisterWorkerIdentity(wName);
                    continue;
                }
                if (!bot.isPermanentlyInvulnerable()) {
                    bot.setPermanentlyInvulnerable(true);
                }
                if (!bot.getAbilities().invulnerable) {
                    bot.getAbilities().invulnerable = true;
                    bot.onUpdateAbilities();
                }
                if (VIEW_DISTANCE_APPLIED.add(wName)) {
                    // H0.1 T4: drop worker fake-player tracked chunk radius to minimum 2
                    bot.updateOptions(new ClientInformation(
                            "en_us", 2, ChatVisiblity.HIDDEN, false, 0,
                            HumanoidArm.RIGHT, false, false, ParticleStatus.MINIMAL
                    ));
                }
                if (serverTick % 200L == 0L) {
                    // H0.1 T3: prevent lone fake players from triggering Phantom spawns
                    bot.getStats().setValue(bot, Stats.CUSTOM.get(Stats.TIME_SINCE_REST), 0);
                }
            }
            for (String name : new ArrayList<>(RELEASED_WORKER_NAMES)) {
                ServerPlayer released = (manager != null) ? manager.findOnlinePlayer(server, name) : null;
                if (released != null) {
                    restoreNormalState(released);
                    RELEASED_WORKER_NAMES.remove(name);
                }
            }
        }

        // 60s background check: auto-expire 7d unpaid contracts, MSPT brake, wake scan, idle logout
        if (serverTick % H0WorkerPolicy.WAKE_SCAN_TICKS == 0L && !contracts.isEmpty()) {
            long now = System.currentTimeMillis();
            double avgMspt = server.getAverageTickTimeNanos() / 1_000_000.0;
            if (avgMspt > H0WorkerPolicy.MSPT_BRAKE_HIGH) {
                if (msptHighSinceMs == 0L) msptHighSinceMs = now;
            } else {
                msptHighSinceMs = 0L;
            }
            long highDur = (msptHighSinceMs > 0L) ? (now - msptHighSinceMs) : 0L;
            H0WorkerPolicy.BrakeAction action = H0WorkerPolicy.updateMsptBrake(avgMspt, highDur, brakePaused);
            if (action == H0WorkerPolicy.BrakeAction.PAUSE_EXTRA_THEN_FARTHEST) {
                brakePaused = true;
                pauseWorkerForLoadBrake();
            } else if (action == H0WorkerPolicy.BrakeAction.RESUME) {
                brakePaused = false;
                resumeBrakePausedWorkers();
            }

            List<String> expired = new ArrayList<>();
            for (WorkerContract c : contracts.values()) {
                if (!"odette".equals(c.workerType) && H0WorkerPolicy.isUnpaidExpired(c.unpaidSinceMs, now)) {
                    expired.add(c.id);
                    continue;
                }
                if (c.paused || !c.hasWork) continue;
                ServerPlayer onlineBot = (manager != null) ? manager.findOnlinePlayer(server, c.workerId) : null;
                if (!"odette".equals(c.workerType) && onlineBot == null && (now - c.lastWakeMs) >= H0WorkerPolicy.WAKE_MIN_GAP_MS) {
                    boolean canWake = !"bram".equals(c.workerType)
                            || (manager != null && manager.getBuilderManager().hasActiveJobForOwner(c.ownerLower));
                    if (canWake) {
                        c.lastWakeMs = now;
                        HumanAiManager.LOGGER.info(
                                "[MC1-HUMAN-AI] WORKER_WAKE {} {} {}", c.workerId, c.ownerName, c.workerType
                        );
                    }
                }
                // Check traitor tag on online owner -> pause without losing balance
                ServerPlayer ownerOnline = (manager != null) ? manager.findOnlinePlayer(server, c.ownerName) : null;
                if (ownerOnline != null && ownerOnline.entityTags().contains("mc1_traitor")) {
                    c.paused = true;
                    c.pauseReason = "traitor";
                    c.dirty = true;
                    this.dirty = true;
                }
            }
            for (String eid : expired) {
                stopContract(server, eid);
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_EXPIRED {}", eid);
            }
        }
    }

    private void pauseWorkerForLoadBrake() {
        for (WorkerContract c : contracts.values()) {
            if (c.isExtra && !c.paused) {
                c.paused = true;
                c.pauseReason = "mspt_brake";
                c.dirty = true;
                this.dirty = true;
                return;
            }
        }
        for (WorkerContract c : contracts.values()) {
            if (!c.paused) {
                c.paused = true;
                c.pauseReason = "mspt_brake";
                c.dirty = true;
                this.dirty = true;
                return;
            }
        }
    }

    private void resumeBrakePausedWorkers() {
        for (WorkerContract c : contracts.values()) {
            if (c.paused && "mspt_brake".equals(c.pauseReason)) {
                c.paused = false;
                c.pauseReason = "";
                c.dirty = true;
                this.dirty = true;
            }
        }
    }

    /** Unified SaveGuard persistence hook called BEFORE SaveGuard.releaseLevels(). */
    public synchronized boolean persistAfterSave(
            MinecraftServer server,
            SaveGuard.SaveOutcome outcome,
            boolean flush,
            boolean force
    ) {
        if (!dirty || server == null) {
            return true;
        }
        if (outcome != null && outcome.hasSkippedGuardedLevel()) {
            return false;
        }
        boolean ok = saveContracts(server);
        if (ok) {
            dirty = false;
            for (WorkerContract c : contracts.values()) {
                c.dirty = false;
            }
        }
        return ok;
    }

    public void onServerStopping(MinecraftServer server) {
        if (server != null && dirty) {
            saveContracts(server);
        }
        VIEW_DISTANCE_APPLIED.clear();
    }

    private Path getLedgerPath(MinecraftServer server) {
        return server.getWorldPath(LevelResource.ROOT).resolve(LEDGER_FILENAME);
    }

    private synchronized boolean saveContracts(MinecraftServer server) {
        try {
            Path target = getLedgerPath(server);
            Path tmp = target.resolveSibling(LEDGER_FILENAME + ".tmp");
            CompoundTag root = new CompoundTag();
            root.putInt("version", 1);
            root.putString("kitDayUtc", kitDayUtc);
            ListTag list = new ListTag();
            for (WorkerContract c : contracts.values()) {
                CompoundTag tag = new CompoundTag();
                tag.putString("id", c.id);
                tag.putString("workerType", c.workerType);
                tag.putString("workerId", c.workerId);
                tag.putString("ownerName", c.ownerName);
                tag.putBoolean("isExtra", c.isExtra);
                tag.putString("dimId", c.dimId);
                if (c.zoneMin != null && c.zoneMax != null) {
                    tag.putIntArray("zoneMin", new int[]{c.zoneMin.getX(), c.zoneMin.getY(), c.zoneMin.getZ()});
                    tag.putIntArray("zoneMax", new int[]{c.zoneMax.getX(), c.zoneMax.getY(), c.zoneMax.getZ()});
                }
                if (c.payChestPos != null) {
                    tag.putIntArray("payChestPos", new int[]{c.payChestPos.getX(), c.payChestPos.getY(), c.payChestPos.getZ()});
                }
                tag.putBoolean("kitChestPlaced", c.kitChestPlaced);
                tag.putInt("creditBalance", c.creditBalance);
                tag.putInt("wagesPaid", c.wagesPaid);
                tag.putBoolean("lowBalanceWarned", c.lowBalanceWarned);
                tag.putLong("unpaidSinceMs", c.unpaidSinceMs);
                tag.putBoolean("paused", c.paused);
                tag.putString("pauseReason", c.pauseReason);
                tag.putDouble("priceMultiplier", c.priceMultiplier);
                tag.putBoolean("hasWork", c.hasWork);
                tag.putLong("lastWakeMs", c.lastWakeMs);
                tag.putInt("paidUnitsRemaining", c.paidUnitsRemaining);
                tag.putInt("totalUnitsDone", c.totalUnitsDone);
                tag.putBoolean("dropChestKitPlaced", c.dropChestKitPlaced);
                ListTag fieldsTag = new ListTag();
                for (H2TomasPolicy.FieldBox fb : c.farmFields) {
                    CompoundTag ft = new CompoundTag();
                    ft.putIntArray("min", new int[]{fb.minX(), fb.minY(), fb.minZ()});
                    ft.putIntArray("max", new int[]{fb.maxX(), fb.maxY(), fb.maxZ()});
                    fieldsTag.add(ft);
                }
                tag.put("farmFields", fieldsTag);
                if (c.penMin != null && c.penMax != null) {
                    tag.putIntArray("penMin", new int[]{c.penMin.getX(), c.penMin.getY(), c.penMin.getZ()});
                    tag.putIntArray("penMax", new int[]{c.penMax.getX(), c.penMax.getY(), c.penMax.getZ()});
                }
                if (c.produceChestPos != null) {
                    tag.putIntArray("produceChestPos", new int[]{c.produceChestPos.getX(), c.produceChestPos.getY(), c.produceChestPos.getZ()});
                }
                if (c.supplyChestPos != null) {
                    tag.putIntArray("supplyChestPos", new int[]{c.supplyChestPos.getX(), c.supplyChestPos.getY(), c.supplyChestPos.getZ()});
                }
                tag.putBoolean("produceKitPlaced", c.produceKitPlaced);
                tag.putBoolean("supplyKitPlaced", c.supplyKitPlaced);
                tag.putBoolean("useBoneMeal", c.useBoneMeal);
                tag.putBoolean("feedingAllowed", c.feedingAllowed);
                tag.putInt("penSpeciesCap", c.penSpeciesCap);
                tag.putInt("feedUnitsRemaining", c.feedUnitsRemaining);
                tag.putInt("cropsHarvestedTotal", c.cropsHarvestedTotal);
                tag.putInt("animalsFedTotal", c.animalsFedTotal);
                long[] fcArr = new long[c.forcedChunkKeys.size()];
                int fi = 0;
                for (Long k : c.forcedChunkKeys) fcArr[fi++] = k;
                tag.putLongArray("forcedChunkKeys", fcArr);
                ListTag dropsTag = new ListTag();
                for (BlockPos dp : c.dropChests) {
                    CompoundTag dpos = new CompoundTag();
                    dpos.putInt("x", dp.getX());
                    dpos.putInt("y", dp.getY());
                    dpos.putInt("z", dp.getZ());
                    dropsTag.add(dpos);
                }
                tag.put("dropChests", dropsTag);
                tag.putString("ownerUuid", c.ownerUuid == null ? "" : c.ownerUuid);
                tag.putInt("odetteMaxPricePct", c.odetteMaxPricePct);
                tag.putLong("odetteLastSaleMs", c.odetteLastSaleMs);
                ListTag oStocks = new ListTag();
                for (BlockPos sp : c.odetteStockChests) {
                    CompoundTag spos = new CompoundTag();
                    spos.putInt("x", sp.getX());
                    spos.putInt("y", sp.getY());
                    spos.putInt("z", sp.getZ());
                    oStocks.add(spos);
                }
                tag.put("odetteStockChests", oStocks);
                ListTag oAllow = new ListTag();
                for (Map.Entry<String, Integer> ae : c.odetteAllowlist.entrySet()) {
                    CompoundTag at = new CompoundTag();
                    at.putString("item", ae.getKey());
                    at.putInt("reserve", ae.getValue());
                    oAllow.add(at);
                }
                tag.put("odetteAllowlist", oAllow);
                if (c.dorinStartPos != null) {
                    tag.putIntArray("dorinStartPos", new int[]{c.dorinStartPos.getX(), c.dorinStartPos.getY(), c.dorinStartPos.getZ()});
                }
                if (c.dorinOutputChest != null) {
                    tag.putIntArray("dorinOutputChest", new int[]{c.dorinOutputChest.getX(), c.dorinOutputChest.getY(), c.dorinOutputChest.getZ()});
                }
                ListTag dSegs = new ListTag();
                for (H3DorinPolicy.TunnelSegment seg : c.dorinSegments) {
                    CompoundTag st = new CompoundTag();
                    st.putString("type", seg.type().name());
                    st.putString("dir", seg.dir().name());
                    st.putInt("len", seg.length());
                    st.putString("prof", seg.profile().name());
                    dSegs.add(st);
                }
                tag.put("dorinSegments", dSegs);
                tag.putInt("dorinStepIdx", c.dorinStepIdx);
                tag.putBoolean("dorinMineOres", c.dorinMineOres);
                tag.putBoolean("dorinDiscardCobble", c.dorinDiscardCobble);
                tag.putBoolean("dorinBellApproved", c.dorinBellApproved);
                tag.putInt("dorinBlocksMinedTotal", c.dorinBlocksMinedTotal);
                tag.putInt("dorinBlocksBuiltTotal", c.dorinBlocksBuiltTotal);
                tag.putInt("dorinOresCommonTotal", c.dorinOresCommonTotal);
                tag.putInt("dorinOresMidTotal", c.dorinOresMidTotal);
                tag.putInt("dorinOresRareTotal", c.dorinOresRareTotal);
                tag.putInt("dorinCommonCredits", c.dorinCommonCredits);
                tag.putInt("dorinMidCredits", c.dorinMidCredits);
                tag.putInt("dorinRareCredits", c.dorinRareCredits);
                tag.putInt("dorinOreWagesPaid", c.dorinOreWagesPaid);
                tag.putInt("dorinPickaxeReturns", c.dorinPickaxeReturns);
                tag.putBoolean("dorinTorchWarned", c.dorinTorchWarned);
                tag.putInt("dorinSealsPlaced", c.dorinSealsPlaced);
                ListTag dSelf = new ListTag();
                for (BlockPos sp : c.dorinSelfPlaced) {
                    CompoundTag spt = new CompoundTag();
                    spt.putInt("x", sp.getX());
                    spt.putInt("y", sp.getY());
                    spt.putInt("z", sp.getZ());
                    dSelf.add(spt);
                }
                tag.put("dorinSelfPlaced", dSelf);
                if (!c.dorinActivePick.isEmpty()) {
                    ItemEscrow pickWrap = new ItemEscrow();
                    pickWrap.add(c.dorinActivePick);
                    tag.put("dorinActivePick", pickWrap.save(server.registryAccess()));
                }
                tag.put("escrow", c.escrow.save(server.registryAccess()));
                list.add(tag);
            }
            root.put("contracts", list);
            NbtIo.writeCompressed(root, tmp);
            try {
                Files.move(tmp, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            } catch (AtomicMoveNotSupportedException ignored) {
                Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING);
            }
            return true;
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed saving worker contracts: {}", ex.toString());
            return false;
        }
    }

    private synchronized void loadContracts(MinecraftServer server) {
        try {
            Path target = getLedgerPath(server);
            if (!Files.exists(target)) {
                return;
            }
            CompoundTag root = NbtIo.readCompressed(target, NbtAccounter.unlimitedHeap());
            kitDayUtc = root.getString("kitDayUtc").orElse(kitDayUtc);
            ListTag list = root.getList("contracts").orElse(new ListTag());
            contracts.clear();
            for (int i = 0; i < list.size(); i++) {
                CompoundTag tag = list.getCompound(i).orElse(null);
                if (tag == null) continue;
                String id = tag.getString("id").orElse("");
                String wType = tag.getString("workerType").orElse("");
                String wId = tag.getString("workerId").orElse("");
                String owner = tag.getString("ownerName").orElse("");
                if (id.isEmpty() || wType.isEmpty() || owner.isEmpty()) continue;
                WorkerContract c = new WorkerContract(id, wType, wId, owner);
                c.isExtra = tag.getBoolean("isExtra").orElse(false);
                c.dimId = tag.getString("dimId").orElse("minecraft:overworld");
                int[] zmin = tag.getIntArray("zoneMin").orElse(new int[0]);
                int[] zmax = tag.getIntArray("zoneMax").orElse(new int[0]);
                if (zmin.length == 3 && zmax.length == 3) {
                    c.zoneMin = new BlockPos(zmin[0], zmin[1], zmin[2]);
                    c.zoneMax = new BlockPos(zmax[0], zmax[1], zmax[2]);
                }
                int[] cp = tag.getIntArray("payChestPos").orElse(new int[0]);
                if (cp.length == 3) {
                    c.payChestPos = new BlockPos(cp[0], cp[1], cp[2]);
                }
                c.kitChestPlaced = tag.getBoolean("kitChestPlaced").orElse(false);
                c.creditBalance = tag.getInt("creditBalance").orElse(0);
                c.wagesPaid = tag.getInt("wagesPaid").orElse(0);
                c.lowBalanceWarned = tag.getBoolean("lowBalanceWarned").orElse(false);
                c.unpaidSinceMs = tag.getLong("unpaidSinceMs").orElse(0L);
                c.paused = tag.getBoolean("paused").orElse(false);
                c.pauseReason = tag.getString("pauseReason").orElse("");
                c.priceMultiplier = Math.max(1.0, tag.getDouble("priceMultiplier").orElse(1.0));
                c.hasWork = tag.getBoolean("hasWork").orElse(true);
                c.lastWakeMs = tag.getLong("lastWakeMs").orElse(0L);
                c.paidUnitsRemaining = tag.getInt("paidUnitsRemaining").orElse(0);
                c.totalUnitsDone = tag.getInt("totalUnitsDone").orElse(0);
                c.dropChestKitPlaced = tag.getBoolean("dropChestKitPlaced").orElse(false);
                c.farmFields.clear();
                ListTag fieldsTag = tag.getList("farmFields").orElse(new ListTag());
                for (int fi = 0; fi < fieldsTag.size(); fi++) {
                    CompoundTag ft = fieldsTag.getCompound(fi).orElse(null);
                    if (ft == null) continue;
                    int[] fmin = ft.getIntArray("min").orElse(new int[0]);
                    int[] fmax = ft.getIntArray("max").orElse(new int[0]);
                    if (fmin.length == 3 && fmax.length == 3) {
                        c.farmFields.add(new H2TomasPolicy.FieldBox(fmin[0], fmin[1], fmin[2], fmax[0], fmax[1], fmax[2]));
                    }
                }
                int[] pnMin = tag.getIntArray("penMin").orElse(new int[0]);
                int[] pnMax = tag.getIntArray("penMax").orElse(new int[0]);
                if (pnMin.length == 3 && pnMax.length == 3) {
                    c.penMin = new BlockPos(pnMin[0], pnMin[1], pnMin[2]);
                    c.penMax = new BlockPos(pnMax[0], pnMax[1], pnMax[2]);
                }
                int[] prp = tag.getIntArray("produceChestPos").orElse(new int[0]);
                if (prp.length == 3) c.produceChestPos = new BlockPos(prp[0], prp[1], prp[2]);
                int[] spp = tag.getIntArray("supplyChestPos").orElse(new int[0]);
                if (spp.length == 3) c.supplyChestPos = new BlockPos(spp[0], spp[1], spp[2]);
                c.produceKitPlaced = tag.getBoolean("produceKitPlaced").orElse(false);
                c.supplyKitPlaced = tag.getBoolean("supplyKitPlaced").orElse(false);
                c.useBoneMeal = tag.getBoolean("useBoneMeal").orElse(true);
                c.feedingAllowed = tag.getBoolean("feedingAllowed").orElse(false);
                c.penSpeciesCap = H2TomasPolicy.clampPenCap(tag.getInt("penSpeciesCap").orElse(H2TomasPolicy.MAX_PEN_SPECIES_CAP));
                c.feedUnitsRemaining = tag.getInt("feedUnitsRemaining").orElse(0);
                c.cropsHarvestedTotal = tag.getInt("cropsHarvestedTotal").orElse(0);
                c.animalsFedTotal = tag.getInt("animalsFedTotal").orElse(0);
                c.forcedChunkKeys.clear();
                for (long fk : tag.getLongArray("forcedChunkKeys").orElse(new long[0])) {
                    c.forcedChunkKeys.add(fk);
                }
                ListTag dropsTag = tag.getList("dropChests").orElse(new ListTag());
                c.dropChests.clear();
                for (int d = 0; d < dropsTag.size(); d++) {
                    CompoundTag dt = dropsTag.getCompound(d).orElse(null);
                    if (dt == null) continue;
                    c.dropChests.add(new BlockPos(
                            dt.getInt("x").orElse(0),
                            dt.getInt("y").orElse(0),
                            dt.getInt("z").orElse(0)
                    ));
                }
                c.ownerUuid = tag.getString("ownerUuid").orElse("");
                c.odetteMaxPricePct = Math.max(100, Math.min(500, tag.getInt("odetteMaxPricePct").orElse(HoOdettePolicy.DEFAULT_MAX_PRICE_PCT)));
                c.odetteLastSaleMs = tag.getLong("odetteLastSaleMs").orElse(0L);
                c.odetteStockChests.clear();
                ListTag oStocks = tag.getList("odetteStockChests").orElse(new ListTag());
                for (int si = 0; si < oStocks.size(); si++) {
                    CompoundTag st = oStocks.getCompound(si).orElse(null);
                    if (st == null) continue;
                    c.odetteStockChests.add(new BlockPos(
                            st.getInt("x").orElse(0), st.getInt("y").orElse(0), st.getInt("z").orElse(0)
                    ));
                }
                c.odetteAllowlist.clear();
                ListTag oAllow = tag.getList("odetteAllowlist").orElse(new ListTag());
                for (int ai = 0; ai < oAllow.size(); ai++) {
                    CompoundTag at = oAllow.getCompound(ai).orElse(null);
                    if (at == null) continue;
                    String it = at.getString("item").orElse("");
                    if (!it.isEmpty()) c.odetteAllowlist.put(it, Math.max(0, at.getInt("reserve").orElse(0)));
                }
                c.escrow.load(tag.getList("escrow").orElse(new ListTag()), server.registryAccess());
                int[] dsp = tag.getIntArray("dorinStartPos").orElse(new int[0]);
                if (dsp.length == 3) c.dorinStartPos = new BlockPos(dsp[0], dsp[1], dsp[2]);
                int[] dop = tag.getIntArray("dorinOutputChest").orElse(new int[0]);
                if (dop.length == 3) c.dorinOutputChest = new BlockPos(dop[0], dop[1], dop[2]);
                c.dorinSegments.clear();
                ListTag dSegs = tag.getList("dorinSegments").orElse(new ListTag());
                for (int si = 0; si < dSegs.size(); si++) {
                    CompoundTag st = dSegs.getCompound(si).orElse(null);
                    if (st == null) continue;
                    try {
                        c.dorinSegments.add(new H3DorinPolicy.TunnelSegment(
                                H3DorinPolicy.SegmentType.valueOf(st.getString("type").orElse("HORIZONTAL")),
                                H3DorinPolicy.Direction2D.valueOf(st.getString("dir").orElse("NORTH")),
                                st.getInt("len").orElse(1),
                                H3DorinPolicy.Profile.valueOf(st.getString("prof").orElse("P2X3"))
                        ));
                    } catch (IllegalArgumentException ignored) { }
                }
                c.dorinStepIdx = Math.max(0, tag.getInt("dorinStepIdx").orElse(0));
                c.dorinMineOres = tag.getBoolean("dorinMineOres").orElse(false);
                c.dorinDiscardCobble = tag.getBoolean("dorinDiscardCobble").orElse(false);
                c.dorinBellApproved = tag.getBoolean("dorinBellApproved").orElse(false);
                c.dorinBlocksMinedTotal = tag.getInt("dorinBlocksMinedTotal").orElse(0);
                c.dorinBlocksBuiltTotal = tag.getInt("dorinBlocksBuiltTotal").orElse(0);
                c.dorinOresCommonTotal = tag.getInt("dorinOresCommonTotal").orElse(0);
                c.dorinOresMidTotal = tag.getInt("dorinOresMidTotal").orElse(0);
                c.dorinOresRareTotal = tag.getInt("dorinOresRareTotal").orElse(0);
                c.dorinCommonCredits = tag.getInt("dorinCommonCredits").orElse(0);
                c.dorinMidCredits = tag.getInt("dorinMidCredits").orElse(0);
                c.dorinRareCredits = tag.getInt("dorinRareCredits").orElse(0);
                c.dorinOreWagesPaid = tag.getInt("dorinOreWagesPaid").orElse(0);
                c.dorinPickaxeReturns = tag.getInt("dorinPickaxeReturns").orElse(0);
                c.dorinTorchWarned = tag.getBoolean("dorinTorchWarned").orElse(false);
                c.dorinSealsPlaced = tag.getInt("dorinSealsPlaced").orElse(0);
                c.dorinSelfPlaced.clear();
                ListTag dSelf = tag.getList("dorinSelfPlaced").orElse(new ListTag());
                for (int si = 0; si < dSelf.size(); si++) {
                    CompoundTag spt = dSelf.getCompound(si).orElse(null);
                    if (spt == null) continue;
                    c.dorinSelfPlaced.add(new BlockPos(
                            spt.getInt("x").orElse(0), spt.getInt("y").orElse(0), spt.getInt("z").orElse(0)
                    ));
                }
                ItemEscrow pickWrap = new ItemEscrow();
                pickWrap.load(tag.getList("dorinActivePick").orElse(new ListTag()), server.registryAccess());
                List<ItemStack> loadedPicks = pickWrap.drainAll();
                c.dorinActivePick = loadedPicks.isEmpty() ? ItemStack.EMPTY : loadedPicks.get(0);
                contracts.put(id, c);
            }
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] Loaded {} persisted worker contracts.", contracts.size());
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading worker contracts: {}", ex.toString());
        }
    }

    private static List<ItemStack> depositIntoContainer(Container cont, Collection<ItemStack> items) {
        List<ItemStack> leftover = new ArrayList<>();
        for (ItemStack raw : items) {
            ItemStack rem = raw.copy();
            for (int i = 0; i < cont.getContainerSize() && !rem.isEmpty(); i++) {
                ItemStack ex = cont.getItem(i);
                if (!ex.isEmpty() && ItemStack.isSameItemSameComponents(ex, rem) && ex.getCount() < ex.getMaxStackSize()) {
                    int add = Math.min(ex.getMaxStackSize() - ex.getCount(), rem.getCount());
                    ex.grow(add);
                    rem.shrink(add);
                }
            }
            for (int i = 0; i < cont.getContainerSize() && !rem.isEmpty(); i++) {
                if (cont.getItem(i).isEmpty()) {
                    int put = Math.min(rem.getMaxStackSize(), rem.getCount());
                    cont.setItem(i, rem.copyWithCount(put));
                    rem.shrink(put);
                }
            }
            if (!rem.isEmpty()) {
                leftover.add(rem);
            }
        }
        cont.setChanged();
        return leftover;
    }

    private static ServerLevel resolveLevel(MinecraftServer server, String dimId) {
        if (server == null) return null;
        for (ServerLevel lvl : server.getAllLevels()) {
            if (lvl.dimension().identifier().toString().equals(dimId)) {
                return lvl;
            }
        }
        return server.overworld();
    }
}
