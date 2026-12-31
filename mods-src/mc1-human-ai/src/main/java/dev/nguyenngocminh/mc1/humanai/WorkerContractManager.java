package dev.nguyenngocminh.mc1.humanai;

import carpet.patches.EntityPlayerMPFake;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ClientInformation;
import net.minecraft.server.level.ParticleStatus;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Container;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.HumanoidArm;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.ai.attributes.AttributeInstance;
import net.minecraft.world.entity.ai.attributes.AttributeModifier;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.player.ChatVisiblity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.StandingSignBlock;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.entity.SignBlockEntity;
import net.minecraft.world.level.block.entity.SignTextSlot;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.ChestType;
import net.minecraft.world.level.storage.LevelResource;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.HitResult;

import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.BooleanSupplier;

/**
 * Java-authoritative contract store, pay-chest wage deduction, scheduler, and worker laws (H0.3 / H0.4).
 * Persisted atomically to `mc1-worker-contracts.nbt` at AFTER_SAVE alongside BuilderJobManager & SaveGuard.
 */
public final class WorkerContractManager {

    private static final String LEDGER_FILENAME = "mc1-worker-contracts.nbt";
    private static final Set<String> REGISTERED_WORKER_NAMES = ConcurrentHashMap.newKeySet();
    private static final Set<String> PROTECTED_WORKER_NAMES = ConcurrentHashMap.newKeySet();
    /** Bram and Kestrel do not work by pay-chest units; their own managers decide when they leave. */
    private static final Set<String> SELF_MANAGED_WORKERS = Set.of("bram", "rurik", "kestrel", "wren");
    /** Paid per unit of work, so a rate change must reach the owner before it applies (H0.6). */
    private static final Set<String> UNIT_PRICED_TYPES = Set.of("mira", "tomas", "dorin");
    private static final long SCAN_TICKS = 200L;
    private static final Set<String> NEEDS_ZONE = Set.of("mira", "odette");
    private static final String NO_ZONE = "no_zone";
    private static final Set<String> RELEASED_WORKER_NAMES = ConcurrentHashMap.newKeySet();
    /** worker id -> in-game bot name, both lower case, for bots whose name differs from their id. */
    private static final Map<String, String> BOT_NAMES = new ConcurrentHashMap<>();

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
        public int creditBalance = 0;
        public int wagesPaid = 0;
        public boolean lowBalanceWarned = false;
        public long unpaidSinceMs = 0L;
        public long hiredAtMs = 0L; // or when its owner last sent for the worker
        long chestAskedMs = 0L; // since when it is stopped for want of a chest; not saved
        public boolean paused = false;
        public String pauseReason = "";
        /** Ended for the owner, but items or Emeralds still have to be handed back. */
        public boolean closing = false;
        /** Rates agreed on before a price change the owner has not been told about yet. */
        public String heldPrices = "";
        public double priceMultiplier = 1.0;
        public boolean hasWork = true;
        public long lastWakeMs = 0L;
        public long lastActiveMs = 0L;
        public boolean dirty = false;
        public int paidUnitsRemaining = 0;
        public int totalUnitsDone = 0;
        public final List<BlockPos> dropChests = new ArrayList<>();
        /** By role: chests besides the first one, used when that is full, and Tomas's chests for "seeds". */
        public final Map<String, List<BlockPos>> moreChests = new ConcurrentHashMap<>();
        // H2 Tomas persisted fields
        public final List<H2TomasPolicy.FieldBox> farmFields = new ArrayList<>();
        public BlockPos penMin = null;
        public BlockPos penMax = null;
        public BlockPos produceChestPos = null;
        public BlockPos supplyChestPos = null;
        public boolean useBoneMeal = true;
        public boolean feedingAllowed = false;
        public int penSpeciesCap = H2TomasPolicy.MAX_PEN_SPECIES_CAP;
        public int feedUnitsRemaining = 0;
        public int cropsHarvestedTotal = 0;
        public int animalsFedTotal = 0;
        public final Set<Long> forcedChunkKeys = ConcurrentHashMap.newKeySet();
        // HO Odette persisted fields
        public final List<BlockPos> odetteStockChests = new ArrayList<>();
        /** Villagers she still has to bring somewhere else, paid for already. */
        final List<VillagerMoveManager.Move> villagerMoves = new ArrayList<>();
        public final Map<String, Integer> odetteAllowlist = new ConcurrentHashMap<>();
        public int odetteMaxPricePct = HoOdettePolicy.DEFAULT_MAX_PRICE_PCT;
        public long odetteLastSaleMs = 0L;
        public final HoOdettePolicy.SaleTally odetteSales = new HoOdettePolicy.SaleTally();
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
        // Dorin's caving trip with his employer, see DorinCaveManager. No ticks left: no trip.
        public int caveTicksLeft = 0;
        public int cavePaidMinutes = 0;
        public int caveFee = 0;
        public int caveTorches = 0;
        public String caveWith = "";         // whom he follows when it is not his employer
        public String caveDim = "";          // where they are together ...
        public BlockPos caveEntry = null;    // ... and where they came in
        public boolean caveOreOwed = false;  // ore of an ended trip that he still carries

        public WorkerContract(String id, String workerType, String workerId, String ownerName) {
            this.id = id;
            this.workerType = workerType.toLowerCase(Locale.ROOT);
            this.workerId = workerId.toLowerCase(Locale.ROOT);
            this.ownerName = ownerName;
            this.ownerLower = ownerName.toLowerCase(Locale.ROOT);
            this.lastActiveMs = System.currentTimeMillis();
        }

        private BlockPos firstChest(String role) {
            return switch (role) {
                case "pay" -> payChestPos;
                case "produce" -> produceChestPos;
                case "output" -> dorinOutputChest;
                case "supply" -> supplyChestPos;
                default -> null;
            };
        }

        /** All chests with this role in the order they are used. */
        public List<BlockPos> chests(String role) {
            List<BlockPos> out = new ArrayList<>(singletonOrEmpty(firstChest(role)));
            out.addAll(moreChests.getOrDefault(role, List.of()));
            return out;
        }

        /** Where Tomas puts the harvest: without a chest of its own into the pay chest, when that is within his reach. */
        public List<BlockPos> harvestChests() {
            List<BlockPos> own = chests("produce");
            return own.isEmpty() ? singletonOrEmpty(payChestInReach(this)) : own;
        }

        /** The next chest of this role moves up when the first one is given up. */
        private BlockPos nextChest(String role) {
            List<BlockPos> more = moreChests.get(role);
            return more == null || more.isEmpty() ? null : more.remove(0);
        }

