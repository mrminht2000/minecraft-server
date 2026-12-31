package dev.nguyenngocminh.mc1.humanai;

import it.unimi.dsi.fastutil.objects.Object2IntMap;
import net.minecraft.core.BlockPos;
import net.minecraft.core.UUIDUtil;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.nbt.StringTag;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Container;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.ai.gossip.GossipType;
import net.minecraft.world.entity.ai.village.poi.PoiManager;
import net.minecraft.world.entity.ai.village.poi.PoiTypes;
import net.minecraft.world.entity.npc.villager.Villager;
import net.minecraft.world.entity.npc.villager.VillagerProfession;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.trading.MerchantOffer;
import net.minecraft.world.item.trading.MerchantOffers;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.entity.BarrelBlockEntity;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.ChestBlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.ChestType;
import net.minecraft.world.level.storage.LevelResource;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;

import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Live Minecraft integration for HO Odette (and extra Envoy Lucan) Merchant Broker.
 *
 * Strictly enforces:
 * - Self-encounter gating via real villager TRADING gossip (never traded_with_villager stat).
 * - Sell-only single-input Emerald offers using vanilla Villager pricing, demand, restock, and XP.
 * - Zero XP orbs & zero player XP (via VillagerTradeMixin + BROKER_TRADE_ACTIVE ThreadLocal).
 * - Atomic single-tick stock removal -> notifyTrade -> specialPriceDiff restore -> ItemEscrow.
 * - Integer fee ledger persisted across restarts (mc1_odette_profiles.dat) with 0 rounding loss.
 * - Idempotent daily quest completion & spawner/broker exclusion (HO-15, HO-16).
 */
public final class OdetteBrokerManager {

    private static final ThreadLocal<Boolean> BROKER_TRADE_ACTIVE = ThreadLocal.withInitial(() -> Boolean.FALSE);
    private static volatile OdetteBrokerManager INSTANCE = null;

    public static final class OdetteProfile {
        public final String playerLower;
        public String ownerUuid = "";
        public boolean everTradedRealVillager = false;
        public int affinity = 0;
        public int feeDebtCents = 0;
        public int feeFreeRemaining = 0;
        public long dailyDayBucket = -1L;
        public int dailyGrossEarned = 0;
        public long dailyBonusDayBucket = -1L;
        public long cooldownUntilTick = 0L;
        public final Set<String> completedQuestIds = ConcurrentHashMap.newKeySet();
        public String activeQuestId = "";
        public String activeQuestType = "";
        public String activeQuestTarget = "";
        public int activeQuestRequired = 0;
        public int activeQuestProgress = 0;

        public OdetteProfile(String playerLower) {
            this.playerLower = playerLower;
        }
    }

    private static final class OdetteState {
        long lastVillagerTradeTick = -1000L;
        long lastLogoutEmitTick = -10000L;
        long nextScanTick = 0L;
        long lastLookTick = -HoOdettePolicy.RESTOCK_WAIT_TICKS;
        long nextPayboxRetryTick = 0L;
        long lastDayBucket = -1L;
        boolean botWasOnline = false;
        TradeCandidate target = null;
        String lastStopReasonEmitted = "";
        final NpcNavigator.NavSession navSession = new NpcNavigator.NavSession();
    }

    private final Map<String, OdetteProfile> profiles = new ConcurrentHashMap<>();
    private final Map<String, OdetteState> states = new ConcurrentHashMap<>();
    private volatile boolean flagEnabled = false;
    private volatile boolean profilesDirty = false;
    private volatile int encounterChancePct = HoOdettePolicy.DEFAULT_ENCOUNTER_CHANCE_PCT;
    private volatile int declineCooldownDays = 3;
    private volatile int ignoreCooldownDays = 1;
    private volatile int maxPricePct = HoOdettePolicy.DEFAULT_MAX_PRICE_PCT;
    private volatile int maxVillagers = HoOdettePolicy.DEFAULT_MAX_VILLAGERS;
    private volatile List<HoOdettePolicy.TierSpec> tiers = HoOdettePolicy.DEFAULT_TIERS;
    private HumanAiManager manager;
    private MinecraftServer profileServer;
    private long lastGreetingTick = -HoOdettePolicy.GREETING_TICKS;
    private String greetedPlayer = "";

    public void setManager(HumanAiManager manager) {
        this.manager = manager;
        INSTANCE = this;
    }

    public static boolean isBrokerTradeInProgress() {
        return Boolean.TRUE.equals(BROKER_TRADE_ACTIVE.get());
    }

    public static boolean isModMerchantVillager(Villager v) {
        if (v == null) return false;
        for (String tag : v.entityTags()) {
            if ("mc1_npc".equals(tag) || "mc1_role".equals(tag) || tag.startsWith("mc1_role_")) {
                return true;
            }
        }
        return false;
    }

    public static void onRealPlayerVillagerTrade(ServerPlayer sp, Villager v) {
        OdetteBrokerManager inst = INSTANCE;
        if (inst == null || sp == null || v == null || isModMerchantVillager(v)) return;
        if (inst.manager != null && inst.manager.isFakeOrManagedPlayer(sp)) return;
        OdetteProfile p = inst.getOrCreateProfile(sp.getScoreboardName(), sp.getUUID().toString());
        if (!p.everTradedRealVillager) {
            p.everTradedRealVillager = true;
            inst.profilesDirty = true;
        }
        if (!p.activeQuestId.isEmpty() && "villager_trade".equals(p.activeQuestType)) {
            String profKey = BuiltInRegistries.VILLAGER_PROFESSION
                    .getKey(v.getVillagerData().profession().value()).toString().toLowerCase(Locale.ROOT);
            String target = p.activeQuestTarget.trim().toLowerCase(Locale.ROOT);
            boolean matches = target.isEmpty() || "any".equals(target)
                    || profKey.equals(target) || profKey.endsWith(":" + target);
            if (matches && p.activeQuestProgress < p.activeQuestRequired) {
                p.activeQuestProgress++;
                inst.profilesDirty = true;
                HumanAiManager.LOGGER.info(
                        "[MC1-HUMAN-AI] ODETTE_QUEST_PROGRESS {} {} {}/{}",
                        sp.getScoreboardName(), p.activeQuestId, p.activeQuestProgress, p.activeQuestRequired
                );
            }
        }
    }

    public void onPlayerHostileKill(ServerPlayer killer, LivingEntity victim) {
        onPlayerHostileKillInternal(killer, victim, false);
    }

    private void onPlayerHostileKillInternal(ServerPlayer killer, LivingEntity victim, boolean allowFakeForOpTest) {
        if (killer == null || victim == null) return;
        if (victim.entityTags().contains("mc1_from_spawner")) return;
        if (!allowFakeForOpTest && manager != null && manager.isFakeOrManagedPlayer(killer)) return;
        OdetteProfile p = getOrCreateProfile(killer.getScoreboardName(), killer.getUUID().toString());
        if (p.activeQuestId.isEmpty() || !"market_guard".equals(p.activeQuestType)) return;
        WorkerContractManager.WorkerContract c = findContractForOwner(p.playerLower);
        if (c == null || c.zoneMin == null || c.zoneMax == null) return;
        AABB zoneExpanded = new AABB(
                c.zoneMin.getX() - 48, c.zoneMin.getY() - 48, c.zoneMin.getZ() - 48,
                c.zoneMax.getX() + 49, c.zoneMax.getY() + 49, c.zoneMax.getZ() + 49
        );
        if (!zoneExpanded.contains(victim.position())) return;
        if (p.activeQuestProgress < p.activeQuestRequired) {
            p.activeQuestProgress++;
            profilesDirty = true;
            HumanAiManager.LOGGER.info(
                    "[MC1-HUMAN-AI] ODETTE_QUEST_PROGRESS {} {} {}/{}",
                    killer.getScoreboardName(), p.activeQuestId, p.activeQuestProgress, p.activeQuestRequired
            );
        }
    }

