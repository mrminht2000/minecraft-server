package dev.nguyenngocminh.mc1.humanai;

import it.unimi.dsi.fastutil.objects.Object2IntMap;
import net.minecraft.core.BlockPos;
import net.minecraft.core.UUIDUtil;
import net.minecraft.core.component.DataComponents;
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
        long lastWakeEmitTick = -1000L;
        long lastLogoutEmitTick = -10000L;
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
        boolean noActive = (findContractForOwner(prof.playerLower) == null);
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
        if (!c.odetteStockChests.contains(imm)) {
            c.odetteStockChests.add(imm);
            c.dirty = true;
            manager.getWorkerManager().markDirty();
        }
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
        return "ALLOW_SET id=" + c.id + " item=" + norm + " reserve=" + res;
    }

    public String setMaxPricePct(String id, int pct) {
        WorkerContractManager.WorkerContract c = getOdetteContract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        c.odetteMaxPricePct = Math.max(100, Math.min(500, pct));
        c.dirty = true;
        manager.getWorkerManager().markDirty();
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
        c.paused = false;
        c.pauseReason = "";
        c.hasWork = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        OdetteState st = states.computeIfAbsent(c.id, k -> new OdetteState());
        st.lastStopReasonEmitted = "";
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
        return "ODETTE_QUEST_SET player=" + playerName + " qid=" + prof.activeQuestId + " type=" + prof.activeQuestType + " req=" + prof.activeQuestRequired;
    }

    public String completeQuest(String playerName, String questId) {
        if (questId == null || questId.isBlank()) return "ERR empty_qid";
        OdetteProfile prof = getOrCreateProfile(playerName, "");
        if (!prof.completedQuestIds.add(questId.trim())) {
            return "QUEST_ALREADY_CREDITED qid=" + questId + " affinity=" + prof.affinity + " feeFree=" + prof.feeFreeRemaining;
        }
        HoOdettePolicy.TierSpec cur = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        if (cur.tier() >= 5) {
            prof.feeFreeRemaining += HoOdettePolicy.TIER5_QUEST_FEE_FREE_EMERALDS;
        } else {
            prof.affinity = HoOdettePolicy.applyAffinityGain(prof.affinity, HoOdettePolicy.questRewardForTier(cur.tier()));
        }
        if (questId.trim().equals(prof.activeQuestId)) {
            prof.activeQuestId = "";
            prof.activeQuestType = "";
            prof.activeQuestTarget = "";
            prof.activeQuestRequired = 0;
            prof.activeQuestProgress = 0;
        }
        profilesDirty = true;
        HoOdettePolicy.TierSpec after = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        return String.format(
                Locale.ROOT,
                "QUEST_CREDITED qid=%s affinity=%d tier=%d fee=%d cap=%d feeFree=%d",
                questId.trim(), prof.affinity, after.tier(), after.feePct(), after.dailyCap(), prof.feeFreeRemaining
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
        );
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
        if (server == null || manager == null || !flagEnabled) return;
        // Periodic HO.1 self-encounter scan every 60s (1200 ticks)
        if (serverTick > 0 && serverTick % 1200L == 0L) {
            for (ServerPlayer sp : server.getPlayerList().getPlayers()) {
                if (!manager.isFakeOrManagedPlayer(sp)) {
                    checkEncounter(server, sp.getScoreboardName(), false);
                }
            }
        }
        WorkerContractManager wm = manager.getWorkerManager();
        long nowMs = System.currentTimeMillis();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"odette".equals(c.workerType) || c.paused) continue;
            if (HoOdettePolicy.shouldSleepForInactivity(c.odetteLastSaleMs, nowMs)) {
                c.paused = true;
                c.pauseReason = "inactive_7d";
                c.dirty = true;
                wm.markDirty();
                continue;
            }
            if (!wm.isActiveTurnForOwner("odette", c.ownerName)) continue;
            ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
            if (lvl == null) continue;
            OdetteProfile prof = getOrCreateProfile(c.ownerName, c.ownerUuid);
            rollDailyBucketIfNeeded(prof, lvl.getGameTime());
            OdetteState st = states.computeIfAbsent(c.id, k -> new OdetteState());
            ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
            if (bot == null) {
                long wakeInterval = "villagers_out_of_stock".equals(st.lastStopReasonEmitted) ? 12_000L : 600L;
                if (serverTick - st.lastWakeEmitTick >= wakeInterval && hasAnyEligibleSell(lvl, c, prof) != null) {
                    st.lastWakeEmitTick = serverTick;
                    st.lastStopReasonEmitted = "";
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} odette", c.workerId, c.ownerName);
                }
                continue;
            }
            // Flush carried Emerald escrow to paybox first
            if (!c.escrow.isEmpty()) {
                if (!flushEscrowToPaybox(lvl, wm, c)) {
                    continue;
                }
            }
            if (serverTick - st.lastVillagerTradeTick < HoOdettePolicy.VILLAGER_COOLDOWN_TICKS) {
                continue;
            }
            int realOnline = countRealPlayersOnline(server);
            HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
            if (ts.dailyCap() > 0 && prof.dailyGrossEarned >= ts.dailyCap()) {
                emitStopAndMaybeLogout(c, st, "daily_cap", realOnline, serverTick);
                continue;
            }
            TradeCandidate cand = hasAnyEligibleSell(lvl, c, prof);
            if (cand == null) {
                String reason = classifyNoTradeReason(lvl, c, prof);
                emitStopAndMaybeLogout(c, st, reason, realOnline, serverTick);
                continue;
            }
            st.lastStopReasonEmitted = "";
            double distSq = bot.position().distanceToSqr(cand.villager.position());
            if (distSq > 9.0) {
                manager.getNavigator().stepToward(
                        bot, st.navSession, cand.villager.position(), 2.5, false, false, c.ownerLower, manager, serverTick
                );
                continue;
            }
            // Execute single-tick atomic trade
            if (executeAtomicBrokerTrade(server, lvl, wm, c, prof, cand)) {
                st.lastVillagerTradeTick = serverTick;
                st.navSession.resetPath();
                st.navSession.resetStuck();
                flushEscrowToPaybox(lvl, wm, c);
            }
        }
    }

    private record TradeCandidate(Villager villager, int offerIdx, MerchantOffer offer, BlockPos chestPos, Item item, int costCount, int emeraldsOut) {
    }

    private TradeCandidate hasAnyEligibleSell(ServerLevel lvl, WorkerContractManager.WorkerContract c, OdetteProfile prof) {
        HoOdettePolicy.TierSpec ts = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        if (ts.dailyCap() > 0 && prof.dailyGrossEarned >= ts.dailyCap()) return null;
        if (c.odetteStockChests.isEmpty() || c.odetteAllowlist.isEmpty()) return null;

        UUID ownerUuid = resolveOwnerUuid(lvl.getServer(), c, prof);
        ServerPlayer ownerOnline = manager.findOnlinePlayer(lvl.getServer(), c.ownerName);
        double heroDiscount = 0.0;
        if (ownerOnline != null) {
            MobEffectInstance hero = ownerOnline.getEffect(MobEffects.HERO_OF_THE_VILLAGE);
            if (hero != null) {
                heroDiscount = 0.3f + 0.0625f * hero.getAmplifier();
            }
        }

        // Count total eligible sellable stock per item across unopened stock chests
        Map<String, Integer> totalCleanStock = new HashMap<>();
        List<BlockPos> openableChests = new ArrayList<>();
        for (BlockPos cp : c.odetteStockChests) {
            if (!lvl.isLoaded(cp) || isChestOpenedByPlayer(lvl, cp)) continue;
            Container cont = resolveContainer(lvl, cp);
            if (cont == null) continue;
            openableChests.add(cp);
            for (int i = 0; i < cont.getContainerSize(); i++) {
                ItemStack is = cont.getItem(i);
                if (isCleanSellableStack(is)) {
                    String iid = BuiltInRegistries.ITEM.getKey(is.getItem()).toString().toLowerCase(Locale.ROOT);
                    totalCleanStock.merge(iid, is.getCount(), Integer::sum);
                }
            }
        }
        if (openableChests.isEmpty()) return null;

        List<TradeCandidate> valid = new ArrayList<>();
        List<HoOdettePolicy.CandidateOffer> sortable = new ArrayList<>();
        for (Villager v : findZoneRealVillagers(lvl, c)) {
            if (v.isBaby() || v.isSleeping() || v.getTradingPlayer() != null) continue;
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
                BlockPos srcChest = openableChests.get(0);
                int slotIdx = valid.size();
                valid.add(new TradeCandidate(v, idx, offer, srcChest, reqItem, actualCount, emOut));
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
        if (v.isRemoved() || v.isBaby() || v.isSleeping() || v.getTradingPlayer() != null) return false;
        MerchantOffer offer = cand.offer;
        if (offer.isOutOfStock() || offer.getUses() >= offer.getMaxUses()) return false;
        HoOdettePolicy.TierSpec prevTier = HoOdettePolicy.tierForAffinity(prof.affinity, tiers);
        if (!HoOdettePolicy.canEarnGross(prof.dailyGrossEarned, cand.emeraldsOut, prevTier.dailyCap())) return false;

        // Re-verify live stock & remove atomically BEFORE calling notifyTrade!
        int remainingToTake = cand.costCount;
        List<BlockPos> validChests = new ArrayList<>();
        int totalAvail = 0;
        for (BlockPos cp : c.odetteStockChests) {
            if (!lvl.isLoaded(cp) || isChestOpenedByPlayer(lvl, cp)) continue;
            Container cont = resolveContainer(lvl, cp);
            if (cont == null) continue;
            validChests.add(cp);
            totalAvail += countCleanItem(cont, cand.item);
        }
        String reqId = BuiltInRegistries.ITEM.getKey(cand.item).toString().toLowerCase(Locale.ROOT);
        if (!HoOdettePolicy.isItemEligibleForSale(reqId, false, false, false, false, c.odetteAllowlist, totalAvail, cand.costCount)) {
            return false;
        }
        for (BlockPos cp : validChests) {
            if (remainingToTake <= 0) break;
            Container cont = resolveContainer(lvl, cp);
            if (cont == null) continue;
            int took = takeCleanItem(cont, cand.item, remainingToTake);
            if (took > 0) {
                SaveGuard.markBlock(lvl, cp);
                remainingToTake -= took;
            }
        }
        if (remainingToTake > 0) {
            // Defensive rollback impossible without partial list; should never trigger since totalAvail >= costCount
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] ODETTE_STOCK_SHORTFALL id={} item={} rem={}", c.id, reqId, remainingToTake);
            return false;
        }

        UUID ownerUuid = resolveOwnerUuid(server, c, prof);
        ServerPlayer ownerOnline = manager.findOnlinePlayer(server, c.ownerName);
        int ownerRep = (ownerUuid == null) ? 0 : v.getGossips().getReputation(ownerUuid, gt -> true);
        double heroDiscount = 0.0;
        if (ownerOnline != null) {
            MobEffectInstance hero = ownerOnline.getEffect(MobEffects.HERO_OF_THE_VILLAGE);
            if (hero != null) {
                heroDiscount = 0.3f + 0.0625f * hero.getAmplifier();
            }
        }
        int savedDiff = offer.getSpecialPriceDiff();
        int ownerDiff = HoOdettePolicy.computeVanillaSpecialPriceDiff(
                offer.getBaseCostA().getCount(), offer.getPriceMultiplier(), ownerRep, heroDiscount
        );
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
        c.odetteLastSaleMs = System.currentTimeMillis();
        c.dirty = true;
        wm.markDirty();
        profilesDirty = true;
        return true;
    }

    private boolean flushEscrowToPaybox(ServerLevel lvl, WorkerContractManager wm, WorkerContractManager.WorkerContract c) {
        if (c.escrow.isEmpty()) return true;
        if (c.payChestPos == null || !lvl.isLoaded(c.payChestPos)) return false;
        Container cont = resolveContainer(lvl, c.payChestPos);
        if (cont == null) return false;
        // Compact 9 Emeralds -> 1 Emerald Block when free slots <= 3 (HO.4)
        compactEmeraldsIfTight(cont);
        List<ItemStack> left = WorkerContractManager.depositIntoContainerPublic(cont, c.escrow.drainAll());
        SaveGuard.markBlock(lvl, c.payChestPos);
        if (!left.isEmpty()) {
            for (ItemStack rem : left) c.escrow.add(rem);
            c.paused = true;
            c.pauseReason = "paybox_full";
            c.dirty = true;
            wm.markDirty();
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_PAYBOX_FULL {} {}", c.workerId, c.ownerName);
            return false;
        }
        c.dirty = true;
        wm.markDirty();
        return true;
    }

    private static void compactEmeraldsIfTight(Container cont) {
        int empty = 0;
        int looseTotal = 0;
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack is = cont.getItem(i);
            if (is.isEmpty()) empty++;
            else if (is.is(Items.EMERALD)) looseTotal += is.getCount();
        }
        if (empty > 3 || looseTotal < 9) return;
        int blocks = looseTotal / 9;
        int toRemove = blocks * 9;
        for (int i = 0; i < cont.getContainerSize() && toRemove > 0; i++) {
            ItemStack is = cont.getItem(i);
            if (is.is(Items.EMERALD)) {
                int take = Math.min(is.getCount(), toRemove);
                is.shrink(take);
                if (is.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
                toRemove -= take;
            }
        }
        cont.setChanged();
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
        Map<String, Integer> totalCleanStock = new HashMap<>();
        for (BlockPos cp : c.odetteStockChests) {
            if (!lvl.isLoaded(cp) || isChestOpenedByPlayer(lvl, cp)) continue;
            Container cont = resolveContainer(lvl, cp);
            if (cont == null) continue;
            for (int i = 0; i < cont.getContainerSize(); i++) {
                ItemStack is = cont.getItem(i);
                if (isCleanSellableStack(is)) {
                    String iid = BuiltInRegistries.ITEM.getKey(is.getItem()).toString().toLowerCase(Locale.ROOT);
                    totalCleanStock.merge(iid, is.getCount(), Integer::sum);
                }
            }
        }
        if (totalCleanStock.isEmpty()) {
            return "no_stock";
        }
        UUID ownerUuid = resolveOwnerUuid(lvl.getServer(), c, prof);
        ServerPlayer ownerOnline = manager.findOnlinePlayer(lvl.getServer(), c.ownerName);
        double heroDiscount = 0.0;
        if (ownerOnline != null) {
            MobEffectInstance hero = ownerOnline.getEffect(MobEffects.HERO_OF_THE_VILLAGE);
            if (hero != null) heroDiscount = 0.3f + 0.0625f * hero.getAmplifier();
        }
        boolean hasStockedOfferBlockedByVillager = false;
        for (Villager v : findZoneRealVillagers(lvl, c)) {
            if (v.isBaby()) continue;
            MerchantOffers offers = v.getOffers();
            if (offers == null || offers.isEmpty()) continue;
            int ownerRep = (ownerUuid == null) ? 0 : v.getGossips().getReputation(ownerUuid, gt -> true);
            for (MerchantOffer offer : offers) {
                String resId = BuiltInRegistries.ITEM.getKey(offer.getResult().getItem()).toString().toLowerCase(Locale.ROOT);
                if (!HoOdettePolicy.isSellOnlyEmeraldOffer(resId, offer.getItemCostB().isPresent())) continue;
                int emOut = offer.getResult().getCount();
                if (!HoOdettePolicy.canEarnGross(prof.dailyGrossEarned, emOut, ts.dailyCap())) continue;
                int baseCount = offer.getBaseCostA().getCount();
                int diff = HoOdettePolicy.computeVanillaSpecialPriceDiff(baseCount, offer.getPriceMultiplier(), ownerRep, heroDiscount);
                int actualCount = HoOdettePolicy.clampModifiedCostCount(
                        baseCount, offer.getDemand(), offer.getPriceMultiplier(), diff, offer.getBaseCostA().getMaxStackSize()
                );
                if (!HoOdettePolicy.isPriceAcceptable(actualCount, baseCount, c.odetteMaxPricePct)) continue;
                String reqId = BuiltInRegistries.ITEM.getKey(offer.getItemCostA().item().value()).toString().toLowerCase(Locale.ROOT);
                int stock = totalCleanStock.getOrDefault(reqId, 0);
                if (HoOdettePolicy.isItemEligibleForSale(reqId, false, false, false, false, c.odetteAllowlist, stock, actualCount)) {
                    if (v.isSleeping() || v.getTradingPlayer() != null || offer.isOutOfStock() || offer.getUses() >= offer.getMaxUses()) {
                        hasStockedOfferBlockedByVillager = true;
                    }
                }
            }
        }
        return hasStockedOfferBlockedByVillager ? "villagers_out_of_stock" : "no_stock";
    }

    private void emitStopAndMaybeLogout(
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
        if (c.escrow.isEmpty() && HoOdettePolicy.shouldLogoutOnStop(reason, realPlayersOnline)) {
            if (firstEmit || (serverTick - st.lastLogoutEmitTick) >= 1200L) {
                st.lastLogoutEmitTick = serverTick;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} odette", c.workerId, c.ownerName);
            }
        }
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
        return !is.isEmpty()
                && !is.isEnchanted()
                && !is.isDamaged()
                && !is.has(DataComponents.CUSTOM_NAME)
                && !is.has(DataComponents.CONTAINER)
                && !is.has(DataComponents.BUNDLE_CONTENTS);
    }

    private static int countCleanItem(Container cont, Item item) {
        int total = 0;
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack is = cont.getItem(i);
            if (is.is(item) && isCleanSellableStack(is)) total += is.getCount();
        }
        return total;
    }

    private static int takeCleanItem(Container cont, Item item, int need) {
        int taken = 0;
        for (int i = 0; i < cont.getContainerSize() && taken < need; i++) {
            ItemStack is = cont.getItem(i);
            if (is.is(item) && isCleanSellableStack(is)) {
                int take = Math.min(is.getCount(), need - taken);
                is.shrink(take);
                if (is.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
                taken += take;
            }
        }
        if (taken > 0) cont.setChanged();
        return taken;
    }

    private static boolean isChestOpenedByPlayer(ServerLevel lvl, BlockPos pos) {
        BlockEntity be = lvl.getBlockEntity(pos);
        if (be instanceof ChestBlockEntity cbe && !cbe.getEntitiesWithContainerOpen().isEmpty()) return true;
        if (be instanceof BarrelBlockEntity bbe && !bbe.getEntitiesWithContainerOpen().isEmpty()) return true;
        return false;
    }

    private static Container resolveContainer(ServerLevel lvl, BlockPos pos) {
        if (lvl == null || pos == null || !lvl.isLoaded(pos)) return null;
        BlockEntity be = lvl.getBlockEntity(pos);
        if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) return null;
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
        try {
            Path target = getProfilesPath(server);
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