        /** Every chest the contract works with, each once. */
        public Set<BlockPos> allChests() {
            Set<BlockPos> out = new LinkedHashSet<>(dropChests);
            out.addAll(odetteStockChests);
            for (String role : List.of("produce", "output", "seeds", "supply", "pay", FAR)) out.addAll(chests(role));
            return out;
        }
    }

    /** Roles that take more than one chest. Shared and stock chests are lists of their own. */
    private static final Set<String> SEVERAL = Set.of(
            "produce/tomas", "seeds/tomas", "supply/tomas", "output/dorin", "supply/dorin", "pay/odette");
    private static final int MAX_MORE_CHESTS = 15;
    /** In this order the chests of a contract are numbered. */
    private static final List<String> ROLES = List.of("pay", "drop", "stock", "produce", "seeds", "supply", "output", "far", ChestPanelPolicy.LABEL);
    /** Role of the chests Mira fills outside her zone. She walks there, so they may stand anywhere. */
    static final String FAR = "far";
    private static final int MAX_CHESTS_ON_FOOT = 32; // of each kind; every one keeps its chunk loaded while she is here
    final ChestGlow glow = new ChestGlow();

    /** Where a player's hired fighters draw their pay, and the last payment by its key: asked for twice, it is taken once. */
    private record FighterPay(String dimId, BlockPos pos, String lastKey, String lastReply) {
    }

    private final Map<String, FighterPay> fighterPay = new LinkedHashMap<>();

    /** A far pay chest whose chunk was loaded for one scan. */
    private record FarLook(String dimId, BlockPos pos) {
        long chunkKey() {
            return H2TomasPolicy.chunkKey(pos.getX() >> 4, pos.getZ() >> 4);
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
    private final List<WorkerContract> closingContracts = new ArrayList<>();
    private final Set<String> disabledTypes = ConcurrentHashMap.newKeySet();
    private final Map<String, Long> unneededSinceMs = new ConcurrentHashMap<>();
    private final Map<String, Long> payChestLookAtMs = new ConcurrentHashMap<>();
    /** Emeralds last seen in each pay chest: while it is not loaded nobody can change that. */
    private final Map<String, Integer> seenFunds = new ConcurrentHashMap<>();
    private final Map<String, FarLook> loadedForLook = new ConcurrentHashMap<>();
    private final Map<String, Long> lastErrorMs = new ConcurrentHashMap<>();
    /** "type:owner" -> Emeralds really paid, see BondPolicy; "fortune:owner" -> Dorin's way to his Fortune pickaxe. Kept when a contract ends. */
    private final Map<String, Integer> bonds = new ConcurrentHashMap<>();
    private static final Identifier BOND_PACE = Identifier.fromNamespaceAndPath("mc1", "bond_pace");
    /** contract -> until when its owner stands in line for Dorin without tunnel work, to go caving. */
    private final Map<String, Long> caveWaitUntilMs = new ConcurrentHashMap<>();
    private final Map<String, H0WorkerPolicy.RotateScheduler> schedulers = new ConcurrentHashMap<>();
    private final Map<String, Integer> payChestKitsToday = new ConcurrentHashMap<>();
    /** Chests this mod put down for an owner, whoever works with them now. */
    private final Set<BlockPos> kitChests = new HashSet<>();
    private static final Set<String> VIEW_DISTANCE_APPLIED = ConcurrentHashMap.newKeySet();
    private volatile String kitDayUtc = LocalDate.now(ZoneOffset.UTC).toString();
    private volatile boolean dirty = false;
    private volatile boolean loaded = false;
    private long msptHighSinceMs = 0L;
    /** Set when the ledger on disk could be neither read nor moved aside: it must not be overwritten. */
    private boolean ledgerLocked = false;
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

    /** Registers a bot under a name of its own; contracts, commands and events keep using the worker id. */
    public static void registerWorkerBot(String mcName, String workerId) {
        registerWorkerIdentity(mcName);
        BOT_NAMES.put(workerId.toLowerCase(Locale.ROOT), mcName.toLowerCase(Locale.ROOT));
    }

    /** The in-game name to look for when somebody asks for a worker id; every other name is returned as it is. */
    public static String botName(String name) {
        return name == null ? null : BOT_NAMES.getOrDefault(name.toLowerCase(Locale.ROOT), name);
    }

    public static String workerIdOf(String botName) {
        String key = botName.toLowerCase(Locale.ROOT);
        for (Map.Entry<String, String> e : BOT_NAMES.entrySet()) {
            if (e.getValue().equals(key)) return e.getKey();
        }
        return key;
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
        BOT_NAMES.values().remove(key);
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

    /** The player's own contract of this kind; among friends any other will do when he has none. */
    public synchronized WorkerContract contractFor(String workerType, String owner) {
        WorkerContract own = contracts.get(H0WorkerPolicy.contractId(workerType, owner));
        if (own != null || !PlayTogether.on()) return own;
        return contracts.values().stream().filter(c -> c.workerType.equals(workerType)).findFirst().orElse(null);
    }

    /** Contracts that may work now. Closing contracts and switched-off worker types are not listed. */
    public synchronized Collection<WorkerContract> allContracts() {
        List<WorkerContract> out = new ArrayList<>(contracts.values());
        out.removeIf(c -> disabledTypes.contains(c.workerType));
        return out;
    }

    /** Owner's feature flag for one worker type. Off: no work and no pay, everything held goes back, the bot leaves. */
    public synchronized String setTypeEnabled(MinecraftServer server, String workerType, boolean enabled) {
        String key = workerType.toLowerCase(Locale.ROOT);
        boolean changed = enabled ? disabledTypes.remove(key) : disabledTypes.add(key);
        if (changed) {
            this.dirty = true;
            if (enabled && "tomas".equals(key) && manager != null) {
                manager.getTomasManager().reconcileForcedChunks(server);
            }
        }
        return "WORKER_FLAG type=" + key + " enabled=" + enabled;
    }

    /** True when the shared worker serves this owner now, or when nobody has work and the contract may look for some. */
    public synchronized boolean isActiveTurnForOwner(String workerType, String ownerName) {
        WorkerContract own = contracts.get(H0WorkerPolicy.contractId(workerType, ownerName));
        if (own == null || disabledTypes.contains(own.workerType)) return false;
        WorkerContract trip = caveTripOfWorker(own);
        if (trip != null) return trip == own; // paid time: nobody takes him away
        String active = schedulerFor(own).pickActive(buildSlots(own), System.currentTimeMillis());
        if (active == null) {
            return !own.paused && !isUnpaid(own);
        }
        return active.equals(own.ownerLower);
    }

    private H0WorkerPolicy.RotateScheduler schedulerFor(WorkerContract c) {
        return schedulers.computeIfAbsent(
                c.workerId, k -> new H0WorkerPolicy.RotateScheduler(rotateMinutes * 60_000L)
        );
    }

    private static boolean isUnpaid(WorkerContract c) {
        return c.unpaidSinceMs != 0L && c.creditBalance <= 0;
    }

    /** Dorin has nothing to do before he knows where to dig. */
    private static boolean hasWork(WorkerContract c) {
        return c.hasWork && !("dorin".equals(c.workerType) && c.dorinSegments.isEmpty());
    }

    /** True while somebody hired this worker less than a game day ago; it then waits for its owner to get ready. */
    /** The owner sent for the worker: like a new hire it waits a game day for something to do. */
    public synchronized String calledByOwner(String id) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        c.hiredAtMs = System.currentTimeMillis();
        c.dirty = true;
        this.dirty = true;
        return "CALLED id=" + id;
    }

    public synchronized boolean isSettlingIn(String workerId) {
        long now = System.currentTimeMillis();
        return contracts.values().stream()
                .anyMatch(c -> c.workerId.equals(workerId)
                        && (H0WorkerPolicy.isSettlingIn(c.hiredAtMs, now) || H0WorkerPolicy.isSettlingIn(c.chestAskedMs, now)));
    }

    private boolean needsWorker(WorkerContract c) {
        if (c.caveTicksLeft > 0 || !c.villagerMoves.isEmpty()) return true;
        return H0WorkerPolicy.needsWorker(
                c.paused, isUnpaid(c), hasWork(c), isActiveTurnForOwner(c.workerType, c.ownerLower)
        );
    }

    // ------------------------------------------------------------------ Dorin's caving trips (DorinCaveManager)

    private WorkerContract caveTripOfWorker(WorkerContract own) {
        for (WorkerContract c : contracts.values()) {
            if (c.caveTicksLeft > 0 && c.workerId.equals(own.workerId)) return c;
        }
        return null;
    }

    /** True while the shared worker is on a trip or works for somebody else. */
    public synchronized boolean servesAnother(WorkerContract own) {
        WorkerContract trip = caveTripOfWorker(own);
        if (trip != null) return trip != own;
        String active = schedulerFor(own).pickActive(buildSlots(own), System.currentTimeMillis());
        return active != null && !active.equals(own.ownerLower);
    }

    /** The owner wants to go caving but the worker is busy: he stands in line like one with a tunnel to dig. */
    public void waitForCave(WorkerContract c, long ms) {
        if (ms > 0L) caveWaitUntilMs.put(c.id, System.currentTimeMillis() + ms);
        else caveWaitUntilMs.remove(c.id);
    }

    public boolean isWaitingForCave(WorkerContract c) {
        return System.currentTimeMillis() < caveWaitUntilMs.getOrDefault(c.id, 0L);
    }

    /** Minutes in the caves and Emeralds for the tunnel. Emeralds paid before anybody counted are the start. */
    public int fortunePoints(WorkerContract c) {
        return bonds.computeIfAbsent("fortune:" + c.ownerLower, k -> Math.max(0, c.wagesPaid));
    }

    public void raiseFortune(WorkerContract c) {
        bonds.put("fortune:" + c.ownerLower, fortunePoints(c) + 1);
        this.dirty = true;
    }

    // ------------------------------------------------------------------ how close worker and owner are (BondPolicy)

    public int bondLevel(String workerType, String owner) {
        return BondPolicy.level(bonds.getOrDefault(workerType + ":" + owner.toLowerCase(Locale.ROOT), 0));
    }

    public int bondLevel(WorkerContract c) {
        return bondLevel(c.workerType, c.ownerLower);
    }

    /** Emeralds that are the worker's for good; negative when some go back. */
    public void countPaid(WorkerContract c, int emeralds) {
        if (c == null || emeralds == 0 || !BondPolicy.WORKERS.contains(c.workerType)) return;
        String key = c.workerType + ":" + c.ownerLower;
        int before = bondLevel(c);
        bonds.put(key, BondPolicy.points(bonds.getOrDefault(key, 0), emeralds));
        this.dirty = true;
        if (bondLevel(c) > before) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_BOND {} {} {} {}", c.workerId, c.ownerName, c.workerType, bondLevel(c));
        }
    }

    /** A flat fee is Bram's when he is paid. Dorin's for the caves is his after the trip, see DorinCaveManager.settle. */
    private void countFee(WorkerContract c, int fee) {
        if (!"dorin".equals(c.workerType)) countPaid(c, fee);
    }

    public synchronized String bondLine(String workerType, String owner) {
        String type = workerType.toLowerCase(Locale.ROOT);
        if (!BondPolicy.WORKERS.contains(type)) return "ERR no_bond";
        WorkerContract c = contractFor(type, owner); // friends of his employer are served like him
        String employer = c == null ? owner : c.ownerLower;
        int level = bondLevel(type, employer);
        String more = "tomas".equals(type) ? " field=" + H2TomasPolicy.fieldSide(level) : "";
        return String.format(Locale.ROOT, "BOND type=%s owner=%s points=%d level=%d off=%d fast=%d next=%d mult=%d",
                type, owner, bonds.getOrDefault(type + ":" + employer.toLowerCase(Locale.ROOT), 0), level,
                BondPolicy.priceOff(level), BondPolicy.faster(level), BondPolicy.nextAt(level),
                Math.round((c == null ? 1.0 : c.priceMultiplier) * 100.0)) + more;
    }

    /** Units of work this owner gets for the next Emerald. */
    public int unitsPerEmerald(WorkerContract c, String field, int fallback) {
        return BondPolicy.unitsPerEmerald(getSyncedPrice(c, field, fallback), c.priceMultiplier, bondLevel(c));
    }

    /** Mira and Tomas spend their time walking: they walk faster for the owner they work for now. */
    public void setBondPace(ServerPlayer bot, WorkerContract c) {
        AttributeInstance speed = bot.getAttribute(Attributes.MOVEMENT_SPEED);
        if (speed == null) return;
        double extra = BondPolicy.faster(bondLevel(c)) / 100.0;
        AttributeModifier now = speed.getModifier(BOND_PACE);
        if ((now == null ? 0.0 : now.amount()) == extra) return;
        speed.removeModifier(BOND_PACE);
        if (extra > 0.0) {
            speed.addTransientModifier(new AttributeModifier(BOND_PACE, extra, AttributeModifier.Operation.ADD_MULTIPLIED_BASE));
        }
    }

    /** Brings the worker to an employer in another dimension: he leaves the world, then he is called like one who slept. */
    public void fetchWorker(MinecraftServer server, WorkerContract c) {
        ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
        if (bot != null) {
            logOut(server, bot, c.workerId, c.ownerName, c.workerType);
            return;
        }
        c.lastWakeMs = System.currentTimeMillis();
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} {}", c.workerId, c.ownerName, c.workerType);
    }

    private static void logOut(MinecraftServer server, ServerPlayer bot, String workerId, String owner, String workerType) {
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} {}", workerId, owner, workerType);
        server.getCommands().performPrefixedCommand(
                server.createCommandSourceStack().withSuppressedOutput(),
                "player " + bot.getScoreboardName() + " kill"
        );
    }

    public int getSyncedPrice(String workerType, String field, int fallback) {
        return H0WorkerPolicy.priceIn(H0WorkerPolicy.priceBlock(lastPricesJson, workerType), field, fallback);
    }

    /** Rate for one contract: the old one until its owner has been told about a change. */
    public int getSyncedPrice(WorkerContract c, String field, int fallback) {
        return c.heldPrices.isEmpty()
                ? getSyncedPrice(c.workerType, field, fallback)
                : H0WorkerPolicy.priceIn(c.heldPrices, field, fallback);
    }

    /** Both halves of a double chest, or just the block itself. */
    public static List<BlockPos> chestHalves(ServerLevel lvl, BlockPos pos) {
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof ChestBlock && bs.hasProperty(ChestBlock.TYPE)
                && bs.getValue(ChestBlock.TYPE) != ChestType.SINGLE) {
            return List.of(pos, pos.relative(ChestBlock.getConnectedDirection(bs)));
        }
        return List.of(pos);
    }

    /** The whole container at pos including both halves of a double chest; null if unloaded, gone, or still untouched loot. */
    public static Container openChest(ServerLevel lvl, BlockPos pos) {
        if (lvl == null || pos == null || !lvl.isLoaded(pos)) return null;
        for (BlockPos half : chestHalves(lvl, pos)) {
            if (!lvl.isLoaded(half)) return null;
            if (lvl.getBlockEntity(half) instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) {
                return null;
            }
        }
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof ChestBlock cb) {
            return ChestBlock.getContainer(cb, bs, lvl, pos, true);
        }
        return lvl.getBlockEntity(pos) instanceof Container cont ? cont : null;
    }

    /** Like {@link #openChest}, but loads the chest first: a pay chest may stand anywhere. */
    private static Container openFarChest(ServerLevel lvl, BlockPos pos, String ownerName) {
        if (lvl == null || pos == null) return null;
        lvl.getChunkAt(pos);
        for (BlockPos half : chestHalves(lvl, pos)) lvl.getChunkAt(half);
        return EditGuard.mayUse(lvl, pos, ownerName) ? openChest(lvl, pos) : null;
    }

    private static boolean isChestLoaded(ServerLevel lvl, BlockPos pos) {
        if (lvl == null || !lvl.isLoaded(pos)) return false;
        for (BlockPos half : chestHalves(lvl, pos)) {
            if (!lvl.isLoaded(half)) return false;
        }
        return true;
    }

    /** Never chosen, or broken since. A chest that is not loaded may well be there. */
    static boolean isGone(ServerLevel lvl, BlockPos pos) {
        return pos == null || (isChestLoaded(lvl, pos) && openChest(lvl, pos) == null);
    }

    /** Guards every chunk whose contents changed through {@link #openChest}. */
    public static void markChest(ServerLevel lvl, BlockPos pos) {
        for (BlockPos half : chestHalves(lvl, pos)) {
            SaveGuard.markBlock(lvl, half);
        }
    }

    /** False, and the contract is stopped, when its employer may not open one of its chests himself any more. */
    boolean mayUseChests(ServerLevel lvl, WorkerContract c) {
        for (BlockPos p : c.allChests()) {
            if (!isChestLoaded(lvl, p) || EditGuard.mayUse(lvl, p, c.ownerName)) continue;
            if (!c.paused) stopWithReason(c, "chest_no_permit", p);
            return false;
        }
        return true;
    }

    /** For whom this worker is out now, or null. */
    synchronized String employerOf(String workerId) {
        return contracts.values().stream().filter(c -> c.workerId.equals(workerId) && needsWorker(c)).map(c -> c.ownerName).findFirst().orElse(null);
    }

    /** Why this chest cannot be used. Goods reach a chest near the site only; wages and what Mira carries know no distance. */
    private String chestProblem(ServerLevel lvl, WorkerContract c, BlockPos pos, boolean anywhere) {
        if (lvl == null || !lvl.isLoaded(pos)) return "ERR unloaded";
        for (BlockPos half : chestHalves(lvl, pos)) {
            if (lvl.isLoaded(half) && lvl.getBlockEntity(half) instanceof RandomizableContainerBlockEntity r
                    && r.getLootTable() != null) {
                return "ERR loot_table_chest";
            }
        }
        Block b = lvl.getBlockState(pos).getBlock();
        if (b != Blocks.CHEST && b != Blocks.TRAPPED_CHEST && b != Blocks.BARREL) return "ERR not_container";
        if (!EditGuard.mayUse(lvl, pos, c.ownerName)) return "ERR no_permit";
        if (BuilderJobManager.isBuildOwnershipEnabled() && manager != null) {
            String other = manager.getBuilderManager().findOtherOwnerAt(lvl, pos, c.ownerLower);
            if (other != null) return "ERR claimed_by:" + other;
        }
        for (WorkerContract other : contracts.values()) {
            if (PlayTogether.keepsApart(other.ownerLower, c.ownerLower) && other.dimId.equals(c.dimId) && usesChest(lvl, other, pos)) {
                return "ERR claimed_by:" + other.ownerName;
            }
        }
        return anywhere || isInReach(c, pos) ? null : "ERR too_far";
    }

    private static boolean isInReach(WorkerContract c, BlockPos pos) {
        List<int[]> boxes = siteBoxes(c);
        return boxes.isEmpty() || isNearSite(pos, boxes, H0WorkerPolicy.CHEST_REACH_BLOCKS);
    }

    private static BlockPos payChestInReach(WorkerContract c) {
        return c.payChestPos != null && isInReach(c, c.payChestPos) ? c.payChestPos : null;
    }

    /** True when the contract works with this chest or with the other half of it. */
    private static boolean usesChest(ServerLevel lvl, WorkerContract c, BlockPos pos) {
        return halvesIfLoaded(lvl, pos).stream().anyMatch(c.allChests()::contains);
    }

    /** Name of another player whose worker uses this chest, or null. */
    public synchronized String otherOwnerOf(ServerLevel lvl, BlockPos pos, String ownerLower) {
        String dimId = lvl.dimension().identifier().toString();
        for (WorkerContract c : contracts.values()) {
            if (PlayTogether.keepsApart(c.ownerLower, ownerLower) && c.dimId.equals(dimId) && usesChest(lvl, c, pos)) return c.ownerName;
        }
        for (Map.Entry<String, FighterPay> e : fighterPay.entrySet()) {
            if (PlayTogether.keepsApart(e.getKey(), ownerLower) && e.getValue().dimId().equals(dimId)
                    && halvesIfLoaded(lvl, pos).contains(e.getValue().pos())) return e.getKey();
        }
        return null;
    }

    private static List<BlockPos> halvesIfLoaded(ServerLevel lvl, BlockPos pos) {
        return lvl != null && lvl.isLoaded(pos) ? chestHalves(lvl, pos) : List.of(pos);
    }

    /** True for a chest that pays anybody's wages: Emeralds in it are never sorted away. */
    public synchronized boolean isPayChest(List<BlockPos> halves) {
        return contracts.values().stream().anyMatch(c -> c.chests("pay").stream().anyMatch(halves::contains))
                || fighterPay.values().stream().anyMatch(p -> halves.contains(p.pos()));
    }

    private boolean isDropChest(List<BlockPos> halves) {
        return contracts.values().stream().anyMatch(c -> c.dropChests.stream().anyMatch(halves::contains));
    }

    static BlockPos blockInSight(ServerPlayer sp) {
        HitResult hr = sp.pick(6.0, 0.0f, false);
        return hr instanceof BlockHitResult bhr && hr.getType() == HitResult.Type.BLOCK ? bhr.getBlockPos() : null;
    }

    /** Uses the chest the owner is looking at for one role: pay, drop, stock, produce, supply or output. */
    public synchronized String useChestInSight(MinecraftServer server, String id, String role, String playerName) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        ServerPlayer sp = (manager == null) ? null : manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR player_offline";
        if (!sp.level().dimension().identifier().toString().equals(c.dimId)) return "ERR overworld_only";
        BlockPos seen = blockInSight(sp);
        if (seen == null) return "ERR no_chest_in_sight";
        BlockPos chest = MiraStorageManager.chestBehind(sp.level(), seen); // or the sign on it
        if (!EditGuard.mayUse(sp.level(), chest, sp.getScoreboardName())) return "ERR no_permit";
        String res = setChest(server, id, role, chest);
        if (!res.startsWith("ERR")) showChest(sp, c, chest); // he who shows it may not be the employer
        return "ERR not_container".equals(res) ? "ERR no_chest_in_sight" : res;
    }

    /** The chest in this player's sight glows for a minute; with a contract, all its chests and areas do for some seconds. */
    public synchronized String glow(MinecraftServer server, String playerName, String id) {
        ServerPlayer sp = (manager == null) ? null : manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR player_offline";
        if (id == null) {
            glow.aim(sp);
            return "GLOW aim";
        }
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        if (!sp.level().dimension().identifier().toString().equals(c.dimId)) return "ERR overworld_only";
        List<ChestGlow.Mark> chests = manager.getChestDesk().marks(c);
        List<WorkArea> areas = workAreas(c);
        glow.show(sp, c.dimId, chests, areas, ChestGlow.AREA_TICKS);
        return "GLOW chests=" + chests.size() + " areas=" + areas.size();
    }

    /**
     * Uses an existing chest at pos for one role; a chest the mod put down for that role before is taken away when empty.
     * "produce+" adds the chest to those the role has already.
     */
    public synchronized String setChest(MinecraftServer server, String id, String role, BlockPos pos) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        ServerLevel lvl = resolveLevel(server, c.dimId);
        String problem = chestProblem(lvl, c, pos, role.startsWith("pay") || "mira".equals(c.workerType));
        if (problem != null) return problem;
        List<BlockPos> halves = chestHalves(lvl, pos);
        pos = Collections.min(halves); // two workers shown one half each of a double chest share it
        if (!isChestInUse(lvl, pos)) kitChests.removeAll(halves); // left over and now chosen: it is the owner's own from here on
        BlockPos old = null;
        String res;
        boolean more = role.endsWith("+") || "seeds".equals(role);
        String plain = role.endsWith("+") ? role.substring(0, role.length() - 1) : role;
        boolean adds = more && SEVERAL.contains(plain + "/" + c.workerType) && ("seeds".equals(plain) || c.firstChest(plain) != null);
        if (more && !adds && !"seeds".equals(plain) && c.firstChest(plain) != null) return "ERR one_chest_only";
        switch (adds ? "more" : plain + "/" + c.workerType) {
            case "more" -> res = addMoreChest(c, plain, halves, pos);
            case "pay/mira", "pay/tomas", "pay/odette", "pay/dorin", "pay/bram" -> {
                old = c.payChestPos;
                res = setPayChest(server, id, c.dimId, pos);
            }
            case "drop/mira" -> res = addDropChest(server, id, pos);
            case "stock/odette" -> res = manager.getOdetteManager().addStockChest(server, id, pos);
            case "produce/tomas", "output/tomas" -> {
                old = c.produceChestPos;
                res = manager.getTomasManager().setProduceChest(server, id, pos);
            }
            case "supply/tomas" -> {
                old = c.supplyChestPos;
                res = manager.getTomasManager().setSupplyChest(server, id, pos);
            }
            case "supply/dorin" -> {
                old = c.supplyChestPos;
                res = manager.getDorinManager().setSupplyChest(server, id, pos);
            }
            case "output/dorin", "produce/dorin" -> {
                old = c.dorinOutputChest;
                res = manager.getDorinManager().setOutputChest(server, id, pos);
            }
            default -> {
                return "ERR bad_role";
            }
        }
        if (res.startsWith("ERR")) return res;
        if (!adds && c.moreChests.get(plain) != null) c.moreChests.get(plain).removeIf(halves::contains); // it is the first one now
        releaseKit(lvl, old, c.ownerLower);
        recountStoppedContract(server, c);
        ServerPlayer owner = manager.findOnlinePlayer(server, c.ownerName);
        if (owner != null && owner.level() == lvl) showChest(owner, c, pos);
        return "CHEST_SET id=" + id + " role=" + role + " pos=" + coords(pos);
    }

    /** The chest just chosen glows in the colour of what it is for. */
    private void showChest(ServerPlayer player, WorkerContract c, BlockPos pos) {
        List<BlockPos> halves = halvesIfLoaded(player.level(), pos);
        glow.show(player, c.dimId, manager.getChestDesk().marks(c).stream().filter(m -> halves.contains(m.pos())).toList(), List.of(), 200);
    }

    static boolean isUsableChest(ServerLevel lvl, BlockPos pos) {
        if (lvl == null || pos == null || !lvl.isLoaded(pos)) return false;
        Block b = lvl.getBlockState(pos).getBlock();
        return b == Blocks.CHEST || b == Blocks.TRAPPED_CHEST || b == Blocks.BARREL;
    }

    /** What each chest of the contract is for, in the order players see them numbered. */
    synchronized Map<BlockPos, List<String>> chestRoles(WorkerContract c) {
        Map<BlockPos, List<String>> out = new LinkedHashMap<>();
        for (String role : ROLES) {
            for (BlockPos p : chestsOf(c, role)) out.computeIfAbsent(p, k -> new ArrayList<>()).add(role);
        }
        if ("bram".equals(c.workerType) && manager != null) {
            for (BlockPos p : manager.getBuilderManager().supplyChestsOf(c.ownerLower, c.dimId)) out.computeIfAbsent(p, k -> new ArrayList<>()).add("supply");
        }
        if ("mira".equals(c.workerType) && manager != null) {
            manager.getMiraManager().labelled(c.id).keySet().stream().filter(p -> !out.containsKey(p)).limit(ChestPanelPolicy.MAX_LABELLED).toList()
                    .forEach(p -> out.put(p, List.of(ChestPanelPolicy.LABEL)));
        }
        return out;
    }

    /** The chests with this role in the order they are used. */
    synchronized List<BlockPos> chestsOf(WorkerContract c, String role) {
        return switch (role) {
            case "drop" -> List.copyOf(c.dropChests);
            case "stock" -> List.copyOf(c.odetteStockChests);
            default -> c.chests(role);
        };
    }

    synchronized void setOrder(WorkerContract c, String role, List<BlockPos> order) {
        List<BlockPos> rest = new ArrayList<>(order);
        switch (role) {
            case "drop" -> {
                c.dropChests.clear();
                c.dropChests.addAll(order);
            }
            case "stock" -> {
                c.odetteStockChests.clear();
                c.odetteStockChests.addAll(order);
            }
            default -> {
                BlockPos first = "seeds".equals(role) || FAR.equals(role) || rest.isEmpty() ? null : rest.remove(0);
                switch (role) {
                    case "pay" -> c.payChestPos = first;
                    case "produce" -> c.produceChestPos = first;
                    case "output" -> c.dorinOutputChest = first;
                    case "supply" -> c.supplyChestPos = first;
                    default -> {
                    }
                }
                c.moreChests.put(role, new java.util.concurrent.CopyOnWriteArrayList<>(rest));
            }
        }
        c.hasWork = true;
        c.dirty = true;
        this.dirty = true;
    }

    /** One more chest for this role, or the first one. */
    synchronized String addChest(MinecraftServer server, WorkerContract c, String role, BlockPos pos) {
        boolean more = SEVERAL.contains(role + "/" + c.workerType) && c.firstChest(role) != null;
        return setChest(server, c.id, more ? role + "+" : role, pos);
    }

    /** Another chest instead of `old`, at its place in the order. */
    synchronized String swapChest(MinecraftServer server, WorkerContract c, String role, BlockPos old, BlockPos pos) {
        ServerLevel lvl = resolveLevel(server, c.dimId);
        List<BlockPos> halves = halvesIfLoaded(lvl, pos);
        if (halves.contains(old)) return "CHEST_SET";
        String res = addChest(server, c, role, pos);
        if (res.startsWith("ERR")) return res;
        List<BlockPos> now = chestsOf(c, role);
        BlockPos fresh = now.stream().filter(halves::contains).findFirst().orElse(null);
        if (fresh != null && now.contains(old)) setOrder(c, role, ChestPanelPolicy.replaced(now, old, fresh));
        if (!chestRoles(c).containsKey(old)) releaseKit(lvl, old, c.ownerLower);
        if ("mira".equals(c.workerType)) manager.getMiraManager().recount(server, c);
        return res;
    }

    private String addMoreChest(WorkerContract c, String role, List<BlockPos> halves, BlockPos pos) {
        if ("pay".equals(role) && isDropChest(halves)) return "ERR same_as_drop";
        if (c.chests(role).stream().noneMatch(halves::contains)) {
            List<BlockPos> more = c.moreChests.computeIfAbsent(role, k -> new java.util.concurrent.CopyOnWriteArrayList<>());
            if (more.size() >= MAX_MORE_CHESTS) return "ERR too_many_chests";
            more.add(pos.immutable());
        }
        c.hasWork = true;
        c.dirty = true;
        this.dirty = true;
        return "ADDED";
    }

    public String chestsLine(MinecraftServer server, String playerName, String npc, String what) {
        return manager.getChestDesk().forDirector(server, playerName, npc, what);
    }

    private static String coords(BlockPos pos) {
        return pos.getX() + "," + pos.getY() + "," + pos.getZ();
    }

    /** Everything the contract works with as "role@x,y,z", plus where the player stands and which chest he looks at. */
    public synchronized String placesLine(MinecraftServer server, String id, String playerName) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        List<String> out = new ArrayList<>(List.of("PLACES", "id=" + id));
        ServerPlayer sp = (manager == null) ? null : manager.findOnlinePlayer(server, playerName);
        if (sp != null && sp.level().dimension().identifier().toString().equals(c.dimId)) {
            ServerLevel lvl = sp.level();
            out.add("feet=" + coords(sp.blockPosition()));
            BlockPos seen = blockInSight(sp);
            if (seen != null) {
                List<String> halves = new ArrayList<>();
                for (BlockPos half : chestHalves(lvl, MiraStorageManager.chestBehind(lvl, seen))) {
                    halves.add(coords(half));
                }
                out.add("look=" + String.join("/", halves));
            }
        }
        Map<BlockPos, List<String>> known = chestRoles(c);
        for (String role : ROLES) {
            // by turn within a role, which leaves the first mention of each chest, its number, as in chestRoles
            Collection<BlockPos> some = chestsOf(c, role).isEmpty() ? known.keySet() : chestsOf(c, role);
            for (BlockPos p : some) if (known.get(p).contains(role)) out.add(role + "@" + coords(p));
        }
        for (H2TomasPolicy.FieldBox f : c.farmFields) {
            out.add("field@" + f.minX() + "," + f.minY() + "," + f.minZ() + "," + f.maxX() + "," + f.maxY() + "," + f.maxZ());
        }
        if (c.penMin != null && c.penMax != null) out.add("pen@" + coords(c.penMin) + "," + coords(c.penMax));
        if (NEEDS_ZONE.contains(c.workerType) && c.zoneMin != null && c.zoneMax != null) {
            out.add("area@" + coords(c.zoneMin) + "," + coords(c.zoneMax));
        }
        for (WorkArea a : workAreas(c)) {
            if (!"tunnel".equals(a.kind())) continue;
            int[] b = a.box();
            out.add("tunnel@" + b[0] + "," + b[1] + "," + b[2] + "," + b[3] + "," + b[4] + "," + b[5]);
        }
        return String.join(" ", out);
    }

    /**
     * Stops using one chest (in every role it had), field, pen or work area. Nothing is moved: chests keep their goods,
     * the worker keeps what he carries until he can put it down, and prepaid units stay paid.
     */
    public synchronized String forgetPlace(MinecraftServer server, String id, String kind, BlockPos pos) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        boolean used = switch (kind) {
            case "chest" -> forgetChest(server, c, pos);
            case "field" -> manager != null && "tomas".equals(c.workerType) && forgetField(server, c, pos);
            case "pen" -> pos.equals(c.penMin);
            case "area" -> NEEDS_ZONE.contains(c.workerType) && pos.equals(c.zoneMin);
            default -> false;
        };
        if (!used) return "ERR not_used";
        if ("chest".equals(kind)) releaseKit(resolveLevel(server, c.dimId), pos, c.ownerLower);
        if ("pen".equals(kind)) {
            c.penMin = null;
            c.penMax = null;
            c.feedingAllowed = false;
        } else if ("area".equals(kind)) {
            c.zoneMin = null;
            c.zoneMax = null;
            setPaused(c, NO_ZONE); // Mira hands her load back while she is stopped
        }
        c.dirty = true;
        this.dirty = true;
        return "FORGOTTEN id=" + id + " kind=" + kind;
    }

    private boolean forgetField(MinecraftServer server, WorkerContract c, BlockPos min) {
        if (!manager.getTomasManager().removeField(server, c, min)) return false;
        if (min.equals(c.zoneMin)) { // the area marked at the hire was this field
            c.zoneMin = null;
            c.zoneMax = null;
        }
        return true;
    }

    private boolean forgetChest(MinecraftServer server, WorkerContract c, BlockPos pos) {
        ServerLevel lvl = resolveLevel(server, c.dimId);
        boolean near = lvl != null && lvl.isLoaded(pos);
        List<BlockPos> halves = new ArrayList<>(); // an unmodifiable list cannot be asked for null
        halves.addAll(near ? chestHalves(lvl, pos) : List.of(pos));
        boolean used = false;
        for (List<BlockPos> more : c.moreChests.values()) used |= more.removeIf(halves::contains);
        if (halves.contains(c.payChestPos)) {
            c.payChestPos = c.nextChest("pay");
            used = true;
        }
        if (halves.contains(c.produceChestPos)) {
            c.produceChestPos = c.nextChest("produce");
            used = true;
        }
        if (halves.contains(c.dorinOutputChest)) {
            c.dorinOutputChest = c.nextChest("output");
            used = true;
        }
        if (halves.contains(c.supplyChestPos)) {
            c.supplyChestPos = c.nextChest("supply");
            if (c.supplyChestPos == null && "dorin".equals(c.workerType)) c.supplyChestPos = payChestInReach(c); // the default
            used = true;
        }
        if ("bram".equals(c.workerType) && manager != null) used |= manager.getBuilderManager().forgetSupply(c.ownerLower, c.dimId, halves);
        boolean sorted = c.dropChests.removeIf(halves::contains);
        used |= sorted | c.odetteStockChests.removeIf(halves::contains);
        if ("mira".equals(c.workerType) && manager != null) {
            boolean unlabelled = near && manager.getMiraManager().clearLabel(server, c, lvl, pos);
            if (sorted && !unlabelled) manager.getMiraManager().recount(server, c);
            used |= unlabelled;
        }
        return used;
    }

    public synchronized String addDropChest(MinecraftServer server, String id, BlockPos pos) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        String problem = chestProblem(resolveLevel(server, c.dimId), c, pos, true);
        if (problem != null) return problem;
        if (isPayChest(halvesIfLoaded(resolveLevel(server, c.dimId), pos))) return "ERR same_as_pay";
        BlockPos imm = pos.immutable();
        if (!c.dropChests.contains(imm)) {
            if (c.dropChests.size() >= MAX_CHESTS_ON_FOOT) return "ERR too_many_chests";
            c.dropChests.add(imm);
        }
        c.hasWork = true;
        c.dirty = true;
        this.dirty = true;
        return "DROPCHEST_ADDED id=" + id + " count=" + c.dropChests.size();
    }

    /** Why Mira cannot fill this chest outside her zone, or null. */
    synchronized String farChestProblem(ServerLevel lvl, WorkerContract c, BlockPos pos) {
        String problem = chestProblem(lvl, c, pos, true);
        if (problem != null) return problem;
        List<BlockPos> far = c.chests(FAR);
        return far.size() >= MAX_CHESTS_ON_FOOT && halvesIfLoaded(lvl, pos).stream().noneMatch(far::contains) ? "ERR too_many_chests" : null;
    }

    synchronized void addFarChest(ServerLevel lvl, WorkerContract c, BlockPos pos) {
        if (halvesIfLoaded(lvl, pos).stream().anyMatch(c.chests(FAR)::contains)) return;
        c.moreChests.computeIfAbsent(FAR, k -> new java.util.concurrent.CopyOnWriteArrayList<>()).add(pos.immutable());
        c.dirty = true;
        this.dirty = true;
    }

    /**
     * Keeps the chests loaded that a contract works with, for a worker that is there. Chunks somebody else already forced
     * are never claimed, so never released.
     */
    public synchronized void holdChestChunks(MinecraftServer server, ServerLevel lvl, WorkerContract c) {
        Map<Long, BlockPos> want = new HashMap<>();
        for (BlockPos p : c.allChests()) {
            for (BlockPos half : halvesIfLoaded(lvl, p)) want.put(H2TomasPolicy.chunkKey(half.getX() >> 4, half.getZ() >> 4), half);
        }
        if (!want.keySet().containsAll(c.forcedChunkKeys)) releaseContractForcedChunksSafely(server, c);
        var forced = lvl.getForceLoadedChunks();
        for (Map.Entry<Long, BlockPos> e : want.entrySet()) {
            if (forced.contains(ChunkPos.pack(e.getValue()))) continue;
            lvl.setChunkForced(e.getValue().getX() >> 4, e.getValue().getZ() >> 4, true);
            if (c.forcedChunkKeys.add(e.getKey())) {
                c.dirty = true;
                this.dirty = true;
            }
        }
    }

    /** Mira's and Odette's chests may stand far from where they are. Tomas and Dorin see to theirs themselves. */
    private void holdWhileHere(MinecraftServer server, WorkerContract c) {
        if (manager == null || !NEEDS_ZONE.contains(c.workerType)) return;
        ServerLevel lvl = resolveLevel(server, c.dimId);
        boolean here = !c.paused && !disabledTypes.contains(c.workerType) && manager.findOnlinePlayer(server, c.workerId) != null;
        if (here && lvl != null) holdChestChunks(server, lvl, c);
        else releaseContractForcedChunksSafely(server, c);
    }

    /**
     * Puts one chest with a sign where the player looks: on top of that block, facing him. It never takes the place of
     * another block, and an owner gets only a few a day (H0.3).
     */
    public synchronized String placeChest(MinecraftServer server, String id, String role, String playerName) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        ServerPlayer sp = (manager == null) ? null : manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR player_offline";
        if (!sp.level().dimension().identifier().toString().equals(c.dimId)) return "ERR overworld_only";
        ServerLevel lvl = sp.level();
        BlockPos seen = blockInSight(sp);
        if (seen == null) return "ERR no_space";
        BlockPos pos = isReplaceable(lvl.getBlockState(seen)) ? seen.immutable() : seen.above(); // grass gives way, as for a player
        String today = LocalDate.now(ZoneOffset.UTC).toString();
        if (!today.equals(kitDayUtc)) {
            kitDayUtc = today;
            payChestKitsToday.clear();
        }
        if (!H0WorkerPolicy.canIssuePayChestKit(payChestKitsToday.getOrDefault(c.ownerLower, 0))) return "ERR kit_limit_3_per_day";
        if (!isFreeSpot(lvl, pos) || tunnelMouth(c).contains(pos) || tunnelMouth(c).contains(pos.above())) return "ERR no_space";
        if (!EditGuard.mayEdit(lvl, pos, sp.getScoreboardName()) || !EditGuard.mayEdit(lvl, pos.above(), sp.getScoreboardName())) return "ERR no_permit";
        BlockState before = lvl.getBlockState(pos);
        Direction facing = sp.getDirection().getOpposite();
        lvl.setBlockAndUpdate(pos, Blocks.CHEST.defaultBlockState().setValue(ChestBlock.FACING, facing));
        String res = setChest(server, id, role, pos);
        if (res.startsWith("ERR")) {
            lvl.setBlockAndUpdate(pos, before);
            return res;
        }
        kitChests.add(pos);
        payChestKitsToday.merge(c.ownerLower, 1, Integer::sum);
        BlockPos signPos = pos.above();
        // Sixteen directions from south over west, four of them for each side
        lvl.setBlockAndUpdate(signPos, Blocks.OAK_SIGN.defaultBlockState()
                .setValue(StandingSignBlock.ROTATION, facing.get2DDataValue() * 4));
        if (lvl.getBlockEntity(signPos) instanceof SignBlockEntity sign) {
            List<String> text = H0WorkerPolicy.kitSign(role.replace("+", ""), c.workerId, c.ownerName);
            List<Component> lines = List.of(Component.literal(text.get(0)), Component.literal(text.get(1)),
                    Component.empty(), Component.empty());
            sign.setText(new net.minecraft.world.level.block.entity.SignText(
                    lines, lines, net.minecraft.world.item.DyeColor.BLACK, false
            ), SignTextSlot.FRONT);
            sign.setChanged();
        }
        this.dirty = true;
        SaveGuard.markBlock(lvl, pos);
        SaveGuard.markBlock(lvl, signPos);
        return "CHEST_PLACED id=" + id + " role=" + role + " pos=" + coords(pos);
    }

    /** Takes back the chest in sight that this mod once put down, when it is empty and nobody else works with it. */
    public synchronized String takeChest(MinecraftServer server, String id, String playerName) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        ServerPlayer sp = (manager == null) ? null : manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR player_offline";
        if (!sp.level().dimension().identifier().toString().equals(c.dimId)) return "ERR overworld_only";
        ServerLevel lvl = sp.level();
        BlockPos seen = blockInSight(sp);
        BlockPos kit = seen == null ? null : kitAt(lvl, MiraStorageManager.chestBehind(lvl, seen));
        if (kit == null || !lvl.getBlockState(kit).is(Blocks.CHEST)) return "ERR no_kit_there";
        for (WorkerContract other : contracts.values()) {
            if (other != c && usesChest(lvl, other, kit)) return "ERR kit_shared";
        }
        if (!(lvl.getBlockEntity(kit) instanceof Container cont) || !cont.isEmpty()) return "ERR kit_not_empty";
        forgetChest(server, c, kit);
        releaseKit(lvl, kit, c.ownerLower);
        c.dirty = true;
        this.dirty = true;
        return "CHEST_TAKEN id=" + id + " pos=" + coords(kit);
    }

    /** The mod's own half of the loaded chest at pos. Null for any other, also for one rebuilt there: that has no sign of ours. */
    private BlockPos kitAt(ServerLevel lvl, BlockPos pos) {
        return chestHalves(lvl, pos).stream()
                .filter(half -> kitChests.contains(half) && lvl.getBlockState(half.above()).is(Blocks.OAK_SIGN))
                .findFirst().orElse(null);
    }

    /** Clears a chest of the mod's own away with its sign once nobody works with it and it is empty. */
    private void releaseKit(ServerLevel lvl, BlockPos pos, String ownerLower) {
        BlockPos kit = pos == null || lvl == null || !lvl.isLoaded(pos) ? null : kitAt(lvl, pos);
        // A barrel or shulker box there now is the player's own, not the kit
        boolean empty = kit != null && lvl.getBlockState(kit).is(Blocks.CHEST)
                && lvl.getBlockEntity(kit) instanceof Container cont && cont.isEmpty();
        if (!H0WorkerPolicy.takesKitAway(kit != null, kit != null && isChestInUse(lvl, kit), empty)) return;
        kitChests.remove(kit);
        payChestKitsToday.computeIfPresent(ownerLower, (k, n) -> Math.max(0, n - 1)); // a chest put down wrong costs nothing
        this.dirty = true;
        BlockPos sp = kit.above();
        lvl.setBlockAndUpdate(kit, Blocks.AIR.defaultBlockState());
        SaveGuard.markBlock(lvl, kit);
        if (lvl.isLoaded(sp) && lvl.getBlockState(sp).is(Blocks.OAK_SIGN)) {
            lvl.setBlockAndUpdate(sp, Blocks.AIR.defaultBlockState());
            SaveGuard.markBlock(lvl, sp);
        }
    }

    private static boolean isFreeSpot(ServerLevel lvl, BlockPos pos) {
        if (!lvl.isLoaded(pos) || !isReplaceable(lvl.getBlockState(pos)) || !isReplaceable(lvl.getBlockState(pos.above()))
                || !lvl.getBlockState(pos.below()).isFaceSturdy(lvl, pos.below(), Direction.UP)) {
            return false;
        }
        for (ServerPlayer sp : lvl.players()) {
            BlockPos feet = sp.blockPosition();
            if (feet.equals(pos) || feet.above().equals(pos) || feet.equals(pos.above())) return false;
        }
        return true;
    }

    private static boolean isReplaceable(BlockState st) {
        return st.canBeReplaced() && st.getFluidState().isEmpty();
    }

    /** The first cells Dorin will dig or walk through; a chest there would block his own tunnel. */
    private static Set<BlockPos> tunnelMouth(WorkerContract c) {
        Set<BlockPos> out = new HashSet<>();
        if (c.dorinStartPos == null) return out;
        out.add(c.dorinStartPos);
        out.add(c.dorinStartPos.above());
        List<H3DorinPolicy.TunnelStep> steps = tunnelSteps(c);
        for (int i = 0; i < Math.min(16, steps.size()); i++) {
            for (H3DorinPolicy.Pos p : H3DorinPolicy.excavationBlocks(steps.get(i))) {
                out.add(new BlockPos(p.x(), p.y(), p.z()));
            }
        }
        return out;
    }

    private static List<H3DorinPolicy.TunnelStep> tunnelSteps(WorkerContract c) {
        return H3DorinPolicy.generateTunnelSteps(
                c.dorinStartPos.getX(), c.dorinStartPos.getY(), c.dorinStartPos.getZ(), c.dorinSegments
        );
    }

    private static int[] box(BlockPos min, BlockPos max) {
        return new int[]{min.getX(), min.getY(), min.getZ(), max.getX(), max.getY(), max.getZ()};
    }

    /** Areas where the contract's worker belongs, as {minX, minY, minZ, maxX, maxY, maxZ}. */
    private static List<int[]> siteBoxes(WorkerContract c) {
        List<int[]> out = new ArrayList<>();
        if ("dorin".equals(c.workerType)) {
            if (c.dorinStartPos != null) {
                BlockPos at = tunnelPosition(c);
                out.add(box(c.dorinStartPos, c.dorinStartPos));
                out.add(box(at, at));
            }
            return out;
        }
        for (H2TomasPolicy.FieldBox fb : c.farmFields) {
            out.add(new int[]{fb.minX(), fb.minY(), fb.minZ(), fb.maxX(), fb.maxY(), fb.maxZ()});
        }
        if (c.penMin != null && c.penMax != null) out.add(box(c.penMin, c.penMax));
        if (c.zoneMin != null && c.zoneMax != null) out.add(box(c.zoneMin, c.zoneMax));
        return out;
    }

    /** What the contract works on, as shown to players. */
    record WorkArea(String kind, int[] box) {
    }

    private static List<WorkArea> workAreas(WorkerContract c) {
        List<WorkArea> out = new ArrayList<>();
        for (H2TomasPolicy.FieldBox f : c.farmFields) {
            out.add(new WorkArea("field", new int[]{f.minX(), f.minY(), f.minZ(), f.maxX(), f.maxY(), f.maxZ()}));
        }
        if (c.penMin != null && c.penMax != null) out.add(new WorkArea("pen", box(c.penMin, c.penMax)));
        if (NEEDS_ZONE.contains(c.workerType) && c.zoneMin != null && c.zoneMax != null) {
            out.add(new WorkArea("area", box(c.zoneMin, c.zoneMax)));
        }
        if (c.dorinStartPos != null && !c.dorinSegments.isEmpty()) {
            int[] b = box(c.dorinStartPos, c.dorinStartPos);
            for (H3DorinPolicy.TunnelStep s : tunnelSteps(c)) {
                for (H3DorinPolicy.Pos p : H3DorinPolicy.excavationBlocks(s)) {
                    b = new int[]{Math.min(b[0], p.x()), Math.min(b[1], p.y()), Math.min(b[2], p.z()),
                            Math.max(b[3], p.x()), Math.max(b[4], p.y()), Math.max(b[5], p.z())};
                }
            }
            out.add(new WorkArea("tunnel", b));
        }
        return out;
    }

    private static BlockPos tunnelPosition(WorkerContract c) {
        List<H3DorinPolicy.TunnelStep> steps = tunnelSteps(c);
        int done = Math.min(c.dorinStepIdx, steps.size());
        if (done <= 0) return c.dorinStartPos;
        H3DorinPolicy.TunnelStep last = steps.get(done - 1);
        return new BlockPos(last.floorX(), last.floorY(), last.floorZ());
    }

    private static boolean isNearSite(BlockPos pos, List<int[]> boxes, int blocks) {
        return boxes.stream().anyMatch(box -> H0WorkerPolicy.distanceToBox(pos.getX(), pos.getY(), pos.getZ(), box) <= blocks);
    }

    /** Where the worker should appear: at the work site, never at the owner's current position (D16). */
    private static BlockPos wakePosition(ServerLevel lvl, WorkerContract c) {
        List<int[]> boxes = siteBoxes(c);
        BlockPos base;
        if ("dorin".equals(c.workerType) && c.dorinStartPos != null) {
            base = tunnelPosition(c);
        } else if (c.payChestPos != null && (boxes.isEmpty() || isNearSite(c.payChestPos, boxes, H0WorkerPolicy.WRONG_SITE_BLOCKS))) {
            base = c.payChestPos.above();
        } else if (!boxes.isEmpty()) {
            int[] b = boxes.get(0);
            base = new BlockPos((b[0] + b[3]) / 2, b[1], (b[2] + b[5]) / 2);
        } else {
            return null;
        }
        return lvl != null && lvl.isLoaded(base) ? freeSpotNear(lvl, base) : base;
    }

    private static BlockPos freeSpotNear(ServerLevel lvl, BlockPos base) {
        for (int[] o : H0WorkerPolicy.nearestOffsets(3, 2)) {
            BlockPos p = base.offset(o[0], o[1], o[2]);
            if (isFreeSpot(lvl, p)) return p;
        }
        return base;
    }

    public synchronized int countPayChestEmeralds(MinecraftServer server, String id) {
        WorkerContract c = contracts.get(id);
        if (c == null) return 0;
        ServerLevel lvl = server == null ? null : resolveLevel(server, c.dimId);
        if (lvl == null || c.payChestPos == null) return c.creditBalance;
        String key = c.dimId + coords(c.payChestPos);
        if (!isChestLoaded(lvl, c.payChestPos) && seenFunds.containsKey(key)) return c.creditBalance + seenFunds.get(key);
        Container cont = openFarChest(lvl, c.payChestPos, c.ownerName);
        int inChest = 0;
        for (int i = 0; cont != null && i < cont.getContainerSize(); i++) {
            ItemStack is = cont.getItem(i);
            if (is.is(Items.EMERALD)) inChest += is.getCount();
            else if (is.is(Items.EMERALD_BLOCK)) inChest += is.getCount() * 9;
        }
        seenFunds.put(key, inChest);
        return c.creditBalance + inChest;
    }

    public static ServerLevel resolveLevelPublic(MinecraftServer server, String dimId) {
        return resolveLevel(server, dimId);
    }

    public static List<ItemStack> depositIntoContainerPublic(Container cont, Collection<ItemStack> items) {
        return depositIntoContainer(cont, items);
    }

    public synchronized void applyConfig(String mode, int rotMin, int perType, int onlineCap, int extraPct, double extraMspt) {
        String norm = "multiple".equalsIgnoreCase(mode) ? "multiple" : "rotate";
        int newRotate = H0WorkerPolicy.clampRotateMinutes(rotMin);
        if (newRotate != this.rotateMinutes) {
            this.schedulers.clear();
        }
        this.workerMode = norm;
        this.rotateMinutes = newRotate;
        this.maxPerType = Math.max(1, perType);
        this.maxOnline = Math.max(1, onlineCap);
        this.extraPricePercent = H0WorkerPolicy.clampExtraPercent(extraPct);
        this.extraMaxMspt = Math.max(10.0, Math.min(50.0, extraMspt));
        // H0.6: rotate has one worker per type. Extra contracts join the main worker's turns at the normal rate,
        // and a contract served by the main worker never pays the extra rate.
        for (WorkerContract c : contracts.values()) {
            if ("rotate".equals(norm) && !SELF_MANAGED_WORKERS.contains(c.workerId) && !c.workerId.equals(c.workerType)) {
                c.workerId = c.workerType;
                this.dirty = true;
            }
            if ((c.isExtra || c.priceMultiplier > 1.0) && ("rotate".equals(norm) || c.workerId.equals(c.workerType))) {
                c.isExtra = false;
                c.priceMultiplier = 1.0;
                c.dirty = true;
                this.dirty = true;
            }
        }
    }

    public synchronized void syncPricesJson(String json) {
        String next = (json == null || json.isBlank()) ? "{}" : json;
        if (next.equals(lastPricesJson)) return;
        for (WorkerContract c : contracts.values()) {
            if (!UNIT_PRICED_TYPES.contains(c.workerType)) continue;
            String before = c.heldPrices.isEmpty() ? H0WorkerPolicy.priceBlock(lastPricesJson, c.workerType) : c.heldPrices;
            c.heldPrices = before.equals(H0WorkerPolicy.priceBlock(next, c.workerType)) ? "" : before;
            c.dirty = true;
        }
        this.lastPricesJson = next;
        this.dirty = true;
    }

    /** The owner has been told about the new rates; they apply from the next unit of work. */
    public synchronized String acceptPrices(String id) {
        WorkerContract c = contracts.get(id);
        if (c == null) return "ERR not_found";
        c.heldPrices = "";
        c.dirty = true;
        this.dirty = true;
        return "PRICES_ACCEPTED id=" + id;
    }

    public synchronized String createContract(
            String workerType,
            String workerId,
            String ownerName,
            double avgMspt1m,
            boolean ownerHasTraitorTag,
            int activeOnlineWorkers
    ) {
        if (manager != null && manager.spawnControl.policy.suppressed()) return "ERR NPC_SUPPRESSED_OR_STALE";
        if (ownerHasTraitorTag) {
            return "ERR traitor";
        }
        String typeKey = workerType.toLowerCase(Locale.ROOT);
        String ownerKey = ownerName.toLowerCase(Locale.ROOT);
        String id = H0WorkerPolicy.contractId(typeKey, ownerKey);
        if (contracts.containsKey(id)) {
            return "ERR exists id=" + id;
        }
        if (disabledTypes.contains(typeKey)) {
            return "ERR flag_off";
        }
        Set<String> busy = new HashSet<>();
        for (WorkerContract existing : contracts.values()) {
            if (existing.workerType.equals(typeKey)) {
                busy.add(existing.workerId);
            }
        }
        H0WorkerPolicy.Seat seat = H0WorkerPolicy.chooseSeat(
                workerMode, typeKey, workerId.toLowerCase(Locale.ROOT), busy,
                avgMspt1m, extraMaxMspt, maxPerType, activeOnlineWorkers, maxOnline, extraPricePercent
        );
        WorkerContract c = new WorkerContract(id, typeKey, seat.workerId(), ownerName);
        c.isExtra = seat.extra();
        c.priceMultiplier = seat.multiplier();
        c.hiredAtMs = System.currentTimeMillis();
        c.dirty = true;
        contracts.put(id, c);
        this.dirty = true;
        return String.format(Locale.ROOT, "CREATED id=%s worker=%s extra=%s mult=%.2f",
                id, c.workerId, c.isExtra, c.priceMultiplier);
    }

    /**
     * Ends a contract for the owner at once. Whatever the worker still holds goes back through the closing state,
     * including the balance, so refund is 0. Only Bram's balance is left to the caller, who also settles his jobs.
     */
    public synchronized String stopContract(MinecraftServer server, String id) {
        return stopContract(server, id, true);
    }

    private synchronized String stopContract(MinecraftServer server, String id, boolean externalBramRefund) {
        WorkerContract c = contracts.remove(id);
        if (c == null) {
            return "ERR not_found";
        }
        if (manager != null) manager.getCaveManager().settle(server, c); // unused minutes become credit, returned below
        if (manager != null) manager.getVillagerMoves().giveUp(server, c, false);
        int items = c.escrow.auditTotalCount() + c.dorinActivePick.getCount();
        int refund = externalBramRefund && "bram".equals(c.workerType) ? c.creditBalance : 0;
        c.creditBalance -= refund;
        int emeralds = c.creditBalance;
        c.closing = true;
        c.paused = true;
        c.pauseReason = "closing";
        c.hasWork = false;
        c.dirty = true;
        this.dirty = true;
        closingContracts.add(c);
        recalculateTypeMultipliersDownward(c.workerType);
        if (server != null) {
            releaseLook(server, c.id);
            releaseContractForcedChunksSafely(server, c);
            finishClosing(server, c);
            logoutUnneededWorkers(server, System.currentTimeMillis(), c.workerId);
        }
        return String.format(Locale.ROOT, "STOPPED id=%s refund=%d items=%d emeralds=%d escrow_left=%d",
                c.id, refund, items, emeralds, c.escrow.auditTotalCount());
    }

    /** Hands back what is left and forgets the contract once nothing is owed any more. */
    private void finishClosing(MinecraftServer server, WorkerContract c) {
        if (!returnHoldings(server, c) || c.escrow.hasUnreadable()) {
            return;
        }
        ServerLevel lvl = resolveLevel(server, c.dimId);
        for (BlockPos pos : c.allChests()) releaseKit(lvl, pos, c.ownerLower);
        closingContracts.remove(c);
        this.dirty = true;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_CLOSED {} {} {}", c.workerId, c.ownerName, c.workerType);
    }

    private boolean isChestInUse(ServerLevel lvl, BlockPos pos) {
        return contracts.values().stream().anyMatch(c -> usesChest(lvl, c, pos));
    }

    /**
     * Gives back everything held for the owner (carried items, borrowed pickaxe, prepaid Emeralds): the contract's own
     * chests first, then the online owner's inventory. What does not fit stays in escrow for the next try.
     */
    private boolean returnHoldings(MinecraftServer server, WorkerContract c) {
        if (!c.dorinActivePick.isEmpty()) {
            c.escrow.add(c.dorinActivePick);
            c.dorinActivePick = ItemStack.EMPTY;
            c.dirty = true;
            this.dirty = true;
        }
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (c.creditBalance > 0) {
            ItemEscrow money = new ItemEscrow();
            money.add(new ItemStack(Items.EMERALD, c.creditBalance));
            c.creditBalance = 0;
            c.dirty = true;
            this.dirty = true;
            try {
                depositIntoChests(lvl, c.chests("pay"), money, c.ownerName);
            } finally {
                for (ItemStack left : money.drainAll()) c.escrow.add(left);
            }
        }
        if (c.escrow.isEmpty()) return true;
        Set<BlockPos> chests = c.allChests();
        c.odetteStockChests.forEach(chests::remove); // what she holds is to be kept, not sold
        chests.addAll(c.chests("pay"));
        depositIntoChests(lvl, chests, c.escrow, c.ownerName);
        ServerPlayer owner = (manager == null) ? null : manager.findOnlinePlayer(server, c.ownerName);
        if (owner != null && owner.isAlive() && !owner.isCreative() && !owner.isSpectator()) {
            List<ItemStack> left = c.escrow.drainAll();
            try {
                for (ItemStack st : left) {
                    owner.getInventory().add(st); // shrinks st by the part that fitted
                }
            } finally {
                for (ItemStack st : left) c.escrow.add(st);
            }
        }
        c.dirty = true;
        this.dirty = true;
        return c.escrow.isEmpty();
    }

    private static List<BlockPos> singletonOrEmpty(BlockPos pos) {
        return pos == null ? List.of() : List.of(pos);
    }

    /**
     * Puts the goods into the first of these chests that has room, then the next. "" when all is put away, "wait" when one
     * of them is not loaded, "missing" when none is there, "full" otherwise.
     */
    static String putAway(ServerLevel lvl, Collection<BlockPos> chests, ItemEscrow goods, String ownerName) {
        depositIntoChests(lvl, chests, goods, ownerName);
        if (goods.isEmpty()) return "";
        if (chests.stream().anyMatch(p -> !isChestLoaded(lvl, p))) return "wait";
        return chests.stream().allMatch(p -> openChest(lvl, p) == null) ? "missing" : "full";
    }

    private static void depositIntoChests(ServerLevel lvl, Collection<BlockPos> chests, ItemEscrow items, String ownerName) {
        for (BlockPos pos : chests) {
            if (items.isEmpty()) break;
            Container cont = openChest(lvl, pos);
            if (cont == null || !EditGuard.mayUse(lvl, pos, ownerName)) continue;
            markChest(lvl, pos);
            depositEscrow(items, cont);
        }
    }

    /** Moves the escrow into the container. What does not fit stays; an error costs at most the stack being moved. */
    public static void depositEscrow(ItemEscrow escrow, Container cont) {
        List<ItemStack> todo = escrow.drainAll();
        List<ItemStack> left = new ArrayList<>();
        try {
            while (!todo.isEmpty()) {
                left.addAll(depositIntoContainer(cont, List.of(todo.remove(0))));
            }
        } finally {
            left.addAll(todo);
            for (ItemStack st : left) escrow.add(st);
        }
    }

    private void recalculateTypeMultipliersDownward(String workerType) {
        // The rate depends on how many other characters of the type are hired, not on how many share one worker.
        List<String> seen = new ArrayList<>();
        for (WorkerContract c : contracts.values()) {
            if (!c.workerType.equals(workerType)) continue;
            if (!seen.contains(c.workerId)) seen.add(c.workerId);
            double target = "multiple".equals(workerMode)
                    ? H0WorkerPolicy.priceMultiplier(seen.indexOf(c.workerId), extraPricePercent)
                    : 1.0;
            c.priceMultiplier = H0WorkerPolicy.recalcDownwardOnly(c.priceMultiplier, target);
            c.dirty = true;
        }
    }

    private Set<Long> chunksForcedForOthers(WorkerContract c) {
        Set<Long> out = new HashSet<>();
        for (WorkerContract other : contracts.values()) {
            if (other != c && c.dimId.equals(other.dimId)) {
                out.addAll(other.forcedChunkKeys);
            }
        }
        return out;
    }

    public synchronized void releaseContractForcedChunksSafely(MinecraftServer server, WorkerContract c) {
        if (server == null || c == null || c.forcedChunkKeys.isEmpty()) return;
        Set<Long> stillNeeded = chunksForcedForOthers(c);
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
        if (NO_ZONE.equals(c.pauseReason) && c.zoneMin == null) return "ERR no_zone";
        c.paused = false;
        c.pauseReason = "";
        c.unpaidSinceMs = 0L;
        c.lastWakeMs = 0L;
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
        if (!dimId.equals(c.dimId)) return "ERR overworld_only";
        String problem = chestProblem(resolveLevel(server, dimId), c, pos, true);
        if (problem != null) return problem;
        if (isDropChest(halvesIfLoaded(resolveLevel(server, dimId), pos))) return "ERR same_as_drop";
        BlockPos old = c.payChestPos;
        c.payChestPos = pos.immutable();
        // Without a supply chest of his own Dorin takes cobblestone, torches and a better pickaxe from the pay chest
        if ("dorin".equals(c.workerType) && (c.supplyChestPos == null || c.supplyChestPos.equals(old))) c.supplyChestPos = payChestInReach(c);
        c.dirty = true;
        this.dirty = true;
        return "PAYCHEST_SET id=" + id + " pos=" + pos.getX() + "," + pos.getY() + "," + pos.getZ();
    }

    // ------------------------------------------------------------------ the pay chest of hired fighters

    /** The pay chest of this player's fighters: any chest, anywhere, that is nobody else's. null pos takes it away. */
    synchronized String setFighterPay(MinecraftServer server, String ownerName, String dimId, BlockPos pos) {
        String owner = ownerName.toLowerCase(Locale.ROOT);
        if (pos == null) {
            if (fighterPay.remove(owner) == null) return "ERR not_used";
            this.dirty = true;
            return "FORGOTTEN";
        }
        ServerLevel lvl = resolveLevel(server, dimId);
        WorkerContract asker = new WorkerContract("fighter:" + owner, "fighter", "fighter", ownerName);
        asker.dimId = dimId;
        String problem = chestProblem(lvl, asker, pos, true);
        if (problem != null) return problem;
        List<BlockPos> halves = chestHalves(lvl, pos);
        if (isDropChest(halves)) return "ERR same_as_drop";
        for (Map.Entry<String, FighterPay> e : fighterPay.entrySet()) {
            if (PlayTogether.keepsApart(e.getKey(), owner) && e.getValue().dimId().equals(dimId) && halves.contains(e.getValue().pos())) return "ERR claimed_by:" + e.getKey();
        }
        fighterPay.put(owner, new FighterPay(dimId, Collections.min(halves), "", ""));
        this.dirty = true;
        return fighterFunds(server, ownerName);
    }

    synchronized BlockPos fighterPayPos(String ownerLower) {
        FighterPay pay = fighterPay.get(ownerLower);
        return pay == null ? null : pay.pos();
    }

    synchronized String fighterPayDim(String ownerLower) {
        FighterPay pay = fighterPay.get(ownerLower);
        return pay == null ? null : pay.dimId();
    }

    /** {loose Emeralds, Emerald Blocks} in a chest. */
    private static int[] emeraldsIn(Container cont) {
        int[] out = new int[2];
        for (int i = 0; cont != null && i < cont.getContainerSize(); i++) {
            ItemStack st = cont.getItem(i);
            if (st.is(Items.EMERALD)) out[0] += st.getCount();
            else if (st.is(Items.EMERALD_BLOCK)) out[1] += st.getCount();
        }
        return out;
    }

    /** "FIGHTERPAY pos=x,y,z dim=... emeralds=n", or why there is none. */
    synchronized String fighterFunds(MinecraftServer server, String ownerName) {
        FighterPay pay = fighterPay.get(ownerName.toLowerCase(Locale.ROOT));
        if (pay == null) return "ERR no_paychest";
        Container cont = openFarChest(resolveLevel(server, pay.dimId()), pay.pos(), ownerName);
        if (cont == null) return "ERR paychest_gone";
        int[] has = emeraldsIn(cont);
        return "FIGHTERPAY pos=" + coords(pay.pos()) + " dim=" + pay.dimId() + " emeralds=" + (has[0] + has[1] * 9);
    }

    /** Takes the pay within one tick. "PAID fee=16 back=2": so many of a broken block were too much and are the player's. */
    synchronized String chargeFighterPay(MinecraftServer server, String ownerName, int fee, String key) {
        String owner = ownerName.toLowerCase(Locale.ROOT);
        FighterPay pay = fighterPay.get(owner);
        if (pay == null) return "ERR no_paychest";
        if (!key.isEmpty() && key.equals(pay.lastKey())) return pay.lastReply();
        ServerLevel lvl = resolveLevel(server, pay.dimId());
        Container cont = openFarChest(lvl, pay.pos(), ownerName);
        if (cont == null) return "ERR paychest_gone";
        int[] has = emeraldsIn(cont);
        int[] take = H5CompanionPolicy.takeFromChest(has[0], has[1], fee);
        if (take == null) return "ERR insufficient_funds need=" + fee + " have=" + (has[0] + has[1] * 9);
        int loose = take[0], blocks = take[1];
        for (int i = 0; i < cont.getContainerSize() && (loose > 0 || blocks > 0); i++) {
            ItemStack st = cont.getItem(i);
            int n = st.is(Items.EMERALD) ? Math.min(loose, st.getCount()) : st.is(Items.EMERALD_BLOCK) ? Math.min(blocks, st.getCount()) : 0;
            if (n == 0) continue;
            if (st.is(Items.EMERALD)) loose -= n;
            else blocks -= n;
            st.shrink(n);
            if (st.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
        }
        cont.setChanged();
        markChest(lvl, pay.pos());
        String reply = "PAID fee=" + fee + " back=" + take[2];
        fighterPay.put(owner, new FighterPay(pay.dimId(), pay.pos(), key, reply));
        this.dirty = true;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] FIGHTER_PAID {} fee={} back={}", ownerName, fee, take[2]);
        return reply;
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
            countPaid(c, 1);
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
        if (lvl == null) return false;
        Container cont = openFarChest(lvl, c.payChestPos, c.ownerName);
        if (cont == null) {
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
        countPaid(c, 1);
        c.unpaidSinceMs = 0L;
        if (!H0WorkerPolicy.shouldWarnLowBalance(c.creditBalance + snap.totalEmeralds(), estUnitsPerMin, false)) {
            c.lowBalanceWarned = false;
        }
        c.dirty = true;
        this.dirty = true;
        markChest(lvl, c.payChestPos);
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
            countFee(c, fee);
            c.unpaidSinceMs = 0L;
            c.dirty = true;
            this.dirty = true;
            return "PAID fee=" + fee + " credit=" + c.creditBalance;
        }
        if (server == null || c.payChestPos == null) return "ERR no_paychest";
        ServerLevel lvl = resolveLevel(server, c.dimId);
        if (lvl == null) return "ERR unloaded";
        Container cont = openFarChest(lvl, c.payChestPos, c.ownerName);
        if (cont == null) return "ERR no_paychest";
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
        countFee(c, fee);
        c.unpaidSinceMs = 0L;
        c.dirty = true;
        this.dirty = true;
        markChest(lvl, c.payChestPos);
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
        countFee(c, -fee);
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

    public synchronized String statusLine(MinecraftServer server, String id) {
        if (id == null || id.isBlank() || "all".equalsIgnoreCase(id)) {
            return String.format(
                    Locale.ROOT,
                    "WORKERS mode=%s count=%d rotateMin=%d maxPerType=%d maxOnline=%d extraPct=%d extraMaxMspt=%.1f online=%d",
                    workerMode, contracts.size(), rotateMinutes, maxPerType, maxOnline, extraPricePercent, extraMaxMspt,
                    countOnlineWorkers(server)
            );
        }
        WorkerContract c = contracts.get(id);
        return c == null ? "ERR not_found" : "WORKER " + describe(server, c);
    }

    /** Every contract as one "key=value ..." record, separated by " | ", closing ones included. */
    public synchronized String listLine(MinecraftServer server) {
        StringBuilder sb = new StringBuilder("WORKER_LIST n=").append(contracts.size() + closingContracts.size());
        for (WorkerContract c : contracts.values()) sb.append(" | ").append(describe(server, c));
        for (WorkerContract c : closingContracts) sb.append(" | ").append(describe(server, c));
        return sb.toString();
    }

    private String describe(MinecraftServer server, WorkerContract c) {
        ServerLevel home = resolveLevel(server, c.dimId);
        List<String> has = new ArrayList<>();
        for (String role : List.of("pay", "produce", "seeds", "supply", "output")) {
            if (c.chests(role).stream().anyMatch(p -> !isGone(home, p))) has.add(role);
        }
        if (c.dropChests.stream().anyMatch(p -> !isGone(home, p))) has.add("drop");
        if (c.odetteStockChests.stream().anyMatch(p -> !isGone(home, p))) has.add("stock");
        if (c.penMin != null) has.add("pen");
        if (!c.dorinSegments.isEmpty()) has.add("plan");
        int units = switch (c.workerType) {
            case "tomas" -> c.cropsHarvestedTotal;
            case "dorin" -> c.dorinBlocksMinedTotal;
            default -> c.totalUnitsDone;
        };
        ServerPlayer caver = c.caveTicksLeft > 0 && manager != null ? DorinCaveManager.reachableOwner(manager, server, c) : null;
        BlockPos at = caver != null ? freeSpotNear(caver.level(), caver.blockPosition())
                : c.caveTicksLeft > 0 ? null : wakePosition(resolveLevel(server, c.dimId), c);
        String extra = "";
        if ("mira".equals(c.workerType) && manager != null) {
            extra = " labels=" + manager.getMiraManager().markedChests(c.id);
        } else if ("dorin".equals(c.workerType) && c.dorinStartPos != null && !c.dorinSegments.isEmpty()) {
            extra = " endy=" + H3DorinPolicy.endY(c.dorinStartPos.getY(), c.dorinSegments);
        } else if ("tomas".equals(c.workerType)) {
            extra = " fields=" + c.farmFields.size();
        }
        if ("dorin".equals(c.workerType)) extra += (c.caveWith.isEmpty() ? "" : " cavewith=" + c.caveWith) + " cave=" + CavePolicy.minutesLeft(c.caveTicksLeft);
        String need = manager == null ? "" : switch (c.workerType) {
            case "mira" -> manager.getMiraManager().idleReason(c.id);
            case "tomas" -> manager.getTomasManager().idleReason(c.id);
            case "dorin" -> manager.getDorinManager().idleReason(c.id);
            case "odette" -> manager.getOdetteManager().idleReason(c.id);
            default -> "";
        };
        if (!need.isEmpty()) extra += " need=" + need;
        String dim = caver != null ? caver.level().dimension().identifier().toString() : c.dimId;
        return contractLine(server, c, has, units, at, dim) + extra;
    }

    private String contractLine(MinecraftServer server, WorkerContract c, List<String> has, int units, BlockPos at, String dim) {
        return String.format(
                Locale.ROOT,
                "id=%s type=%s worker=%s owner=%s extra=%s mult=%.2f credit=%d wages=%d escrow=%d paused=%s"
                        + " reason=%s unpaid=%s closing=%s enabled=%s units=%d funds=%d has=%s turn=%s online=%s held=%s dim=%s at=%s",
                c.id, c.workerType, c.workerId, c.ownerName, c.isExtra, c.priceMultiplier,
                c.creditBalance, c.wagesPaid, c.escrow.auditTotalCount(), c.paused,
                c.pauseReason.isBlank() ? "none" : c.pauseReason.replaceAll("[\\s|]", "_"), isUnpaid(c), c.closing,
                !disabledTypes.contains(c.workerType), units, c.closing ? 0 : countPayChestEmeralds(server, c.id),
                has.isEmpty() ? "none" : String.join("+", has),
                !c.closing && isActiveTurnForOwner(c.workerType, c.ownerName),
                manager != null && manager.findOnlinePlayer(server, c.workerId) != null,
                !c.heldPrices.isEmpty(), dim, at == null ? "none" : coords(at)
        );
    }

    public synchronized String queueStatus(String workerType, String ownerName) {
        String typeKey = workerType.toLowerCase(Locale.ROOT);
        WorkerContract own = contracts.get(H0WorkerPolicy.contractId(typeKey, ownerName));
        if (own == null) return "ERR not_found";
        List<H0WorkerPolicy.RotateSlot> slots = buildSlots(own);
        H0WorkerPolicy.RotateScheduler sched = schedulerFor(own);
        long now = System.currentTimeMillis();
        sched.pickActive(slots, now);
        int pos = sched.queuePosition(slots, ownerName);
        int eta = sched.etaMinutes(slots, ownerName, now);
        WorkerContract trip = caveTripOfWorker(own);
        if (trip != null && trip != own) { // the line only moves on after the trip
            pos = Math.max(0, pos) + 1;
            eta += CavePolicy.minutesLeft(trip.caveTicksLeft);
        }
        return String.format(Locale.ROOT, "QUEUE type=%s owner=%s pos=%d etaMin=%d", typeKey, ownerName, pos, eta);
    }

    public synchronized int escrowAudit(String id) {
        WorkerContract c = contracts.get(id);
        return c == null ? 0 : c.escrow.auditTotalCount();
    }

    /** One slot per contract that shares the same worker. */
    private List<H0WorkerPolicy.RotateSlot> buildSlots(WorkerContract own) {
        List<H0WorkerPolicy.RotateSlot> slots = new ArrayList<>();
        for (WorkerContract c : contracts.values()) {
            if (!c.workerType.equals(own.workerType) || !c.workerId.equals(own.workerId)) continue;
            boolean waits = isWaitingForCave(c);
            slots.add(new H0WorkerPolicy.RotateSlot(c.ownerLower, waits || !isUnpaid(c), waits || (hasWork(c) && !c.paused)));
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

    public synchronized void cancelForSpawnToggle(MinecraftServer server) {
        if (!loaded) { loadContracts(server); loaded = true; }
        if (ledgerLocked) throw new IllegalStateException("worker ledger locked");
        if (manager != null) for (WorkerContract c : contracts.values()) {
            ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
            if (bot instanceof EntityPlayerMPFake) bot.addTag(NpcSpawnControl.OWNED);
        }
        for (String id : new ArrayList<>(contracts.keySet())) stopContract(server, id, false);
    }

    public void returnSuppressedHoldings(MinecraftServer server) { returnOwedHoldings(server); }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null) return;
        if (!loaded) {
            loadContracts(server);
            loaded = true;
            // Forced chunks can only be compared with the contracts once those are loaded.
            if (manager != null) manager.getTomasManager().reconcileForcedChunks(server);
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
            }
            for (String name : new ArrayList<>(RELEASED_WORKER_NAMES)) {
                ServerPlayer released = (manager != null) ? manager.findOnlinePlayer(server, name) : null;
                if (released != null) {
                    restoreNormalState(released);
                    RELEASED_WORKER_NAMES.remove(name);
                }
            }
        }

        if (serverTick % 20L == 0L) {
            returnOwedHoldings(server);
        }
        if (serverTick % SCAN_TICKS == 0L) {
            long now = System.currentTimeMillis();
            applyLoadBrake(server, now);
            reviewContracts(server, now);
            logoutUnneededWorkers(server, now, null);
            wakeWorkers(server, now);
        }
    }

    private synchronized void returnOwedHoldings(MinecraftServer server) {
        for (WorkerContract c : new ArrayList<>(closingContracts)) {
            runGuarded(c, () -> {
                finishClosing(server, c);
                return true;
            });
        }
        for (WorkerContract c : contracts.values()) {
            if (disabledTypes.contains(c.workerType)) {
                runGuarded(c, () -> {
                    if (manager != null) manager.getCaveManager().settle(server, c);
                    releaseContractForcedChunksSafely(server, c);
                    return returnHoldings(server, c);
                });
            }
        }
    }

    /** Low standing, refilled pay chests, emptied output chests, and the 7-day end of unpaid contracts. */
    private synchronized void reviewContracts(MinecraftServer server, long now) {
        List<String> expired = new ArrayList<>();
        Set<String> oldLooks = new HashSet<>(loadedForLook.keySet());
        for (WorkerContract c : contracts.values()) {
            runGuarded(c, () -> {
                checkStanding(server, c);
                recountStoppedContract(server, c);
                holdWhileHere(server, c);
                if (c.payChestPos != null) countPayChestEmeralds(server, c.id); // remembered for when it is not loaded
                boolean stopped = c.paused || c.unpaidSinceMs != 0L;
                ServerLevel lvl = resolveLevel(server, c.dimId);
                List<BlockPos> goods = "mira".equals(c.workerType) ? c.dropChests : c.odetteStockChests;
                boolean goodsGone = lvl != null && !goods.isEmpty() && goods.stream().allMatch(p -> isGone(lvl, p));
                boolean waits = goodsGone || (stopped && (c.pauseReason.endsWith("_missing") || isGone(lvl, c.payChestPos)));
                if (!waits) {
                    c.chestAskedMs = 0L;
                } else if (c.chestAskedMs == 0L) {
                    c.chestAskedMs = now; // he stays a game day to be shown another one
                    if (goodsGone && !stopped && "mira".equals(c.workerType)) reportReason(c, "drop_missing", null); // Odette tells it herself
                }
                return true;
            });
            if (!"odette".equals(c.workerType) && H0WorkerPolicy.isUnpaidExpired(c.unpaidSinceMs, now)) {
                expired.add(c.id);
            }
        }
        // One scan is all a look gets, whatever became of the contract meanwhile
        for (String id : oldLooks) {
            releaseLook(server, id);
        }
        for (String eid : expired) {
            stopContract(server, eid);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_EXPIRED {}", eid);
        }
    }

    private void checkStanding(MinecraftServer server, WorkerContract c) {
        ServerPlayer owner = (manager != null) ? manager.findOnlinePlayer(server, c.ownerName) : null;
        if (owner == null) return;
        boolean traitor = owner.entityTags().contains("mc1_traitor");
        if (traitor && !c.paused) {
            setPaused(c, "traitor");
        } else if (!traitor && c.paused && "traitor".equals(c.pauseReason)) {
            setPaused(c, null);
        }
    }

    /**
     * Runs one contract's part of a tick. An error stops only this contract: it is logged, paused and its owner told once;
     * everything it holds stays with it. False when the work was skipped or failed.
     */
    public boolean runGuarded(WorkerContract c, BooleanSupplier work) {
        long now = System.currentTimeMillis();
        if (!H0WorkerPolicy.mayRunAfterError(c.paused, lastErrorMs.getOrDefault(c.id, 0L), now)) return false;
        try {
            return work.getAsBoolean();
        } catch (Exception ex) {
            lastErrorMs.put(c.id, now);
            HumanAiManager.LOGGER.error("[MC1-HUMAN-AI] Worker contract {} failed", c.id, ex);
            if (!c.paused) stopWithReason(c, "error", null);
            return false;
        }
    }

    /** A worker type failed and nobody knows at which contract: stop the ones it was serving. */
    public synchronized void stopServedContracts(String workerType) {
        List<WorkerContract> served = new ArrayList<>(allContracts());
        served.removeIf(c -> !c.workerType.equals(workerType) || c.paused || SELF_MANAGED_WORKERS.contains(c.workerId)
                || !isActiveTurnForOwner(workerType, c.ownerName));
        for (WorkerContract c : served) {
            stopWithReason(c, "error", null);
        }
    }

    /** Pauses a contract and has its owner told why; the director puts the reason into words. */
    public void stopWithReason(WorkerContract c, String reason, BlockPos at) {
        setPaused(c, reason);
        reportReason(c, reason, at);
    }

    /** Has the owner told why nothing happens, without stopping the contract: the worker goes on once that has changed. */
    public void reportReason(WorkerContract c, String reason, BlockPos at) {
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_STOP_REASON {} {} {}{}",
                c.workerId, c.ownerName, reason, at == null ? "" : " @" + coords(at));
    }

    private void setPaused(WorkerContract c, String reason) {
        c.paused = reason != null;
        c.pauseReason = reason == null ? "" : reason;
        c.dirty = true;
        this.dirty = true;
    }

    /** Lets a contract continue by itself once its pay chest has Emeralds again or its full chest has room. */
    private void recountStoppedContract(MinecraftServer server, WorkerContract c) {
        if (c.unpaidSinceMs != 0L || (c.paused && "unpaid".equals(c.pauseReason))) {
            int funds = countPayChestEmeralds(server, c.id);
            lookIntoFarPayChest(server, c);
            if (funds <= 0) return;
            c.unpaidSinceMs = 0L;
            c.lowBalanceWarned = false;
            if ("unpaid".equals(c.pauseReason)) setPaused(c, null);
            c.lastWakeMs = 0L;
            c.dirty = true;
            this.dirty = true;
            if ("tomas".equals(c.workerType) && manager != null) {
                manager.getTomasManager().reconcileForcedChunks(server);
            }
            return;
        }
        if (!c.paused) return;
        List<BlockPos> full = switch (c.pauseReason) {
            case "produce_full", "produce_missing" -> c.harvestChests();
            case "paybox_full" -> c.chests("pay");
            case "output_full", "output_missing" -> c.chests("output");
            default -> List.of();
        };
        for (BlockPos pos : full) {
            Container cont = openChest(resolveLevel(server, c.dimId), pos);
            for (int i = 0; cont != null && i < cont.getContainerSize(); i++) {
                if (cont.getItem(i).isEmpty()) {
                    setPaused(c, null);
                    c.lastWakeMs = 0L;
                    return;
                }
            }
        }
    }

    /** An unloaded chest is not an empty one: once a minute its chunk is loaded for one scan, then let go again. */
    private void lookIntoFarPayChest(MinecraftServer server, WorkerContract c) {
        if (releaseLook(server, c.id)) return;
        ServerLevel lvl = resolveLevel(server, c.dimId);
        long now = System.currentTimeMillis();
        if (lvl == null || c.payChestPos == null || lvl.isLoaded(c.payChestPos)
                || now - payChestLookAtMs.getOrDefault(c.id, 0L) < 60_000L
                || lvl.getForceLoadedChunks().contains(ChunkPos.pack(c.payChestPos))) {
            return;
        }
        payChestLookAtMs.put(c.id, now);
        loadedForLook.put(c.id, new FarLook(c.dimId, c.payChestPos));
        this.dirty = true;
        lvl.setChunkForced(c.payChestPos.getX() >> 4, c.payChestPos.getZ() >> 4, true);
    }

    /** Ends a look. A chunk that a contract has claimed since then stays loaded. */
    private boolean releaseLook(MinecraftServer server, String id) {
        FarLook look = loadedForLook.remove(id);
        if (look == null) return false;
        this.dirty = true;
        ServerLevel lvl = resolveLevel(server, look.dimId());
        boolean claimed = contracts.values().stream()
                .anyMatch(c -> c.dimId.equals(look.dimId()) && c.forcedChunkKeys.contains(look.chunkKey()));
        if (lvl != null && !claimed) {
            lvl.setChunkForced(look.pos().getX() >> 4, look.pos().getZ() >> 4, false);
        }
        return true;
    }

    /** True for a chunk that is only loaded for a look, so a contract that needs it may claim it. */
    public boolean isLoadedForLook(String dimId, long chunkKey) {
        return loadedForLook.values().stream().anyMatch(l -> l.dimId().equals(dimId) && l.chunkKey() == chunkKey);
    }

    /** Sends workers home that nobody pays, needs or may use now, and one that stands at another owner's site. */
    private synchronized void logoutUnneededWorkers(MinecraftServer server, long now, String stoppedWorkerId) {
        if (manager == null) return;
        for (String name : new ArrayList<>(REGISTERED_WORKER_NAMES)) {
            String id = workerIdOf(name);
            if (SELF_MANAGED_WORKERS.contains(id) || manager.getTomasManager().mustStayOnline(server, id)
                    || manager.getOdetteManager().isGreeting(server, id)) continue;
            if (!(manager.findOnlinePlayer(server, name) instanceof EntityPlayerMPFake bot)) {
                unneededSinceMs.remove(name);
                continue;
            }
            WorkerContract served = null;
            WorkerContract any = null;
            for (WorkerContract c : contracts.values()) {
                if (!c.workerId.equals(id)) continue;
                any = c;
                if (needsWorker(c)) served = c;
            }
            boolean wrongSite = served != null && isAwayFromSite(bot, served);
            if (served != null && !wrongSite) {
                unneededSinceMs.remove(name);
                continue;
            }
            long since = unneededSinceMs.computeIfAbsent(name, k -> now);
            boolean switchedOff = any != null && disabledTypes.contains(any.workerType);
            boolean justStopped = any == null && id.equals(stoppedWorkerId);
            if (!wrongSite && !switchedOff && !justStopped
                    && (isSettlingIn(id) || !H0WorkerPolicy.shouldLogout(since, now, any != null))) {
                continue;
            }
            if (wrongSite) served.lastWakeMs = 0L;
            unneededSinceMs.remove(name);
            logOut(server, bot, id, any == null ? "none" : any.ownerName, any == null ? "none" : any.workerType);
        }
    }

    private static boolean isAwayFromSite(ServerPlayer bot, WorkerContract c) {
        if (c.caveTicksLeft > 0) return false; // DorinCaveManager keeps him with his employer
        if (!bot.level().dimension().identifier().toString().equals(c.dimId)) return true;
        List<int[]> boxes = siteBoxes(c);
        if (boxes.isEmpty()) return false;
        if ("mira".equals(c.workerType)) boxes = List.of(H0WorkerPolicy.around(boxes, c.allChests().stream().map(p -> box(p, p)).toList()));
        return !isNearSite(bot.blockPosition(), boxes, H0WorkerPolicy.WRONG_SITE_BLOCKS); // Mira may be on her way to a far chest
    }

    private synchronized void wakeWorkers(MinecraftServer server, long now) {
        if (manager == null) return;
        int online = countOnlineWorkers(server);
        for (WorkerContract c : allContracts()) {
            // Tomas and Odette call for themselves: they know when enough crops or trades are ready.
            if ("tomas".equals(c.workerType) || "odette".equals(c.workerType)) continue;
            boolean needed = "bram".equals(c.workerType)
                    ? !c.paused && c.hasWork && manager.getBuilderManager().hasActiveJobForOwner(c.ownerLower)
                    : needsWorker(c);
            if (!needed || manager.findOnlinePlayer(server, c.workerId) != null
                    || !H0WorkerPolicy.mayWake(online, maxOnline, now - c.lastWakeMs)) {
                continue;
            }
            c.lastWakeMs = now;
            online++;
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} {}", c.workerId, c.ownerName, c.workerType);
        }
    }

    private synchronized void applyLoadBrake(MinecraftServer server, long now) {
        double avgMspt = server.getAverageTickTimeNanos() / 1_000_000.0;
        if (avgMspt <= H0WorkerPolicy.MSPT_BRAKE_HIGH) {
            msptHighSinceMs = 0L;
        } else if (msptHighSinceMs == 0L) {
            msptHighSinceMs = now;
        }
        WorkerContract braked = null;
        for (WorkerContract c : contracts.values()) {
            if (c.paused && "mspt_brake".equals(c.pauseReason)) braked = c;
        }
        long highFor = msptHighSinceMs > 0L ? now - msptHighSinceMs : 0L;
        H0WorkerPolicy.BrakeAction action = H0WorkerPolicy.updateMsptBrake(avgMspt, highFor, braked != null);
        if (action == H0WorkerPolicy.BrakeAction.PAUSE_EXTRA_THEN_FARTHEST) {
            msptHighSinceMs = now; // measure again before the next worker has to stop
            WorkerContract pick = pickForLoadBrake(server);
            if (pick != null) setPaused(pick, "mspt_brake");
        } else if (action == H0WorkerPolicy.BrakeAction.RESUME) {
            setPaused(braked, null); // one per scan, so the load does not jump back at once
            braked.lastWakeMs = 0L;
        }
    }

    /** Extra workers first, then the working one farthest from every real player. */
    private WorkerContract pickForLoadBrake(MinecraftServer server) {
        WorkerContract best = null;
        double bestScore = -1.0;
        for (WorkerContract c : allContracts()) {
            ServerPlayer bot = (manager == null) ? null : manager.findOnlinePlayer(server, c.workerId);
            if (bot == null || SELF_MANAGED_WORKERS.contains(c.workerId) || !needsWorker(c) || c.caveTicksLeft > 0) continue;
            double nearest = 1.0e12;
            for (ServerPlayer sp : bot.level().players()) {
                if (sp != bot && !manager.isFakeOrManagedPlayer(sp)) nearest = Math.min(nearest, sp.distanceToSqr(bot));
            }
            double score = nearest + (c.isExtra ? 1.0e13 : 0.0);
            if (score > bestScore) {
                bestScore = score;
                best = c;
            }
        }
        return best;
    }

    /** Unified SaveGuard persistence hook called BEFORE SaveGuard.releaseLevels(). */
    public synchronized boolean persistAfterSave(
            MinecraftServer server,
            SaveGuard.SaveOutcome outcome,
            boolean flush,
            boolean force
    ) {
        if (!dirty || !loaded || server == null) {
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
        for (String id : new ArrayList<>(loadedForLook.keySet())) {
            releaseLook(server, id);
        }
        if (server != null && dirty && loaded) {
            saveContracts(server);
        }
        VIEW_DISTANCE_APPLIED.clear();
    }

    private Path getLedgerPath(MinecraftServer server) {
        return server.getWorldPath(LevelResource.ROOT).resolve(LEDGER_FILENAME);
    }

    private synchronized boolean saveContracts(MinecraftServer server) {
        if (ledgerLocked) return false;
        try {
            Path target = getLedgerPath(server);
            Path tmp = target.resolveSibling(LEDGER_FILENAME + ".tmp");
            CompoundTag root = new CompoundTag();
            root.putInt("version", 1);
            root.putString("kitDayUtc", kitDayUtc);
            root.putString("prices", lastPricesJson);
            root.putString("disabledTypes", String.join(",", disabledTypes));
            ListTag kits = new ListTag();
            for (Map.Entry<String, Integer> e : payChestKitsToday.entrySet()) {
                CompoundTag kt = new CompoundTag();
                kt.putString("owner", e.getKey());
                kt.putInt("used", e.getValue());
                kits.add(kt);
            }
            root.put("kitsToday", kits);
            ListTag kitList = new ListTag();
            for (BlockPos pos : kitChests) {
                CompoundTag kt = new CompoundTag();
                kt.putIntArray("pos", new int[]{pos.getX(), pos.getY(), pos.getZ()});
                kitList.add(kt);
            }
            root.put("kitChests", kitList);
            ListTag fighters = new ListTag();
            fighterPay.forEach((owner, pay) -> {
                CompoundTag ft = new CompoundTag();
                ft.putString("owner", owner);
                ft.putString("dim", pay.dimId());
                ft.putIntArray("pos", new int[]{pay.pos().getX(), pay.pos().getY(), pay.pos().getZ()});
                ft.putString("lastKey", pay.lastKey());
                ft.putString("lastReply", pay.lastReply());
                fighters.add(ft);
            });
            root.put("fighterPay", fighters);
            ListTag looks = new ListTag();
            for (Map.Entry<String, FarLook> e : loadedForLook.entrySet()) {
                BlockPos pos = e.getValue().pos();
                CompoundTag lt = new CompoundTag();
                lt.putString("id", e.getKey());
                lt.putString("dimId", e.getValue().dimId());
                lt.putIntArray("pos", new int[]{pos.getX(), pos.getY(), pos.getZ()});
                looks.add(lt);
            }
            root.put("farLooks", looks);
            CompoundTag bondsTag = new CompoundTag();
            bonds.forEach(bondsTag::putInt);
            root.put("bonds", bondsTag);
            ListTag list = new ListTag();
            List<WorkerContract> all = new ArrayList<>(closingContracts);
            all.addAll(contracts.values());
            for (WorkerContract c : all) {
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
                tag.putInt("creditBalance", c.creditBalance);
                tag.putInt("wagesPaid", c.wagesPaid);
                tag.putBoolean("lowBalanceWarned", c.lowBalanceWarned);
                tag.putLong("unpaidSinceMs", c.unpaidSinceMs);
                tag.putLong("hiredAtMs", c.hiredAtMs);
                tag.putBoolean("paused", c.paused);
                tag.putString("pauseReason", c.pauseReason);
                tag.putBoolean("closing", c.closing);
                tag.putString("heldPrices", c.heldPrices);
                tag.putDouble("priceMultiplier", c.priceMultiplier);
                tag.putBoolean("hasWork", c.hasWork);
                tag.putLong("lastWakeMs", c.lastWakeMs);
                tag.putInt("paidUnitsRemaining", c.paidUnitsRemaining);
                tag.putInt("totalUnitsDone", c.totalUnitsDone);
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
                CompoundTag moreTag = new CompoundTag();
                c.moreChests.forEach((role, chests) -> moreTag.putIntArray(role,
                        chests.stream().flatMapToInt(p -> java.util.stream.IntStream.of(p.getX(), p.getY(), p.getZ())).toArray()));
                tag.put("moreChests", moreTag);
                ListTag movesTag = new ListTag();
                for (VillagerMoveManager.Move m : c.villagerMoves) {
                    CompoundTag mt = new CompoundTag();
                    mt.putString("villager", m.villager().toString());
                    mt.putIntArray("way", new int[]{m.from().getX(), m.from().getY(), m.from().getZ(), m.to().getX(), m.to().getY(), m.to().getZ(), m.fee()});
                    movesTag.add(mt);
                }
                tag.put("villagerMoves", movesTag);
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
                ListTag oSold = new ListTag();
                for (Map.Entry<String, Integer> se : c.odetteSales.goods.entrySet()) {
                    CompoundTag st = new CompoundTag();
                    st.putString("item", se.getKey());
                    st.putInt("count", se.getValue());
                    oSold.add(st);
                }
                tag.put("odetteSold", oSold);
                tag.putInt("odetteSoldNet", c.odetteSales.playerNet);
                tag.putString("odetteDone", c.odetteSales.done);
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
                tag.putInt("caveTicksLeft", c.caveTicksLeft);
                tag.putInt("cavePaidMinutes", c.cavePaidMinutes);
                tag.putInt("caveFee", c.caveFee);
                tag.putInt("caveTorches", c.caveTorches);
                tag.putString("caveDim", c.caveDim);
                tag.putString("caveWith", c.caveWith);
                tag.putBoolean("caveOreOwed", c.caveOreOwed);
                if (c.caveEntry != null) {
                    tag.putIntArray("caveEntry", new int[]{c.caveEntry.getX(), c.caveEntry.getY(), c.caveEntry.getZ()});
                }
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
        Path target = getLedgerPath(server);
        if (!Files.exists(target)) {
            return;
        }
        try {
            CompoundTag root = NbtIo.readCompressed(target, NbtAccounter.unlimitedHeap());
            kitDayUtc = root.getString("kitDayUtc").orElse(kitDayUtc);
            lastPricesJson = root.getString("prices").orElse("{}");
            for (String type : root.getString("disabledTypes").orElse("").split(",")) {
                if (!type.isBlank()) disabledTypes.add(type);
            }
            ListTag kits = root.getList("kitsToday").orElse(new ListTag());
            for (int i = 0; i < kits.size(); i++) {
                CompoundTag kt = kits.getCompound(i).orElse(new CompoundTag());
                payChestKitsToday.put(kt.getString("owner").orElse(""), kt.getInt("used").orElse(0));
            }
            kitChests.clear();
            ListTag kitList = root.getList("kitChests").orElse(new ListTag());
            for (int i = 0; i < kitList.size(); i++) {
                int[] at = kitList.getCompound(i).orElse(new CompoundTag()).getIntArray("pos").orElse(new int[0]);
                if (at.length == 3) kitChests.add(new BlockPos(at[0], at[1], at[2]));
            }
            fighterPay.clear();
            ListTag fighters = root.getList("fighterPay").orElse(new ListTag());
            for (int i = 0; i < fighters.size(); i++) {
                CompoundTag ft = fighters.getCompound(i).orElse(new CompoundTag());
                int[] at = ft.getIntArray("pos").orElse(new int[0]);
                String owner = ft.getString("owner").orElse("");
                if (at.length == 3 && !owner.isEmpty()) {
                    fighterPay.put(owner, new FighterPay(ft.getString("dim").orElse("minecraft:overworld"), new BlockPos(at[0], at[1], at[2]),
                            ft.getString("lastKey").orElse(""), ft.getString("lastReply").orElse("")));
                }
            }
            ListTag list = root.getList("contracts").orElse(new ListTag());
            contracts.clear();
            closingContracts.clear();
            int bad = 0;
            for (int i = 0; i < list.size(); i++) {
                try {
                    CompoundTag tag = list.getCompound(i).orElse(new CompoundTag());
                    WorkerContract c = readContract(server, tag);
                    readOldKits(c, tag);
                    if (c.closing) closingContracts.add(c);
                    else contracts.put(c.id, c);
                } catch (Exception ex) {
                    bad++;
                    HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Unreadable worker contract #{}: {}", i, ex.toString());
                }
            }
            readBonds(root);
            if (bad > 0) keepBadLedger(target, false);
            releaseSavedLooks(server, root.getList("farLooks").orElse(new ListTag()));
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] Loaded {} persisted worker contracts ({} closing, {} unreadable).",
                    contracts.size(), closingContracts.size(), bad);
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading worker contracts: {}", ex.toString());
            keepBadLedger(target, true);
        }
    }

    /** Ledgers from before every worker had a bond hold Dorin's only; the wages of the contracts are the start then. */
    private void readBonds(CompoundTag root) {
        CompoundTag saved = root.getCompound("bonds").orElse(null);
        if (saved != null) {
            for (String key : saved.keySet()) bonds.put(key, saved.getInt(key).orElse(0));
            return;
        }
        CompoundTag old = root.getCompound("dorinBonds").orElse(new CompoundTag());
        for (String owner : old.keySet()) {
            bonds.put("fortune:" + owner, old.getInt(owner).orElse(0));
            bonds.put("dorin:" + owner, old.getInt(owner).orElse(0));
        }
        List<WorkerContract> all = new ArrayList<>(closingContracts);
        all.addAll(contracts.values());
        for (WorkerContract c : all) {
            if (!BondPolicy.WORKERS.contains(c.workerType)) continue;
            bonds.merge(c.workerType + ":" + c.ownerLower, Math.max(0, c.wagesPaid - c.caveFee), Integer::max); // an open trip counts at its end
        }
        this.dirty = true;
    }

    /** Ledgers from before the list of kit chests marked them on their contract. */
    private void readOldKits(WorkerContract c, CompoundTag tag) {
        if (tag.getBoolean("kitChestPlaced").orElse(false)) kitChests.add(c.payChestPos);
        if (tag.getBoolean("outputKitPlaced").orElse(false)) kitChests.add(c.dorinOutputChest);
        if (tag.getBoolean("produceKitPlaced").orElse(false)) kitChests.add(c.produceChestPos);
        if (tag.getBoolean("supplyKitPlaced").orElse(false)) kitChests.add(c.supplyChestPos);
        if (tag.getBoolean("dropChestKitPlaced").orElse(false) && !c.dropChests.isEmpty()) kitChests.add(c.dropChests.get(0));
        kitChests.remove(null);
    }

    /** Chunks that were loaded for a look when the server went down; the world still has them marked as forced. */
    private void releaseSavedLooks(MinecraftServer server, ListTag looks) {
        for (int i = 0; i < looks.size(); i++) {
            CompoundTag lt = looks.getCompound(i).orElse(new CompoundTag());
            int[] at = lt.getIntArray("pos").orElse(new int[0]);
            if (at.length != 3) continue;
            String id = lt.getString("id").orElse("");
            loadedForLook.put(id, new FarLook(lt.getString("dimId").orElse("minecraft:overworld"), new BlockPos(at[0], at[1], at[2])));
            releaseLook(server, id);
        }
    }

    /** Puts a damaged ledger aside so the next save cannot destroy it. Without that copy nothing is saved at all. */
    private void keepBadLedger(Path target, boolean move) {
        Path aside = target.resolveSibling(LEDGER_FILENAME + ".corrupt-" + System.currentTimeMillis());
        try {
            if (move) Files.move(target, aside);
            else Files.copy(target, aside);
            HumanAiManager.LOGGER.error("[MC1-HUMAN-AI] Damaged worker ledger kept as {}", aside.getFileName());
        } catch (Exception ex) {
            ledgerLocked = true;
            HumanAiManager.LOGGER.error("[MC1-HUMAN-AI] Worker ledger is damaged and could not be set aside; contracts are NOT saved: {}", ex.toString());
        }
    }

    private static WorkerContract readContract(MinecraftServer server, CompoundTag tag) {
        String id = tag.getString("id").orElse("");
        String wType = tag.getString("workerType").orElse("");
        String wId = tag.getString("workerId").orElse("");
        String owner = tag.getString("ownerName").orElse("");
        if (id.isEmpty() || wType.isEmpty() || owner.isEmpty()) {
            throw new IllegalArgumentException("contract without id, type or owner");
        }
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
        c.creditBalance = tag.getInt("creditBalance").orElse(0);
        c.wagesPaid = tag.getInt("wagesPaid").orElse(0);
        c.lowBalanceWarned = tag.getBoolean("lowBalanceWarned").orElse(false);
        c.unpaidSinceMs = tag.getLong("unpaidSinceMs").orElse(0L);
        c.hiredAtMs = tag.getLong("hiredAtMs").orElse(0L);
        c.paused = tag.getBoolean("paused").orElse(false);
        c.pauseReason = tag.getString("pauseReason").orElse("");
        c.closing = tag.getBoolean("closing").orElse(false);
        c.heldPrices = tag.getString("heldPrices").orElse("");
        c.priceMultiplier = Math.max(1.0, tag.getDouble("priceMultiplier").orElse(1.0));
        c.hasWork = tag.getBoolean("hasWork").orElse(true);
        c.lastWakeMs = tag.getLong("lastWakeMs").orElse(0L);
        c.paidUnitsRemaining = tag.getInt("paidUnitsRemaining").orElse(0);
        c.totalUnitsDone = tag.getInt("totalUnitsDone").orElse(0);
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
        ListTag movesTag = tag.getListOrEmpty("villagerMoves");
        for (int i = 0; i < movesTag.size(); i++) {
            CompoundTag mt = movesTag.getCompoundOrEmpty(i);
            int[] way = mt.getIntArray("way").orElse(new int[0]);
            if (way.length == 7) c.villagerMoves.add(new VillagerMoveManager.Move(java.util.UUID.fromString(mt.getStringOr("villager", "")),
                    new BlockPos(way[0], way[1], way[2]), new BlockPos(way[3], way[4], way[5]), way[6]));
        }
        CompoundTag moreTag = tag.getCompoundOrEmpty("moreChests");
        for (String role : List.of("pay", "produce", "output", "seeds", "supply")) {
            int[] at = moreTag.getIntArray(role).orElse(new int[0]);
            List<BlockPos> chests = new java.util.concurrent.CopyOnWriteArrayList<>();
            for (int i = 0; i + 2 < at.length; i += 3) chests.add(new BlockPos(at[i], at[i + 1], at[i + 2]));
            if (!chests.isEmpty()) c.moreChests.put(role, chests);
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
        ListTag oSold = tag.getList("odetteSold").orElse(new ListTag());
        for (int oi = 0; oi < oSold.size(); oi++) {
            CompoundTag st = oSold.getCompound(oi).orElse(null);
            if (st != null) c.odetteSales.goods.put(st.getString("item").orElse(""), st.getInt("count").orElse(0));
        }
        c.odetteSales.playerNet = tag.getInt("odetteSoldNet").orElse(0);
        c.odetteSales.done = tag.getString("odetteDone").orElse("");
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
        c.caveTicksLeft = Math.max(0, tag.getInt("caveTicksLeft").orElse(0));
        c.cavePaidMinutes = tag.getInt("cavePaidMinutes").orElse(0);
        c.caveFee = tag.getInt("caveFee").orElse(0);
        c.caveTorches = tag.getInt("caveTorches").orElse(0);
        c.caveDim = tag.getString("caveDim").orElse("");
        c.caveWith = tag.getString("caveWith").orElse("");
        c.caveOreOwed = tag.getBoolean("caveOreOwed").orElse(false);
        int[] cen = tag.getIntArray("caveEntry").orElse(new int[0]);
        if (cen.length == 3) c.caveEntry = new BlockPos(cen[0], cen[1], cen[2]);
        return c;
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