    public String testHostileKillNearPlayer(MinecraftServer server, String playerName) {
        if (server == null || manager == null) return "ERR no_server";
        ServerPlayer sp = manager.findOnlinePlayer(server, playerName);
        if (sp == null || sp.isRemoved()) return "ERR offline";
        AABB box = sp.getBoundingBox().inflate(6.0);
        LivingEntity best = null;
        double bestSq = Double.MAX_VALUE;
        for (LivingEntity le : sp.level().getEntitiesOfClass(LivingEntity.class, box)) {
            if (le instanceof net.minecraft.world.entity.monster.Enemy && le.isAlive() && !le.isRemoved()) {
                double d = le.distanceToSqr(sp);
                if (d < bestSq) {
                    bestSq = d;
                    best = le;
                }
            }
        }
        if (best == null) return "ERR no_enemy_near";
        boolean fromSpawner = best.entityTags().contains("mc1_from_spawner");
        onPlayerHostileKillInternal(sp, best, true);
        best.discard();
        return "TEST_KILL fromSpawner=" + fromSpawner + " " + questStatus(sp.getScoreboardName());
    }

    public String setFlag(boolean enabled) {
        this.flagEnabled = enabled;
        return "ODETTE_FLAG=" + enabled;
    }

    public String syncConfig(String spec) {
        if (spec == null || spec.isBlank()) return "ERR empty";
        List<HoOdettePolicy.TierSpec> parsedTiers = new ArrayList<>();
        for (String tok : spec.trim().split("\\s+")) {
            String[] kv = tok.split("=", 2);
            if (kv.length != 2) continue;
            String k = kv[0].trim();
            String v = kv[1].trim();
            try {
                switch (k) {
                    case "chance" -> encounterChancePct = Math.max(0, Math.min(100, Integer.parseInt(v)));
                    case "declineDays" -> declineCooldownDays = Math.max(1, Math.min(30, Integer.parseInt(v)));
                    case "ignoreDays" -> ignoreCooldownDays = Math.max(1, Math.min(30, Integer.parseInt(v)));
                    case "maxPrice" -> maxPricePct = Math.max(100, Math.min(500, Integer.parseInt(v)));
                    case "maxVillagers" -> maxVillagers = Math.max(1, Math.min(200, Integer.parseInt(v)));
                    case "tiers" -> {
                        int idx = 1;
                        for (String tPart : v.split(",")) {
                            String[] nums = tPart.split(":");
                            if (nums.length == 3) {
                                parsedTiers.add(new HoOdettePolicy.TierSpec(
                                        idx++,
                                        Integer.parseInt(nums[0]),
                                        Integer.parseInt(nums[1]),
                                        Integer.parseInt(nums[2])
                                ));
                            }
                        }
                    }
                    default -> { }
                }
            } catch (NumberFormatException ignored) {
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Odette synccfg bad field {}={}", k, v);
            }
        }
        if (!parsedTiers.isEmpty()) {
            if (HoOdettePolicy.validateTiers(parsedTiers)) {
                this.tiers = List.copyOf(parsedTiers);
            } else {
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Odette synccfg rejected invalid tiers, keeping defaults.");
                this.tiers = HoOdettePolicy.DEFAULT_TIERS;
            }
        }
        return String.format(
                Locale.ROOT,
                "ODETTE_CFG chance=%d declineDays=%d ignoreDays=%d maxPrice=%d maxVillagers=%d tiers=%d",
                encounterChancePct, declineCooldownDays, ignoreCooldownDays, maxPricePct, maxVillagers, tiers.size()
        );
    }

    /** While she waits for a player's answer no contract may use her or send her home. */
    public boolean isGreeting(MinecraftServer server, String workerId) {
        return flagEnabled && "odette".equals(workerId)
                && manager.getServerTick() - lastGreetingTick < HoOdettePolicy.GREETING_TICKS
                && manager.findOnlinePlayer(server, workerId) != null;
    }

    /** The player said yes or no, or never answered. */
    private void endGreeting(String playerLower) {
        if (playerLower.equals(greetedPlayer)) {
            lastGreetingTick = -HoOdettePolicy.GREETING_TICKS;
        }
    }

    public String checkEncounter(MinecraftServer server, String playerName, boolean forceRoll) {
        return checkEncounterInternal(server, playerName, forceRoll, false, true);
    }

    public String checkEncounterForOpTest(MinecraftServer server, String playerName, boolean forceRoll) {
        return checkEncounterInternal(server, playerName, forceRoll, true, false);
    }

    private String checkEncounterInternal(
            MinecraftServer server,
            String playerName,
            boolean forceRoll,
            boolean allowFakeForOpTest,
            boolean emitLog
    ) {
        if (server == null || manager == null) return "ERR no_server";
        if (!flagEnabled) return "NO_ENCOUNTER reason=flag_off";
        if (emitLog && manager.findOnlinePlayer(server, "odette") != null) return "NO_ENCOUNTER reason=busy";
        ServerPlayer sp = manager.findOnlinePlayer(server, playerName);
        if (sp == null || sp.isRemoved() || (!allowFakeForOpTest && manager.isFakeOrManagedPlayer(sp))) {
            return "NO_ENCOUNTER reason=offline";
        }
        ServerLevel lvl = sp.level();
        boolean isOverworld = "minecraft:overworld".equals(lvl.dimension().identifier().toString());
        boolean isDay = lvl.isBrightOutside();
        int claimedBeds = countClaimedBeds48(lvl, sp.blockPosition());
        List<Villager> nearbyReal = findRealJobVillagers(lvl, sp.blockPosition(), 16.0);
        boolean nearV = HoOdettePolicy.isNearVillagers(claimedBeds, nearbyReal.size());

        OdetteProfile prof = getOrCreateProfile(sp.getScoreboardName(), sp.getUUID().toString());
        // Latch permanent TRADING gossip unlock from nearby genuine villagers (never traded_with_villager stat!)
        if (!prof.everTradedRealVillager) {
            for (Villager v : findAllRealVillagersInRadius(lvl, sp.blockPosition(), 48.0)) {
                Object2IntMap<GossipType> entries = v.getGossips().getGossipEntries().get(sp.getUUID());
                if (entries != null && entries.getInt(GossipType.TRADING) > 0) {
                    prof.everTradedRealVillager = true;
                    profilesDirty = true;
                    break;
                }
            }
        }
        String actSummary = manager.getPlayerActivitySummary(server, sp.getScoreboardName());
        boolean notAfk = !actSummary.contains("state=AFK") && !actSummary.contains("state=MANUAL_AFK");
        boolean outOfCombat = !manager.isInCombatTicks(sp.getUUID(), 600L);
        boolean noActive = manager.getWorkerManager().contractFor("odette", prof.playerLower) == null; // his own or a friend's
        boolean notTraitor = !sp.entityTags().contains("mc1_traitor");
        double avgMspt = server.getAverageTickTimeNanos() / 1_000_000.0;
        boolean serverNotHeavy = avgMspt < manager.getWorkerManager().getExtraMaxMspt();
        long gt = lvl.getGameTime();

        if (!HoOdettePolicy.canOfferEncounter(
                flagEnabled, isOverworld, isDay, nearV, prof.everTradedRealVillager,
                notAfk, outOfCombat, noActive, notTraitor, serverNotHeavy, gt, prof.cooldownUntilTick
        )) {
            return String.format(
                    Locale.ROOT,
                    "NO_ENCOUNTER flag=%s ow=%s day=%s near=%s(beds=%d,v=%d) traded=%s notAfk=%s ooc=%s free=%s clean=%s light=%s cd=%s",
                    flagEnabled, isOverworld, isDay, nearV, claimedBeds, nearbyReal.size(),
                    prof.everTradedRealVillager, notAfk, outOfCombat, noActive, notTraitor,
                    serverNotHeavy, gt >= prof.cooldownUntilTick
            );
        }
        if (!forceRoll && lvl.getRandom().nextInt(100) >= encounterChancePct) {
            return "NO_ENCOUNTER reason=roll_missed";
        }
        HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        BlockPos p = sp.blockPosition();
        String msg = String.format(
                Locale.ROOT,
                "ENCOUNTER player=%s fee=%d cap=%d tier=%d x=%d y=%d z=%d",
                sp.getScoreboardName(), ts.feePct(), ts.dailyCap(), ts.tier(), p.getX(), p.getY(), p.getZ()
        );
        if (emitLog) {
            lastGreetingTick = manager.getServerTick();
            greetedPlayer = prof.playerLower;
            HumanAiManager.LOGGER.info(
                    "[MC1-HUMAN-AI] ODETTE_ENCOUNTER {} fee={} cap={} tier={} x={} y={} z={}",
                    sp.getScoreboardName(), ts.feePct(), ts.dailyCap(), ts.tier(), p.getX(), p.getY(), p.getZ()
            );
        }
        return msg;
    }

    public String setCooldown(MinecraftServer server, String playerName, String kind) {
        ServerLevel ow = WorkerContractManager.resolveLevelPublic(server, "minecraft:overworld");
        long gt = ow == null ? 0L : ow.getGameTime();
        OdetteProfile prof = getOrCreateProfile(playerName, "");
        long delta = "decline".equalsIgnoreCase(kind)
                ? (declineCooldownDays * HoOdettePolicy.DAY_TICKS)
                : (ignoreCooldownDays * HoOdettePolicy.DAY_TICKS);
        prof.cooldownUntilTick = gt + delta;
        endGreeting(prof.playerLower);
        profilesDirty = true;
        return "ODETTE_COOLDOWN player=" + playerName + " until=" + prof.cooldownUntilTick;
    }

    public String addStockChest(MinecraftServer server, String id, BlockPos pos) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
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
        BlockPos imm = pos.immutable();
        List<BlockPos> halves = lvl != null && lvl.isLoaded(imm) ? chestHalves(lvl, imm) : List.of(imm);
        if (halves.stream().noneMatch(c.odetteStockChests::contains)) {
            c.odetteStockChests.add(imm);
            c.dirty = true;
            manager.getWorkerManager().markDirty();
        }
        rescanNow(c.id);
        return "STOCK_ADDED id=" + c.id + " count=" + c.odetteStockChests.size();
    }

    public String allowItem(String id, String itemId, int reserve) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        String norm = HoOdettePolicy.normalizeItemId(itemId);
        if (norm.isEmpty()) return "ERR bad_item";
        int res = Math.max(0, reserve);
        c.odetteAllowlist.put(norm, res);
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        rescanNow(c.id);
        return "ALLOW_SET id=" + c.id + " item=" + norm + " reserve=" + res;
    }

    public String revokeItem(String id, String itemId) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        String norm = HoOdettePolicy.normalizeItemId(itemId);
        if (c.odetteAllowlist.remove(norm) == null) return "ERR not_allowed item=" + norm;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        rescanNow(c.id);
        return "ALLOW_REVOKED id=" + c.id + " item=" + norm;
    }

    /** Selling rules or chests changed: forget the planned trade and look again on the next tick. */
    private void rescanNow(String contractId) {
        OdetteState st = states.computeIfAbsent(contractId, k -> new OdetteState());
        st.target = null;
        st.nextScanTick = 0L;
    }

    public String setMaxPricePct(String id, int pct) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        c.odetteMaxPricePct = Math.max(100, Math.min(500, pct));
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        rescanNow(c.id);
        return "MAX_PRICE id=" + c.id + " pct=" + c.odetteMaxPricePct;
    }

    public String startContract(MinecraftServer server, String id) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        if (!flagEnabled) return "ERR flag_off";
        if (server != null && c.ownerUuid.isEmpty()) {
            ServerPlayer op = manager.findOnlinePlayer(server, c.ownerName);
            c.ownerUuid = (op != null ? op.getUUID() : UUIDUtil.createOfflinePlayerUUID(c.ownerName)).toString();
        }
        OdetteProfile prof = getOrCreateProfile(c.ownerName, c.ownerUuid);
        if (prof.ownerUuid.isEmpty() && !c.ownerUuid.isEmpty()) {
            prof.ownerUuid = c.ownerUuid;
            profilesDirty = true;
        }
        endGreeting(c.ownerLower);
        c.paused = false;
        c.pauseReason = "";
        c.hasWork = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        rescanNow(c.id);
        states.get(c.id).lastStopReasonEmitted = "";
        return "ODETTE_STARTED id=" + c.id;
    }

    public String setAffinity(String playerName, int points) {
        OdetteProfile prof = getOrCreateProfile(playerName, "");
        prof.affinity = Math.max(0, points);
        profilesDirty = true;
        HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        return "AFFINITY player=" + playerName + " points=" + prof.affinity + " tier=" + ts.tier() + " fee=" + ts.feePct() + " cap=" + ts.dailyCap();
    }

    public String setActiveQuest(String playerName, String questId, String type, String target, int required) {
        OdetteProfile prof = getOrCreateProfile(playerName, "");
        prof.activeQuestId = questId == null ? "" : questId.trim();
        prof.activeQuestType = type == null ? "" : type.trim().toLowerCase(Locale.ROOT);
        prof.activeQuestTarget = target == null ? "" : target.trim().toLowerCase(Locale.ROOT);
        prof.activeQuestRequired = Math.max(1, required);
        prof.activeQuestProgress = 0;
        profilesDirty = true;
        saveProfiles(profileServer);
        return "ODETTE_QUEST_SET player=" + playerName + " qid=" + prof.activeQuestId + " type=" + prof.activeQuestType + " req=" + prof.activeQuestRequired;
    }

    public String completeQuest(String playerName, String questId) {
        if (questId == null || questId.isBlank()) return "ERR empty_qid";
        OdetteProfile prof = getOrCreateProfile(playerName, "");
        if (!prof.completedQuestIds.add(questId.trim())) {
            // A retry after a failed write must not be confirmed before the credit is on disk.
            if (!saveProfiles(profileServer)) return "ERR save_failed qid=" + questId.trim();
            return "QUEST_ALREADY_CREDITED qid=" + questId + " affinity=" + prof.affinity + " feeFree=" + prof.feeFreeRemaining;
        }
        WorkerContractManager.WorkerContract served = manager == null ? null : manager.getWorkerManager().contractFor("odette", prof.playerLower);
        OdetteProfile gains = served == null ? prof : getOrCreateProfile(served.ownerName, served.ownerUuid); // his own, or the friend's whose Odette it is
        HoOdettePolicy.TierSpec cur = HoOdettePolicy.tierForAffinity(gains.affinity, tiers);
        if (cur.tier() >= 5) {
            gains.feeFreeRemaining += HoOdettePolicy.TIER5_QUEST_FEE_FREE_EMERALDS;
        } else {
            gains.affinity = HoOdettePolicy.applyAffinityGain(gains.affinity, HoOdettePolicy.questRewardForTier(cur.tier()));
        }
        if (questId.trim().equals(prof.activeQuestId)) {
            prof.activeQuestId = "";
            prof.activeQuestType = "";
            prof.activeQuestTarget = "";
            prof.activeQuestRequired = 0;
            prof.activeQuestProgress = 0;
        }
        profilesDirty = true;
        if (!saveProfiles(profileServer)) return "ERR save_failed qid=" + questId.trim();
        HoOdettePolicy.TierSpec after = HoOdettePolicy.tierForAffinity(gains.affinity, tiers);
        return String.format(
                Locale.ROOT,
                "QUEST_CREDITED qid=%s affinity=%d tier=%d fee=%d cap=%d feeFree=%d",
                questId.trim(), gains.affinity, after.tier(), after.feePct(), after.dailyCap(), gains.feeFreeRemaining
        );
    }

    public String questStatus(String playerName) {
        OdetteProfile prof = getOrCreateProfile(playerName, "");
        return String.format(
                Locale.ROOT,
                "ODETTE_QUEST player=%s qid=%s type=%s target=%s prog=%d req=%d",
                playerName,
                prof.activeQuestId.isEmpty() ? "none" : prof.activeQuestId,
                prof.activeQuestType.isEmpty() ? "none" : prof.activeQuestType,
                prof.activeQuestTarget.isEmpty() ? "none" : prof.activeQuestTarget,
                prof.activeQuestProgress,
                prof.activeQuestRequired
        );
    }

    public String profileLine(String playerName) {
        OdetteProfile prof = getOrCreateProfile(playerName, "");
        HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        int nextMin = HoOdettePolicy.nextTierMinPoints(prof.affinity, tiers);
        return String.format(
                Locale.ROOT,
                "ODETTE_PROFILE player=%s traded=%s affinity=%d tier=%d fee=%d cap=%d nextMin=%d earnedToday=%d debt=%d feeFree=%d cdUntil=%d",
                playerName, prof.everTradedRealVillager, prof.affinity, ts.tier(), ts.feePct(), ts.dailyCap(),
                nextMin, prof.dailyGrossEarned, prof.feeDebtCents, prof.feeFreeRemaining, prof.cooldownUntilTick
        );
    }

    public String statusLine(MinecraftServer server, String id) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        OdetteProfile prof = getOrCreateProfile(c.ownerName, c.ownerUuid);
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null) {
            rollDailyBucketIfNeeded(prof, lvl.getGameTime());
        }
        HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        return String.format(
                Locale.ROOT,
                "ODETTE id=%s flag=%s affinity=%d tier=%d fee=%d cap=%d earnedToday=%d debt=%d feeFree=%d escrow=%d stocks=%d allows=%d paused=%s reason=%s",
                c.id, flagEnabled, prof.affinity, ts.tier(), ts.feePct(), ts.dailyCap(),
                prof.dailyGrossEarned, prof.feeDebtCents, prof.feeFreeRemaining,
                c.escrow.auditTotalCount(), c.odetteStockChests.size(), c.odetteAllowlist.size(),
                c.paused, c.pauseReason.isEmpty() ? "none" : c.pauseReason
        ) + " done=" + (c.odetteSales.done.isEmpty() ? "none" : c.odetteSales.done)
                + " net=" + c.odetteSales.playerNet + " sold=" + c.odetteSales.goodsText() + goodsLeft(lvl, c);
    }

    /** The owner has heard that the order is done; the next sale begins a new one. */
    public String markReported(String id) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        c.odetteSales.told();
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "ODETTE_REPORTED id=" + c.id;
    }

    /** Why she sells nothing just now, "" while she does. */
    public String idleReason(String contractId) {
        OdetteState st = states.get(contractId);
        return st == null ? "" : st.lastStopReasonEmitted;
    }

    /** Goods above the reserve that wait in the stock chests, or nothing when the chests cannot be counted now. */
    private static String goodsLeft(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (lvl == null || !isStockLoaded(lvl, c) || isStockInUse(lvl, c)) return "";
        Map<String, Integer> stock = countCleanStock(openStockChests(lvl, c));
        int left = 0;
        for (Map.Entry<String, Integer> e : c.odetteAllowlist.entrySet()) {
            left += Math.max(0, stock.getOrDefault(e.getKey(), 0) - e.getValue());
        }
        return " left=" + left;
    }

    public String listVillagerProfessions(MinecraftServer server, String id) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl == null || c.zoneMin == null || c.zoneMax == null) return "VILLAGERS none";
        Set<String> profs = new HashSet<>();
        for (Villager v : findZoneRealVillagers(lvl, c)) {
            profs.add(BuiltInRegistries.VILLAGER_PROFESSION.getKey(v.getVillagerData().profession().value()).toString());
        }
        return profs.isEmpty() ? "VILLAGERS none" : "VILLAGERS " + String.join(",", profs);
    }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null || manager == null) return;
        // Periodic HO.1 self-encounter scan every 60s (1200 ticks)
        if (flagEnabled && serverTick > 0 && serverTick % 1200L == 0L) {
            for (ServerPlayer sp : server.getPlayerList().getPlayers()) {
                if (!manager.isFakeOrManagedPlayer(sp)) {
                    checkEncounter(server, sp.getScoreboardName(), false);
                }
            }
        }
        WorkerContractManager wm = manager.getWorkerManager();
        long nowMs = System.currentTimeMillis();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"odette".equals(c.workerType)) continue;
            OdetteState st = states.computeIfAbsent(c.id, k -> new OdetteState());
            if (manager.getVillagerMoves().isMoving(c)) { // that is paid for: her trade waits
                st.target = null;
                continue;
            }
            if (flagEnabled) {
                long clock = HoOdettePolicy.inactivityClock(c.paused, c.odetteLastSaleMs, nowMs);
                if (clock != c.odetteLastSaleMs) {
                    c.odetteLastSaleMs = clock;
                    c.dirty = true;
                    wm.markDirty();
                }
                if (!c.paused && HoOdettePolicy.shouldSleepForInactivity(c.odetteLastSaleMs, nowMs)) {
                    pause(wm, c, "inactive_7d");
                }
            }
            if (!flagEnabled || c.paused) {
                tickResting(server, wm, c, st, serverTick);
                continue;
            }
            ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
            if (lvl == null || !wm.mayUseChests(lvl, c)) continue;
            OdetteProfile prof = getOrCreateProfile(c.ownerName, c.ownerUuid);
            rollDailyBucketIfNeeded(prof, lvl.getGameTime());
            if (st.lastDayBucket != prof.dailyDayBucket) {
                st.lastDayBucket = prof.dailyDayBucket;
                st.nextScanTick = 0L;
            }
            ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
            if (bot == null || isGreeting(server, c.workerId) || !wm.isActiveTurnForOwner("odette", c.ownerName)) {
                // Contracts waiting for their turn look for work too, so that one without work does not hold the turn
                st.botWasOnline = false;
                st.target = null;
                if (serverTick < st.nextScanTick) continue;
                st.nextScanTick = serverTick + HoOdettePolicy.SCAN_INTERVAL_TICKS;
                boolean canSell = findBestSell(lvl, c, prof) != null;
                boolean visit = !canSell && HoOdettePolicy.shouldVisitToLook(
                        maySellToday(c, prof), isStockLoaded(lvl, c), serverTick - st.lastLookTick);
                setHasWork(wm, c, canSell || visit);
                if ((canSell || visit) && bot == null && wm.isActiveTurnForOwner("odette", c.ownerName)) {
                    if (canSell) st.lastStopReasonEmitted = "";
                    else st.lastLookTick = serverTick;
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} odette", c.workerId, c.ownerName);
                }
                continue;
            }
            if (!st.botWasOnline) {
                st.botWasOnline = true;
                boolean justCameToLook = serverTick - st.lastLookTick < HoOdettePolicy.SCAN_INTERVAL_TICKS;
                st.nextScanTick = justCameToLook || !isStockLoaded(lvl, c) ? serverTick + HoOdettePolicy.ARRIVAL_TICKS : 0L;
            }
            // Flush carried Emerald escrow to paybox first
            if (!flushEscrowToPaybox(lvl, wm, c)) {
                continue;
            }
            if (serverTick - st.lastVillagerTradeTick < HoOdettePolicy.VILLAGER_COOLDOWN_TICKS) {
                continue;
            }
            if (st.target != null && !isReadyToTrade(st.target.villager())) {
                st.target = null;
                st.nextScanTick = serverTick + HoOdettePolicy.VILLAGER_COOLDOWN_TICKS;
            }
            if (serverTick >= st.nextScanTick) {
                st.nextScanTick = serverTick + HoOdettePolicy.SCAN_INTERVAL_TICKS;
                st.lastLookTick = serverTick;
                st.target = findBestSell(lvl, c, prof);
                if (st.target == null && isStockInUse(lvl, c)) {
                    st.nextScanTick = serverTick + HoOdettePolicy.ARRIVAL_TICKS; // somebody is just filling a chest: not "sold out"
                    continue;
                }
                boolean loggedOut = false;
                if (st.target == null) {
                    String reason = classifyNoTradeReason(lvl, c, prof);
                    if (c.odetteSales.finish(reason, isStockLoaded(lvl, c))) {
                        st.lastStopReasonEmitted = ""; // the end of an order is news, whatever was said before
                        c.dirty = true;
                        wm.markDirty();
                    }
                    loggedOut = emitStopAndMaybeLogout(c, st, reason, countRealPlayersOnline(server), serverTick);
                    st.nextScanTick = serverTick + HoOdettePolicy.nextScanDelayTicks(reason, loggedOut);
                }
                setHasWork(wm, c, !loggedOut); // waiting in the village for a restock counts as work
            }
            TradeCandidate cand = st.target;
            if (cand == null) continue;
            st.lastStopReasonEmitted = "";
            double distSq = bot.position().distanceToSqr(cand.villager.position());
            if (distSq > 9.0) {
                manager.getNavigator().stepToward(
                        bot, st.navSession, cand.villager.position(), 2.5, false, false, c.ownerLower, manager, serverTick
                );
                continue;
            }
            // Execute single-tick atomic trade, then look for the next one after the villager cooldown
            st.target = null;
            st.nextScanTick = serverTick + HoOdettePolicy.VILLAGER_COOLDOWN_TICKS;
            if (executeAtomicBrokerTrade(server, lvl, wm, c, prof, cand)) {
                st.lastVillagerTradeTick = serverTick;
                st.navSession.resetPath();
                st.navSession.resetStuck();
                flushEscrowToPaybox(lvl, wm, c);
            }
        }
    }

    private static void setHasWork(WorkerContractManager wm, WorkerContractManager.WorkerContract c, boolean hasWork) {
        if (c.hasWork == hasWork) return;
        c.hasWork = hasWork;
        c.dirty = true;
        wm.markDirty();
    }

    private boolean maySellToday(WorkerContractManager.WorkerContract c, OdetteProfile prof) {
        int cap = HoOdettePolicy.tierForAffinity(prof.affinity, tiers).dailyCap();
        return (cap <= 0 || prof.dailyGrossEarned < cap) && !c.odetteStockChests.isEmpty() && !c.odetteAllowlist.isEmpty();
    }

    private static boolean isStockLoaded(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        return c.odetteStockChests.stream().allMatch(lvl::isLoaded);
    }

    private static boolean isStockInUse(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        return c.odetteStockChests.stream().filter(lvl::isLoaded)
                .anyMatch(p -> chestHalves(lvl, p).stream().anyMatch(h -> isChestOpenedByPlayer(lvl, h)));
    }

    private static void pause(WorkerContractManager wm, WorkerContractManager.WorkerContract c, String reason) {
        c.paused = true;
        c.pauseReason = reason;
        c.dirty = true;
        wm.markDirty();
    }

    /** Paused contract or disabled flag: resume once the paybox has room again, otherwise send the bot home. */
    private void tickResting(
            MinecraftServer server,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            OdetteState st,
            long serverTick
    ) {
        st.target = null;
        if (flagEnabled && HoOdettePolicy.resumesWhenPayboxHasRoom(c.pauseReason) && serverTick >= st.nextPayboxRetryTick) {
            st.nextPayboxRetryTick = serverTick + HoOdettePolicy.SCAN_INTERVAL_TICKS;
            ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
            if (lvl != null && flushEscrowToPaybox(lvl, wm, c)) {
                c.paused = false;
                c.pauseReason = "";
                c.dirty = true;
                wm.markDirty();
                st.nextScanTick = 0L;
                st.lastStopReasonEmitted = "";
                return;
            }
        }
        boolean needed = flagEnabled && wm.allContracts().stream().anyMatch(
                o -> "odette".equals(o.workerType) && !o.paused && o.workerId.equals(c.workerId)
        );
        if (!wm.isSettlingIn(c.workerId) && HoOdettePolicy.shouldLogoutWhilePaused(
                manager.findOnlinePlayer(server, c.workerId) != null, needed,
                serverTick - lastGreetingTick, serverTick - st.lastLogoutEmitTick
        )) {
            emitLogout(c, st, serverTick);
        }
    }

    private void emitLogout(WorkerContractManager.WorkerContract c, OdetteState st, long serverTick) {
        st.lastLogoutEmitTick = serverTick;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} odette", c.workerId, c.ownerName);
    }

    private static boolean isReadyToTrade(Villager v) {
        return !v.isRemoved() && !v.isBaby() && !v.isSleeping() && v.getTradingPlayer() == null;
    }

    private record TradeCandidate(Villager villager, int offerIdx, MerchantOffer offer, Item item, int emeraldsOut) {
    }

    private TradeCandidate findBestSell(ServerLevel lvl, WorkerContractManager.WorkerContract c, OdetteProfile prof) {
        HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        if (ts.dailyCap() > 0 && prof.dailyGrossEarned >= ts.dailyCap()) return null;
        if (c.odetteStockChests.isEmpty() || c.odetteAllowlist.isEmpty()) return null;

        UUID ownerUuid = resolveOwnerUuid(lvl.getServer(), c, prof);
        double heroDiscount = heroDiscount(lvl.getServer(), c);

        // Count total eligible sellable stock per item across unopened stock chests
        List<StockChest> chests = openStockChests(lvl, c);
        if (chests.isEmpty()) return null;
        Map<String, Integer> totalCleanStock = countCleanStock(chests);

        List<TradeCandidate> valid = new ArrayList<>();
        List<HoOdettePolicy.CandidateOffer> sortable = new ArrayList<>();
        for (Villager v : findZoneRealVillagers(lvl, c)) {
            if (!isReadyToTrade(v)) continue;
            MerchantOffers offers = v.getOffers();
            if (offers == null || offers.isEmpty()) continue;
            int ownerRep = (ownerUuid == null) ? 0 : v.getGossips().getReputation(ownerUuid, gt -> true);
            for (int idx = 0; idx < offers.size(); idx++) {
                MerchantOffer offer = offers.get(idx);
                if (offer.isOutOfStock() || offer.getUses() >= offer.getMaxUses()) continue;
                String resId = BuiltInRegistries.ITEM.getKey(offer.getResult().getItem()).toString().toLowerCase(Locale.ROOT);
                boolean hasCostB = offer.getItemCostB().isPresent();
                if (!HoOdettePolicy.isSellOnlyEmeraldOffer(resId, hasCostB)) continue;
                int emOut = offer.getResult().getCount();
                if (!HoOdettePolicy.canEarnGross(prof.dailyGrossEarned, emOut, ts.dailyCap())) continue;
                int baseCount = offer.getBaseCostA().getCount();
                int diff = HoOdettePolicy.computeVanillaSpecialPriceDiff(baseCount, offer.getPriceMultiplier(), ownerRep, heroDiscount);
                int actualCount = HoOdettePolicy.clampModifiedCostCount(
                        baseCount, offer.getDemand(), offer.getPriceMultiplier(), diff, offer.getBaseCostA().getMaxStackSize()
                );
                if (!HoOdettePolicy.isPriceAcceptable(actualCount, baseCount, c.odetteMaxPricePct)) continue;
                Item reqItem = offer.getItemCostA().item().value();
                String reqId = BuiltInRegistries.ITEM.getKey(reqItem).toString().toLowerCase(Locale.ROOT);
                int stock = totalCleanStock.getOrDefault(reqId, 0);
                if (!HoOdettePolicy.isItemEligibleForSale(reqId, false, false, false, false, c.odetteAllowlist, stock, actualCount)) {
                    continue;
                }
                int slotIdx = valid.size();
                valid.add(new TradeCandidate(v, idx, offer, reqItem, emOut));
                sortable.add(new HoOdettePolicy.CandidateOffer(slotIdx, reqId, actualCount, emOut));
            }
        }
        HoOdettePolicy.CandidateOffer best = HoOdettePolicy.pickBestOffer(sortable);
        return best == null ? null : valid.get(best.offerIdx());
    }

    private boolean executeAtomicBrokerTrade(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            OdetteProfile prof,
            TradeCandidate cand
    ) {
        Villager v = cand.villager;
        if (!isReadyToTrade(v)) return false;
        MerchantOffer offer = cand.offer;
        MerchantOffers liveOffers = v.getOffers();
        if (liveOffers == null || cand.offerIdx >= liveOffers.size() || liveOffers.get(cand.offerIdx) != offer) return false;
        if (offer.isOutOfStock() || offer.getUses() >= offer.getMaxUses()) return false;
        HoOdettePolicy.TierSpec prevTier = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        if (!HoOdettePolicy.canEarnGross(prof.dailyGrossEarned, cand.emeraldsOut, prevTier.dailyCap())) return false;

        // The price may have moved while Odette walked here: pay exactly what the owner would pay now.
        UUID ownerUuid = resolveOwnerUuid(server, c, prof);
        int ownerRep = (ownerUuid == null) ? 0 : v.getGossips().getReputation(ownerUuid, gt -> true);
        int savedDiff = offer.getSpecialPriceDiff();
        int baseCount = offer.getBaseCostA().getCount();
        int ownerDiff = HoOdettePolicy.computeVanillaSpecialPriceDiff(
                baseCount, offer.getPriceMultiplier(), ownerRep, heroDiscount(server, c)
        );
        int costCount = HoOdettePolicy.clampModifiedCostCount(
                baseCount, offer.getDemand(), offer.getPriceMultiplier(), ownerDiff, offer.getBaseCostA().getMaxStackSize()
        );
        if (!HoOdettePolicy.isPriceAcceptable(costCount, baseCount, c.odetteMaxPricePct)) return false;

        // Re-verify live stock & remove atomically BEFORE calling notifyTrade!
        List<StockChest> chests = openStockChests(lvl, c);
        String reqId = BuiltInRegistries.ITEM.getKey(cand.item).toString().toLowerCase(Locale.ROOT);
        int totalAvail = countCleanStock(chests).getOrDefault(reqId, 0);
        if (!HoOdettePolicy.isItemEligibleForSale(reqId, false, false, false, false, c.odetteAllowlist, totalAvail, costCount)) {
            return false;
        }
        int remainingToTake = costCount;
        Map<StockChest, List<ItemStack>> taken = new HashMap<>();
        for (StockChest chest : chests) {
            if (remainingToTake <= 0) break;
            List<ItemStack> took = takeCleanItem(chest.cont(), cand.item, remainingToTake);
            if (took.isEmpty()) continue;
            taken.put(chest, took);
            for (ItemStack is : took) remainingToTake -= is.getCount();
            markChest(lvl, chest.halves());
        }
        if (remainingToTake > 0) {
            // Should never happen since totalAvail >= costCount: put the goods back, the escrow keeps any overflow
            for (Map.Entry<StockChest, List<ItemStack>> e : taken.entrySet()) {
                for (ItemStack rem : WorkerContractManager.depositIntoContainerPublic(e.getKey().cont(), e.getValue())) {
                    c.escrow.add(rem);
                }
            }
            c.dirty = true;
            wm.markDirty();
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] ODETTE_STOCK_SHORTFALL id={} item={} rem={}", c.id, reqId, remainingToTake);
            return false;
        }

        BROKER_TRADE_ACTIVE.set(Boolean.TRUE);
        try {
            offer.setSpecialPriceDiff(ownerDiff);
            v.notifyTrade(offer);
        } finally {
            offer.setSpecialPriceDiff(savedDiff);
            BROKER_TRADE_ACTIVE.set(Boolean.FALSE);
        }

        // Exact integer fee split -> playerNet into ItemEscrow, fee Emerald vanished
        HoOdettePolicy.FeeLedger ledger = new HoOdettePolicy.FeeLedger(prof.feeDebtCents, prof.feeFreeRemaining);
        HoOdettePolicy.FeeSplit split = ledger.applyEarnedEmeralds(cand.emeraldsOut, prevTier.feePct());
        prof.feeDebtCents = split.debtAfter();
        prof.feeFreeRemaining = split.feeFreeAfter();
        prof.dailyGrossEarned += cand.emeraldsOut;
        if (split.playerNet() > 0) {
            c.escrow.add(new ItemStack(Items.EMERALD, split.playerNet()));
        }
        long dayB = HoOdettePolicy.dayBucket(lvl.getGameTime());
        int tradeXp = 3 + lvl.getRandom().nextInt(4);
        prof.affinity = HoOdettePolicy.applyAffinityGain(prof.affinity, tradeXp);
        if (prof.dailyBonusDayBucket != dayB) {
            prof.dailyBonusDayBucket = dayB;
            prof.affinity = HoOdettePolicy.applyAffinityGain(prof.affinity, HoOdettePolicy.DAILY_TRADE_AFFINITY_BONUS);
        }
        HoOdettePolicy.TierSpec newTier = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        if (newTier.tier() > prevTier.tier()) {
            HumanAiManager.LOGGER.info(
                    "[MC1-HUMAN-AI] ODETTE_TIER_UP {} tier={} fee={} cap={}",
                    c.ownerName, newTier.tier(), newTier.feePct(), newTier.dailyCap()
            );
        }
        c.odetteSales.sold(reqId, costCount, split.playerNet());
        c.odetteLastSaleMs = System.currentTimeMillis();
        c.dirty = true;
        wm.markDirty();
        profilesDirty = true;
        return true;
    }

    private boolean flushEscrowToPaybox(ServerLevel lvl, WorkerContractManager wm, WorkerContractManager.WorkerContract c) {
        if (c.escrow.isEmpty()) return true;
        List<BlockPos> boxes = c.chests("pay");
        for (BlockPos box : boxes) {
            Container cont = resolveContainer(lvl, box);
            // Compact 9 Emeralds -> 1 Emerald Block when free slots <= 3 (HO.4)
            if (cont == null) continue;
            compactEmeraldsIfTight(cont);
            markChest(lvl, chestHalves(lvl, box));
        }
        String left = WorkerContractManager.putAway(lvl, boxes, c.escrow, c.ownerName);
        if ("wait".equals(left)) return false;
        if ("missing".equals(left)) {
            if (!c.paused) {
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_STOP_REASON {} {} no_paybox", c.workerId, c.ownerName);
            }
            pause(wm, c, "no_paybox");
            return false;
        }
        c.dirty = true;
        wm.markDirty();
        if (left.isEmpty()) return true;
        if (!c.paused) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_PAYBOX_FULL {} {}", c.workerId, c.ownerName);
        }
        pause(wm, c, "paybox_full");
        return false;
    }

    private static void compactEmeraldsIfTight(Container cont) {
        ItemStack plainEmerald = new ItemStack(Items.EMERALD, 1);
        ItemStack plainBlock = new ItemStack(Items.EMERALD_BLOCK, 1);
        int empty = 0;
        int roomInBlockStacks = 0;
        List<Integer> looseSlots = new ArrayList<>();
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack is = cont.getItem(i);
            if (is.isEmpty()) empty++;
            else if (ItemStack.isSameItemSameComponents(is, plainEmerald)) looseSlots.add(i);
            else if (ItemStack.isSameItemSameComponents(is, plainBlock)) roomInBlockStacks += is.getMaxStackSize() - is.getCount();
        }
        if (empty > 3) return;
        int[] looseStacks = looseSlots.stream().mapToInt(i -> cont.getItem(i).getCount()).toArray();
        int blocks = HoOdettePolicy.emeraldBlocksThatFit(looseStacks, empty, roomInBlockStacks);
        if (blocks == 0) return;
        int toRemove = blocks * 9;
        for (int i : looseSlots) {
            ItemStack is = cont.getItem(i);
            int take = Math.min(is.getCount(), toRemove);
            is.shrink(take);
            if (is.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
            toRemove -= take;
        }
        WorkerContractManager.depositIntoContainerPublic(cont, List.of(new ItemStack(Items.EMERALD_BLOCK, blocks)));
    }

    private int countRealPlayersOnline(MinecraftServer server) {
        int count = 0;
        for (ServerPlayer sp : server.getPlayerList().getPlayers()) {
            if (manager == null || !manager.isFakeOrManagedPlayer(sp)) {
                count++;
            }
        }
        return count;
    }

    private String classifyNoTradeReason(ServerLevel lvl, WorkerContractManager.WorkerContract c, OdetteProfile prof) {
        HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        if (ts.dailyCap() > 0 && prof.dailyGrossEarned >= ts.dailyCap()) {
            return "daily_cap";
        }
        if (c.odetteStockChests.isEmpty() || c.odetteAllowlist.isEmpty()) {
            return "no_stock_chest";
        }
        if (c.odetteStockChests.stream().allMatch(p -> WorkerContractManager.isGone(lvl, p))) return "stock_missing";
        Map<String, Integer> totalCleanStock = countCleanStock(openStockChests(lvl, c));
        if (totalCleanStock.isEmpty()) {
            return "no_stock";
        }
        UUID ownerUuid = resolveOwnerUuid(lvl.getServer(), c, prof);
        double heroDiscount = heroDiscount(lvl.getServer(), c);
        boolean goodsLeft = c.odetteAllowlist.entrySet().stream()
                .anyMatch(e -> totalCleanStock.getOrDefault(e.getKey(), 0) > e.getValue());
        boolean buyerInZone = false;
        boolean hasStockedOfferBlockedByVillager = false;
        for (Villager v : findZoneRealVillagers(lvl, c)) {
            if (v.isBaby()) continue;
            MerchantOffers offers = v.getOffers();
            if (offers == null || offers.isEmpty()) continue;
            int ownerRep = (ownerUuid == null) ? 0 : v.getGossips().getReputation(ownerUuid, gt -> true);
            for (MerchantOffer offer : offers) {
                String resId = BuiltInRegistries.ITEM.getKey(offer.getResult().getItem()).toString().toLowerCase(Locale.ROOT);
                if (!HoOdettePolicy.isSellOnlyEmeraldOffer(resId, offer.getItemCostB().isPresent())) continue;
                String reqId = BuiltInRegistries.ITEM.getKey(offer.getItemCostA().item().value()).toString().toLowerCase(Locale.ROOT);
                Integer reserve = c.odetteAllowlist.get(reqId);
                buyerInZone |= reserve != null && totalCleanStock.getOrDefault(reqId, 0) > reserve;
                int emOut = offer.getResult().getCount();
                if (!HoOdettePolicy.canEarnGross(prof.dailyGrossEarned, emOut, ts.dailyCap())) continue;
                int baseCount = offer.getBaseCostA().getCount();
                int diff = HoOdettePolicy.computeVanillaSpecialPriceDiff(baseCount, offer.getPriceMultiplier(), ownerRep, heroDiscount);
                int actualCount = HoOdettePolicy.clampModifiedCostCount(
                        baseCount, offer.getDemand(), offer.getPriceMultiplier(), diff, offer.getBaseCostA().getMaxStackSize()
                );
                if (!HoOdettePolicy.isPriceAcceptable(actualCount, baseCount, c.odetteMaxPricePct)) continue;
                int stock = totalCleanStock.getOrDefault(reqId, 0);
                if (HoOdettePolicy.isItemEligibleForSale(reqId, false, false, false, false, c.odetteAllowlist, stock, actualCount)) {
                    if (v.isSleeping() || v.getTradingPlayer() != null || offer.isOutOfStock() || offer.getUses() >= offer.getMaxUses()) {
                        hasStockedOfferBlockedByVillager = true;
                    }
                }
            }
        }
        return HoOdettePolicy.noTradeReason(hasStockedOfferBlockedByVillager, goodsLeft, buyerInZone);
    }

    /** Returns whether Odette is asked to log out for this reason. */
    private boolean emitStopAndMaybeLogout(
            WorkerContractManager.WorkerContract c,
            OdetteState st,
            String reason,
            int realPlayersOnline,
            long serverTick
    ) {
        boolean firstEmit = !reason.equals(st.lastStopReasonEmitted);
        if (firstEmit) {
            st.lastStopReasonEmitted = reason;
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_STOP_REASON {} {} {}", c.workerId, c.ownerName, reason);
        }
        boolean logout = HoOdettePolicy.shouldLogoutOnStop(reason, realPlayersOnline)
                && !manager.getWorkerManager().isSettlingIn(c.workerId);
        if (logout && (firstEmit || (serverTick - st.lastLogoutEmitTick) >= HoOdettePolicy.SCAN_INTERVAL_TICKS)) {
            emitLogout(c, st, serverTick);
        }
        return logout;
    }

    private double heroDiscount(MinecraftServer server, WorkerContractManager.WorkerContract c) {
        ServerPlayer owner = manager.findOnlinePlayer(server, c.ownerName);
        MobEffectInstance hero = owner == null ? null : owner.getEffect(MobEffects.HERO_OF_THE_VILLAGE);
        return hero == null ? 0.0 : 0.3f + 0.0625f * hero.getAmplifier();
    }

    private void rollDailyBucketIfNeeded(OdetteProfile prof, long gameTime) {
        long bucket = HoOdettePolicy.dayBucket(gameTime);
        if (prof.dailyDayBucket != bucket) {
            prof.dailyDayBucket = bucket;
            prof.dailyGrossEarned = 0;
            profilesDirty = true;
        }
    }

    private int countClaimedBeds48(ServerLevel lvl, BlockPos center) {
        return (int) lvl.getPoiManager().getCountInRange(
                h -> h.is(PoiTypes.HOME), center, 48, PoiManager.Occupancy.IS_OCCUPIED
        );
    }

    private List<Villager> findRealJobVillagers(ServerLevel lvl, BlockPos center, double radius) {
        AABB box = new AABB(center).inflate(radius);
        List<Villager> out = new ArrayList<>();
        for (Villager v : lvl.getEntitiesOfClass(Villager.class, box)) {
            if (v.isRemoved() || v.isBaby() || isModMerchantVillager(v)) continue;
            var prof = v.getVillagerData().profession();
            if (prof.is(VillagerProfession.NONE) || prof.is(VillagerProfession.NITWIT)) continue;
            out.add(v);
        }
        return out;
    }

    private List<Villager> findAllRealVillagersInRadius(ServerLevel lvl, BlockPos center, double radius) {
        AABB box = new AABB(center).inflate(radius);
        List<Villager> out = new ArrayList<>();
        for (Villager v : lvl.getEntitiesOfClass(Villager.class, box)) {
            if (!v.isRemoved() && !isModMerchantVillager(v)) out.add(v);
        }
        return out;
    }

    private List<Villager> findZoneRealVillagers(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (c.zoneMin == null || c.zoneMax == null) return List.of();
        AABB box = new AABB(
                c.zoneMin.getX(), c.zoneMin.getY(), c.zoneMin.getZ(),
                c.zoneMax.getX() + 1, c.zoneMax.getY() + 1, c.zoneMax.getZ() + 1
        );
        List<Villager> out = new ArrayList<>();
        for (Villager v : lvl.getEntitiesOfClass(Villager.class, box)) {
            if (v.isRemoved() || isModMerchantVillager(v)) continue;
            out.add(v);
            if (out.size() >= maxVillagers) break;
        }
        return out;
    }

    private static boolean isCleanSellableStack(ItemStack is) {
        return !is.isEmpty() && ItemStack.isSameItemSameComponents(is, new ItemStack(is.getItem()));
    }

    private record StockChest(Container cont, List<BlockPos> halves) {
    }

    /** Stock chests that can be used right now, a double chest counted once even if both halves are listed. */
    private static List<StockChest> openStockChests(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        List<BlockPos> loaded = c.odetteStockChests.stream().filter(lvl::isLoaded).toList();
        List<StockChest> out = new ArrayList<>();
        for (BlockPos cp : HoOdettePolicy.onePerChest(loaded, p -> chestHalves(lvl, p))) {
            Container cont = resolveContainer(lvl, cp);
            if (cont == null) continue;
            List<BlockPos> halves = chestHalves(lvl, cp);
            if (halves.stream().noneMatch(h -> isChestOpenedByPlayer(lvl, h))) out.add(new StockChest(cont, halves));
        }
        return out;
    }

    private static Map<String, Integer> countCleanStock(List<StockChest> chests) {
        Map<String, Integer> total = new HashMap<>();
        for (StockChest chest : chests) {
            for (int i = 0; i < chest.cont().getContainerSize(); i++) {
                ItemStack is = chest.cont().getItem(i);
                if (isCleanSellableStack(is)) {
                    String iid = BuiltInRegistries.ITEM.getKey(is.getItem()).toString().toLowerCase(Locale.ROOT);
                    total.merge(iid, is.getCount(), Integer::sum);
                }
            }
        }
        return total;
    }

    private static List<ItemStack> takeCleanItem(Container cont, Item item, int need) {
        List<ItemStack> taken = new ArrayList<>();
        int left = need;
        for (int i = 0; i < cont.getContainerSize() && left > 0; i++) {
            ItemStack is = cont.getItem(i);
            if (is.is(item) && isCleanSellableStack(is)) {
                int take = Math.min(is.getCount(), left);
                taken.add(is.copyWithCount(take));
                is.shrink(take);
                if (is.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
                left -= take;
            }
        }
        if (!taken.isEmpty()) cont.setChanged();
        return taken;
    }

    /** Both positions of a double chest, or the position itself. The position must be loaded. */
    private static List<BlockPos> chestHalves(ServerLevel lvl, BlockPos pos) {
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof ChestBlock && bs.getValue(ChestBlock.TYPE) != ChestType.SINGLE) {
            return List.of(pos, pos.relative(ChestBlock.getConnectedDirection(bs)));
        }
        return List.of(pos);
    }

    private static void markChest(ServerLevel lvl, List<BlockPos> halves) {
        for (BlockPos h : halves) SaveGuard.markBlock(lvl, h);
    }

    private static boolean isChestOpenedByPlayer(ServerLevel lvl, BlockPos pos) {
        BlockEntity be = lvl.getBlockEntity(pos);
        if (be instanceof ChestBlockEntity cbe && !cbe.getEntitiesWithContainerOpen().isEmpty()) return true;
        if (be instanceof BarrelBlockEntity bbe && !bbe.getEntitiesWithContainerOpen().isEmpty()) return true;
        return false;
    }

    private static Container resolveContainer(ServerLevel lvl, BlockPos pos) {
        if (lvl == null || pos == null || !lvl.isLoaded(pos)) return null;
        for (BlockPos h : chestHalves(lvl, pos)) {
            if (!lvl.isLoaded(h)) return null;
            if (lvl.getBlockEntity(h) instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) return null;
        }
        BlockEntity be = lvl.getBlockEntity(pos);
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof ChestBlock cb) {
            return ChestBlock.getContainer(cb, bs, lvl, pos, true);
        }
        return (be instanceof Container cont) ? cont : null;
    }

    private UUID resolveOwnerUuid(MinecraftServer server, WorkerContractManager.WorkerContract c, OdetteProfile prof) {
        if (c.ownerUuid != null && !c.ownerUuid.isEmpty()) {
            try { return UUID.fromString(c.ownerUuid); } catch (IllegalArgumentException ignored) { }
        }
        if (prof.ownerUuid != null && !prof.ownerUuid.isEmpty()) {
            try { return UUID.fromString(prof.ownerUuid); } catch (IllegalArgumentException ignored) { }
        }
        ServerPlayer op = manager.findOnlinePlayer(server, c.ownerName);
        if (op != null) {
            c.ownerUuid = op.getUUID().toString();
            prof.ownerUuid = c.ownerUuid;
            profilesDirty = true;
            return op.getUUID();
        }
        return UUIDUtil.createOfflinePlayerUUID(c.ownerName);
    }

    private WorkerContractManager.WorkerContract getOdetteContract(String id) {
        if (manager == null || id == null) return null;
        WorkerContractManager.WorkerContract c = manager.getWorkerManager().getContract(id);
        return (c != null && "odette".equals(c.workerType)) ? c : null;
    }

    private WorkerContractManager.WorkerContract findContractForOwner(String ownerLower) {
        if (manager == null || ownerLower == null) return null;
        for (WorkerContractManager.WorkerContract c : manager.getWorkerManager().allContracts()) {
            if ("odette".equals(c.workerType) && c.ownerLower.equals(ownerLower)) return c;
        }
        return null;
    }

    public OdetteProfile getOrCreateProfile(String playerName, String uuidStr) {
        String key = (playerName == null ? "" : playerName).trim().toLowerCase(Locale.ROOT);
        OdetteProfile prof = profiles.computeIfAbsent(key, OdetteProfile::new);
        if (prof.ownerUuid.isEmpty() && uuidStr != null && !uuidStr.isEmpty()) {
            prof.ownerUuid = uuidStr;
            profilesDirty = true;
        }
        return prof;
    }

    private static Path getProfilesPath(MinecraftServer server) {
        return server.getWorldPath(LevelResource.ROOT).resolve("data").resolve("mc1_odette_profiles.dat");
    }

    public synchronized void loadProfiles(MinecraftServer server) {
        if (server == null) return;
        profileServer = server;
        Path target = getProfilesPath(server);
        try {
            if (!Files.exists(target)) return;
            CompoundTag root = NbtIo.readCompressed(target, NbtAccounter.unlimitedHeap());
            ListTag list = root.getList("profiles").orElse(new ListTag());
            profiles.clear();
            for (int i = 0; i < list.size(); i++) {
                CompoundTag t = list.getCompound(i).orElse(null);
                if (t == null) continue;
                String pl = t.getString("playerLower").orElse("");
                if (pl.isEmpty()) continue;
                OdetteProfile p = new OdetteProfile(pl);
                p.ownerUuid = t.getString("ownerUuid").orElse("");
                p.everTradedRealVillager = t.getBoolean("everTraded").orElse(false);
                p.affinity = t.getInt("affinity").orElse(0);
                p.feeDebtCents = t.getInt("feeDebtCents").orElse(0);
                p.feeFreeRemaining = t.getInt("feeFreeRemaining").orElse(0);
                p.dailyDayBucket = t.getLong("dailyDayBucket").orElse(-1L);
                p.dailyGrossEarned = t.getInt("dailyGrossEarned").orElse(0);
                p.dailyBonusDayBucket = t.getLong("dailyBonusDayBucket").orElse(-1L);
                p.cooldownUntilTick = t.getLong("cooldownUntilTick").orElse(0L);
                p.activeQuestId = t.getString("activeQuestId").orElse("");
                p.activeQuestType = t.getString("activeQuestType").orElse("");
                p.activeQuestTarget = t.getString("activeQuestTarget").orElse("");
                p.activeQuestRequired = t.getInt("activeQuestRequired").orElse(0);
                p.activeQuestProgress = t.getInt("activeQuestProgress").orElse(0);
                ListTag qids = t.getList("completedQuestIds").orElse(new ListTag());
                for (int q = 0; q < qids.size(); q++) {
                    qids.getString(q).ifPresent(p.completedQuestIds::add);
                }
                profiles.put(pl, p);
            }
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] Loaded {} persisted Odette profiles.", profiles.size());
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading Odette profiles: {}", ex.toString());
            // Keep the unreadable file: the next save would otherwise replace everyone's affinity with nothing.
            try {
                Files.move(target, target.resolveSibling(target.getFileName() + ".corrupt-" + System.currentTimeMillis()));
            } catch (java.io.IOException moveEx) {
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Could not keep a copy of the unreadable Odette profiles: {}", moveEx.toString());
            }
        }
    }

    public synchronized boolean saveProfiles(MinecraftServer server) {
        if (server == null || !profilesDirty) return true;
        try {
            Path target = getProfilesPath(server);
            Files.createDirectories(target.getParent());
            Path tmp = target.resolveSibling(target.getFileName().toString() + ".tmp");
            CompoundTag root = new CompoundTag();
            ListTag list = new ListTag();
            for (OdetteProfile p : profiles.values()) {
                CompoundTag t = new CompoundTag();
                t.putString("playerLower", p.playerLower);
                t.putString("ownerUuid", p.ownerUuid);
                t.putBoolean("everTraded", p.everTradedRealVillager);
                t.putInt("affinity", p.affinity);
                t.putInt("feeDebtCents", p.feeDebtCents);
                t.putInt("feeFreeRemaining", p.feeFreeRemaining);
                t.putLong("dailyDayBucket", p.dailyDayBucket);
                t.putInt("dailyGrossEarned", p.dailyGrossEarned);
                t.putLong("dailyBonusDayBucket", p.dailyBonusDayBucket);
                t.putLong("cooldownUntilTick", p.cooldownUntilTick);
                t.putString("activeQuestId", p.activeQuestId);
                t.putString("activeQuestType", p.activeQuestType);
                t.putString("activeQuestTarget", p.activeQuestTarget);
                t.putInt("activeQuestRequired", p.activeQuestRequired);
                t.putInt("activeQuestProgress", p.activeQuestProgress);
                ListTag qids = new ListTag();
                for (String qid : p.completedQuestIds) qids.add(StringTag.valueOf(qid));
                t.put("completedQuestIds", qids);
                list.add(t);
            }
            root.put("profiles", list);
            NbtIo.writeCompressed(root, tmp);
            try {
                Files.move(tmp, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            } catch (AtomicMoveNotSupportedException ignored) {
                Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING);
            }
            profilesDirty = false;
            return true;
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed saving Odette profiles: {}", ex.toString());
            return false;
        }
    }
}
