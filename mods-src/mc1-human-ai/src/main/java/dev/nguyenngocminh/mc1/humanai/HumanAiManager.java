package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.helpers.EntityPlayerActionPack;
import carpet.patches.EntityPlayerMPFake;
import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.protocol.game.ClientboundRemoveMobEffectPacket;
import net.minecraft.network.protocol.game.ClientboundUpdateMobEffectPacket;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.DamageTypeTags;
import net.minecraft.tags.FluidTags;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.ai.attributes.AttributeInstance;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.TamableAnimal;
import net.minecraft.world.entity.monster.Creeper;
import net.minecraft.world.entity.npc.villager.Villager;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.component.SwingAnimation;
import net.minecraft.world.item.enchantment.EnchantmentHelper;
import net.minecraft.world.item.enchantment.Enchantments;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.chunk.LevelChunk;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.portal.TeleportTransition;
import net.minecraft.world.phys.EntityHitResult;
import net.minecraft.world.phys.Vec3;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;

/**
 * Manages all active human-like AI Fake Players, 20 TPS chat bubbles, Squad coordination,
 * real Combat Telemetry (`MATCH_REPORT` + `NPC_VICTORY`), instant self-defense hooks,
 * and loot-safe death handling.
 */
public final class HumanAiManager {

    private static final boolean COMPANION_PVP_ENABLED = ModConfig.on("MC1_COMPANION_PVP");
    private volatile boolean companionV2Enabled = false;

    public static boolean isCompanionPvpEnabled() {
        return COMPANION_PVP_ENABLED;
    }

    public boolean isCompanionV2Enabled() {
        return companionV2Enabled;
    }

    public String setCompanionV2Flag(boolean enabled) {
        this.companionV2Enabled = enabled;
        return "COMPANIONV2_FLAG=" + enabled;
    }

    public static final Logger LOGGER = KeyedLog.wrap(LoggerFactory.getLogger("mc1-human-ai"), PlayerEvents.KEY);

    private static final class TrackedBubble {
        final String hostKey;
        final String bubbleTag;
        UUID hostUuid;
        UUID bubbleUuid;
        int remainingTicks;

        TrackedBubble(String hostKey, UUID hostUuid, String bubbleTag, UUID bubbleUuid, int remainingTicks) {
            this.hostKey = hostKey;
            this.hostUuid = hostUuid;
            this.bubbleTag = bubbleTag;
            this.bubbleUuid = bubbleUuid;
            this.remainingTicks = remainingTicks;
        }
    }

    private static final class TrackedTempBlock {
        final ServerLevel level;
        final BlockPos pos;
        final BlockState placedState;
        final BlockState replacedState;
        int remainingTicks;

        TrackedTempBlock(ServerLevel level, BlockPos pos, BlockState placedState, BlockState replacedState, int remainingTicks) {
            this.replacedState = replacedState;
            this.level = level;
            this.pos = pos.immutable();
            this.placedState = placedState;
            this.remainingTicks = remainingTicks;
        }
    }

    private static final class TrackedGodHover {
        final String botName;
        UUID summonerUuid;
        String summonerName;
        HpGodHoverPolicy.GodMode baseMode = HpGodHoverPolicy.GodMode.HOVER;
        HpGodHoverPolicy.GodMode mode = HpGodHoverPolicy.GodMode.HOVER;
        double anchorX;
        double anchorY;
        double anchorZ;
        double posX;
        double posY;
        double posZ;
        double driftGoalX;
        double driftGoalZ;
        double vx;
        double vz;
        int driftPauseTicks;
        int talkingTicks;
        UUID talkSpeakerUuid;
        long lastVanishTick = -10000L;
        int vanishTicksRemaining;
        double vanishDestX;
        double vanishDestY;
        double vanishDestZ;
        boolean hasAnchor;
        int blockedTicks;

        TrackedGodHover(String botName, UUID summonerUuid, String summonerName) {
            this.botName = botName;
            this.summonerUuid = summonerUuid;
            this.summonerName = summonerName;
        }
    }

    private static final class MerchantWalkState {
        UUID targetUuid;
        int remainingTicks;
        final NpcNavigator.NavSession nav = new NpcNavigator.NavSession();

        MerchantWalkState(UUID targetUuid, int remainingTicks, Vec3 startPos) {
            this.targetUuid = targetUuid;
            this.remainingTicks = remainingTicks;
            this.nav.lastPos = startPos;
            this.nav.stuckAnchorPos = startPos;
        }
    }

    private static final class TrackedGodTrail {
        final String playerName;
        final double targetX;
        final double targetZ;
        final String label;
        int remainingTicks;

        TrackedGodTrail(String playerName, double targetX, double targetZ, String label, int remainingTicks) {
            this.playerName = playerName;
            this.targetX = targetX;
            this.targetZ = targetZ;
            this.label = label;
            this.remainingTicks = remainingTicks;
        }
    }

    private static final class PlayerActivity {
        Vec3 exactPos;
        float yaw;
        float pitch;
        long lastMoveTick;
        long lastLookTick;
        Vec3 anchorPos;
        long anchorSinceTick;
        long lastChatTick;
        long lastDealtNpcDmgTick = -999999L;
        boolean manualAfk;
        Vec3 manualAfkPos;
        long manualAfkCooldownUntilTick = -999999L;
        boolean afkWarmupPending;
        long afkWarmupDoneTick;
        Vec3 afkWarmupPos;
        boolean inSanctuary;
        BlockPos nearestBell;
        final BellZonePolicy bellZone = new BellZonePolicy();
        long lastAfkHintTick = -999999L;

        PlayerActivity(Vec3 pos, float yaw, float pitch, long tick) {
            this.exactPos = pos;
            this.yaw = yaw;
            this.pitch = pitch;
            this.lastMoveTick = tick;
            this.lastLookTick = tick;
            this.anchorPos = pos;
            this.anchorSinceTick = tick;
            this.lastChatTick = tick;
        }
    }

    private static final class NpcNavState {
        final NpcWaterHelper.WaterTracker waterTracker = new NpcWaterHelper.WaterTracker();
        long lastTeleportTick = -100000L;
        HpBlinkPolicy.TeleportMove lastTeleportMove = HpBlinkPolicy.TeleportMove.NONE;
        boolean waterGuardActive = false;
        boolean wasSwimming = false;
        long lastInWaterTick = -100000L;
        int idleSubmergedTicks = 0;
        long lastWalkTick = -100000L;
        long lastJobProgressTick = -100000L;
        int lastJobUnits = -1;
    }

    private final Map<String, HumanAiState> active = new ConcurrentHashMap<>();
    private final Map<String, NpcNavState> npcNavStates = new ConcurrentHashMap<>();
    private final Map<UUID, PlayerActivity> playerActivities = new ConcurrentHashMap<>();
    private final Map<String, TrackedBubble> bubbles = new ConcurrentHashMap<>();
    private final Map<String, TrackedGodHover> godHovers = new ConcurrentHashMap<>();
    private final Map<String, TrackedGodTrail> godTrails = new ConcurrentHashMap<>();
    private final Map<UUID, Long> playerLastCombatTick = new ConcurrentHashMap<>();
    private final Map<UUID, Long> playerLastBarkTick = new ConcurrentHashMap<>();
    private final Map<UUID, Long> playerLastNpcChatTick = new ConcurrentHashMap<>();
    private final Set<String> secondWindArmed = ConcurrentHashMap.newKeySet();
    private final Map<String, String> merchantBindings = new ConcurrentHashMap<>();
    private final Map<String, UUID> merchantVillagerUuids = new ConcurrentHashMap<>();
    private final Map<String, UUID> merchantMobThreats = new ConcurrentHashMap<>();
    private static final String GUARD_TAG = "mc1_guard"; // called by a struck merchant, never his target
    private final Map<String, Long> merchantLastPlayerHitTick = new ConcurrentHashMap<>();
    private final Map<String, Long> merchantLastAssaultEmitTick = new ConcurrentHashMap<>();
    private final Map<String, Long> workersRestUntilTick = new ConcurrentHashMap<>();
    private final Map<String, MerchantWalkState> merchantWalks = new ConcurrentHashMap<>();
    private final Map<String, UUID> mountBindings = new ConcurrentHashMap<>();
    private final Map<UUID, Integer> lastTraitorRefusalIdx = new ConcurrentHashMap<>();
    private static final String[] TRAITOR_REFUSALS = {
            "The Guild refuses to trade with you right now. Speak with me in chat to earn a redemption task.",
            "My stall stays shut to outcasts — talk to me in chat to work off your debt to the Guild.",
            "No bargains until your name is cleared. Chat with me for a redemption errand.",
            "Keep your coin for now; speak to me directly if you want a chance to redeem your standing.",
    };
    private static final class PendingPlacement {
        final ServerLevel level;
        final BlockPos pos;
        final BlockState prevState;
        final long placedTick;

        PendingPlacement(ServerLevel level, BlockPos pos, BlockState prevState, long placedTick) {
            this.level = level;
            this.pos = pos.immutable();
            this.prevState = prevState;
            this.placedTick = placedTick;
        }
    }

    private final List<TrackedTempBlock> tempBlocks = new CopyOnWriteArrayList<>();
    private final SignatureMoves signatures = new SignatureMoves(this);
    private final NpcPresence presence = new NpcPresence(this);
    private final List<PendingPlacement> pendingPlacements = new CopyOnWriteArrayList<>();
    private final Map<Entity, UUID> npcTridents = new java.util.HashMap<>(); // thrown and still in the world, by their owner
    private final VillagerMoveManager villagerMoves = new VillagerMoveManager(this);
    private final ChestDesk chestDesk = new ChestDesk(this);
    final AllyDesk allyDesk = new AllyDesk(this);

    public ChestDesk getChestDesk() {
        return chestDesk;
    }

    public VillagerMoveManager getVillagerMoves() {
        return villagerMoves;
    }

    private final NpcCampManager campManager = new NpcCampManager();
    private final BuilderJobManager builderManager = new BuilderJobManager();
    private final WorkerContractManager workerManager = new WorkerContractManager();
    private final MiraStorageManager miraManager = new MiraStorageManager();
    private final TomasFarmManager tomasManager = new TomasFarmManager();
    private final OdetteBrokerManager odetteManager = new OdetteBrokerManager();
    private final DorinMinerManager dorinManager = new DorinMinerManager();
    private final DorinCaveManager caveManager = new DorinCaveManager(this);
    private final KestrelScoutManager kestrelManager = new KestrelScoutManager();
    private final NpcNavigator navigator = new NpcNavigator();
    private final NpcIdleLife idleLife = new NpcIdleLife();
    private final SparManager spars = new SparManager(this);

    private final MercyManager mercies = new MercyManager(this);

    private final BoatRaceManager races = new BoatRaceManager(this);

    BoatRaceManager getRaces() {
        return races;
    }

    MercyManager getMercies() {
        return mercies;
    }

    SparManager getSpars() {
        return spars;
    }

    public final NpcSpawnControl spawnControl = new NpcSpawnControl(this);

    /** Positive project registration, not merely a reserved persona name or any Carpet bot. */
    public boolean isRegisteredProjectNpc(ServerPlayer p) {
        String key = p.getScoreboardName().toLowerCase(Locale.ROOT);
        return active.containsKey(key) || merchantBindings.containsKey(key) || godHovers.containsKey(key)
                || builderManager.isManagedBuilder(key) || WorkerContractManager.isRegisteredWorkerName(key)
                || (p.getTeam() != null && p.getTeam().getName().startsWith("mc1_"));
    }

    public void cancelNpcWork(MinecraftServer server) {
        races.stop("");
        spars.stop(""); // the player gets back what he had, before his opponent goes
        builderManager.cancelForSpawnToggle(server);
        workerManager.cancelForSpawnToggle(server);
        kestrelManager.cancelForSpawnToggle(server);
        campManager.teardownAll();
        revertAllTempBlocks();
        godTrails.clear();
        secondWindArmed.clear();
    }

    public boolean npcSettlementSaved(MinecraftServer server) {
        SaveGuard.SaveOutcome outcome = SaveGuard.flushSavedLevels(server, true, true);
        return !outcome.hasSkippedGuardedLevel()
                && builderManager.persistAfterSave(server, outcome, true, true)
                && workerManager.persistAfterSave(server, outcome, true, true)
                && kestrelManager.saveTrips(server);
    }

    public NpcNavigator getNavigator() {
        return navigator;
    }

    public NpcIdleLife getIdleLife() {
        return idleLife;
    }

    public WorkerContractManager getWorkerManager() {
        return workerManager;
    }

    public MiraStorageManager getMiraManager() {
        return miraManager;
    }

    public TomasFarmManager getTomasManager() {
        return tomasManager;
    }

    public OdetteBrokerManager getOdetteManager() {
        return odetteManager;
    }

    public DorinMinerManager getDorinManager() {
        return dorinManager;
    }

    public DorinCaveManager getCaveManager() {
        return caveManager;
    }

    public KestrelScoutManager getKestrelManager() {
        return kestrelManager;
    }

    public HumanAiManager() {
        builderManager.setManager(this);
        workerManager.setManager(this);
        miraManager.setManager(this);
        tomasManager.setManager(this);
        odetteManager.setManager(this);
        dorinManager.setManager(this);
        kestrelManager.setManager(this);
    }

    public boolean isWaterGuardActive(String botName) {
        if (botName == null) return false;
        NpcNavState ns = npcNavStates.get(botName.toLowerCase(Locale.ROOT));
        return ns != null && ns.waterGuardActive;
    }

    /** Called by the navigator for every step it takes with a bot. */
    void noteWalking(ServerPlayer bot) {
        npcNavStates.computeIfAbsent(bot.getScoreboardName().toLowerCase(Locale.ROOT), k -> new NpcNavState()).lastWalkTick = serverTick;
    }

    boolean isWalkingNow(ServerPlayer bot) {
        NpcNavState ns = npcNavStates.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        return ns != null && ns.lastWalkTick == serverTick;
    }

    public boolean isNavBlinkReady(String botName) {
        if (botName == null) return false;
        NpcNavState ns = npcNavStates.get(botName.toLowerCase(Locale.ROOT));
        long lastT = (ns != null) ? ns.lastTeleportTick : -100000L;
        HpBlinkPolicy.TeleportMove lastM = (ns != null) ? ns.lastTeleportMove : HpBlinkPolicy.TeleportMove.NONE;
        HumanAiState st = active.get(botName.toLowerCase(Locale.ROOT));
        if (st != null && st.lastTeleportTick > lastT) {
            lastT = st.lastTeleportTick;
            lastM = st.lastTeleportMove;
        }
        return HpBlinkPolicy.isTeleportReady(
                serverTick, lastT, lastM, false,
                HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds()
        );
    }

    public void recordTeleport(String botName, HpBlinkPolicy.TeleportMove move) {
        if (botName == null || move == null || move == HpBlinkPolicy.TeleportMove.NONE) return;
        String key = botName.toLowerCase(Locale.ROOT);
        NpcNavState ns = npcNavStates.computeIfAbsent(key, k -> new NpcNavState());
        ns.lastTeleportTick = serverTick;
        ns.lastTeleportMove = move;
        HumanAiState st = active.get(key);
        if (st != null) {
            st.lastTeleportTick = serverTick;
            st.lastTeleportMove = move;
        }
    }
    private long serverTick = 0L;

    public long getServerTick() {
        return serverTick;
    }

    public boolean isManagedHostileBotUuid(ServerLevel level, UUID uuid) {
        if (level == null || uuid == null) return false;
        Entity e = level.getEntity(uuid);
        if (!(e instanceof ServerPlayer sp)) return false;
        HumanAiState st = active.get(sp.getScoreboardName().toLowerCase(Locale.ROOT));
        return st != null && !st.isCompanion && st.stance == HumanAiState.Stance.HOSTILE;
    }

    /** Tricks of this player the NPC has met or heard of: it sees through them in 3 s instead of 8. */
    public boolean makeWary(MinecraftServer server, String botName, String tricks) {
        ServerPlayer bot = findOnlinePlayer(server, botName);
        HumanAiState st = bot == null ? null : active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (st == null) {
            return false;
        }
        for (FightStatePolicy.State s : FightStatePolicy.State.values()) {
            if (("-" + tricks + "-").contains("-" + s.name() + "-")) {
                st.patience.learn(s);
            }
        }
        return true;
    }

    /** The director's own strong moves (auras, summons): it applies the effect when the log says `BIG_MOVE <bot> <kind> LAND`. */
    public String warnBigMove(MinecraftServer server, String botName, String kind, int ticks) {
        ServerPlayer bot = findOnlinePlayer(server, botName);
        HumanAiState st = bot == null ? null : active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (st == null || st.stance != HumanAiState.Stance.HOSTILE || st.targetUuid == null) {
            return "ERR no_fight";
        }
        if (st.bigMove.isWindingUp()) {
            return "ERR busy";
        }
        ServerPlayer foe = server.getPlayerList().getPlayer(st.targetUuid);
        if (foe == null || HumanAiController.isLeftAlone(st, foe, serverTick)) {
            return "ERR traveller";
        }
        return HumanAiController.warnBefore(bot, st, ticks, kind) == BigMovePolicy.Phase.WAIT
                ? "WARN_OK " + bot.getScoreboardName() + " " + kind + " AT " + foe.getScoreboardName() : "ERR too_soon";
    }

    /** HP.3: Cave-safe same-Y-level Shadow Blink (6-10m from bot, >=5m from target; replaces spreadplayers!). */
    public String triggerShadowBlink(MinecraftServer server, String botName, String targetName) {
        ServerPlayer bot = findOnlinePlayer(server, botName);
        ServerPlayer target = findOnlinePlayer(server, targetName);
        if (bot == null || bot.isRemoved() || !bot.isAlive() || target == null || bot.level() != target.level()) {
            return "ERR offline";
        }
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        HumanAiState st = active.get(key);
        if (st == null) {
            return "ERR unmanaged";
        }
        if (!HpBlinkPolicy.isTeleportReady(
                serverTick, st.lastTeleportTick, st.lastTeleportMove, true,
                HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds())) {
            return "ERR cooldown";
        }
        Vec3 spot = HumanPathfinder.findSameFloorBlinkSpot(bot.level(), bot.position(), target.position());
        if (spot == null) {
            return "ERR no_spot";
        }
        st.pendingBlinkTicks = HpBlinkPolicy.COMBAT_TELEGRAPH_TICKS;
        st.pendingBlinkMove = HpBlinkPolicy.TeleportMove.VEXIA_SHADOW_BLINK;
        st.pendingBlinkLanding = spot;
        st.pendingBlinkDest = spot;
        bot.level().sendParticles(ParticleTypes.PORTAL, bot.getX(), bot.getY() + 1.0, bot.getZ(), 24, 0.5, 0.8, 0.5, 0.15);
        bot.level().playSound(null, bot.getX(), bot.getY(), bot.getZ(),
                net.minecraft.sounds.SoundEvents.ENDERMAN_TELEPORT, net.minecraft.sounds.SoundSource.PLAYERS, 0.8f, 1.2f);
        return "SHADOWBLINK_TELEGRAPH " + bot.getScoreboardName();
    }

    public String cleanseMainhandCurses(MinecraftServer server, String playerName) {
        ServerPlayer sp = findOnlinePlayer(server, playerName);
        if (sp == null || sp.isRemoved()) return "ERR offline";
        ItemStack held = sp.getMainHandItem();
        if (held.isEmpty()) return "ERR empty_hand";
        int[] removed = {0};
        EnchantmentHelper.updateEnchantments(held, mutable -> {
            mutable.removeIf(holder -> {
                boolean isCurse = holder.is(Enchantments.BINDING_CURSE) || holder.is(Enchantments.VANISHING_CURSE);
                if (isCurse) removed[0]++;
                return isCurse;
            });
        });
        if (removed[0] == 0) {
            return "ERR no_curse";
        }
        sp.level().sendParticles(ParticleTypes.ENCHANT, sp.getX(), sp.getY() + 1.2, sp.getZ(), 24, 0.4, 0.5, 0.4, 0.15);
        LOGGER.info("[MC1-HUMAN-AI] CLEANSED {} removed={}", sp.getScoreboardName(), removed[0]);
        return "CLEANSED " + removed[0];
    }

    public void onPlayerDisconnect(ServerPlayer player) {
        if (player == null) return;
        spars.onDisconnect(player);
        builderManager.catalog.onDisconnect(player);
        villagerMoves.onDisconnect(player);
        chestDesk.onDisconnect(player);
        UUID uid = player.getUUID();
        playerActivities.remove(uid);
        playerLastBarkTick.remove(uid);
        playerLastNpcChatTick.remove(uid);
        // Keep playerLastCombatTick for 60s after disconnect so combat-logging cannot bypass Recall cooldown!
    }

    public String buildSnapshot(MinecraftServer server, int requestedPage) {
        if (server == null) return "SNAPSHOT page=1/1";
        List<String> entries = new ArrayList<>();
        for (ServerPlayer p : server.getPlayerList().getPlayers()) {
            if (p.isRemoved()) continue;
            String dim = p.level().dimension().identifier().toString();
            String name = p.getScoreboardName();
            if (isFakeOrManagedPlayer(p)) {
                entries.add(String.format(
                        Locale.ROOT,
                        "B:%s,%.1f,%.1f,%.1f,%s",
                        name, p.getX(), p.getY(), p.getZ(), dim
                ));
            } else {
                PlayerActivity act = playerActivities.computeIfAbsent(
                        p.getUUID(),
                        u -> new PlayerActivity(p.position(), p.getYRot(), p.getXRot(), serverTick)
                );
                long idleSec = Math.max(0L, (serverTick - Math.max(act.lastMoveTick, act.lastChatTick)) / 20L);
                long statSec = Math.max(0L, (serverTick - Math.max(act.anchorSinceTick, act.lastChatTick)) / 20L);
                boolean inCombat = isInCombatTicks(p.getUUID(), 400L);
                String state;
                if (act.manualAfk) {
                    state = "MANUAL_AFK";
                } else if (!inCombat && idleSec >= 180L) {
                    state = "AFK";
                } else if (!inCombat && statSec >= 240L) {
                    state = "AUTO_FARM";
                } else {
                    state = "ACTIVE";
                }
                int bellFlag = act.inSanctuary ? 1 : 0;
                entries.add(String.format(
                        Locale.ROOT,
                        "P:%s,%.1f,%.1f,%.1f,%s,%s,%d",
                        name, p.getX(), p.getY(), p.getZ(), dim, state, bellFlag
                ));
            }
        }

        // Paginate strictly under 3,600 chars (< 4,000 limit)
        final int maxPageChars = 3500;
        List<String> pages = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        for (String ent : entries) {
            if (cur.length() > 0 && cur.length() + ent.length() + 3 > maxPageChars) {
                pages.add(cur.toString());
                cur = new StringBuilder();
            }
            if (cur.length() > 0) cur.append(" | ");
            cur.append(ent);
        }
        if (cur.length() > 0 || pages.isEmpty()) {
            pages.add(cur.toString());
        }
        int totalPages = pages.size();
        int pageIdx = Math.max(1, Math.min(requestedPage, totalPages));
        String body = pages.get(pageIdx - 1);
        double mspt = server.getAverageTickTimeNanos() / 1_000_000.0;
        String header = String.format(Locale.ROOT, "SNAPSHOT page=%d/%d mspt=%.2f", pageIdx, totalPages, mspt);
        return body.isEmpty() ? header : (header + " | " + body);
    }

    public void onBeforeWorldSave(MinecraftServer server, boolean flush, boolean force) {
        SaveGuard.beginSave(server, flush, force);
    }

    public void onAfterWorldSave(MinecraftServer server) {
        onAfterWorldSave(server, false, false);
    }

    public void onAfterWorldSave(MinecraftServer server, boolean flush, boolean force) {
        if (server == null) return;
        SaveGuard.SaveOutcome outcome = SaveGuard.flushSavedLevels(server, flush, force);
        boolean builderOk = builderManager.persistAfterSave(server, outcome, flush, force);
        boolean workerOk = workerManager.persistAfterSave(server, outcome, flush, force);
        boolean odetteOk = odetteManager.saveProfiles(server);
        boolean kestrelOk = kestrelManager.saveTrips(server);
        if (builderOk && workerOk && odetteOk && kestrelOk && !outcome.hasSkippedGuardedLevel()) {
            SaveGuard.releaseLevels(server, outcome.savedLevels());
        }
    }

    public void onServerStarted(MinecraftServer server) {
        int cleaned = NpcNavigator.cleanupTempMounts(server, true);
        if (cleaned > 0) {
            LOGGER.info("[MC1-HUMAN-AI] Cleaned up {} orphaned mc1_mount entities on startup.", cleaned);
        }
        idleLife.sweepSeats(server);
        tomasManager.reconcileForcedChunks(server);
        odetteManager.loadProfiles(server);
        kestrelManager.loadTrips(server);
    }

    public void onServerStopping(MinecraftServer server) {
        spars.stop("");
        races.stop("");
        campManager.teardownAll();
        revertAllTempBlocks();
        navigator.tickDoorClosures(server, Long.MAX_VALUE);
        signatures.stop();
        idleLife.onServerStopping(server);
        NpcNavigator.cleanupTempMounts(server, false);
        workerManager.onServerStopping(server);
        builderManager.onServerStopping(server);
        LOGGER.info("[MC1-HUMAN-AI] SERVER_STOPPING cleanup complete (camps, temp blocks, temp mounts, worker & builder state).");
    }

    private void revertAllTempBlocks() {
        for (TrackedTempBlock tb : new ArrayList<>(tempBlocks)) {
            try {
                BlockState cur = tb.level.getBlockState(tb.pos);
                if (cur.is(tb.placedState.getBlock())) {
                    tb.level.setBlockAndUpdate(tb.pos, tb.replacedState);
                }
            } catch (Exception ignored) {
            }
            tempBlocks.remove(tb);
        }
    }

    SignatureMoves getSignatures() {
        return signatures;
    }

    public BuilderJobManager getBuilderManager() {
        return builderManager;
    }

    public InteractionResult onUseBlock(Player player, Level level, InteractionHand hand, net.minecraft.world.phys.BlockHitResult hit) {
        if (!level.isClientSide() && hand == InteractionHand.MAIN_HAND && player instanceof ServerPlayer pointing) {
            InteractionResult chosen = chestDesk.onUseBlock(pointing, hit.getBlockPos());
            if (chosen != InteractionResult.PASS) return chosen;
            InteractionResult place = villagerMoves.onUseBlock(pointing, hit); // the wand marks a place, not a corner
            if (place != InteractionResult.PASS) return place;
        }
        InteractionResult res = builderManager.onUseBlock(player, level, hand, hit);
        if (res == InteractionResult.PASS && !level.isClientSide() && level instanceof ServerLevel sl
                && player instanceof ServerPlayer sp && !isManagedNpc(sp)
                && sp.getItemInHand(hand).getItem() instanceof net.minecraft.world.item.BlockItem) {
            boolean anyHostileNear = false;
            for (HumanAiState st : active.values()) {
                if (st.stance == HumanAiState.Stance.HOSTILE) {
                    anyHostileNear = true;
                    break;
                }
            }
            if (anyHostileNear) {
                BlockPos hitPos = hit.getBlockPos();
                BlockState hitState = sl.getBlockState(hitPos);
                BlockPos placePos = hitState.canBeReplaced() ? hitPos : hitPos.relative(hit.getDirection());
                pendingPlacements.add(new PendingPlacement(sl, placePos, sl.getBlockState(placePos), serverTick));
            }
        }
        return res;
    }

    private void processPendingPlacements(MinecraftServer server) {
        if (pendingPlacements.isEmpty()) {
            return;
        }
        for (PendingPlacement pp : new ArrayList<>(pendingPlacements)) {
            if (serverTick <= pp.placedTick) {
                continue;
            }
            pendingPlacements.remove(pp);
            try {
                BlockState cur = pp.level.getBlockState(pp.pos);
                if (!cur.equals(pp.prevState) && !cur.isAir() && !cur.hasBlockEntity()) {
                    float speed = cur.getDestroySpeed(pp.level, pp.pos);
                    if (speed >= 0.0f && speed < 50.0f) {
                        for (HumanAiState st : active.values()) {
                            if (st.stance != HumanAiState.Stance.HOSTILE) continue;
                            ServerPlayer bot = findOnlinePlayer(server, st.botName);
                            if (bot != null && bot.level() == pp.level && bot.distanceToSqr(
                                    pp.pos.getX() + 0.5, pp.pos.getY() + 0.5, pp.pos.getZ() + 0.5) <= 48.0 * 48.0) {
                                st.combatPlacedBlocks.add(pp.pos);
                            }
                        }
                    }
                }
            } catch (Exception ignored) {
            }
        }
    }

    public void onBlockBroken(Level level, Player player, BlockPos pos, BlockState state, net.minecraft.world.level.block.entity.BlockEntity be) {
        if (pos != null) {
            for (HumanAiState st : active.values()) {
                st.combatPlacedBlocks.remove(pos);
            }
        }
        builderManager.onBlockBroken(level, pos, state);
    }

    public boolean mountBot(MinecraftServer server, String botName, String mountTag) {
        if (botName == null || mountTag == null) return false;
        ServerPlayer bot = findOnlinePlayer(server, botName);
        if (bot == null || bot.isRemoved() || !bot.isAlive()) return false;
        Entity mount = findEntityByTag(server, mountTag);
        if (mount == null || mount.isRemoved() || mount.level() != bot.level()) return false;
        mountBindings.put(bot.getScoreboardName().toLowerCase(Locale.ROOT), mount.getUUID());
        boolean ok = bot.startRiding(mount, true, true);
        if (ok) {
            LOGGER.info("[MC1-HUMAN-AI] MOUNTED {} onto {} (tag={})", bot.getScoreboardName(), mount.getName().getString(), mountTag);
        }
        return ok;
    }

    public void clearMount(MinecraftServer server, String botName) {
        if (botName == null || botName.isBlank()) return;
        String key = botName.toLowerCase(Locale.ROOT);
        UUID mId = mountBindings.remove(key);
        if (mId != null && server != null) {
            Entity mount = findEntityByUuid(server, mId);
            if (mount != null && !mount.isRemoved()) {
                if (mount.level() instanceof ServerLevel sl) {
                    sl.sendParticles(ParticleTypes.CLOUD, mount.getX(), mount.getY() + 0.9, mount.getZ(), 14, 0.5, 0.5, 0.5, 0.03);
                }
                mount.ejectPassengers();
                mount.discard();
            }
        }
    }

    private void discardMountInLevel(ServerLevel level, String key) {
        UUID mId = mountBindings.remove(key);
        if (mId != null && level != null) {
            Entity mount = level.getEntity(mId);
            if (mount != null && !mount.isRemoved()) {
                level.sendParticles(ParticleTypes.CLOUD, mount.getX(), mount.getY() + 0.9, mount.getZ(), 14, 0.5, 0.5, 0.5, 0.03);
                mount.ejectPassengers();
                mount.discard();
            }
        }
    }

    public boolean buildCamp(MinecraftServer server, String botName, String campType) {
        ServerPlayer bot = findOnlinePlayer(server, botName);
        // Not in the middle of a building site: the camp would stand in Bram's way and be put back into his work
        return bot != null && !builderManager.worksNear(bot.level(), bot.blockPosition(), 8) && campManager.buildCampNear(bot, campType);
    }

    /** Takes down the camps and stalls that NPCs put up in this box. */
    int clearCamps(ServerLevel level, BlockPos a, BlockPos b, String asker) {
        return campManager.clearInside(level, a, b, asker);
    }

    public void clearCamp(String botName) {
        campManager.teardownCamp(botName);
    }

    public boolean playEmote(MinecraftServer server, String botName, String emoteType, String targetPlayerName) {
        if (botName == null || emoteType == null) return false;
        ServerPlayer bot = findOnlinePlayer(server, botName);
        if (bot == null || bot.isRemoved() || !bot.isAlive()) return false;
        ServerPlayer target = findOnlinePlayer(server, targetPlayerName);
        ServerLevel level = bot.level();
        String em = emoteType.trim().toLowerCase(Locale.ROOT);
        idleLife.noteTalk(botName, null, serverTick);

        if (target != null && target.level() == level) {
            if ("offended".equals(em)) {
                // Turn away coldly
                faceTarget(bot, target);
                float away = bot.getYRot() + 180.0f;
                bot.setYRot(away);
                bot.setYHeadRot(away);
            } else {
                faceTarget(bot, target);
            }
        }

        switch (em) {
            case "bow" -> {
                if (bot instanceof ServerPlayerInterface spi) {
                    HumanAiController.crouch(bot, spi.getActionPack(), true);
                }
                level.sendParticles(ParticleTypes.HAPPY_VILLAGER, bot.getX(), bot.getY() + 1.4, bot.getZ(), 6, 0.35, 0.3, 0.35, 0.02);
            }
            case "applaud" -> {
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                if (bot.onGround()) {
                    bot.push(0.0, 0.35, 0.0);
                }
                level.sendParticles(ParticleTypes.HAPPY_VILLAGER, bot.getX(), bot.getY() + 1.6, bot.getZ(), 10, 0.45, 0.4, 0.45, 0.04);
            }
            case "threat" -> {
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                level.sendParticles(ParticleTypes.ANGRY_VILLAGER, bot.getX(), bot.getY() + 1.8, bot.getZ(), 8, 0.4, 0.3, 0.4, 0.03);
            }
            case "stepback" -> {
                if (target != null && target.level() == level) {
                    double dx = bot.getX() - target.getX();
                    double dz = bot.getZ() - target.getZ();
                    double norm = Math.max(0.01, Math.hypot(dx, dz));
                    bot.push((dx / norm) * 0.42, 0.14, (dz / norm) * 0.42);
                }
                level.sendParticles(ParticleTypes.SMOKE, bot.getX(), bot.getY() + 1.2, bot.getZ(), 6, 0.3, 0.3, 0.3, 0.01);
            }
            case "offended" -> {
                level.sendParticles(ParticleTypes.ANGRY_VILLAGER, bot.getX(), bot.getY() + 1.8, bot.getZ(), 6, 0.35, 0.3, 0.35, 0.02);
            }
            default -> {
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                level.sendParticles(ParticleTypes.GLOW, bot.getX(), bot.getY() + 1.5, bot.getZ(), 5, 0.3, 0.3, 0.3, 0.02);
            }
        }

        HumanAiState st = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (st != null) {
            st.activeEmote = em;
            st.emoteTicks = 24;
            st.emoteTargetUuid = (target != null) ? target.getUUID() : null;
        }
        return true;
    }

    public boolean lookAtPlayer(MinecraftServer server, String botName, String targetPlayerName) {
        if (botName == null || targetPlayerName == null) return false;
        ServerPlayer bot = findOnlinePlayer(server, botName);
        ServerPlayer target = findOnlinePlayer(server, targetPlayerName);
        if (bot == null || target == null || bot.isRemoved() || !bot.isAlive() || bot.level() != target.level()) {
            return false;
        }
        HumanAiState st = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (st != null && st.stance == HumanAiState.Stance.HOSTILE) {
            return false;
        }
        idleLife.noteTalk(botName, target.getUUID(), serverTick);
        faceTarget(bot, target);
        if (st != null) {
            st.lookFocusTargetUuid = target.getUUID();
            st.lookFocusTicks = 40;
        }
        return true;
    }

    public void bindMerchant(String botName, String villagerTag) {
        if (botName == null || villagerTag == null) return;
        merchantBindings.put(botName.toLowerCase(Locale.ROOT), villagerTag);
        LOGGER.info("[MC1-HUMAN-AI] MERCHANT_BIND {} -> {}", botName, villagerTag);
    }

    public void unbindMerchant(String botName) {
        if (botName == null) return;
        String key = botName.toLowerCase(Locale.ROOT);
        merchantBindings.remove(key);
        merchantMobThreats.remove(key);
        merchantLastPlayerHitTick.remove(key);
        merchantLastAssaultEmitTick.remove(key);
        merchantWalks.remove(key);
        idleLife.release(key);
        npcNavStates.remove(key);
        campManager.teardownCamp(key);
    }

    public boolean bindGodHover(MinecraftServer server, String botName, String summonerName) {
        if (botName == null || botName.isBlank()) return false;
        ServerPlayer bot = findOnlinePlayer(server, botName);
        if (bot == null || bot.isRemoved()) return false;
        ServerPlayer summoner = findOnlinePlayer(server, summonerName);
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);

        bot.setNoGravity(true);
        bot.getAbilities().mayfly = true;
        bot.getAbilities().flying = true;
        bot.getAbilities().invulnerable = true;
        bot.onUpdateAbilities();
        bot.fallDistance = 0.0f;
        bot.setDeltaMovement(Vec3.ZERO);
        if (bot instanceof ServerPlayerInterface spi) {
            spi.getActionPack().stopAll();
        }

        double[] safeAnchor = findCeilingSafeAnchor(bot.level(), bot.getX(), bot.getY(), bot.getZ());
        TrackedGodHover gh = godHovers.get(key);
        // Calling God again must not cancel "follow me" for the player being followed; only "stay here" does.
        boolean keepFollow = gh != null && gh.baseMode == HpGodHoverPolicy.GodMode.FOLLOW
                && summoner != null && summoner.getUUID().equals(gh.summonerUuid);
        if (gh == null) {
            gh = new TrackedGodHover(
                    bot.getScoreboardName(),
                    summoner != null ? summoner.getUUID() : null,
                    summoner != null ? summoner.getScoreboardName() : summonerName
            );
            godHovers.put(key, gh);
        } else {
            gh.summonerUuid = summoner != null ? summoner.getUUID() : gh.summonerUuid;
            if (summoner != null) {
                gh.summonerName = summoner.getScoreboardName();
            } else if (summonerName != null && !summonerName.isBlank()) {
                gh.summonerName = summonerName;
            }
        }
        gh.baseMode = keepFollow ? HpGodHoverPolicy.GodMode.FOLLOW : HpGodHoverPolicy.GodMode.HOVER;
        gh.mode = gh.baseMode;
        gh.anchorX = safeAnchor[0];
        gh.anchorY = safeAnchor[1];
        gh.anchorZ = safeAnchor[2];
        gh.posX = safeAnchor[0];
        gh.posY = safeAnchor[1];
        gh.posZ = safeAnchor[2];
        gh.driftGoalX = safeAnchor[0];
        gh.driftGoalZ = safeAnchor[2];
        gh.vx = 0.0;
        gh.vz = 0.0;
        gh.driftPauseTicks = 60;
        gh.talkingTicks = 0;
        if (gh.vanishTicksRemaining > 0) {
            bot.setInvisible(false);
        }
        gh.vanishTicksRemaining = 0;
        gh.hasAnchor = true;
        bot.setPos(gh.posX, gh.posY, gh.posZ);
        if (summoner != null && summoner.level() == bot.level()) {
            faceTarget(bot, summoner);
        }
        LOGGER.info("[MC1-HUMAN-AI] GOD_HOVER {} mode={} anchor=({},{},{}) summoner={}",
                bot.getScoreboardName(), gh.baseMode, (int) gh.anchorX, (int) gh.anchorY, (int) gh.anchorZ, gh.summonerName);
        return true;
    }

    public String setGodMode(MinecraftServer server, String botName, String modeRaw, String requesterName) {
        if (botName == null || botName.isBlank()) return "ERR invalid_bot";
        TrackedGodHover gh = godHovers.get(botName.toLowerCase(Locale.ROOT));
        if (gh == null) return "ERR not_active";
        HpGodHoverPolicy.GodMode newMode = HpGodHoverPolicy.GodMode.parse(modeRaw);
        ServerPlayer req = findOnlinePlayer(server, requesterName);
        ServerPlayer bot = findOnlinePlayer(server, gh.botName);
        if (newMode == HpGodHoverPolicy.GodMode.FOLLOW && req != null) {
            gh.summonerUuid = req.getUUID();
            gh.summonerName = req.getScoreboardName();
            gh.baseMode = HpGodHoverPolicy.GodMode.FOLLOW;
            gh.mode = HpGodHoverPolicy.GodMode.FOLLOW;
            gh.talkingTicks = 0;
            LOGGER.info("[MC1-HUMAN-AI] GOD_MODE {} -> FOLLOW ({})", gh.botName, gh.summonerName);
            return "GOD_MODE FOLLOW";
        }
        gh.baseMode = HpGodHoverPolicy.GodMode.HOVER;
        gh.mode = HpGodHoverPolicy.GodMode.HOVER;
        gh.talkingTicks = 0;
        if (bot != null) {
            double[] safe = findCeilingSafeAnchor(bot.level(), gh.posX, gh.posY, gh.posZ);
            gh.anchorX = safe[0];
            gh.anchorY = safe[1];
            gh.anchorZ = safe[2];
            gh.driftGoalX = safe[0];
            gh.driftGoalZ = safe[2];
        }
        gh.vx = 0.0;
        gh.vz = 0.0;
        gh.driftPauseTicks = 80;
        LOGGER.info("[MC1-HUMAN-AI] GOD_MODE {} -> HOVER", gh.botName);
        return "GOD_MODE HOVER";
    }

    public boolean notifyGodTalk(MinecraftServer server, String botName, String speakerName) {
        if (botName == null || botName.isBlank()) return false;
        TrackedGodHover gh = godHovers.get(botName.toLowerCase(Locale.ROOT));
        if (gh == null) return false;
        ServerPlayer sp = findOnlinePlayer(server, speakerName);
        if (sp == null || sp.isRemoved() || !sp.isAlive()) return false;
        ServerPlayer bot = findOnlinePlayer(server, gh.botName);
        if (bot == null || bot.level() != sp.level() || bot.distanceTo(sp) > HpGodHoverPolicy.RESUMMON_MOVE_DIST) {
            return false;
        }
        gh.mode = HpGodHoverPolicy.GodMode.TALKING;
        gh.talkingTicks = HpGodHoverPolicy.TALKING_DURATION_TICKS;
        gh.talkSpeakerUuid = sp.getUUID();
        gh.vx = 0.0;
        gh.vz = 0.0;
        faceTarget(bot, sp);
        return true;
    }

    public String getGodStatus(MinecraftServer server, String botName) {
        if (botName == null) return "GOD_STATUS inactive";
        TrackedGodHover gh = godHovers.get(botName.toLowerCase(Locale.ROOT));
        if (gh == null) return "GOD_STATUS inactive";
        return String.format(Locale.ROOT, "GOD_STATUS mode=%s pos=%.1f,%.1f,%.1f",
                gh.baseMode.name(), gh.posX, gh.posY, gh.posZ);
    }

    private static double[] findCeilingSafeAnchor(ServerLevel level, double x, double baseY, double z) {
        BlockPos start = BlockPos.containing(x, baseY, z);
        double floorY = baseY;
        for (int dy = 0; dy <= 5; dy++) {
            BlockPos below = start.below(dy);
            if (!level.getBlockState(below).getCollisionShape(level, below).isEmpty()) {
                floorY = below.getY() + 1.0;
                break;
            }
        }
        double ceilY = floorY + 12.0;
        BlockPos floorBp = BlockPos.containing(x, floorY, z);
        for (int dy = 1; dy <= 8; dy++) {
            BlockPos above = floorBp.above(dy);
            if (!level.getBlockState(above).getCollisionShape(level, above).isEmpty()) {
                ceilY = above.getY();
                break;
            }
        }
        double safeY = HpGodHoverPolicy.pickCeilingSafeY(floorY, ceilY);
        if (isHoverSpaceClear(level, x, safeY, z)) {
            return new double[]{x, safeY, z};
        }
        if (isHoverSpaceClear(level, x, floorY + 0.1, z)) {
            return new double[]{x, floorY + 0.1, z};
        }
        return new double[]{x, baseY, z};
    }

    public void unbindGodHover(String botName) {
        if (botName == null) return;
        godHovers.remove(botName.toLowerCase(Locale.ROOT));
    }

    private static boolean isHoverSpaceClear(ServerLevel level, double x, double y, double z) {
        return isColumnClear(level, x - 0.29, y, z - 0.29) && isColumnClear(level, x - 0.29, y, z + 0.29)
                && isColumnClear(level, x + 0.29, y, z - 0.29) && isColumnClear(level, x + 0.29, y, z + 0.29);
    }

    private static boolean isColumnClear(ServerLevel level, double x, double y, double z) {
        for (double dy : new double[]{0.0, 1.0, 1.75}) {
            BlockPos bp = BlockPos.containing(x, y + dy, z);
            if (!level.getBlockState(bp).getCollisionShape(level, bp).isEmpty()) {
                return false;
            }
        }
        return true;
    }

    /** Open spot behind the player on their side of any wall; otherwise any open spot around them. */
    private static double[] pickFollowGoal(ServerLevel level, ServerPlayer player) {
        double[] ft = HpGodHoverPolicy.computeFollowTarget(player.getX(), player.getY(), player.getZ(), player.getYRot());
        double[] safe = findCeilingSafeAnchor(level, ft[0], player.getY(), ft[2]);
        if (isHoverSpaceClear(level, safe[0], safe[1], safe[2]) && hasOpenLine(level, player.getEyePosition(), safe)) {
            return safe;
        }
        Vec3 alt = pickSafeHoverGoal(level, player, Math.atan2(ft[2] - player.getZ(), ft[0] - player.getX()), 0.0);
        return new double[]{alt.x, alt.y, alt.z};
    }

    private static boolean hasOpenLine(ServerLevel level, Vec3 eye, double[] feet) {
        for (int i = 1; i <= 8; i++) {
            double t = i / 8.0;
            BlockPos bp = BlockPos.containing(
                    eye.x + (feet[0] - eye.x) * t, eye.y + (feet[1] + 1.0 - eye.y) * t, eye.z + (feet[2] - eye.z) * t);
            if (!level.getBlockState(bp).getCollisionShape(level, bp).isEmpty()) {
                return false;
            }
        }
        return true;
    }

    /** Applies the vertical bob unless it would push God into a floor or ceiling. */
    private static void placeGod(ServerPlayer bot, TrackedGodHover gh, double bob) {
        double y = isHoverSpaceClear(bot.level(), gh.posX, gh.posY + bob, gh.posZ) ? gh.posY + bob : gh.posY;
        bot.setPos(gh.posX, y, gh.posZ);
    }

    private static Vec3 pickSafeHoverGoal(ServerLevel level, ServerPlayer target, double orbitAngle, double bob) {
        double tx = target.getX();
        double ty = target.getY();
        double tz = target.getZ();

        // Preferred heights (hovering gracefully above eye level outdoors; lower smoothly indoors)
        double[] radii = {2.5, 2.0};
        double[] angleOffsets = {0.0, Math.PI * 0.5, -Math.PI * 0.5, Math.PI};
        double[] heightOffsets = {1.65 + bob, 1.05 + bob * 0.6, 0.45 + bob * 0.35};

        for (double r : radii) {
            for (double h : heightOffsets) {
                double cx = tx + Math.cos(orbitAngle) * r;
                double cy = ty + h;
                double cz = tz + Math.sin(orbitAngle) * r;
                if (isHoverSpaceClear(level, cx, cy, cz)) {
                    return new Vec3(cx, cy, cz);
                }
            }
        }
        for (double aOff : angleOffsets) {
            if (aOff == 0.0) continue;
            double a = orbitAngle + aOff;
            for (double h : heightOffsets) {
                double cx = tx + Math.cos(a) * 2.1;
                double cy = ty + h;
                double cz = tz + Math.sin(a) * 2.1;
                if (isHoverSpaceClear(level, cx, cy, cz)) {
                    return new Vec3(cx, cy, cz);
                }
            }
        }
        // Fallback right above/at player's open standing column (never inside ground or walls!)
        if (isHoverSpaceClear(level, tx, ty + 1.2, tz)) {
            return new Vec3(tx, ty + 1.2, tz);
        }
        return new Vec3(tx, ty + 0.35, tz);
    }

    private void tickGodHover(MinecraftServer server) {
        if (godHovers.isEmpty()) {
            return;
        }
        for (String key : new ArrayList<>(godHovers.keySet())) {
            TrackedGodHover gh = godHovers.get(key);
            if (gh == null) continue;
            ServerPlayer bot = findOnlinePlayer(server, gh.botName);
            if (bot == null || bot.isRemoved() || !bot.isAlive()) {
                godHovers.remove(key);
                continue;
            }

            // Lock weightless creative flight every tick so God NEVER sinks or falls (and legs never animate)!
            bot.setNoGravity(true);
            if (!bot.getAbilities().flying || !bot.getAbilities().mayfly || !bot.getAbilities().invulnerable) {
                bot.getAbilities().mayfly = true;
                bot.getAbilities().flying = true;
                bot.getAbilities().invulnerable = true;
                bot.onUpdateAbilities();
            }
            bot.fallDistance = 0.0f;
            bot.setDeltaMovement(Vec3.ZERO);
            if (bot instanceof ServerPlayerInterface spi) {
                spi.getActionPack().stopAll();
            }

            ServerLevel botLevel = bot.level();

            // Handle brief light-vanish sequence (4 ticks invisible + clear glowing around teleport so client never animates walking legs!)
            if (gh.vanishTicksRemaining > 0) {
                gh.vanishTicksRemaining--;
                if (gh.vanishTicksRemaining == 2) {
                    gh.posX = gh.vanishDestX;
                    gh.posY = gh.vanishDestY;
                    gh.posZ = gh.vanishDestZ;
                    gh.vx = 0.0;
                    gh.vz = 0.0;
                    bot.setPos(gh.posX, gh.posY, gh.posZ);
                } else if (gh.vanishTicksRemaining == 0) {
                    bot.setInvisible(false);
                    bot.addEffect(new MobEffectInstance(MobEffects.GLOWING, 6000, 0, true, false));
                    botLevel.sendParticles(ParticleTypes.END_ROD, gh.posX, gh.posY + 1.0, gh.posZ, 22, 0.45, 0.65, 0.45, 0.04);
                }
                continue;
            }

            double bob = 0.18 * Math.sin(serverTick * 0.075);

            // Handle TALKING mode (stop drift smoothly & face speaker for 10s, then resume baseMode)
            if (gh.mode == HpGodHoverPolicy.GodMode.TALKING) {
                gh.talkingTicks--;
                gh.vx *= 0.7;
                gh.vz *= 0.7;
                double[] nextPos = applySafeGodStep(botLevel, gh.posX, gh.posY, gh.posZ, gh.vx, gh.vz);
                gh.posX = nextPos[0];
                gh.posZ = nextPos[2];
                placeGod(bot, gh, bob * 0.5);
                if (gh.talkSpeakerUuid != null) {
                    for (ServerPlayer p : botLevel.players()) {
                        if (p.getUUID().equals(gh.talkSpeakerUuid) && p.isAlive() && bot.distanceTo(p) <= HpGodHoverPolicy.RESUMMON_MOVE_DIST) {
                            faceTarget(bot, p);
                            break;
                        }
                    }
                }
                if (gh.talkingTicks <= 0) {
                    gh.mode = gh.baseMode;
                    gh.talkSpeakerUuid = null;
                }
                continue;
            }

            // Locate summoner for FOLLOW mode (or face nearest player in HOVER mode)
            ServerPlayer summoner = null;
            if (gh.summonerUuid != null) {
                for (ServerPlayer p : botLevel.players()) {
                    if (p.getUUID().equals(gh.summonerUuid) && p.isAlive() && !p.isRemoved()) {
                        summoner = p;
                        break;
                    }
                }
            }
            if (summoner == null && gh.summonerName != null) {
                ServerPlayer byName = findOnlinePlayer(server, gh.summonerName);
                if (byName != null && byName.isAlive() && !byName.isRemoved()) {
                    if (byName.level() == botLevel) {
                        summoner = byName;
                        gh.summonerUuid = byName.getUUID();
                    } else if (HpGodHoverPolicy.shouldFollowToOtherDimension(gh.mode, serverTick - gh.lastVanishTick)) {
                        followToOtherDimension(server, bot, gh, byName);
                        continue;
                    }
                }
            }

            if (gh.mode == HpGodHoverPolicy.GodMode.FOLLOW && summoner != null) {
                double[] safeGoal = pickFollowGoal(botLevel, summoner);
                double distToGoal = new Vec3(safeGoal[0], safeGoal[1], safeGoal[2]).distanceTo(new Vec3(gh.posX, gh.posY, gh.posZ));
                double pSpd = Math.hypot(summoner.getDeltaMovement().x, summoner.getDeltaMovement().z);
                long sinceVanish = serverTick - gh.lastVanishTick;
                if (HpGodHoverPolicy.shouldLightVanish(HpGodHoverPolicy.GodMode.FOLLOW, distToGoal, pSpd, sinceVanish)
                        || HpGodHoverPolicy.shouldVanishPastObstacle(distToGoal, gh.blockedTicks, sinceVanish)) {
                    botLevel.sendParticles(ParticleTypes.END_ROD, gh.posX, gh.posY + 1.0, gh.posZ, 22, 0.45, 0.65, 0.45, 0.05);
                    bot.removeEffect(MobEffects.GLOWING);
                    bot.setInvisible(true);
                    gh.vanishDestX = safeGoal[0];
                    gh.vanishDestY = safeGoal[1];
                    gh.vanishDestZ = safeGoal[2];
                    gh.vanishTicksRemaining = HpGodHoverPolicy.VANISH_HIDE_TICKS;
                    gh.lastVanishTick = serverTick;
                    gh.blockedTicks = 0;
                    continue;
                }
                // Keep >= 2m clearance from the summoner, drifting at the normal speed (never shoved aside in one tick)
                double[] goalXz = HpGodHoverPolicy.keepClearOfPlayer(
                        safeGoal[0], safeGoal[2], gh.posX, gh.posZ, summoner.getX(), summoner.getZ());
                double[] v = HpGodHoverPolicy.stepHorizontalVelocity(gh.vx, gh.vz, goalXz[0], goalXz[1], gh.posX, gh.posZ);
                gh.vx = v[0];
                gh.vz = v[1];
                double[] np = applySafeGodStep(botLevel, gh.posX, gh.posY, gh.posZ, gh.vx, gh.vz);
                double nextY = gh.posY + (safeGoal[1] - gh.posY) * 0.08;
                boolean canMoveY = Math.abs(nextY - gh.posY) > 0.002 && isHoverSpaceClear(botLevel, np[0], nextY, np[2]);
                // Resting next to the player is not being blocked
                gh.blockedTicks = (distToGoal <= 1.0 || canMoveY || np[0] != gh.posX || np[2] != gh.posZ)
                        ? 0 : gh.blockedTicks + 1;
                gh.posX = np[0];
                gh.posZ = np[2];
                if (canMoveY) {
                    gh.posY = nextY;
                }
                // If the player logs out, God lingers here instead of drifting back to an old anchor
                gh.anchorX = gh.posX;
                gh.anchorZ = gh.posZ;
                gh.driftGoalX = gh.posX;
                gh.driftGoalZ = gh.posZ;
                placeGod(bot, gh, bob);
                faceTarget(bot, summoner);
            } else {
                // HOVER mode: stay at summoned anchor! Gentle vertical bob + occasional slow <=0.4m/s drift within 4m radius
                if (!gh.hasAnchor) {
                    double[] safe = findCeilingSafeAnchor(botLevel, bot.getX(), bot.getY(), bot.getZ());
                    gh.anchorX = safe[0];
                    gh.anchorY = safe[1];
                    gh.anchorZ = safe[2];
                    gh.posX = safe[0];
                    gh.posY = safe[1];
                    gh.posZ = safe[2];
                    gh.driftGoalX = safe[0];
                    gh.driftGoalZ = safe[2];
                    gh.hasAnchor = true;
                }
                if (gh.driftPauseTicks > 0) {
                    gh.driftPauseTicks--;
                    gh.vx *= 0.75;
                    gh.vz *= 0.75;
                    if (gh.driftPauseTicks == 0) {
                        double ang = java.util.concurrent.ThreadLocalRandom.current().nextDouble(0.0, Math.PI * 2.0);
                        double r = 1.2 + java.util.concurrent.ThreadLocalRandom.current().nextDouble(0.0, HpGodHoverPolicy.HOVER_DRIFT_RADIUS - 1.2);
                        gh.driftGoalX = gh.anchorX + Math.cos(ang) * r;
                        gh.driftGoalZ = gh.anchorZ + Math.sin(ang) * r;
                    }
                } else {
                    double[] v = HpGodHoverPolicy.stepHorizontalVelocity(gh.vx, gh.vz, gh.driftGoalX, gh.driftGoalZ, gh.posX, gh.posZ);
                    gh.vx = v[0];
                    gh.vz = v[1];
                    if (Math.hypot(gh.driftGoalX - gh.posX, gh.driftGoalZ - gh.posZ) < 0.25) {
                        gh.driftPauseTicks = 60 + java.util.concurrent.ThreadLocalRandom.current().nextInt(60);
                    }
                }
                double[] np = applySafeGodStep(botLevel, gh.posX, gh.posY, gh.posZ, gh.vx, gh.vz);
                gh.posX = np[0];
                gh.posZ = np[2];
                placeGod(bot, gh, bob);
                if (summoner != null && bot.distanceTo(summoner) <= 18.0) {
                    faceTarget(bot, summoner);
                }
            }

            if ((serverTick % 6L) == 0L) {
                botLevel.sendParticles(
                        ParticleTypes.END_ROD,
                        bot.getX(), bot.getY() + 0.12, bot.getZ(),
                        2, 0.22, 0.08, 0.22, 0.01
                );
            }
        }
    }

    private void followToOtherDimension(MinecraftServer server, ServerPlayer bot, TrackedGodHover gh, ServerPlayer summoner) {
        double[] goal = pickFollowGoal(summoner.level(), summoner);
        bot.level().sendParticles(ParticleTypes.END_ROD, gh.posX, gh.posY + 1.0, gh.posZ, 22, 0.45, 0.65, 0.45, 0.05);
        gh.lastVanishTick = serverTick;
        gh.posX = gh.anchorX = gh.driftGoalX = goal[0];
        gh.posY = gh.anchorY = goal[1];
        gh.posZ = gh.anchorZ = gh.driftGoalZ = goal[2];
        gh.vx = 0.0;
        gh.vz = 0.0;
        gh.blockedTicks = 0;
        server.getCommands().performPrefixedCommand(
                server.createCommandSourceStack().withSuppressedOutput(),
                String.format(Locale.ROOT, "execute in %s run tp %s %.2f %.2f %.2f",
                        summoner.level().dimension().identifier(), bot.getScoreboardName(), goal[0], goal[1], goal[2])
        );
    }

    private static double[] applySafeGodStep(ServerLevel level, double curX, double curY, double curZ, double vx, double vz) {
        double nx = curX + vx;
        double nz = curZ + vz;
        // Already touching a wall (spawned beside one): the centre column alone decides, so God can drift free.
        if (isHoverSpaceClear(level, nx, curY, nz)
                || (!isHoverSpaceClear(level, curX, curY, curZ) && isColumnClear(level, nx, curY, nz))) {
            return new double[]{nx, curY, nz};
        }
        return new double[]{curX, curY, curZ};
    }

    public boolean walkMerchantTo(MinecraftServer server, String botName, String targetPlayerName) {
        return walkNpcTo(server, botName, targetPlayerName);
    }

    /** Unified A* pathfinding walk request for BOTH Merchants AND Friendly/Companion Roaming NPCs! */
    public boolean walkNpcTo(MinecraftServer server, String botName, String targetPlayerName) {
        if (botName == null || targetPlayerName == null) return false;
        String key = botName.toLowerCase(Locale.ROOT);
        ServerPlayer bot = findOnlinePlayer(server, botName);
        ServerPlayer target = findOnlinePlayer(server, targetPlayerName);
        if (bot == null || target == null || bot.level() != target.level()) return false;
        if (bot.distanceTo(target) > 48.0f) return false;

        if (merchantBindings.containsKey(key)) {
            // Nobody walks off while a customer has the trade window open
            Villager backing = findBackingVillager(bot.level(), merchantBindings.get(key), bot);
            if (backing != null && backing.getTradingPlayer() != null) return false;
            MerchantWalkState walk = merchantWalks.get(key);
            if (walk != null && target.getUUID().equals(walk.targetUuid)) {
                walk.remainingTicks = 300; // asked again: he keeps what he knows about the way
                return true;
            }
            merchantWalks.put(key, new MerchantWalkState(target.getUUID(), 300, bot.position()));
            return true;
        }
        HumanAiState state = active.get(key);
        if (state != null) {
            boolean again = state.walkRequestTicks > 0 && target.getUUID().equals(state.walkRequestTargetUuid);
            state.walkRequestTargetUuid = target.getUUID();
            state.walkRequestTicks = 300;
            if (again) return true;
            state.navPath = List.of();
            state.navIndex = 0;
            state.lastPathTick = -100L;
            return true;
        }
        return false;
    }

    static void facePoint(ServerPlayer bot, double x, double y, double z) {
        double dx = x - bot.getX();
        double dy = y - bot.getEyeY();
        double dz = z - bot.getZ();
        double horiz = Math.sqrt(dx * dx + dz * dz);
        float yaw = (float) (Math.toDegrees(Math.atan2(-dx, dz)));
        float pitch = (float) Math.clamp(-Math.toDegrees(Math.atan2(dy, Math.max(0.01, horiz))), -35.0, 35.0);
        bot.setYRot(yaw);
        bot.setYHeadRot(yaw);
        bot.setXRot(pitch);
    }

    private void tickMerchantWalk(MinecraftServer server) {
        if (merchantWalks.isEmpty()) {
            return;
        }
        for (String key : new ArrayList<>(merchantWalks.keySet())) {
            MerchantWalkState ws = merchantWalks.get(key);
            if (ws == null) continue;
            if (!ws.nav.way.busy()) ws.remainingTicks--;

            ServerPlayer bot = findOnlinePlayer(server, key);
            if (bot == null || bot.isRemoved() || !bot.isAlive() || !(bot instanceof ServerPlayerInterface spi)) {
                navigator.dismountAndRemoveTempMount(bot, ws.nav);
                merchantWalks.remove(key);
                continue;
            }
            EntityPlayerActionPack pack = spi.getActionPack();
            ServerLevel level = bot.level();
            ServerPlayer target = null;
            if (ws.targetUuid != null) {
                for (ServerPlayer p : level.players()) {
                    if (p.getUUID().equals(ws.targetUuid) && p.isAlive() && !p.isRemoved()) {
                        target = p;
                        break;
                    }
                }
            }
            double dist = (target != null) ? bot.distanceTo(target) : 999.0;
            if (ws.remainingTicks <= 0 || target == null || dist <= 2.6 || dist > 48.0) {
                pack.setForward(0.0f);
                pack.setStrafing(0.0f);
                pack.setSprinting(false);
                navigator.dismountAndRemoveTempMount(bot, ws.nav);
                merchantWalks.remove(key);
                if (target != null) {
                    faceTarget(bot, target);
                }
                String vTag = merchantBindings.get(key);
                if (vTag != null) {
                    Villager backing = findBackingVillager(level, vTag, bot);
                    if (backing != null) {
                        backing.setPos(bot.getX(), bot.getY() - 2.2, bot.getZ());
                    }
                }
                continue;
            }

            if (isWaterGuardActive(key)) {
                continue; // short of air: the guard surfaces first, then the walk goes on
            }
            if (bot.getFoodData().getFoodLevel() < 17) {
                bot.getFoodData().setFoodLevel(17);
            }

            boolean arrived = navigator.stepToward(
                    bot, ws.nav, target.position(), 2.6, dist > 4.5, false, "", this, serverTick
            );
            String vTag = merchantBindings.get(key);
            if (vTag != null) {
                Villager backing = findBackingVillager(level, vTag, bot);
                if (backing != null) {
                    backing.setPos(bot.getX(), bot.getY() - 2.2, bot.getZ());
                }
            }
            if (arrived) {
                merchantWalks.remove(key);
                faceTarget(bot, target);
            }
        }
    }

    public InteractionResult onUseEntity(
            Player player,
            Level world,
            InteractionHand hand,
            Entity entity,
            EntityHitResult hitResult
    ) {
        if (world.isClientSide()) {
            return InteractionResult.PASS;
        }
        if (entity instanceof LivingEntity le
                && (KestrelScoutManager.isProtectedKestrelMount(le)
                    || le.entityTags().contains(H0NavigatorPolicy.TEMP_MOUNT_TAG))) {
            return InteractionResult.FAIL;
        }
        if (hand != InteractionHand.MAIN_HAND) {
            return InteractionResult.PASS;
        }
        if (player instanceof ServerPlayer pointing) {
            InteractionResult picked = villagerMoves.onUseEntity(pointing, entity);
            if (picked != InteractionResult.PASS) return picked;
        }
        if (!(player instanceof ServerPlayer sp) || !(entity instanceof ServerPlayer targetBot)) {
            return InteractionResult.PASS;
        }
        String key = targetBot.getScoreboardName().toLowerCase(Locale.ROOT);
        String villagerTag = merchantBindings.get(key);
        if (villagerTag == null || villagerTag.isBlank()) {
            return InteractionResult.PASS;
        }
        if (sp.entityTags().contains("mc1_traitor")) {
            faceTarget(targetBot, sp);
            String[] pool = TRAITOR_REFUSALS;
            int prev = lastTraitorRefusalIdx.getOrDefault(sp.getUUID(), -1);
            int idx = java.util.concurrent.ThreadLocalRandom.current().nextInt(pool.length);
            if (pool.length > 1 && idx == prev) {
                idx = (idx + 1 + java.util.concurrent.ThreadLocalRandom.current().nextInt(pool.length - 1)) % pool.length;
            }
            lastTraitorRefusalIdx.put(sp.getUUID(), idx);
            sp.sendSystemMessage(
                    net.minecraft.network.chat.Component.literal(pool[idx])
                            .withStyle(net.minecraft.ChatFormatting.RED),
                    false
            );
            return InteractionResult.SUCCESS;
        }
        ServerLevel level = (ServerLevel) world;
        Villager backing = findBackingVillager(level, villagerTag, targetBot);
        if (backing == null) {
            return InteractionResult.PASS;
        }
        // One customer at a time: a second one would close both trade windows
        Player customer = backing.getTradingPlayer();
        if (customer != null && customer != sp && customer.isAlive() && !customer.isRemoved()) {
            faceTarget(targetBot, sp);
            sp.sendSystemMessage(
                    net.minecraft.network.chat.Component.literal("Serving " + customer.getScoreboardName() + ". One moment, friend.")
                            .withStyle(net.minecraft.ChatFormatting.YELLOW),
                    true
            );
            return InteractionResult.SUCCESS;
        }
        // Keep backing villager directly beneath the merchant (within stillValid range) and open native Trade GUI!
        backing.setPos(targetBot.getX(), targetBot.getY() - 2.2, targetBot.getZ());
        faceTarget(targetBot, sp);
        MerchantDesk.open(sp, backing, villagerTag);
        return InteractionResult.SUCCESS;
    }

    private Villager findBackingVillager(ServerLevel level, String villagerTag, ServerPlayer bot) {
        UUID cached = merchantVillagerUuids.get(villagerTag);
        if (cached != null) {
            Entity e = level.getEntity(cached);
            if (e instanceof Villager v && !v.isRemoved() && v.entityTags().contains(villagerTag)) {
                return v;
            }
            merchantVillagerUuids.remove(villagerTag, cached);
        }
        Villager best = null;
        double bestDistSq = 256.0;
        for (Entity e : level.getAllEntities()) {
            if (e instanceof Villager v && !v.isRemoved() && v.entityTags().contains(villagerTag)) {
                double dSq = v.distanceToSqr(bot);
                if (dSq < bestDistSq) {
                    bestDistSq = dSq;
                    best = v;
                }
            }
        }
        if (best != null) {
            merchantVillagerUuids.put(villagerTag, best.getUUID());
        }
        return best;
    }

    private static void faceTarget(ServerPlayer bot, Entity target) {
        double dx = target.getX() - bot.getX();
        double dy = (target.getEyeY()) - bot.getEyeY();
        double dz = target.getZ() - bot.getZ();
        double horiz = Math.sqrt(dx * dx + dz * dz);
        float yaw = (float) (Math.toDegrees(Math.atan2(-dx, dz)));
        float pitch = (float) Math.clamp(-Math.toDegrees(Math.atan2(dy, Math.max(0.01, horiz))), -45.0, 45.0);
        bot.setYRot(yaw);
        bot.setYHeadRot(yaw);
        bot.setXRot(pitch);
    }

    /** As far as a Skeleton shoots, and a little more. */
    private static final double WARD_REACH = 24.0;

    private void tickMerchants(MinecraftServer server) {
        if (merchantBindings.isEmpty() || (serverTick % 10L) != 0L) {
            return;
        }
        for (Map.Entry<String, String> entry : new ArrayList<>(merchantBindings.entrySet())) {
            String key = entry.getKey();
            ServerPlayer bot = findOnlinePlayer(server, key);
            if (bot == null || bot.isRemoved() || !bot.isAlive()) {
                continue;
            }
            ServerLevel level = bot.level();

            // 0. Anti-Trap: Merchants can NEVER be trapped inside a player's Boat or Minecart (keep own mc1_mount!)
            if (bot.isPassenger()) {
                Entity veh = bot.getVehicle();
                if (veh != null && !veh.entityTags().contains("mc1_mount")) {
                    bot.stopRiding();
                    if (!(veh instanceof LivingEntity)) {
                        veh.discard();
                    }
                    bot.push(0.0, 0.35, 0.0);
                }
            }

            // 1. Self-Defense against hostile Mobs / Creepers (prevents players cheesing Merchants with mobs!)
            LivingEntity mobThreat = null;
            UUID threatId = merchantMobThreats.get(key);
            if (threatId != null) {
                Entity te = level.getEntity(threatId);
                if (te instanceof LivingEntity le && le.isAlive() && !le.isRemoved() && bot.distanceTo(le) <= (le instanceof net.minecraft.world.entity.monster.Enemy ? WARD_REACH : 8.5)
                        && bot.hasLineOfSight(le) && (le instanceof net.minecraft.world.entity.monster.Enemy || !(le instanceof net.minecraft.world.entity.Mob pet) || pet.getTarget() == bot)) { // a dog that let go is left alone
                    mobThreat = le;
                } else {
                    merchantMobThreats.remove(key);
                }
            }
            if (mobThreat == null) {
                List<net.minecraft.world.entity.Mob> nearMobs = level.getEntitiesOfClass(
                        net.minecraft.world.entity.Mob.class,
                        bot.getBoundingBox().inflate(WARD_REACH),
                        m -> m.isAlive() && !m.isRemoved() && !m.entityTags().contains(GUARD_TAG)
                                && HumanAiController.isRealThreat(m) && (m.getTarget() == bot || bot.distanceTo(m) <= 6.0) && bot.hasLineOfSight(m)
                );
                double bestMobDist = Double.MAX_VALUE;
                for (net.minecraft.world.entity.Mob m : nearMobs) {
                    double d = bot.distanceTo(m);
                    if (d < bestMobDist) {
                        bestMobDist = d;
                        mobThreat = m;
                    }
                }
            }
            if (mobThreat != null) {
                idleLife.interrupt(key, serverTick);
                faceTarget(bot, mobThreat);
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                double dx = mobThreat.getX() - bot.getX();
                double dz = mobThreat.getZ() - bot.getZ();
                double norm = Math.max(0.01, Math.hypot(dx, dz));
                float wardDmg = (mobThreat instanceof Creeper) ? 12.0f : 8.5f;
                // D11: use a non-entity damage source. A fake player is a Player, so playerAttack(bot) would count as a
                // player kill (XP + killed_by_player loot such as blaze rods). generic() keeps vanilla non-player drops.
                mobThreat.hurtServer(level, level.damageSources().generic(), wardDmg);
                if (norm <= 8.5) {
                    mobThreat.push((dx / norm) * 1.15, 0.42, (dz / norm) * 1.15);
                } else { // an archer far off: a bolt of light goes over to him
                    MoveFx.line(level, bot.getEyePosition().add(0, -0.3, 0), mobThreat.getBoundingBox().getCenter(), 0.4, ParticleTypes.END_ROD);
                    level.playSound(null, bot.getX(), bot.getY(), bot.getZ(), net.minecraft.sounds.SoundEvents.ILLUSIONER_CAST_SPELL,
                            net.minecraft.sounds.SoundSource.PLAYERS, 0.8f, 1.5f);
                }
                level.sendParticles(ParticleTypes.SWEEP_ATTACK, mobThreat.getX(), mobThreat.getY() + 1.0, mobThreat.getZ(), 1, 0, 0, 0, 0);
                level.sendParticles(ParticleTypes.ENCHANT, bot.getX(), bot.getY() + 1.2, bot.getZ(), 8, 0.4, 0.4, 0.4, 0.1);
                if (!mobThreat.isAlive()) {
                    merchantMobThreats.remove(key);
                }
            } else {
                // Recover HP from stray mob hits if no player recently assaulted this merchant
                long lastPlayerHit = merchantLastPlayerHitTick.getOrDefault(key, -1000L);
                if ((serverTick - lastPlayerHit) > 200L && bot.getHealth() < bot.getMaxHealth() && (serverTick % 40L) == 0L) {
                    bot.setHealth(Math.min(bot.getMaxHealth(), bot.getHealth() + 4.0f));
                }
                // Gently look toward nearest real player within 10 blocks so merchants feel alive
                ServerPlayer nearest = null;
                double bestSq = 100.0;
                for (ServerPlayer p : level.players()) {
                    if (p == bot || isFakeOrManagedPlayer(p) || p.isSpectator()) continue;
                    double dSq = bot.distanceToSqr(p);
                    if (dSq < bestSq) {
                        bestSq = dSq;
                        nearest = p;
                    }
                }
                if (nearest != null && !idleLife.ownsGaze(key, serverTick)) {
                    faceTarget(bot, nearest);
                }
            }

            Villager backing = findBackingVillager(level, entry.getValue(), bot);
            if (backing != null && backing.distanceToSqr(bot.getX(), bot.getY() - 2.2, bot.getZ()) > 1.0) {
                backing.setPos(bot.getX(), bot.getY() - 2.2, bot.getZ());
            }
            if (backing != null) {
                MerchantDesk.refresh(backing, entry.getValue());
            }
        }
    }

    public HumanAiState attach(ServerPlayer bot, CombatStyle style, HumanAiState.Stance stance, Vec3 homePos) {
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        NpcIdleLife.leaveStraySeat(bot);
        HumanAiState state = new HumanAiState(
                bot.getScoreboardName(),
                style,
                stance,
                homePos != null ? homePos : bot.position(),
                bot.getYRot(),
                bot.getXRot()
        );
        active.put(key, state);
        LOGGER.info("[MC1-HUMAN-AI] ATTACHED {} style={} stance={} home=({},{},{})",
                bot.getScoreboardName(), style.name(), stance.name(),
                Math.round(state.homePos.x), Math.round(state.homePos.y), Math.round(state.homePos.z));
        return state;
    }

    public boolean applyPolicy(
            ServerPlayer bot,
            float gappleHp,
            float critChance,
            int strafeFlip,
            boolean axeBreak,
            boolean pearl,
            boolean antiPillar,
            int adaptLvl,
            String squadId
    ) {
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null) {
            return false;
        }
        state.policy.apply(gappleHp, critChance, strafeFlip, axeBreak, pearl, antiPillar, adaptLvl, squadId);
        LOGGER.info("[MC1-HUMAN-AI] POLICY {} adapt={} gapple={} crit={} axe={} pearl={} pillar={} squad={}",
                bot.getScoreboardName(), state.policy.adaptationLevel,
                state.policy.gappleHpThreshold, state.policy.critJumpChance,
                state.policy.axeShieldBreak, state.policy.useEnderPearl,
                state.policy.antiPillarBow, state.policy.squadId);
        return true;
    }

    public boolean applyExtendedPolicy(
            ServerPlayer bot,
            boolean cobweb,
            boolean waterMlg,
            boolean windCharge,
            boolean crossbow,
            boolean bait,
            float flank
    ) {
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null) {
            return false;
        }
        state.policy.applyExtended(cobweb, waterMlg, windCharge, crossbow, bait, flank);
        LOGGER.info("[MC1-HUMAN-AI] POLICYEX {} cobweb={} water={} wind={} xbow={} bait={} flank={}",
                bot.getScoreboardName(), cobweb, waterMlg, windCharge, crossbow, bait, flank);
        return true;
    }

    public boolean setCompanion(ServerPlayer bot, ServerPlayer owner, boolean guardMode) {
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null || owner == null) {
            return false;
        }
        state.isCompanion = true;
        state.duelMode = false; // the owner's order comes before a duel
        state.ownerUuid = owner.getUUID();
        state.ownerName = owner.getScoreboardName();
        state.stance = guardMode ? HumanAiState.Stance.COMPANION_GUARD : HumanAiState.Stance.COMPANION_FOLLOW;
        if (guardMode) {
            state.homePos = bot.position();
        }
        state.targetUuid = null;
        state.targetName = null;
        LOGGER.info("[MC1-HUMAN-AI] COMPANION {} owner={} mode={}",
                bot.getScoreboardName(), owner.getScoreboardName(), state.stance.name());
        return true;
    }

    public String configureCompanionV2(
            MinecraftServer server,
            String botName,
            String ownerName,
            String roleRaw,
            String tierRaw,
            int ownerGearTier,
            String modeRaw
    ) {
        if (server == null) return "ERR no_server";
        ServerPlayer bot = findOnlinePlayer(server, botName);
        ServerPlayer owner = findOnlinePlayer(server, ownerName);
        if (bot == null || owner == null) return "ERR offline";
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        H5CompanionPolicy.Role role = H5CompanionPolicy.Role.parse(roleRaw);
        H5CompanionPolicy.Tier tier = H5CompanionPolicy.Tier.parse(tierRaw);
        int effGear = H5CompanionPolicy.effectiveGearTier(
                ownerGearTier, tier, state == null ? 1 : state.companionLevel);
        boolean guardMode = modeRaw != null && modeRaw.trim().equalsIgnoreCase("guard");
        CombatStyle cs = switch (role) {
            case GARRICK -> CombatStyle.LANCER;
            case FINN -> CombatStyle.ARCHER;
            case ELARA -> CombatStyle.CLERIC;
            case SERA -> CombatStyle.KNIGHT;
        };
        if (state == null) {
            state = attach(bot, cs, guardMode ? HumanAiState.Stance.COMPANION_GUARD : HumanAiState.Stance.COMPANION_FOLLOW, bot.position());
        } else {
            state.style = cs;
        }
        state.isCompanion = true;
        state.duelMode = false; // the owner's order comes before a duel
        state.ownerUuid = owner.getUUID();
        state.ownerName = owner.getScoreboardName();
        state.companionRole = role;
        state.companionTier = tier;
        state.companionGearTier = effGear;
        state.stance = guardMode ? HumanAiState.Stance.COMPANION_GUARD : HumanAiState.Stance.COMPANION_FOLLOW;
        if (guardMode) {
            state.homePos = bot.position();
        }
        state.targetUuid = null;
        state.targetName = null;
        equipCompanionGear(bot, role, tier, effGear, state.companionLevel);
        LOGGER.info("[MC1-HUMAN-AI] COMPANIONV2 {} owner={} role={} tier={} gear={} mode={}",
                bot.getScoreboardName(), owner.getScoreboardName(), role.name(), tier.name(), effGear, state.stance.name());
        return String.format(
                Locale.ROOT,
                "COMPANIONV2_OK bot=%s owner=%s role=%s tier=%s gear=%d mode=%s",
                bot.getScoreboardName(), owner.getScoreboardName(), role.name(), tier.name(), effGear, state.stance.name()
        );
    }

    public String upgradeCompanionGear(MinecraftServer server, String botName, String tierRaw, int ownerGearTier) {
        if (server == null) return "ERR no_server";
        ServerPlayer bot = findOnlinePlayer(server, botName);
        if (bot == null) return "ERR offline";
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null || !state.isCompanion) return "ERR not_companion";
        H5CompanionPolicy.Tier tier = (tierRaw == null || tierRaw.isBlank())
                ? state.companionTier
                : H5CompanionPolicy.Tier.parse(tierRaw);
        int effGear = H5CompanionPolicy.effectiveGearTier(ownerGearTier, tier, state.companionLevel);
        state.companionTier = tier;
        state.companionGearTier = effGear;
        equipCompanionGear(bot, state.companionRole, tier, effGear, state.companionLevel);
        return String.format(Locale.ROOT, "COMPANIONV2_GEAR bot=%s tier=%s gear=%d",
                bot.getScoreboardName(), tier.name(), effGear);
    }

    /** What this companion learned with its owner. The outfit follows with the next `config` or `gear`. */
    public String setCompanionLevel(String botName, int level) {
        HumanAiState st = active.get((botName == null ? "" : botName).toLowerCase(Locale.ROOT));
        if (st == null || !st.isCompanion) return "ERR not_companion";
        st.companionLevel = H5CompanionPolicy.clampLevel(level);
        return "COMPANIONV2_LEVEL bot=" + st.botName + " level=" + st.companionLevel;
    }

    /** The player this outlaw came for. "none": he had his say and stays where he is. */
    public String setQuarry(MinecraftServer server, String botName, String playerName) {
        HumanAiState st = getState(botName);
        if (st == null || st.isCompanion) return "ERR no_npc";
        ServerPlayer player = "none".equals(playerName) ? null : findOnlinePlayer(server, playerName);
        if (player == null && !"none".equals(playerName)) return "ERR player_offline";
        st.quarryUuid = player == null ? null : player.getUUID();
        st.holdsGround = player == null;
        return "QUARRY " + st.botName + " " + playerName;
    }

    /** How this companion meets danger from now on. */
    public String setCompanionTactic(String botName, String word) {
        HumanAiState st = active.get((botName == null ? "" : botName).toLowerCase(Locale.ROOT));
        H5CompanionPolicy.Tactic tactic = H5CompanionPolicy.Tactic.parse(word);
        if (st == null || !st.isCompanion) return "ERR not_companion";
        if (tactic == null) return "ERR no_such_tactic";
        st.companionTactic = tactic;
        st.mobTargetUuid = null;
        st.companionTacticalPos = null;
        LOGGER.info("[MC1-HUMAN-AI] TACTIC {} {}", st.botName, tactic);
        return "COMPANIONV2_TACTIC bot=" + st.botName + " tactic=" + tactic;
    }

    /** A foe fell to a companion or its owner while both stood near: the companion learns from it. */
    private void creditCompanions(LivingEntity victim, DamageSource source, int deed) {
        if (!(source.getEntity() instanceof ServerPlayer killer) || !(victim.level() instanceof ServerLevel level)) return;
        for (ServerPlayer p : level.players()) {
            HumanAiState comp = active.get(p.getScoreboardName().toLowerCase(Locale.ROOT));
            if (comp == null || !comp.isCompanion || comp.ownerUuid == null) continue;
            Entity owner = level.getEntity(comp.ownerUuid);
            if (owner != null && (killer == p || killer == owner)
                    && p.distanceTo(victim) <= H5CompanionPolicy.DEED_RANGE
                    && owner.distanceTo(victim) <= H5CompanionPolicy.DEED_RANGE) {
                comp.companionDeeds += deed;
            }
        }
    }

    public String companionV2Status(String botName) {
        HumanAiState st = active.get((botName == null ? "" : botName).toLowerCase(Locale.ROOT));
        if (st == null || !st.isCompanion) return "ERR not_companion";
        return String.format(
                Locale.ROOT,
                "COMPANIONV2 bot=%s owner=%s role=%s tier=%s gear=%d mode=%s level=%d deeds=%d tactic=%s",
                st.botName, st.ownerName == null ? "" : st.ownerName,
                st.companionRole.name(), st.companionTier.name(), st.companionGearTier, st.stance.name(),
                st.companionLevel, st.companionDeeds, st.companionTactic
        );
    }

    private static void equipCompanionGear(
            ServerPlayer bot,
            H5CompanionPolicy.Role role,
            H5CompanionPolicy.Tier tier,
            int effGear,
            int level
    ) {
        int g = Math.max(1, Math.min(H5CompanionPolicy.MAX_GEAR_TIER, effGear));
        int bonus = H5CompanionPolicy.enchantLevelBonus(tier, level);
        int extra = H5CompanionPolicy.extraSupplies(level);
        var reg = bot.level().registryAccess().lookupOrThrow(net.minecraft.core.registries.Registries.ENCHANTMENT);

        bot.getInventory().clearContent();
        ItemStack head = new ItemStack(g >= 5 ? Items.NETHERITE_HELMET : (g >= 3 ? Items.DIAMOND_HELMET : (g == 2 ? Items.IRON_HELMET : Items.LEATHER_HELMET)));
        ItemStack chest = new ItemStack(g >= 5 ? Items.NETHERITE_CHESTPLATE : (g >= 3 ? Items.DIAMOND_CHESTPLATE : (g == 2 ? Items.IRON_CHESTPLATE : Items.LEATHER_CHESTPLATE)));
        ItemStack legs = new ItemStack(g >= 5 ? Items.NETHERITE_LEGGINGS : (g >= 3 ? Items.DIAMOND_LEGGINGS : (g == 2 ? Items.IRON_LEGGINGS : Items.LEATHER_LEGGINGS)));
        ItemStack feet = new ItemStack(g >= 5 ? Items.NETHERITE_BOOTS : (g >= 3 ? Items.DIAMOND_BOOTS : (g == 2 ? Items.IRON_BOOTS : Items.LEATHER_BOOTS)));

        int protLvl = Math.min(4, (g >= 5 ? 3 : (g >= 4 ? 2 : (g >= 3 ? 1 : 0))) + bonus);
        if (protLvl > 0) {
            applyEnchantLvl(head, reg, Enchantments.PROTECTION, protLvl);
            applyEnchantLvl(chest, reg, Enchantments.PROTECTION, protLvl);
            applyEnchantLvl(legs, reg, Enchantments.PROTECTION, protLvl);
            applyEnchantLvl(feet, reg, Enchantments.PROTECTION, protLvl);
        }
        bot.setItemSlot(net.minecraft.world.entity.EquipmentSlot.HEAD, head);
        bot.setItemSlot(net.minecraft.world.entity.EquipmentSlot.CHEST, chest);
        bot.setItemSlot(net.minecraft.world.entity.EquipmentSlot.LEGS, legs);
        bot.setItemSlot(net.minecraft.world.entity.EquipmentSlot.FEET, feet);

        ItemStack sword = new ItemStack(g >= 5 ? Items.NETHERITE_SWORD : (g >= 3 ? Items.DIAMOND_SWORD : (g == 2 ? Items.IRON_SWORD : Items.STONE_SWORD)));
        int sharpLvl = Math.max(0, (g >= 5 ? 3 : (g >= 4 ? 2 : (g >= 3 ? 1 : 0))) + bonus);
        if (sharpLvl > 0) {
            applyEnchantLvl(sword, reg, Enchantments.SHARPNESS, sharpLvl);
        }

        switch (role) {
            case SERA -> {
                bot.getInventory().setItem(0, sword);
                bot.setItemSlot(net.minecraft.world.entity.EquipmentSlot.OFFHAND, new ItemStack(Items.SHIELD));
                bot.getInventory().setItem(2, new ItemStack(Items.GOLDEN_APPLE, (tier == H5CompanionPolicy.Tier.ELITE ? 4 : 2) + extra));
                bot.getInventory().setSelectedSlot(0);
            }
            case FINN -> {
                ItemStack bow = new ItemStack(Items.BOW);
                int powLvl = Math.max(0, (g >= 5 ? 3 : (g >= 3 ? 2 : (g == 2 ? 1 : 0))) + bonus);
                if (powLvl > 0) {
                    applyEnchantLvl(bow, reg, Enchantments.POWER, powLvl);
                }
                bot.getInventory().setItem(0, sword); // melee uses slot 0, the bow is looked up by item
                bot.getInventory().setItem(1, bow);
                bot.getInventory().setItem(2, new ItemStack(Items.GOLDEN_APPLE, (tier == H5CompanionPolicy.Tier.ELITE ? 3 : 2) + extra));
                bot.getInventory().setItem(9, new ItemStack(Items.ARROW, 64));
                bot.getInventory().setSelectedSlot(0);
            }
            case ELARA -> {
                ItemStack mace = new ItemStack(g >= 3 ? Items.MACE : Items.IRON_SWORD);
                bot.getInventory().setItem(0, mace);
                bot.getInventory().setItem(1, potionStack(
                        net.minecraft.world.item.alchemy.Potions.STRONG_HEALING, H5CompanionPolicy.HEAL_POTIONS + extra));
                bot.getInventory().setItem(2, potionStack(
                        net.minecraft.world.item.alchemy.Potions.SWIFTNESS, H5CompanionPolicy.BUFF_POTIONS));
                bot.getInventory().setItem(3, new ItemStack(Items.GOLDEN_APPLE, 2 + extra));
                bot.setItemSlot(net.minecraft.world.entity.EquipmentSlot.OFFHAND, new ItemStack(Items.SHIELD));
                bot.getInventory().setSelectedSlot(0);
            }
            case GARRICK -> {
                ItemStack spear = new ItemStack(g >= 5 ? Items.NETHERITE_SPEAR : (g >= 3 ? Items.DIAMOND_SPEAR : (g == 2 ? Items.IRON_SPEAR : Items.STONE_SPEAR)));
                applyEnchantLvl(spear, reg, Enchantments.LUNGE, Math.min(3, 1 + bonus));
                ItemStack trident = new ItemStack(Items.TRIDENT);
                applyEnchantLvl(trident, reg, Enchantments.LOYALTY, Math.min(3, 2 + bonus));
                bot.getInventory().setItem(0, spear);
                bot.getInventory().setItem(1, trident);
                bot.getInventory().setItem(2, new ItemStack(Items.GOLDEN_APPLE, (tier == H5CompanionPolicy.Tier.ELITE ? 4 : 2) + extra));
                bot.setItemSlot(net.minecraft.world.entity.EquipmentSlot.OFFHAND, new ItemStack(Items.SHIELD));
                bot.getInventory().setSelectedSlot(0);
            }
        }
        bot.setHealth(bot.getMaxHealth());
    }

    /** Splash potions do not stack by default: the stack carries its own limit. */
    private static ItemStack potionStack(
            net.minecraft.core.Holder<net.minecraft.world.item.alchemy.Potion> potion, int count
    ) {
        ItemStack stack = net.minecraft.world.item.alchemy.PotionContents.createItemStack(Items.SPLASH_POTION, potion);
        stack.set(net.minecraft.core.component.DataComponents.MAX_STACK_SIZE, count);
        stack.setCount(count);
        return stack;
    }

    static void applyEnchantLvl(
            ItemStack stack,
            net.minecraft.core.Registry<net.minecraft.world.item.enchantment.Enchantment> reg,
            net.minecraft.resources.ResourceKey<net.minecraft.world.item.enchantment.Enchantment> key,
            int level
    ) {
        if (level <= 0) return;
        reg.get(key).ifPresent(holder -> EnchantmentHelper.updateEnchantments(stack, m -> m.set(holder, level)));
    }

    /** Safely place a temporary combat block (Cobweb/Water) and auto-clean it back to Air! */
    public boolean placeTempBlock(ServerLevel level, BlockPos pos, BlockState stateToPlace, int durationTicks) {
        BlockState existing = level.getBlockState(pos);
        if (!(existing.isAir() || existing.is(Blocks.WATER)) || TrialArena.holds(level, pos) || !EditGuard.mayEdit(level, pos, null)) {
            return false;
        }
        if (!level.setBlockAndUpdate(pos, stateToPlace)) {
            return false;
        }
        tempBlocks.add(new TrackedTempBlock(level, pos, stateToPlace, existing, Math.clamp(durationTicks, 15, 260)));
        return true;
    }

    private void tickTempBlocks() {
        if (tempBlocks.isEmpty()) {
            return;
        }
        for (TrackedTempBlock tb : tempBlocks) {
            tb.remainingTicks--;
            if (tb.remainingTicks <= 0) {
                try {
                    BlockState cur = tb.level.getBlockState(tb.pos);
                    if (cur.is(tb.placedState.getBlock())) {
                        tb.level.setBlockAndUpdate(tb.pos, tb.replacedState);
                    }
                } catch (Exception ignored) {
                }
                tempBlocks.remove(tb);
            }
        }
    }

    public ServerPlayer findHostileBotNear(ServerPlayer self, double maxRange) {
        ServerPlayer closest = null;
        double bestSq = maxRange * maxRange;
        for (ServerPlayer cand : self.level().players()) {
            if (cand == self || !cand.isAlive() || cand.isRemoved()) continue;
            HumanAiState st = active.get(cand.getScoreboardName().toLowerCase(Locale.ROOT));
            if (st == null || st.isCompanion || st.stance != HumanAiState.Stance.HOSTILE || spars.isSparring(cand)) continue;
            double dSq = self.distanceToSqr(cand);
            if (dSq < bestSq) {
                bestSq = dSq;
                closest = cand;
            }
        }
        return closest;
    }

    public boolean setStance(ServerPlayer bot, HumanAiState.Stance stance, ServerPlayer target) {
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null) {
            return false;
        }
        state.stance = stance;
        state.duelMode = false;
        endRaid(state);
        if (stance != HumanAiState.Stance.HOSTILE) {
            state.combatPlacedBlocks.clear();
            state.walkingAwayTicks = 0;
            state.combatStartTick = -1L;
            state.healRetreatsUsed = 0;
            state.tacticsTriedMask = 0;
            state.activeSituation = HpCombatPolicy.CounterSituation.NORMAL;
            state.activeTactic = null;
            state.testTargetUuid = null;
        }
        if (target != null) {
            state.targetUuid = target.getUUID();
            state.targetName = target.getScoreboardName();
        } else if (stance != HumanAiState.Stance.HOSTILE) {
            state.targetUuid = null;
            state.targetName = null;
        }
        LOGGER.info("[MC1-HUMAN-AI] STANCE {} -> {} target={}",
                bot.getScoreboardName(), stance.name(), target != null ? target.getScoreboardName() : "none");
        return true;
    }

    /** Merchant ambush: this bandit strikes the merchant until a player draws it away. "none" ends the assault. */
    public String setRaidTarget(MinecraftServer server, String botName, String merchantName) {
        HumanAiState state = getState(botName);
        if (state == null || state.isCompanion) return "ERR no_npc";
        endRaid(state);
        if (merchantName.equalsIgnoreCase("none")) return "RAID none";
        ServerPlayer merchant = findOnlinePlayer(server, merchantName);
        if (merchant == null || !merchantBindings.containsKey(merchant.getScoreboardName().toLowerCase(Locale.ROOT))) {
            return "ERR no_merchant";
        }
        state.raidTargetUuid = merchant.getUUID();
        return "RAID " + merchant.getScoreboardName();
    }

    private static void endRaid(HumanAiState state) {
        if (state.raidTargetUuid != null && state.raidTargetUuid.equals(state.mobTargetUuid)) {
            state.mobTargetUuid = null;
        }
        state.raidTargetUuid = null;
    }

    private boolean isRaided(ServerPlayer merchant) {
        return active.values().stream().anyMatch(st -> merchant.getUUID().equals(st.raidTargetUuid));
    }

    /** OP-only QA seam: lets an isolated test server pit a non-duel hostile NPC against a Carpet fake player. */
    public boolean setTestTarget(MinecraftServer server, String botName, String targetName) {
        ServerPlayer bot = findOnlinePlayer(server, botName);
        ServerPlayer target = findOnlinePlayer(server, targetName);
        if (bot == null || target == null || bot == target || bot.level() != target.level()) {
            return false;
        }
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null) {
            return false;
        }
        state.stance = HumanAiState.Stance.HOSTILE;
        state.duelMode = false;
        state.targetUuid = target.getUUID();
        state.targetName = target.getScoreboardName();
        state.testTargetUuid = target.getUUID();
        state.combatStartTick = -1L;
        state.lastBotHitTick = -1L;
        state.lastCombatDamageTick = -1L;
        state.lastTargetWithin64Tick = -1L;
        state.walkingAwayTicks = 0;
        state.healRetreatsUsed = 0;
        state.tacticsTriedMask = 0;
        state.activeSituation = HpCombatPolicy.CounterSituation.NORMAL;
        state.activeTactic = null;
        state.combatPlacedBlocks.clear();
        LOGGER.info("[MC1-HUMAN-AI] TEST_TARGET {} -> {}", bot.getScoreboardName(), target.getScoreboardName());
        return true;
    }

    public boolean setWeakness(String botName, String weakness) {
        if (botName == null) return false;
        HumanAiState state = active.get(botName.toLowerCase(Locale.ROOT));
        if (state == null) return false;
        state.nemesisWeakness = (weakness == null || weakness.equalsIgnoreCase("none")) ? "" : weakness.trim().toLowerCase(Locale.ROOT);
        LOGGER.info("[MC1-HUMAN-AI] WEAKNESS {} -> {}", state.botName, state.nemesisWeakness);
        return true;
    }

    public boolean detach(MinecraftServer server, String name) {
        String key = name.toLowerCase(Locale.ROOT);
        HumanAiState removed = active.remove(key);
        if (removed != null) {
            removed.combatPlacedBlocks.clear();
        }
        npcNavStates.remove(key);
        idleLife.release(key);
        campManager.teardownCamp(key);
        clearMount(server, key);
        ServerPlayer bot = findOnlinePlayer(server, name);
        if (bot instanceof ServerPlayerInterface spi) {
            spi.getActionPack().stopAll();
        }
        if (removed != null) {
            navigator.dismountAndRemoveTempMount(bot, removed.navSession);
            LOGGER.info("[MC1-HUMAN-AI] DETACHED {}", removed.botName);
            return true;
        }
        return false;
    }

    /** The player this NPC is out for now, or null: its doors are those he may open. */
    String employerOf(ServerPlayer bot) {
        HumanAiState st = getState(bot.getScoreboardName());
        if (st != null && st.isCompanion) return st.ownerName;
        String builds = builderManager.ownerOfJob(bot.getScoreboardName());
        return builds != null ? builds : workerManager.employerOf(WorkerContractManager.workerIdOf(bot.getScoreboardName()));
    }

    public HumanAiState getState(String name) {
        if (name == null) return null;
        return active.get(name.toLowerCase(Locale.ROOT));
    }

    public Collection<HumanAiState> listStates() {
        return new ArrayList<>(active.values());
    }

    public boolean isManagedNpc(ServerPlayer player) {
        if (player == null) {
            return false;
        }
        String lower = player.getScoreboardName().toLowerCase(Locale.ROOT);
        return active.containsKey(lower)
                || merchantBindings.containsKey(lower)
                || godHovers.containsKey(lower)
                || builderManager.isManagedBuilder(lower)
                || lower.equals("aetherion");
    }

    public boolean isFakeOrManagedPlayer(ServerPlayer player) {
        if (NpcSpawnNeutrality.isNpc(player)) {
            return true;
        }
        return isManagedNpc(player);
    }

    // =========================================================================
    // Squad Helper Queries (for Phase 3 Cleric & Shared Squad Aggro)
    // =========================================================================
    public ServerPlayer findMostInjuredSquadmate(ServerPlayer self, String squadId, double maxRange) {
        if (squadId == null || squadId.isBlank()) {
            return null;
        }
        ServerPlayer worst = null;
        float worstRatio = 0.68f;
        for (ServerPlayer candidate : self.level().players()) {
            if (candidate == self || !candidate.isAlive() || candidate.isRemoved()) continue;
            HumanAiState st = active.get(candidate.getScoreboardName().toLowerCase(Locale.ROOT));
            if (st == null || !squadId.equals(st.policy.squadId)) continue;
            if (self.distanceTo(candidate) > maxRange) continue;
            float ratio = candidate.getHealth() / Math.max(1.0f, candidate.getMaxHealth());
            if (ratio < worstRatio) {
                worstRatio = ratio;
                worst = candidate;
            }
        }
        return worst;
    }

    public boolean hasAliveSquadmate(ServerPlayer self, String squadId) {
        if (squadId == null || squadId.isBlank()) {
            return false;
        }
        for (ServerPlayer candidate : self.level().players()) {
            if (candidate == self || !candidate.isAlive() || candidate.isRemoved()) continue;
            HumanAiState st = active.get(candidate.getScoreboardName().toLowerCase(Locale.ROOT));
            if (st != null && squadId.equals(st.policy.squadId)) {
                return true;
            }
        }
        return false;
    }

    /** Those of his squad who fight beside him within this range. */
    List<ServerPlayer> squadMates(ServerPlayer self, HumanAiState st, double range) {
        String squad = st.policy.squadId;
        List<ServerPlayer> out = new ArrayList<>();
        if (squad == null || squad.isBlank() || squad.equalsIgnoreCase("none")) return out;
        for (ServerPlayer p : self.level().players()) {
            HumanAiState other = p == self || !p.isAlive() || p.distanceTo(self) > range ? null : getState(p.getScoreboardName());
            if (other != null && squad.equals(other.policy.squadId) && other.stance == HumanAiState.Stance.HOSTILE
                    && !other.surrendered && other.walkingAwayTicks == 0) out.add(p);
        }
        return out;
    }

    /** One of his squad is in the middle of a strong move: two at once could not be told apart, nor answered. */
    boolean isMateBusy(ServerPlayer bot, HumanAiState st) {
        return squadMates(bot, st, 40.0).stream().map(p -> getState(p.getScoreboardName()))
                .anyMatch(o -> o.bigMove.isWindingUp() || o.held != null || o.flight != SignatureMoves.Flight.NO);
    }

    /** His move holds the foe in place: the others strike now. */
    void strikeNow(ServerPlayer bot) {
        HumanAiState st = getState(bot.getScoreboardName());
        if (st == null) return;
        for (ServerPlayer mate : squadMates(bot, st, 30.0)) {
            HumanAiState other = getState(mate.getScoreboardName());
            other.signaturePause = Math.min(other.signaturePause, SignaturePolicy.FOLLOW_UP_TICKS);
        }
    }

    /** Where he belongs in the formation of a group around this foe; null alone, with one mate, or in a pair, which takes turns. */
    Vec3 squadPlace(ServerPlayer bot, HumanAiState st, ServerPlayer foe) {
        if (st.policy.squadId == null || st.policy.squadId.startsWith(SquadPolicy.PAIR)) return null;
        List<ServerPlayer> all = squadMates(bot, st, 40.0);
        if (all.size() < 2) return null;
        all.add(bot);
        List<ServerPlayer> front = new ArrayList<>(), back = new ArrayList<>();
        for (ServerPlayer p : all) (backs(getState(p.getScoreboardName())) ? back : front).add(p);
        if (front.isEmpty()) return null;
        // The strongest leads: his side is where the others count from
        front.sort(java.util.Comparator.comparingDouble((ServerPlayer p) -> -p.getMaxHealth()).thenComparing(ServerPlayer::getScoreboardName));
        back.sort(java.util.Comparator.comparing(ServerPlayer::getScoreboardName));
        ServerPlayer lead = front.get(0);
        double first = Math.atan2(lead.getZ() - foe.getZ(), lead.getX() - foe.getX());
        boolean behind = back.contains(bot);
        float best = 0.0f; // only another one at close range can take his place
        for (ServerPlayer p : front) if (p != bot) best = Math.max(best, p.getHealth() / p.getMaxHealth());
        boolean hurt = !behind && SquadPolicy.fallsBack(bot.getHealth() / bot.getMaxHealth(), best);
        double side = behind ? SquadPolicy.sideBehind(back.indexOf(bot), first) : hurt ? first : SquadPolicy.side(front.indexOf(bot), front.size(), first);
        double far = behind ? SquadPolicy.BACK_FAR : hurt ? 8.0 : SquadPolicy.FRONT_FAR;
        return new Vec3(foe.getX() + Math.cos(side) * far, foe.getY(), foe.getZ() + Math.sin(side) * far);
    }

    /** True: the other one of his pair is at close range now. */
    boolean waitsForMate(ServerPlayer bot, HumanAiState st, long tick) {
        ServerPlayer mate = pairMate(bot, st);
        if (mate == null) return false;
        HumanAiState other = getState(mate.getScoreboardName());
        return SquadPolicy.waits(st.key, bot.getHealth() / bot.getMaxHealth(), backs(st),
                other.key, mate.getHealth() / mate.getMaxHealth(), backs(other), tick);
    }

    /** In a pair with somebody else, and it is his turn. */
    boolean isInFront(ServerPlayer bot, HumanAiState st) {
        return pairMate(bot, st) != null && !waitsForMate(bot, st, serverTick);
    }

    private static boolean backs(HumanAiState st) {
        return st.style.prefersBow || st.style == CombatStyle.CLERIC;
    }

    private ServerPlayer pairMate(ServerPlayer bot, HumanAiState st) {
        String squad = st.policy.squadId;
        if (squad == null || !squad.startsWith(SquadPolicy.PAIR)) return null;
        for (ServerPlayer p : bot.level().players()) {
            HumanAiState other = p == bot || !p.isAlive() ? null : getState(p.getScoreboardName());
            if (other != null && squad.equals(other.policy.squadId) && !other.surrendered && other.walkingAwayTicks == 0
                    && other.stance == HumanAiState.Stance.HOSTILE && p.distanceTo(bot) < 40.0) {
                return p;
            }
        }
        return null;
    }

    String setYield(String botName, int percent) {
        HumanAiState st = getState(botName);
        if (st == null) return "ERR no_npc";
        st.yieldShare = Math.max(0, Math.min(90, percent)) / 100.0f;
        return "YIELD_SET";
    }

    String setPeaceful(String botName, boolean on) {
        HumanAiState st = getState(botName);
        if (st == null) return "ERR no_npc";
        st.peaceful = on;
        return "PEACEFUL " + on;
    }

    /** The director ends his part of the fight: he gives up (`surrender`) or takes to his heels. */
    String endFight(MinecraftServer server, String botName, String reason) {
        ServerPlayer bot = findOnlinePlayer(server, botName);
        HumanAiState st = getState(botName);
        if (bot == null || st == null || st.surrendered) return "ERR no_npc";
        if (reason.equals("surrender")) {
            surrender(st, bot, null, false);
        } else {
            walkOff(st, st.targetName, reason);
        }
        return "FIGHT_ENDED";
    }

    /** Beaten without dying: the same report as a kill, then he walks off and nothing touches him any more. */
    private void surrender(HumanAiState st, ServerPlayer bot, ServerPlayer by, boolean lastByAlly) {
        st.surrendered = true;
        boolean fair = st.telemetry.playerMeleeDmg + st.telemetry.playerRangedDmg > st.telemetry.playerOtherDmg;
        String winner = by != null ? by.getScoreboardName() : st.targetName == null || st.targetName.isBlank() ? "unknown" : st.targetName;
        if (!st.telemetry.reportSent && !winner.equals("unknown")) {
            st.telemetry.reportSent = true;
            LOGGER.info("[MC1-HUMAN-AI] MATCH_REPORT {}", st.telemetry.toJson(st.botName, winner, false, serverTick,
                    HumanAiController.countHotbarItem(bot, Items.GOLDEN_APPLE), st.policy.adaptationLevel));
        }
        LOGGER.info("[MC1-HUMAN-AI] FIGHT_SHARES {}", st.shares.toJson(st.botName, by == null ? "" : winner, lastByAlly));
        LOGGER.info(String.format(Locale.ROOT, "[MC1-HUMAN-AI] SURRENDERED %s TO %s MODE %s AT %.2f %.2f %.2f DIM %s",
                st.botName, winner, fair ? "FULL" : "BASIC_ONLY", bot.getX(), bot.getY(), bot.getZ(),
                bot.level().dimension().identifier().toString()));
        bot.stopRiding();
        bot.getInventory().clearContent();
        bot.clearFire();
        walkOff(st, winner, "surrender");
    }

    private void walkOff(HumanAiState st, String from, String reason) {
        st.blowTicks = 0;
        st.windedTicks = 0;
        st.held = null;
        st.walkingAwayTicks = HpCombatPolicy.WALK_AWAY_TICKS;
        st.walkAwayStartTick = serverTick + 1L;
        st.walkAwayTargetName = from == null ? "" : from;
        st.walkAwayReason = reason;
        st.stance = HumanAiState.Stance.HOSTILE; // the walk away is part of that state
    }

    /** Squad Frontline Swap: returns an injured/retreating squadmate who needs a teammate to peel/intercept! */
    public ServerPlayer findRetreatingSquadmate(ServerPlayer self, String squadId, double maxRange) {
        if (squadId == null || squadId.isBlank()) {
            return null;
        }
        for (ServerPlayer candidate : self.level().players()) {
            if (candidate == self || !candidate.isAlive() || candidate.isRemoved()) continue;
            HumanAiState st = active.get(candidate.getScoreboardName().toLowerCase(Locale.ROOT));
            if (st == null || !squadId.equals(st.policy.squadId)) continue;
            if (self.distanceTo(candidate) > maxRange) continue;
            float hpRatio = candidate.getHealth() / Math.max(1.0f, candidate.getMaxHealth());
            if (st.isEatingGapple || st.retreatTicks > 0 || hpRatio < 0.42f) {
                return candidate;
            }
        }
        return null;
    }

    /** Live PvP Arena Bot-vs-Bot Duel launcher for realistic 20 TPS combat testing! */
    public boolean startDuel(MinecraftServer server, String nameA, String nameB) {
        ServerPlayer botA = findOnlinePlayer(server, nameA);
        ServerPlayer botB = findOnlinePlayer(server, nameB);
        if (botA == null || botB == null || botA == botB || botA.level() != botB.level()) {
            return false;
        }
        HumanAiState stA = active.get(botA.getScoreboardName().toLowerCase(Locale.ROOT));
        HumanAiState stB = active.get(botB.getScoreboardName().toLowerCase(Locale.ROOT));
        if (stA == null || stB == null) {
            return false;
        }
        for (HumanAiState st : new HumanAiState[]{stA, stB}) {
            if (st.duelMode) continue;
            st.duelMode = true;
            st.stanceBeforeDuel = st.stance;
            st.targetUuidBeforeDuel = st.targetUuid;
            st.targetNameBeforeDuel = st.targetName;
        }
        stA.stance = HumanAiState.Stance.HOSTILE;
        stB.stance = HumanAiState.Stance.HOSTILE;
        stA.targetUuid = botB.getUUID();
        stA.targetName = botB.getScoreboardName();
        stB.targetUuid = botA.getUUID();
        stB.targetName = botA.getScoreboardName();
        LOGGER.info("[MC1-HUMAN-AI] DUEL_START {} VS {}", stA.botName, stB.botName);
        return true;
    }

    private void alertSquadmates(String squadId, ServerPlayer attacker) {
        if (squadId == null || squadId.isBlank()) {
            return;
        }
        for (HumanAiState st : active.values()) {
            if (squadId.equals(st.policy.squadId)) {
                st.threatTable.seedIfAbsent(attacker.getUUID(), 1.0);
                if (HpCombatPolicy.LEAVE_AFTER_VICTORY.equals(st.walkAwayReason)) st.walkingAwayTicks = 0; // one struck, all fight
                // Phase I5: alert squadmates to HOSTILE without hijacking an already valid target!
                if (st.stance != HumanAiState.Stance.HOSTILE || st.targetUuid == null) {
                    st.targetUuid = attacker.getUUID();
                    st.targetName = attacker.getScoreboardName();
                }
                st.stance = HumanAiState.Stance.HOSTILE;
            }
        }
    }

    // =========================================================================
    // Online Player & Floating Chat Bubble Tracking (20 TPS)
    // =========================================================================
    public ServerPlayer findOnlinePlayer(MinecraftServer server, String name) {
        if (server == null || name == null || name.isBlank()) {
            return null;
        }
        name = WorkerContractManager.botName(name);
        ServerPlayer exact = server.getPlayerList().getPlayerByName(name);
        if (exact != null) {
            return exact;
        }
        String target = name.toLowerCase(Locale.ROOT);
        for (ServerPlayer p : server.getPlayerList().getPlayers()) {
            if (p.getScoreboardName().toLowerCase(Locale.ROOT).equals(target)) {
                return p;
            }
        }
        return null;
    }

    public boolean trackBubble(MinecraftServer server, String hostKey, String bubbleTag, int durationTicks) {
        String key = hostKey.toLowerCase(Locale.ROOT);
        TrackedBubble prev = bubbles.remove(key);
        if (prev != null) {
            discardBubbleEntity(server, prev.bubbleUuid, prev.bubbleTag);
        }
        Entity bubble = findEntityByTag(server, bubbleTag);
        if (bubble == null) {
            return false;
        }
        int clampedTicks = Math.clamp(durationTicks, 20, 400);
        Entity host = findHostEntity(server, hostKey);
        UUID hostUuid = (host != null) ? host.getUUID() : null;
        TrackedBubble tb = new TrackedBubble(hostKey, hostUuid, bubbleTag, bubble.getUUID(), clampedTicks);
        bubbles.put(key, tb);
        if (host != null && host.level() == bubble.level()) {
            bubble.setPos(host.getX(), host.getY() + host.getBbHeight() + 0.52, host.getZ());
        }
        return true;
    }

    private Entity findHostEntity(MinecraftServer server, String hostKey) {
        ServerPlayer player = findOnlinePlayer(server, hostKey);
        if (player != null) {
            return player;
        }
        return findEntityByTag(server, hostKey);
    }

    private Entity findEntityByTag(MinecraftServer server, String tag) {
        for (ServerLevel level : server.getAllLevels()) {
            for (Entity e : level.getAllEntities()) {
                if (!e.isRemoved() && e.entityTags().contains(tag)) {
                    return e;
                }
            }
        }
        return null;
    }

    private Entity findEntityByUuid(MinecraftServer server, UUID uuid) {
        if (uuid == null) return null;
        for (ServerLevel level : server.getAllLevels()) {
            Entity e = level.getEntity(uuid);
            if (e != null && !e.isRemoved()) {
                return e;
            }
        }
        return null;
    }

    private void discardBubbleEntity(MinecraftServer server, UUID uuid, String tag) {
        Entity byUuid = findEntityByUuid(server, uuid);
        if (byUuid != null) {
            byUuid.discard();
            return;
        }
        if (tag != null && !tag.isBlank()) {
            for (ServerLevel level : server.getAllLevels()) {
                for (Entity e : level.getAllEntities()) {
                    if (!e.isRemoved() && e.entityTags().contains(tag)) {
                        e.discard();
                    }
                }
            }
        }
    }

    private void tickBubbles(MinecraftServer server) {
        if (bubbles.isEmpty()) {
            return;
        }
        for (String key : new ArrayList<>(bubbles.keySet())) {
            TrackedBubble tb = bubbles.get(key);
            if (tb == null) continue;
            tb.remainingTicks--;
            Entity bubble = findEntityByUuid(server, tb.bubbleUuid);
            if (bubble == null || bubble.isRemoved()) {
                bubbles.remove(key);
                continue;
            }
            Entity host = (tb.hostUuid != null) ? findEntityByUuid(server, tb.hostUuid) : null;
            if (host == null) {
                host = findHostEntity(server, tb.hostKey);
                if (host != null) tb.hostUuid = host.getUUID();
            }
            if (tb.remainingTicks <= 0 || host == null || host.isRemoved() || !host.isAlive() || host.level() != bubble.level()) {
                bubble.discard();
                bubbles.remove(key);
                continue;
            }
            bubble.setPos(host.getX(), host.getY() + host.getBbHeight() + 0.52, host.getZ());
        }
    }

    public boolean startGodTrail(MinecraftServer server, String playerName, double tx, double tz, String label) {
        ServerPlayer p = findOnlinePlayer(server, playerName);
        if (p == null || p.isRemoved() || !p.isAlive()) return false;
        String key = p.getScoreboardName().toLowerCase(Locale.ROOT);
        String cleanLabel = (label == null || label.isBlank()) ? "Destination" : label.replace('_', ' ');
        godTrails.put(key, new TrackedGodTrail(p.getScoreboardName(), tx, tz, cleanLabel, 280)); // 14s animated golden ribbon!
        LOGGER.info("[MC1-HUMAN-AI] GOD_TRAIL {} -> ({},{}) [{}]", p.getScoreboardName(), (int) tx, (int) tz, cleanLabel);
        return true;
    }

    private static String compassBearing(double dx, double dz) {
        double deg = (Math.toDegrees(Math.atan2(dx, -dz)) + 360.0) % 360.0;
        String[] dirs = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"};
        return dirs[(int) Math.floor(((deg + 22.5) % 360.0) / 45.0)];
    }

    private void tickGodTrails(MinecraftServer server) {
        if (godTrails.isEmpty()) return;
        for (String key : new ArrayList<>(godTrails.keySet())) {
            TrackedGodTrail tr = godTrails.get(key);
            if (tr == null) continue;
            tr.remainingTicks--;
            ServerPlayer p = findOnlinePlayer(server, tr.playerName);
            if (p == null || p.isRemoved() || !p.isAlive() || tr.remainingTicks <= 0) {
                godTrails.remove(key);
                continue;
            }
            double dx = tr.targetX - p.getX();
            double dz = tr.targetZ - p.getZ();
            double dist = Math.hypot(dx, dz);
            ServerLevel level = p.level();
            if (dist < 6.0) {
                level.sendParticles(ParticleTypes.HAPPY_VILLAGER, p.getX(), p.getY() + 1.4, p.getZ(), 18, 0.7, 0.7, 0.7, 0.05);
                p.sendSystemMessage(
                        net.minecraft.network.chat.Component.literal("✦ You have arrived at " + tr.label + "!")
                                .withStyle(net.minecraft.ChatFormatting.GOLD),
                        true
                );
                godTrails.remove(key);
                continue;
            }
            // Emit animated golden Guidance of Grace waves every 3 ticks (high daylight visibility!)
            if (tr.remainingTicks % 3 == 0) {
                double ux = dx / dist;
                double uz = dz / dist;
                double maxLen = Math.min(24.0, dist);
                double phase = (280 - tr.remainingTicks) * 0.45;
                for (double step = 2.0; step <= maxLen; step += 1.8) {
                    double sx = p.getX() + ux * step;
                    double sz = p.getZ() + uz * step;
                    int surfY = level.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, (int) Math.floor(sx), (int) Math.floor(sz));
                    double baseY = (surfY > level.getMinY() && Math.abs(surfY - p.getY()) <= 10.0)
                            ? Math.max(p.getY() + 0.9, surfY + 0.85)
                            : (p.getY() + 1.25);
                    double sy = baseY + 0.35 * Math.sin(step * 0.45 - phase);
                    level.sendParticles(ParticleTypes.WAX_ON, sx, sy, sz, 2, 0.08, 0.08, 0.08, 0.01);
                    if (((int) step) % 3 == 0) {
                        level.sendParticles(ParticleTypes.END_ROD, sx, sy + 0.15, sz, 1, 0.04, 0.04, 0.04, 0.005);
                        level.sendParticles(ParticleTypes.FLAME, sx, sy, sz, 1, 0.04, 0.04, 0.04, 0.005);
                    }
                }
                // Tall radiant golden tip beacon at 24m (or destination)
                double tipX = p.getX() + ux * maxLen;
                double tipZ = p.getZ() + uz * maxLen;
                int tipSurf = level.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, (int) Math.floor(tipX), (int) Math.floor(tipZ));
                double tipY = (tipSurf > level.getMinY() && Math.abs(tipSurf - p.getY()) <= 12.0)
                        ? Math.max(p.getY() + 1.4, tipSurf + 1.4)
                        : (p.getY() + 1.9);
                level.sendParticles(ParticleTypes.TOTEM_OF_UNDYING, tipX, tipY, tipZ, 6, 0.25, 0.9, 0.25, 0.02);
                level.sendParticles(ParticleTypes.GLOW, tipX, tipY + 0.6, tipZ, 5, 0.25, 0.5, 0.25, 0.02);
            }
            if (tr.remainingTicks % 10 == 0) {
                String bearing = compassBearing(dx, dz);
                p.sendSystemMessage(
                        net.minecraft.network.chat.Component.literal(
                                "✦ Guidance of Grace → " + bearing + " • " + (int) Math.round(dist) + "m (" + tr.label + ")"
                        ).withStyle(net.minecraft.ChatFormatting.GOLD),
                        true
                );
            }
        }
    }

    public String recallPlayerToRespawn(MinecraftServer server, String playerName) {
        ServerPlayer p = findOnlinePlayer(server, playerName);
        if (p == null || p.isRemoved() || !p.isAlive()) return "ERR offline";
        ServerLevel oldLevel = p.level();
        oldLevel.sendParticles(ParticleTypes.PORTAL, p.getX(), p.getY() + 1.0, p.getZ(), 32, 0.5, 0.9, 0.5, 0.12);
        TeleportTransition tr = p.findRespawnPositionAndUseSpawnBlock(true, TeleportTransition.DO_NOTHING);
        if (tr == null) {
            tr = TeleportTransition.createDefault(p, TeleportTransition.DO_NOTHING);
        }
        ServerPlayer moved = p.teleport(tr);
        if (moved == null) moved = p;
        Vec3 pos = moved.position();
        moved.level().sendParticles(ParticleTypes.TOTEM_OF_UNDYING, pos.x, pos.y + 1.1, pos.z, 28, 0.5, 0.8, 0.5, 0.08);
        String dimId = moved.level().dimension().identifier().toString();
        LOGGER.info("[MC1-HUMAN-AI] GOD_RECALL {} -> {} ({},{},{})", moved.getScoreboardName(), dimId, (int) pos.x, (int) pos.y, (int) pos.z);
        return String.format(Locale.ROOT, "RECALLED %s %.1f %.1f %.1f", dimId, pos.x, pos.y, pos.z);
    }

    public String mendHeldItem(MinecraftServer server, String playerName, float pct) {
        ServerPlayer p = findOnlinePlayer(server, playerName);
        if (p == null || p.isRemoved() || !p.isAlive()) return "ERR offline";
        ItemStack stack = p.getMainHandItem();
        if (stack.isEmpty() || !stack.isDamageableItem() || stack.getDamageValue() <= 0) {
            return "NOT_DAMAGEABLE";
        }
        int maxDmg = stack.getMaxDamage();
        int curDmg = stack.getDamageValue();
        int heal = Math.max(1, Math.round(maxDmg * Math.max(0.05f, Math.min(1.0f, pct))));
        int newDmg = Math.max(0, curDmg - heal);
        stack.setDamageValue(newDmg);
        int repaired = curDmg - newDmg;
        p.level().sendParticles(ParticleTypes.ENCHANT, p.getX(), p.getY() + 1.3, p.getZ(), 24, 0.5, 0.5, 0.5, 0.25);
        p.level().sendParticles(ParticleTypes.HAPPY_VILLAGER, p.getX(), p.getY() + 1.2, p.getZ(), 12, 0.4, 0.4, 0.4, 0.05);
        LOGGER.info("[MC1-HUMAN-AI] GOD_MEND {} item={} repaired={}", p.getScoreboardName(), stack.getHoverName().getString(), repaired);
        return "MENDED " + stack.getHoverName().getString() + " +" + repaired;
    }

    public String checkPlayerCombat(MinecraftServer server, String playerName, int windowSec) {
        ServerPlayer p = findOnlinePlayer(server, playerName);
        if (p == null) return "COMBAT false 999";
        long last = playerLastCombatTick.getOrDefault(p.getUUID(), -999999L);
        long diffTicks = serverTick - last;
        long secAgo = Math.max(0L, diffTicks / 20L);
        boolean inCombat = diffTicks >= 0 && diffTicks < (windowSec * 20L);
        return "COMBAT " + inCombat + " " + secAgo;
    }

    public void setSecondWind(String playerName, boolean enabled) {
        if (playerName == null || playerName.isBlank()) return;
        String key = playerName.toLowerCase(Locale.ROOT);
        if (enabled) {
            secondWindArmed.add(key);
        } else {
            secondWindArmed.remove(key);
        }
    }

    /** An error in one kind of worker must not stop the server: its contracts at work are paused and it rests for a minute. */
    private void tickWorkers(String type, Runnable work) {
        if (serverTick < workersRestUntilTick.getOrDefault(type, 0L)) return;
        try {
            work.run();
        } catch (Exception ex) {
            workersRestUntilTick.put(type, serverTick + 1200L);
            LOGGER.error("[MC1-HUMAN-AI] Worker tick {} failed, next try in a minute", type, ex);
            workerManager.stopServedContracts(type);
        }
    }

    /** What an NPC shoots or throws is part of its kit: nobody picks it up. A loyal trident still flies back to it. */
    public void onProjectileLoaded(Entity e) {
        if (e instanceof net.minecraft.world.entity.projectile.arrow.AbstractArrow a
                && a.getOwner() instanceof ServerPlayer p && NpcSpawnNeutrality.isNpc(p)) {
            a.pickup = net.minecraft.world.entity.projectile.arrow.AbstractArrow.Pickup.DISALLOWED;
            if (a instanceof net.minecraft.world.entity.projectile.arrow.ThrownTrident) {
                npcTridents.put(a, p.getUUID());
            }
        }
    }

    /** The trident of an NPC that died or left goes with it. */
    private void clearTridents(MinecraftServer server) {
        npcTridents.entrySet().removeIf(e -> {
            ServerPlayer owner = server.getPlayerList().getPlayer(e.getValue());
            if (!e.getKey().isRemoved() && (owner == null || !owner.isAlive())) {
                e.getKey().discard();
            }
            return e.getKey().isRemoved();
        });
    }

    public void tick(MinecraftServer server) {
        serverTick++;
        clearTridents(server);
        mercies.tick();
        races.tick();
        spars.tick(); // also while NPCs are switched off: the rest after a duel, when nothing hurts him, must end
        if (spawnControl.policy.suppressed()) {
            if (serverTick % 20L == 0L) {
                tickPlayerActivities(server);
                spawnControl.tick(server);
            }
            signatures.tick(server); // what the players still see of the last fight goes away
            presence.tick(server);
            return;
        }
        processPendingPlacements(server);
        if (serverTick % 20L == 0L) {
            tickPlayerActivities(server);
        }
        if (serverTick % 1200L == 0L) {
            playerLastCombatTick.entrySet().removeIf(e -> (serverTick - e.getValue()) > 1200L);
        }
        tickGodHover(server);
        tickGodTrails(server);
        // HP.4: Universal per-tick drowning guard runs BEFORE ALL per-type NPC ticks (incl. stationary merchants & Bram!)
        tickUniversalWaterGuard(server);
        builderManager.tick(server);
        tickWorkers("contracts", () -> workerManager.tick(server, serverTick));
        chestDesk.tick();
        tickWorkers("glow", () -> workerManager.glow.tick(server));
        tickWorkers("mira", () -> miraManager.tick(server, serverTick));
        tickWorkers("tomas", () -> tomasManager.tick(server, serverTick));
        tickWorkers("villagers", () -> villagerMoves.tick(server, serverTick));
        tickWorkers("odette", () -> odetteManager.tick(server, serverTick));
        tickWorkers("dorin", () -> dorinManager.tick(server, serverTick));
        tickWorkers("cave", () -> caveManager.tick(server, serverTick));
        tickWorkers("kestrel", () -> kestrelManager.tick(server, serverTick));
        tickBubbles(server);
        tickTempBlocks();
        signatures.tick(server);
        presence.tick(server);
        campManager.tick();
        navigator.tickDoorClosures(server, serverTick);
        tickMerchantWalk(server);
        tickMerchants(server);
        if (serverTick % 200L == 0L) {
            NpcSpawnNeutrality.keepRested(server.getPlayerList().getPlayers());
        }
        idleLife.tick(server, merchantBindings.keySet(), merchantWalks.keySet(), this, serverTick);
        if (active.isEmpty()) {
            return;
        }
        for (String key : new ArrayList<>(active.keySet())) {
            HumanAiState state = active.get(key);
            if (state == null) {
                continue;
            }
            ServerPlayer bot = findOnlinePlayer(server, state.botName);
            if (bot == null || bot.isRemoved()) {
                active.remove(key);
                continue;
            }
            try {
                HumanAiController.tickBot(bot, state, this, serverTick);
            } catch (Exception ex) {
                LOGGER.warn("[MC1-HUMAN-AI] Tick error for {}: {}", state.botName, ex.toString());
            }
        }
    }

    // =========================================================================
    // v4.2 AFK / Auto-Farm Telemetry & 64-Block Sanctuary Bell Protection
    // =========================================================================
    private static final long AFK_IDLE_TICKS = 180L * 20L;        // 3 minutes completely still
    private static final long AUTO_FARM_TICKS = 240L * 20L;       // 4 minutes inside <= 4-block radius (auto-clicker / AFK pool)
    private static final long MANUAL_AFK_WARMUP_TICKS = 10L * 20L;// 10s warm-up outside combat
    /**
     * HP.4: Universal per-tick drowning & water-exit guard for ALL managed NPCs
     * (active roaming/companions, stationary or walking merchants, hired workers, and Guild Builders — skipping God).
     * Runs every single tick BEFORE per-type ticks so merchants (10-tick loop) never drown!
     */
    private void tickUniversalWaterGuard(MinecraftServer server) {
        Set<String> allKeys = new java.util.HashSet<>();
        allKeys.addAll(active.keySet());
        allKeys.addAll(merchantBindings.keySet());
        allKeys.addAll(builderManager.getActiveBuilderNames());
        ServerPlayer idleBram = findOnlinePlayer(server, "bram");
        if (idleBram instanceof EntityPlayerMPFake) {
            allKeys.add("bram");
        }
        for (String worker : WorkerContractManager.registeredWorkerNames()) {
            if (findOnlinePlayer(server, worker) instanceof EntityPlayerMPFake) {
                allKeys.add(worker);
            }
        }
        if (allKeys.isEmpty()) {
            return;
        }
        for (String key : allKeys) {
            if (godHovers.containsKey(key)) {
                continue;
            }
            ServerPlayer bot = findOnlinePlayer(server, key);
            if (bot == null || bot.isRemoved() || !bot.isAlive() || !(bot instanceof ServerPlayerInterface spi)) {
                npcNavStates.remove(key);
                continue;
            }
            NpcNavState ns = npcNavStates.computeIfAbsent(key, k -> new NpcNavState());
            HumanAiState aiState = active.get(key);
            NpcWaterHelper.WaterTracker wt = (aiState != null) ? aiState.waterTracker : ns.waterTracker;
            EntityPlayerActionPack pack = spi.getActionPack();

            boolean workerBusy = WorkerContractManager.isRegisteredWorkerName(key) && isWorkerBusy(key, ns);
            boolean hostile = aiState != null && aiState.stance == HumanAiState.Stance.HOSTILE && !aiState.isCompanion;
            if (hostile) {
                // PvP NPCs run HP.1 air priority inside HumanAiController.tickHostile
                ns.waterGuardActive = false;
                ns.wasSwimming = false;
                continue;
            }
            if (!bot.isInWater() || NpcWaterHelper.hasWaterBreathing(bot)) {
                ns.idleSubmergedTicks = 0;
                if (ns.waterGuardActive && !NpcWaterHelper.hasWaterBreathing(bot) && !builderManager.isWorking(key)
                        && HpSwimPolicy.isBobbing(serverTick - ns.lastInWaterTick, bot.onGround(), bot.isPassenger())) {
                    continue; // letting go here would restart the no-progress count at every bob
                }
                if (ns.wasSwimming) {
                    ns.wasSwimming = false;
                    releaseWaterGuard(bot, pack, ns, wt);
                }
                continue;
            }
            ns.wasSwimming = true;
            ns.lastInWaterTick = serverTick;
            if (builderManager.isWorking(key)) {
                // Bram on a job is immortal and loses no air: BuilderJobManager steers him, also under water
                if (ns.waterGuardActive) {
                    releaseWaterGuard(bot, pack, ns, wt);
                }
                continue;
            }

            boolean busy = workerBusy || hasActiveGoal(bot, key, aiState);
            ServerLevel level = bot.level();
            BlockPos headPos = BlockPos.containing(bot.getX(), bot.getEyeY(), bot.getZ());
            NpcWaterHelper.AirEscapeResult airEsc = NpcWaterHelper.findAirEscape(level, headPos, this, 400, 16);
            boolean breathing = headPos.equals(airEsc.airCell());
            ns.idleSubmergedTicks = (busy || breathing) ? 0 : ns.idleSubmergedTicks + 1;
            float airRatio = HpSwimPolicy.effectiveAirRatio(NpcWaterHelper.getAirRatio(bot), ns.idleSubmergedTicks, bot.getMaxAirSupply());
            HpSwimPolicy.AirDecision dec = HpSwimPolicy.evaluateAir(airRatio, true, busy, airEsc.upwardBlocked(), false, wt.recoveringAir);
            wt.recoveringAir = dec.recoveringAir();
            if (dec.action() == HpSwimPolicy.AirAction.NONE) {
                // Enough air and something to do: keep walking / following / fighting across the water
                ns.waterGuardActive = false;
                wt.clearDig(bot);
                continue;
            }

            // Idle NPCs surface at once and head for the shore; busy ones only until they have air again
            if (!ns.waterGuardActive) {
                ns.waterGuardActive = true;
                wt.shoreGoal = null;
                wt.shoreRefreshTicks = 0;
                wt.shoreProgress.reset();
            }
            NpcWaterHelper.setSwimUp(bot, pack, wt, true);

            Vec3 airSpot = (dec.action() == HpSwimPolicy.AirAction.EMERGENCY_BLINK && !breathing)
                    ? NpcWaterHelper.findEmergencyAirSpot(level, bot.blockPosition(), 16, wt)
                    : null;
            if (airSpot != null) {
                blinkOutOfWater(bot, key, wt, airSpot, "AIR_EMERGENCY_BLINK");
            } else if (dec.action() != HpSwimPolicy.AirAction.SURFACE && airEsc.digBlock() != null) {
                // Also after a blink that found no spot: keep digging, it is the only way left
                NpcWaterHelper.tickProgressiveDig(bot, level, airEsc.digBlock(), wt, this, null);
            } else {
                wt.clearDig(bot);
                if (!breathing && airEsc.foundAir() && (busy || airEsc.upwardBlocked())) {
                    BlockPos step = airEsc.firstStep();
                    boolean sideways = step.getX() != headPos.getX() || step.getZ() != headPos.getZ();
                    if (sideways) {
                        facePoint(bot, step.getX() + 0.5, step.getY() + 0.5, step.getZ() + 0.5);
                    }
                    pack.setForward(sideways ? 1.0f : 0.0f);
                    pack.setStrafing(0.0f);
                    pack.setSprinting(false);
                } else if (busy) {
                    pack.setForward(0.0f);
                    pack.setStrafing(0.0f);
                } else {
                    swimToShore(bot, key, pack, wt, aiState);
                }
            }

            // Keep merchant backing villager synced so trading never desyncs while swimming out!
            String vTag = merchantBindings.get(key);
            if (vTag != null) {
                Villager backing = findBackingVillager(level, vTag, bot);
                if (backing != null && backing.distanceToSqr(bot.getX(), bot.getY() - 2.2, bot.getZ()) > 4.0) {
                    backing.setPos(bot.getX(), bot.getY() - 2.2, bot.getZ());
                }
            }
        }
    }

    /** No new PvP NPC appears this close to a Bell. */
    static final int SANCTUARY_BELL_RADIUS = 64;
    /** NPCs never break blocks on their own this close to a Bell (D6). */
    static final int NPC_BLOCK_GUARD_RADIUS = 24;

    /** Lets go of the swim and walk keys; whoever moves the NPC next this tick presses them again. */
    private static void releaseWaterGuard(ServerPlayer bot, EntityPlayerActionPack pack, NpcNavState ns, NpcWaterHelper.WaterTracker wt) {
        ns.waterGuardActive = false;
        wt.swimUpActive = true; // the key may have been pressed through another tracker (walk / job)
        NpcWaterHelper.setSwimUp(bot, pack, wt, false);
        wt.recoveringAir = false;
        wt.clearDig(bot);
        wt.shoreGoal = null;
        pack.setForward(0.0f);
        pack.setSprinting(false);
    }

    private boolean isWorkerBusy(String key, NpcNavState ns) {
        int units = 0;
        for (WorkerContractManager.WorkerContract c : workerManager.allContracts()) {
            if (WorkerContractManager.workerIdOf(key).equals(c.workerId)) {
                units += c.totalUnitsDone;
            }
        }
        if (ns.lastJobUnits >= 0 && units > ns.lastJobUnits) {
            ns.lastJobProgressTick = serverTick;
        }
        ns.lastJobUnits = units;
        return HpSwimPolicy.isWorkerBusy(serverTick - ns.lastWalkTick, serverTick - ns.lastJobProgressTick);
    }

    /** True while the NPC has somewhere to go or something to fight, so it may stay in water while it has air. */
    private boolean hasActiveGoal(ServerPlayer bot, String key, HumanAiState st) {
        if (merchantWalks.containsKey(key)) {
            return true;
        }
        if (st == null) {
            return false;
        }
        if (st.walkRequestTicks > 0 && st.walkRequestTargetUuid != null) {
            return true;
        }
        if (st.mobTargetUuid != null && bot.level().getEntity(st.mobTargetUuid) instanceof LivingEntity threat
                && threat.isAlive() && bot.distanceTo(threat) <= 22.0) {
            return true;
        }
        if (!st.isCompanion) {
            return false;
        }
        ServerPlayer owner = findFollowedOwner(bot, st);
        Vec3 anchor = (owner != null) ? owner.position() : st.homePos;
        // Same leash as tickCompanion: 4.2 blocks to the owner, 7.5 to a guarded post
        return HpSwimPolicy.companionKeepsGoal(bot.position().distanceTo(anchor), owner != null ? 4.2 : 7.5,
                owner != null && isWaterAt(bot.level(), anchor));
    }

    private static boolean isWaterAt(ServerLevel level, Vec3 feet) {
        BlockPos pos = BlockPos.containing(feet);
        return level.getBlockState(pos).getFluidState().is(FluidTags.WATER)
                || level.getBlockState(pos.below()).getFluidState().is(FluidTags.WATER);
    }

    private static ServerPlayer findFollowedOwner(ServerPlayer bot, HumanAiState st) {
        if (st.stance != HumanAiState.Stance.COMPANION_FOLLOW || st.ownerUuid == null) {
            return null;
        }
        ServerPlayer owner = bot.level().getServer().getPlayerList().getPlayer(st.ownerUuid);
        return (owner != null && owner.level() == bot.level() && owner.isAlive()) ? owner : null;
    }

    private void swimToShore(ServerPlayer bot, String key, EntityPlayerActionPack pack, NpcWaterHelper.WaterTracker wt, HumanAiState st) {
        ServerLevel level = bot.level();
        if (wt.shoreRefreshTicks-- <= 0) {
            Vec3 shore;
            if (st != null && st.isCompanion) {
                // Leave on the owner's side, or the companion would cross back and forth
                ServerPlayer owner = findFollowedOwner(bot, st);
                if (owner == null && isWaterAt(level, st.homePos)) {
                    // A post in the water moves to the shore, or the companion would swim back to it for ever
                    Vec3 dry = NpcWaterHelper.findNearestDryShore(level, bot.blockPosition(), 16);
                    if (dry != null) st.homePos = dry;
                    shore = dry;
                } else {
                    shore = (owner != null) ? owner.position() : st.homePos;
                }
            } else {
                shore = NpcWaterHelper.findNearestDryShore(level, bot.blockPosition(), 16);
            }
            wt.shoreGoal = (shore != null) ? BlockPos.containing(shore.x, shore.y, shore.z) : null;
            wt.shoreRefreshTicks = NpcWaterHelper.SEARCH_RETRY_TICKS;
        }
        if (wt.shoreGoal == null) {
            pack.setForward(0.0f);
            return;
        }
        Vec3 shore = Vec3.atBottomCenterOf(wt.shoreGoal);
        facePoint(bot, shore.x, bot.getEyeY(), shore.z);
        pack.setForward(1.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(false);
        int noProgressTicks = wt.shoreProgress.update(bot.position().distanceTo(shore));
        boolean fighting = st != null && HpBlinkPolicy.isNpcInCombat(false, false, false, serverTick, st.lastHitByRealPlayerTick);
        if (!fighting && HpBlinkPolicy.canNavBlink(false, noProgressTicks, isNavBlinkReady(key))) {
            wt.shoreProgress.reset();
            Vec3 landing = HumanPathfinder.findSafeStandNear(
                    level, shore, bot.position(), HpBlinkPolicy.NAV_BLINK_MAX_RANGE, 0.0, null, true);
            if (landing != null) {
                blinkOutOfWater(bot, key, wt, landing, "SHORE_NAV_BLINK");
            }
        }
    }

    private void blinkOutOfWater(ServerPlayer bot, String key, NpcWaterHelper.WaterTracker wt, Vec3 spot, String move) {
        double d = spot.distanceTo(bot.position());
        bot.level().sendParticles(ParticleTypes.BUBBLE_POP, bot.getX(), bot.getY() + 1.0, bot.getZ(), 18, 0.4, 0.5, 0.4, 0.05);
        bot.setPos(spot.x, spot.y, spot.z);
        bot.setDeltaMovement(Vec3.ZERO);
        bot.fallDistance = 0.0f;
        wt.clearDig(bot);
        wt.shoreGoal = null;
        wt.shoreRefreshTicks = 0;
        recordTeleport(key, HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK);
        LOGGER.info(String.format(
                Locale.ROOT,
                "[MC1-HUMAN-AI] TELEPORT %s move=%s combat=false cd_ticks=%d dist=%.1f tick=%d",
                bot.getScoreboardName(),
                move,
                HpBlinkPolicy.navCooldownTicks(HpBlinkPolicy.getConfiguredNavCooldownSeconds()),
                d,
                serverTick
        ));
    }


    public BlockPos findNearbyBell(ServerLevel level, BlockPos center, int radius) {
        if (level == null || center == null) return null;
        int minCx = (center.getX() - radius) >> 4;
        int maxCx = (center.getX() + radius) >> 4;
        int minCz = (center.getZ() - radius) >> 4;
        int maxCz = (center.getZ() + radius) >> 4;
        double bestSq = (double) radius * radius;
        BlockPos best = null;
        for (int cx = minCx; cx <= maxCx; cx++) {
            for (int cz = minCz; cz <= maxCz; cz++) {
                LevelChunk chunk = level.getChunkSource().getChunkNow(cx, cz);
                if (chunk == null) continue;
                for (BlockEntity be : chunk.getBlockEntities().values()) {
                    if (be != null && !be.isRemoved() && be.getBlockState().is(Blocks.BELL)) {
                        BlockPos bp = be.getBlockPos();
                        double dSq = bp.distSqr(center);
                        if (dSq <= bestSq) {
                            bestSq = dSq;
                            best = bp.immutable();
                        }
                    }
                }
            }
        }
        return best;
    }

    public boolean isNearSanctuaryBell(ServerLevel level, BlockPos pos, int radius) {
        return findNearbyBell(level, pos, radius) != null;
    }

    public boolean hasHostileBotNear(ServerPlayer player, double range) {
        if (player == null) return false;
        double rSq = range * range;
        for (ServerPlayer cand : player.level().players()) {
            if (cand == player || !cand.isAlive() || cand.isRemoved()) continue;
            HumanAiState st = active.get(cand.getScoreboardName().toLowerCase(Locale.ROOT));
            if (st != null && !st.isCompanion
                    && (st.stance == HumanAiState.Stance.HOSTILE || st.stance == HumanAiState.Stance.WARNING)
                    && player.distanceToSqr(cand) <= rSq) {
                return true;
            }
        }
        return false;
    }

    boolean isInCombatTicks(UUID uuid, long windowTicks) {
        long last = playerLastCombatTick.getOrDefault(uuid, -999999L);
        return (serverTick - last) >= 0L && (serverTick - last) < windowTicks;
    }

    private void tickPlayerActivities(MinecraftServer server) {
        if (server == null) return;
        for (ServerPlayer p : server.getPlayerList().getPlayers()) {
            if (isFakeOrManagedPlayer(p) || p.isRemoved()) continue;
            Vec3 pos = p.position();
            PlayerActivity act = playerActivities.computeIfAbsent(
                    p.getUUID(),
                    u -> new PlayerActivity(pos, p.getYRot(), p.getXRot(), serverTick)
            );
            boolean inCombat20s = isInCombatTicks(p.getUUID(), 400L);
            boolean hostileNear = hasHostileBotNear(p, 48.0);

            // 1. Track strict AFK movement & voluntary camera look (knockback NEVER turns yaw/pitch!)
            double exactMove = pos.distanceTo(act.exactPos);
            float dyaw = Math.abs(net.minecraft.util.Mth.wrapDegrees(p.getYRot() - act.yaw));
            float dpitch = Math.abs(p.getXRot() - act.pitch);
            if (dyaw > 3.0f || dpitch > 3.0f) {
                act.yaw = p.getYRot();
                act.pitch = p.getXRot();
                act.lastLookTick = serverTick;
                act.lastMoveTick = serverTick;
            }
            if (exactMove > 1.5 && !inCombat20s) {
                act.exactPos = pos;
                act.lastMoveTick = serverTick;
            }

            // 2. Track Auto-Farm / AFK-Pool stationary radius (<= 4.0 blocks)
            if (pos.distanceTo(act.anchorPos) > 4.0 && !inCombat20s) {
                act.anchorPos = pos;
                act.anchorSinceTick = serverTick;
            }

            // 3. Handle !afk 10-second warm-up
            if (act.afkWarmupPending) {
                if (inCombat20s || hostileNear) {
                    act.afkWarmupPending = false;
                    p.sendSystemMessage(
                            net.minecraft.network.chat.Component.literal("✖ !afk cancelled — enemy threat or combat detected!")
                                    .withStyle(net.minecraft.ChatFormatting.RED),
                            true
                    );
                } else if (pos.distanceTo(act.afkWarmupPos) > 2.5) {
                    act.afkWarmupPending = false;
                    p.sendSystemMessage(
                            net.minecraft.network.chat.Component.literal("✖ !afk cancelled — moved during 10s warm-up.")
                                    .withStyle(net.minecraft.ChatFormatting.YELLOW),
                            true
                    );
                } else if (serverTick >= act.afkWarmupDoneTick) {
                    act.afkWarmupPending = false;
                    act.manualAfk = true;
                    act.manualAfkPos = pos;
                    p.sendSystemMessage(
                            net.minecraft.network.chat.Component.literal("✦ [AFK PROTECTED] Hostile NPC PvP paused while within 5 blocks (auto-farm friendly!).")
                                    .withStyle(net.minecraft.ChatFormatting.AQUA, net.minecraft.ChatFormatting.BOLD),
                            false
                    );
                }
            }

            // 4. Maintain or auto-cancel manual !afk if player walks > 5 blocks away
            if (act.manualAfk) {
                if (act.manualAfkPos != null && pos.distanceTo(act.manualAfkPos) > 5.0) {
                    act.manualAfk = false;
                    act.manualAfkCooldownUntilTick = serverTick + (60L * 20L); // 60s re-arm cooldown
                    p.sendSystemMessage(
                            net.minecraft.network.chat.Component.literal("✦ Welcome back! [AFK] mode ended (moved > 5 blocks).")
                                    .withStyle(net.minecraft.ChatFormatting.GREEN),
                            true
                    );
                } else if ((serverTick - act.lastAfkHintTick) >= 200L) {
                    act.lastAfkHintTick = serverTick;
                    p.sendSystemMessage(
                            net.minecraft.network.chat.Component.literal("⏸ [AFK PROTECTED] Hostile NPCs ignore you here • Move >5m or type '!afk off' to resume")
                                    .withStyle(net.minecraft.ChatFormatting.AQUA),
                            true
                    );
                }
            }

            // 5. Sanctuary Bell check (every 3 seconds = 60 ticks, ultra-lightweight chunk BlockEntity scan!)
            if (serverTick % 60L == 0L) {
                BlockPos bell = findNearbyBell(p.level(), p.blockPosition(), SANCTUARY_BELL_RADIUS);
                act.inSanctuary = (bell != null);
                act.nearestBell = bell;
                boolean wasInside = act.bellZone.isInside();
                BellZonePolicy.Notice notice = act.bellZone.update(act.inSanctuary, serverTick);
                showBellStatus(p, act.bellZone.isInside(), wasInside);
                if (notice != BellZonePolicy.Notice.NONE) {
                    p.sendSystemMessage(
                            net.minecraft.network.chat.Component.literal(BellZonePolicy.text(notice))
                                    .withStyle(net.minecraft.ChatFormatting.GOLD),
                            true
                    );
                }
            }
        }
    }

    /**
     * Shows a buff-like icon while the player is protected by a Bell. Only the client is told: the server never holds
     * the effect, so stats do not change. Luck, because survival play never gives it; God's real Luck blessing is left alone.
     */
    private static void showBellStatus(ServerPlayer p, boolean inside, boolean wasInside) {
        if ((!inside && !wasInside) || p.hasEffect(MobEffects.LUCK)) return;
        p.connection.send(inside
                ? new ClientboundUpdateMobEffectPacket(
                        p.getId(),
                        new MobEffectInstance(MobEffects.LUCK, BellZonePolicy.ICON_TICKS, 0, true, false, true),
                        false)
                : new ClientboundRemoveMobEffectPacket(p.getId(), MobEffects.LUCK));
    }

    public void notePlayerChat(MinecraftServer server, String playerName) {
        ServerPlayer p = findOnlinePlayer(server, playerName);
        if (p == null) return;
        playerLastNpcChatTick.put(p.getUUID(), serverTick);
        PlayerActivity act = playerActivities.get(p.getUUID());
        if (act != null) {
            act.lastMoveTick = serverTick;
            act.lastLookTick = serverTick;
            act.lastChatTick = serverTick;
            act.anchorPos = p.position();
            act.anchorSinceTick = serverTick;
        }
    }

    public String toggleManualAfk(MinecraftServer server, String playerName, boolean enable) {
        ServerPlayer p = findOnlinePlayer(server, playerName);
        if (p == null || p.isRemoved() || !p.isAlive()) return "ERR offline";
        PlayerActivity act = playerActivities.computeIfAbsent(
                p.getUUID(),
                u -> new PlayerActivity(p.position(), p.getYRot(), p.getXRot(), serverTick)
        );
        if (!enable) {
            act.manualAfk = false;
            act.afkWarmupPending = false;
            return "AFK_OFF";
        }
        if (act.manualAfk) return "AFK_ALREADY_ON";
        if (act.afkWarmupPending) return "AFK_WARMING_UP";
        if (serverTick < act.manualAfkCooldownUntilTick) {
            long rem = Math.max(1L, (act.manualAfkCooldownUntilTick - serverTick) / 20L);
            return "ERR cooldown " + rem;
        }
        if (isInCombatTicks(p.getUUID(), 400L)) {
            return "ERR in_combat";
        }
        if (hasHostileBotNear(p, 48.0)) {
            return "ERR hostile_near";
        }
        act.afkWarmupPending = true;
        act.afkWarmupDoneTick = serverTick + MANUAL_AFK_WARMUP_TICKS;
        act.afkWarmupPos = p.position();
        p.sendSystemMessage(
                net.minecraft.network.chat.Component.literal("⏳ Entering [AFK] protection in 10s — stay still and out of combat...")
                        .withStyle(net.minecraft.ChatFormatting.YELLOW),
                true
        );
        return "AFK_WARMUP 10";
    }

    public boolean isPlayerAfkForBark(ServerPlayer player) {
        if (player == null || isFakeOrManagedPlayer(player)) return true;
        if (player.isRemoved() || !player.isAlive() || player.isSpectator()) return true;
        PlayerActivity act = playerActivities.get(player.getUUID());
        if (act == null) return false;
        if (act.manualAfk) return true;
        long idleTicks = serverTick - Math.max(act.lastMoveTick, act.lastChatTick);
        long statTicks = serverTick - Math.max(act.anchorSinceTick, act.lastChatTick);
        return idleTicks >= AFK_IDLE_TICKS || statTicks >= AUTO_FARM_TICKS;
    }

    public void flushCombatCues(ServerPlayer bot, HumanAiState state, ServerPlayer target) {
        if (state.pendingTickCues.isEmpty()) {
            return;
        }
        HtCombatBarkPolicy.CueCode picked = HtCombatBarkPolicy.pickHighestPriority(state.pendingTickCues);
        state.pendingTickCues.clear();
        if (picked == null || target == null || state.isCompanion || state.duelMode) {
            return;
        }
        boolean fightActive = (state.stance == HumanAiState.Stance.HOSTILE) && bot.isAlive() && !bot.isRemoved();
        boolean afk = isPlayerAfkForBark(target);
        boolean dead = !target.isAlive() || target.isRemoved();
        long pLastBark = playerLastBarkTick.getOrDefault(target.getUUID(), -100000L);
        long pLastChat = playerLastNpcChatTick.getOrDefault(target.getUUID(), -100000L);
        double roll = java.util.concurrent.ThreadLocalRandom.current().nextDouble();
        if (!HtCombatBarkPolicy.canEmit(
                picked,
                serverTick,
                state.lastBarkTick,
                state.lastBarkCodeTick,
                pLastBark,
                pLastChat,
                state.barkSeenMask,
                HtCombatBarkPolicy.getConfiguredBarkSeconds(),
                HtCombatBarkPolicy.isEnabled(),
                fightActive,
                afk,
                dead,
                false,
                roll
        )) {
            return;
        }
        state.lastBarkTick = serverTick;
        state.lastBarkCodeTick[picked.ordinal()] = serverTick;
        state.barkSeenMask |= (1 << picked.ordinal());
        playerLastBarkTick.put(target.getUUID(), serverTick);
        LOGGER.info("[MC1-HUMAN-AI] COMBAT_CUE {} {} {}", state.botName, target.getScoreboardName(), picked.name());
    }

    public void maybeEmitCombatSnapshot(ServerPlayer bot, HumanAiState state, ServerPlayer target) {
        if (bot == null || target == null || state.isCompanion || state.duelMode) {
            return;
        }
        if (!HtCombatBarkPolicy.shouldEmitCombatSnapshot(serverTick, state.lastSnapshotEmitTick)) {
            return;
        }
        state.lastSnapshotEmitTick = serverTick;
        String weapon = target.getMainHandItem().isEmpty()
                ? "none"
                : BuiltInRegistries.ITEM.getKey(target.getMainHandItem().getItem()).getPath();
        String biome = bot.level().getBiome(bot.blockPosition())
                .unwrapKey()
                .map(k -> k.identifier().getPath())
                .orElse("plains");
        String timePhase = bot.level().isBrightOutside() ? "day" : "night";
        boolean raining = bot.level().isRaining();
        int npcAllies = 0;
        String sq = state.policy.squadId == null ? "" : state.policy.squadId;
        if (!sq.isEmpty() && !sq.equalsIgnoreCase("none")) {
            for (HumanAiState other : active.values()) {
                if (other != state && sq.equals(other.policy.squadId)) {
                    npcAllies++;
                }
            }
        }
        int playerAllies = 0;
        for (ServerPlayer sp : bot.level().players()) {
            if (sp != target && !isFakeOrManagedPlayer(sp) && sp.isAlive() && sp.distanceTo(target) <= 32.0) {
                playerAllies++;
            }
        }
        String json = state.telemetry.toSnapshotJson(
                state.botName,
                target.getScoreboardName(),
                sq.equalsIgnoreCase("none") ? "" : sq,
                serverTick,
                weapon,
                biome,
                timePhase,
                raining,
                npcAllies,
                playerAllies
        );
        LOGGER.info("[MC1-HUMAN-AI] COMBAT_SNAPSHOT {}", json);
    }

    public boolean isProtectedAfkTarget(ServerPlayer player) {
        if (player == null || isFakeOrManagedPlayer(player)) return false;
        PlayerActivity act = playerActivities.get(player.getUUID());
        if (act == null) return false;
        if (isInCombatTicks(player.getUUID(), 400L)) return false; // Never protects mid-combat fake-AFK!
        if (act.manualAfk) return true;
        long idleTicks = serverTick - Math.max(act.lastMoveTick, act.lastChatTick);
        long statTicks = serverTick - Math.max(act.anchorSinceTick, act.lastChatTick);
        return idleTicks >= AFK_IDLE_TICKS || statTicks >= AUTO_FARM_TICKS;
    }

    public String getPlayerActivitySummary(MinecraftServer server, String playerName) {
        ServerPlayer p = findOnlinePlayer(server, playerName);
        if (p == null || p.isRemoved()) return "ERR offline";
        PlayerActivity act = playerActivities.computeIfAbsent(
                p.getUUID(),
                u -> new PlayerActivity(p.position(), p.getYRot(), p.getXRot(), serverTick)
        );
        // Fresh Bell scan on query so newly placed bells take effect immediately!
        BlockPos bell = findNearbyBell(p.level(), p.blockPosition(), SANCTUARY_BELL_RADIUS);
        act.inSanctuary = (bell != null);
        act.nearestBell = bell;

        long idleSec = Math.max(0L, (serverTick - Math.max(act.lastMoveTick, act.lastChatTick)) / 20L);
        long statSec = Math.max(0L, (serverTick - Math.max(act.anchorSinceTick, act.lastChatTick)) / 20L);
        boolean inCombat = isInCombatTicks(p.getUUID(), 400L);
        boolean hostileNear = hasHostileBotNear(p, 48.0);
        boolean responded = (serverTick - act.lastDealtNpcDmgTick) < (60L * 20L);

        String state;
        if (act.manualAfk) {
            state = "MANUAL_AFK";
        } else if (!inCombat && idleSec >= 180L) {
            state = "AFK";
        } else if (!inCombat && statSec >= 240L) {
            state = "AUTO_FARM";
        } else {
            state = "ACTIVE";
        }
        String bellStr = (bell != null) ? (bell.getX() + "," + bell.getY() + "," + bell.getZ()) : "none";
        return String.format(
                Locale.ROOT,
                "ACTIVITY state=%s idle_sec=%d stationary_sec=%d in_combat=%s hostile_near=%s sanctuary=%s bell=%s responded=%s",
                state, idleSec, statSec, inCombat, hostileNear, act.inSanctuary, bellStr, responded
        );
    }

    private ServerPlayer findNearestSurvivalPlayer(ServerPlayer around, double maxRange) {
        ServerPlayer best = null;
        double bestSq = maxRange * maxRange;
        for (ServerPlayer p : around.level().players()) {
            if (p == around || isFakeOrManagedPlayer(p) || p.isCreative() || p.isSpectator() || !p.isAlive()) continue;
            double dSq = around.distanceToSqr(p);
            if (dSq < bestSq) {
                bestSq = dSq;
                best = p;
            }
        }
        return best;
    }

    // =========================================================================
    // Damage & Death Hooks (Instant Provocation + Telemetry + Nemesis Victory!)
    // =========================================================================
    public boolean onAllowDamage(LivingEntity entity, DamageSource source, float amount) {
        return spars.allowDamage(entity, source, amount) && !isCompanionHittingFriend(entity, source)
                && mercies.allowDamage(entity, source) && !isOutOfTheFight(entity, source)
                && signatures.allowsDamage(entity, source);
    }

    /** Who has given up is left alone by everybody; who came to offer a duel takes a blow as the answer. */
    private boolean isOutOfTheFight(LivingEntity entity, DamageSource source) {
        if (!(entity instanceof ServerPlayer bot) || !(bot instanceof EntityPlayerMPFake)) return false;
        HumanAiState st = getState(bot.getScoreboardName());
        if (st == null) return false;
        if (st.surrendered) return !source.is(DamageTypeTags.BYPASSES_INVULNERABILITY);
        if (!st.peaceful || spars.isSparring(bot) || !(source.getEntity() instanceof ServerPlayer by) || isFakeOrManagedPlayer(by)) return false;
        if (serverTick - st.lastFriendlyWarningTick > 40L) {
            st.lastFriendlyWarningTick = serverTick;
            LOGGER.info("[MC1-HUMAN-AI] DUEL_STRUCK {} BY {}", st.botName, by.getScoreboardName());
        }
        return true;
    }

    /** The sweep of a companion's sword or a stray arrow never hurts its employer, nor other people unless that is switched on. */
    private boolean isCompanionHittingFriend(LivingEntity entity, DamageSource source) {
        if (source == null || !(entity instanceof ServerPlayer sp) || isFakeOrManagedPlayer(sp)
                || !(source.getEntity() instanceof EntityPlayerMPFake bot)) return false;
        HumanAiState st = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        return st != null && st.isCompanion && (!COMPANION_PVP_ENABLED || sp.getUUID().equals(st.ownerUuid));
    }

    public void onAfterDamage(LivingEntity entity, DamageSource source, float baseDamage, float damageTaken, boolean blocked) {
        if (spars.isResting(entity)) {
            return; // the blow that ended a practice duel
        }
        if (companionV2Enabled && damageTaken > 0.0f && source != null && !spars.isSparring(entity)
                && source.getEntity() instanceof ServerPlayer ownerAtt && !isFakeOrManagedPlayer(ownerAtt)
                && entity != null && entity != ownerAtt) {
            boolean allowT = true;
            if (entity instanceof ServerPlayer spT && !isFakeOrManagedPlayer(spT)) {
                allowT = COMPANION_PVP_ENABLED && (entity.level() instanceof ServerLevel sl && sl.isPvpAllowed());
            } else if (entity instanceof ServerPlayer spC) {
                String cKey = spC.getScoreboardName().toLowerCase(Locale.ROOT);
                HumanAiState cSt = active.get(cKey);
                allowT = (cSt == null || !cSt.isCompanion)
                        && !merchantBindings.containsKey(cKey)
                        && !builderManager.isManagedBuilder(cKey)
                        && !WorkerContractManager.isProtectedWorkerEntity(spC);
            } else {
                allowT = H5CompanionPolicy.shouldAssistAgainstMob(
                        entity instanceof net.minecraft.world.entity.monster.Enemy,
                        entity instanceof net.minecraft.world.entity.Mob mob && mob.getTarget() == ownerAtt
                );
            }
            if (allowT) {
                for (HumanAiState comp : active.values()) {
                    if (comp.isCompanion && ownerAtt.getUUID().equals(comp.ownerUuid)) {
                        comp.ownerAttackTargetUuid = entity.getUUID();
                        comp.ownerAttackTargetTick = serverTick;
                    }
                }
            }
        }
        if (!(entity instanceof ServerPlayer victim)) {
            if (entity != null && entity.entityTags().contains("mc1_mount") && source.getEntity() instanceof ServerPlayer by
                    && !isFakeOrManagedPlayer(by) && !by.isCreative() && entity.getFirstPassenger() instanceof ServerPlayer rider) {
                HumanAiState st = getState(rider.getScoreboardName());
                if (st != null && st.stance == HumanAiState.Stance.WARNING) {
                    turnHostile(st, by, damageTaken); // otherwise he sits there while somebody kills his horse
                }
            }
            return;
        }
        if (damageTaken <= 0.0f && !blocked) {
            return;
        }

        String msgId = source.type().msgId();
        Entity attacker = source.getEntity();

        // Track real-player combat timestamps (for Astral Teleport 15s anti-combat-log guard!)
        if (!isFakeOrManagedPlayer(victim) && damageTaken > 0.2f) {
            playerLastCombatTick.put(victim.getUUID(), serverTick);
        }
        if (attacker instanceof ServerPlayer attSp && !isFakeOrManagedPlayer(attSp) && damageTaken > 0.2f) {
            playerLastCombatTick.put(attSp.getUUID(), serverTick);
        }

        // Resolve indirect player attribution (tamed Wolf/Pet owner OR Bed/Anchor/Crystal explosion near a player!)
        ServerPlayer attributedPlayer = null;
        boolean viaPet = false;
        boolean viaIndirectExplosion = false;
        if (attacker instanceof ServerPlayer sp && !isFakeOrManagedPlayer(sp)) {
            attributedPlayer = sp;
        } else if (attacker instanceof TamableAnimal pet && pet.getOwner() instanceof ServerPlayer owner && !isFakeOrManagedPlayer(owner)) {
            attributedPlayer = owner;
            viaPet = true;
        } else if (attacker == null && CombatTelemetry.isExplosion(msgId)) {
            ServerPlayer suspect = findNearestSurvivalPlayer(victim, 10.5);
            if (suspect != null) {
                attributedPlayer = suspect;
                viaIndirectExplosion = true;
            }
        }

        // Record 26.4.1 PvP skill hits (Mace Smash, Kinetic Spear) dealt by ANY active bot (including Duel Arena!)
        if (attacker instanceof ServerPlayer botAttacker) {
            HumanAiState attSt = active.get(botAttacker.getScoreboardName().toLowerCase(Locale.ROOT));
            if (attSt != null) {
                String mLow = (msgId == null) ? "" : msgId.toLowerCase(Locale.ROOT);
                if (mLow.contains("mace")) {
                    attSt.telemetry.maceSmashHits++;
                    LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} MACE_SMASH dmg={} target={}",
                            attSt.botName, String.format(Locale.ROOT, "%.1f", damageTaken), victim.getScoreboardName());
                } else if (mLow.contains("spear") || botAttacker.getMainHandItem().is(net.minecraft.tags.ItemTags.SPEARS)) {
                    attSt.telemetry.spearHits++;
                    if (attSt.spearChargeTicks > 0 || mLow.contains("spear")) {
                        LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} SPEAR_STRIKE dmg={} target={}",
                                attSt.botName, String.format(Locale.ROOT, "%.1f", damageTaken), victim.getScoreboardName());
                    }
                }
                if ((attSt.duelMode || (attSt.testTargetUuid != null && victim.getUUID().equals(attSt.testTargetUuid)))
                        && victim != botAttacker) {
                    attSt.telemetry.markStart(serverTick);
                    attSt.telemetry.botDamageDealt += damageTaken;
                    attSt.telemetry.botHitsLanded++;
                    attSt.lastBotHitTick = serverTick;
                    attSt.lastBlowTick = serverTick;
                    attSt.lastCombatDamageTick = serverTick;
                    attSt.unretaliatedDmgAccum = 0.0f;
                    attSt.tacticRotationIdx = 0;
                    attSt.tacticsTriedMask = 0;
                    attSt.activeSituation = HpCombatPolicy.CounterSituation.NORMAL;
                    attSt.activeTactic = null;
                }
            }
        }

        // Case 1B: Victim is a Custom-Skinned Merchant Fake Player -> track mob threats vs REAL player assaults ONLY!
        String victimKey = victim.getScoreboardName().toLowerCase(Locale.ROOT);
        if (merchantBindings.containsKey(victimKey)) {
            idleLife.interrupt(victimKey, serverTick);
            if (attributedPlayer != null) {
                merchantLastPlayerHitTick.put(victimKey, serverTick);
                if (!attributedPlayer.isCreative() && !attributedPlayer.isSpectator()) {
                    long lastEmit = merchantLastAssaultEmitTick.getOrDefault(victimKey, -1000L);
                    // Every blow is reported: the director warns first and punishes the second. A pet only follows its owner.
                    if (!viaPet && (serverTick - lastEmit) >= 10L) {
                        merchantLastAssaultEmitTick.put(victimKey, serverTick);
                        LOGGER.info("[MC1-HUMAN-AI] MERCHANT_ASSAULT {} BY {}",
                                victim.getScoreboardName(), attributedPlayer.getScoreboardName());
                    }
                }
            }
            // No ward against a bandit: it would kill him within seconds, before anybody could come to help
            boolean npcFighter = attacker instanceof ServerPlayer spN && getState(spN.getScoreboardName()) != null;
            if (!npcFighter && attacker instanceof LivingEntity mobAttacker && attacker != victim && !attacker.entityTags().contains(GUARD_TAG) && !(attacker instanceof ServerPlayer spM && !isFakeOrManagedPlayer(spM))) {
                merchantMobThreats.put(victimKey, mobAttacker.getUUID());
            }
            return;
        }

        // Case 1: Victim is one of our AI Fake Players -> granular DamageType telemetry + anti-cheese + aggro!
        HumanAiState botState = active.get(victimKey);
        if (botState != null) {
            if (attacker instanceof ServerPlayer) {
                botState.telemetry.struckFrom(attacker.distanceTo(victim));
            }
            botState.telemetry.recordDamage(viaPet ? "wolf_owner" : msgId, damageTaken);
            botState.bigMove.onHurt(damageTaken);
            botState.patience.onHurt(botState.telemetry.state());
            if (attributedPlayer != null || (attacker != null && attacker.getUUID().equals(botState.testTargetUuid))) {
                botState.lastBlowTick = serverTick;
            }
            countShare(botState, victim, attributedPlayer, attacker, damageTaken);
            if (botState.yieldShare > 0.0f && !botState.surrendered && !spars.isSparring(victim) && victim.isAlive()
                    && victim.getHealth() <= victim.getMaxHealth() * botState.yieldShare) {
                ServerPlayer by = attributedPlayer != null ? attributedPlayer : employerOf(attacker);
                if (by != null) { // booked here, because the rest of this method is skipped
                    botState.telemetry.playerMeleeDmg += attributedPlayer != null ? damageTaken : 0.0f;
                    surrender(botState, victim, by, attributedPlayer == null);
                    return;
                }
            }
            if (victim.isOnFire()) {
                botState.telemetry.usedFire = true;
            }
            // HP.2 (P-4): track lava damage only when player recently hit/pushed NPC (within 4s / 80 ticks)
            String mLowDmg = (msgId == null) ? "" : msgId.toLowerCase(Locale.ROOT);
            if (mLowDmg.contains("lava") && (serverTick - botState.lastLavaKnockbackPlayerTick) <= 80L) {
                botState.telemetry.lavaPushedDmg += damageTaken;
            }
            boolean fromDuelOpponent = (botState.duelMode
                    || (botState.testTargetUuid != null && attacker != null && attacker.getUUID().equals(botState.testTargetUuid)))
                    && attacker instanceof ServerPlayer;
            if (attributedPlayer != null || fromDuelOpponent) {
                botState.lastCombatDamageTick = serverTick;
                if (botState.lastBotHitTick >= 0L && (serverTick - botState.lastBotHitTick) > 60L) {
                    botState.unretaliatedDmgAccum += damageTaken;
                }
            }
            if (attributedPlayer != null) {
                botState.lastHitByRealPlayerTick = serverTick;
                botState.lastLavaKnockbackPlayerTick = serverTick;
                // Record active player retaliation against NPC (and cancel manual !afk if player attacks an NPC!)
                PlayerActivity attAct = playerActivities.get(attributedPlayer.getUUID());
                if (attAct != null) {
                    attAct.lastDealtNpcDmgTick = serverTick;
                    attAct.lastMoveTick = serverTick;
                    if (attAct.manualAfk) {
                        attAct.manualAfk = false;
                        attAct.manualAfkCooldownUntilTick = serverTick + (60L * 20L);
                    }
                }
                // Companions NEVER turn hostile on their own owner from accidental friendly fire!
                if (botState.isCompanion && attributedPlayer.getUUID().equals(botState.ownerUuid)) {
                    return;
                }
                botState.consecutiveBotHits = 0;
                if (damageTaken >= victim.getMaxHealth() * HtCombatBarkPolicy.BIG_HIT_HP_RATIO && victim.isAlive()) {
                    botState.pendingTickCues.add(HtCombatBarkPolicy.CueCode.BIG_HIT);
                }
                if (!attributedPlayer.isCreative() && !attributedPlayer.isSpectator()) {
                    botState.telemetry.markStart(serverTick);
                    if (!victim.hasLineOfSight(attributedPlayer)) {
                        botState.telemetry.noLosHitTicks += 10;
                    }
                    if (viaPet || viaIndirectExplosion) {
                        botState.telemetry.playerOtherDmg += damageTaken;
                    } else {
                        Entity direct = source.getDirectEntity();
                        if (direct != null && direct != attacker) {
                            botState.telemetry.playerRangedDmg += damageTaken;
                        } else {
                            botState.telemetry.playerMeleeDmg += damageTaken;
                        }
                    }
                    mercies.onBlow(botState, attributedPlayer);
                    HumanAiState.Stance oldStance = botState.stance;
                    if (!botState.isCompanion && oldStance == HumanAiState.Stance.PATROL) {
                        // Friendly NPC: a stray blow in a mob fight is forgiven once, the next one soon after is not
                        boolean forgiven = HpCombatPolicy.isStrayHit(serverTick - botState.lastFriendlyWarningTick);
                        botState.lastFriendlyWarningTick = serverTick;
                        if (forgiven) {
                            attributedPlayer.sendSystemMessage(net.minecraft.network.chat.Component.literal(
                                    botState.botName + ": Mind your blade, friend! Strike me again and I strike back.")
                                    .withStyle(net.minecraft.ChatFormatting.YELLOW));
                            return;
                        }
                    }
                    if (!botState.isCompanion) {
                        turnHostile(botState, attributedPlayer, damageTaken);
                    }
                    alertSquadmates(botState.policy.squadId, attributedPlayer);

                    // Shadow-of-Mordor style Nemesis Weakness Exploitation!
                    if (botState.nemesisWeakness != null && !botState.nemesisWeakness.isEmpty() && damageTaken >= 1.0f && victim.isAlive()) {
                        String wk = botState.nemesisWeakness;
                        String mLow = (msgId == null) ? "" : msgId.toLowerCase(Locale.ROOT);
                        boolean exploited = false;
                        float mult = 0.0f;
                        switch (wk) {
                            case "fire" -> {
                                if (victim.isOnFire() || mLow.contains("fire") || mLow.contains("lava")) {
                                    exploited = true;
                                    mult = 0.50f;
                                    victim.level().sendParticles(ParticleTypes.FLAME, victim.getX(), victim.getY() + 1.1, victim.getZ(), 14, 0.4, 0.5, 0.4, 0.05);
                                }
                            }
                            case "ranged" -> {
                                Entity directEnt = source.getDirectEntity();
                                if (directEnt != null && directEnt != attacker) {
                                    exploited = true;
                                    mult = 0.45f;
                                    victim.level().sendParticles(ParticleTypes.CRIT, victim.getX(), victim.getY() + 1.1, victim.getZ(), 14, 0.4, 0.5, 0.4, 0.12);
                                }
                            }
                            case "water" -> {
                                if (victim.isInWater() || victim.level().isRainingAt(victim.blockPosition())) {
                                    exploited = true;
                                    mult = 0.40f;
                                    victim.level().sendParticles(ParticleTypes.SPLASH, victim.getX(), victim.getY() + 1.1, victim.getZ(), 16, 0.4, 0.5, 0.4, 0.1);
                                }
                            }
                            case "crit" -> {
                                boolean isJumpCrit = attributedPlayer.fallDistance > 0.1f && !attributedPlayer.onGround();
                                boolean isAxe = attributedPlayer.getMainHandItem().is(net.minecraft.tags.ItemTags.AXES);
                                if (isJumpCrit || isAxe) {
                                    exploited = true;
                                    mult = 0.35f;
                                    victim.level().sendParticles(ParticleTypes.ENCHANTED_HIT, victim.getX(), victim.getY() + 1.1, victim.getZ(), 14, 0.4, 0.5, 0.4, 0.1);
                                }
                            }
                            case "daylight" -> {
                                if (victim.level().isBrightOutside() && victim.level().canSeeSky(victim.blockPosition())) {
                                    exploited = true;
                                    mult = 0.35f;
                                    victim.level().sendParticles(ParticleTypes.END_ROD, victim.getX(), victim.getY() + 1.2, victim.getZ(), 10, 0.4, 0.5, 0.4, 0.04);
                                }
                            }
                        }
                        if (exploited && mult > 0.0f) {
                            float bonus = Math.min(8.0f, damageTaken * mult);
                            float newHp = Math.max(0.5f, victim.getHealth() - bonus);
                            double extra = victim.getHealth() - newHp;
                            victim.setHealth(newHp);
                            countShare(botState, victim, attributedPlayer, attacker, extra);
                            attributedPlayer.sendSystemMessage(
                                    net.minecraft.network.chat.Component.literal("✦ Weakness exploited!")
                                            .withStyle(net.minecraft.ChatFormatting.GOLD),
                                    true
                            );
                        }
                    }
                }
                // If attacked by a player's tamed Wolf, also retaliate against the Wolf!
                if (viaPet && attacker instanceof LivingEntity petMob) {
                    botState.mobTargetUuid = petMob.getUUID();
                }
            } else if (attacker instanceof LivingEntity mobAttacker && attacker != victim) {
                // ALL Roaming NPCs (PATROL, WARNING, HOSTILE, COMPANION) fight back when attacked by ANY mob/Golem!
                // Companion fake-player damage is counted once here in playerOtherDmg (never playerMeleeDmg/playerRangedDmg).
                botState.telemetry.playerOtherDmg += damageTaken;
                botState.struckByUuid = mobAttacker.getUUID();
                botState.struckByTick = serverTick;
                if (!(mobAttacker instanceof ServerPlayer spOther && isFakeOrManagedPlayer(spOther))) {
                    botState.mobTargetUuid = mobAttacker.getUUID();
                }
            } else {
                botState.telemetry.playerOtherDmg += damageTaken;
            }
            return;
        }

        // Case 2: Victim is a REAL player -> record bot damage dealt AND alert player's Companions!
        if (!isFakeOrManagedPlayer(victim)) {
            if (attacker instanceof ServerPlayer botAttacker) {
                HumanAiState st = active.get(botAttacker.getScoreboardName().toLowerCase(Locale.ROOT));
                if (st != null) {
                    st.telemetry.markStart(serverTick);
                    st.telemetry.botDamageDealt += damageTaken;
                    st.telemetry.botHitsLanded++;
                    st.lastBotHitTick = serverTick;
                    st.lastBlowTick = serverTick;
                    st.lastCombatDamageTick = serverTick;
                    st.unretaliatedDmgAccum = 0.0f;
                    st.tacticRotationIdx = 0;
                    st.tacticsTriedMask = 0;
                    st.activeSituation = HpCombatPolicy.CounterSituation.NORMAL;
                    st.activeTactic = null;
                    st.consecutiveBotHits++;
                    if (source.getDirectEntity() instanceof net.minecraft.world.entity.projectile.arrow.ThrownTrident) {
                        signatures.onTridentHit(botAttacker, st, victim);
                    }
                    if (st.consecutiveBotHits >= 3) {
                        st.consecutiveBotHits = 0;
                        st.pendingTickCues.add(HtCombatBarkPolicy.CueCode.COMBO);
                    }
                }
            }
            if (victim.isAlive() && victim.getHealth() <= MercyPolicy.SPARE_HEALTH) {
                mercies.spares(victim, source, false);
            }
            // Alert any Companion owned by this player to immediately defend them!
            // Companions NEVER attack real players unless MC1_COMPANION_PVP=true AND server PvP is enabled!
            if (attacker instanceof LivingEntity threat && threat != victim && !spars.isSparring(victim)) {
                boolean allowTarget = true;
                if (threat instanceof ServerPlayer spAtt && !isFakeOrManagedPlayer(spAtt)) {
                    boolean pvpAllowed = victim.level().isPvpAllowed();
                    allowTarget = COMPANION_PVP_ENABLED && pvpAllowed;
                }
                if (allowTarget) {
                    for (HumanAiState comp : active.values()) {
                        if (comp.isCompanion && victim.getUUID().equals(comp.ownerUuid)) {
                            comp.mobTargetUuid = threat.getUUID();
                            comp.ownerAttackerUuid = threat.getUUID();
                            comp.ownerAttackerTick = serverTick;
                        }
                    }
                }
            }
        }
    }

    public void onAfterDeath(LivingEntity entity, DamageSource source) {
        if (entity == null || source == null) return;
        if (entity instanceof net.minecraft.world.entity.monster.Enemy && !entity.entityTags().contains("mc1_from_spawner")) {
            creditCompanions(entity, source, H5CompanionPolicy.MOB_DEED);
        }
        if (entity instanceof net.minecraft.world.entity.monster.Enemy
                && !entity.entityTags().contains("mc1_from_spawner")
                && source.getEntity() instanceof ServerPlayer killer
                && !isFakeOrManagedPlayer(killer)) {
            odetteManager.onPlayerHostileKill(killer, entity);
        }
    }

    public boolean onAllowDeath(LivingEntity entity, DamageSource source, float damageAmount) {
        if (KestrelScoutManager.isProtectedKestrelMount(entity)
                || entity.entityTags().contains(H0NavigatorPolicy.TEMP_MOUNT_TAG)) {
            entity.ejectPassengers();
            entity.discard();
            return false;
        }
        if (entity.entityTags().contains(SignatureMoves.BEAST)) { // back into the smoke it came from: no loot, no experience
            ((ServerLevel) entity.level()).sendParticles(ParticleTypes.POOF, entity.getX(), entity.getY() + 0.5, entity.getZ(), 12, 0.3, 0.3, 0.3, 0.03);
            entity.discard();
            return false;
        }
        if (!(entity instanceof ServerPlayer dying)) {
            return true;
        }
        if (spars.endsWithDeadlyBlow(dying, source)) {
            return false;
        }

        HumanAiState givesUp = getState(dying.getScoreboardName());
        if (givesUp != null && givesUp.yieldShare > 0.0f && !source.is(DamageTypeTags.BYPASSES_INVULNERABILITY)) {
            ServerPlayer by = source.getEntity() instanceof ServerPlayer p && !isFakeOrManagedPlayer(p) ? p : null;
            ServerPlayer lord = by == null ? employerOf(source.getEntity()) : by;
            if (lord != null) {
                double lethal = givesUp.shares.deadlyDamage(damageAmount);
                countShare(givesUp, dying, by, source.getEntity(), lethal);
                givesUp.telemetry.playerMeleeDmg += by != null ? (float) lethal : 0.0f;
                dying.setHealth(1.0f);
                surrender(givesUp, dying, lord, by == null);
                return false;
            }
        }

        // Case A: Managed AI Fake Player died -> auto-revert temporary camp & mount + emit MATCH_REPORT + KILLED
        String key = dying.getScoreboardName().toLowerCase(Locale.ROOT);
        // HP.4: Merchants, Companions & Builders can NEVER die from drowning — emergency blink to dry land!
        boolean isDrowning = source.is(DamageTypeTags.IS_DROWNING) || dying.getAirSupply() <= 0;
        HumanAiState maybeComp = active.get(key);
        if (isDrowning && (merchantBindings.containsKey(key) || builderManager.isManagedBuilder(key)
                || ("bram".equals(key) && dying instanceof EntityPlayerMPFake)
                || (maybeComp != null && maybeComp.isCompanion))) {
            Vec3 dry = NpcWaterHelper.findEmergencyAirSpot(dying.level(), dying.blockPosition(), 16);
            if (dry == null && maybeComp != null) {
                dry = maybeComp.homePos;
            }
            if (dry != null) {
                dying.setPos(dry.x, dry.y, dry.z);
                dying.setDeltaMovement(Vec3.ZERO);
                dying.fallDistance = 0.0f;
            }
            dying.setHealth(Math.max(6.0f, dying.getMaxHealth() * 0.5f));
            dying.setAirSupply(dying.getMaxAirSupply());
            recordTeleport(key, HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK);
            LOGGER.info("[MC1-HUMAN-AI] TELEPORT {} move=DROWN_GUARD_RESCUE combat=false cd_ticks={} dist=0.0 tick={}",
                    dying.getScoreboardName(), HpBlinkPolicy.navCooldownTicks(HpBlinkPolicy.getConfiguredNavCooldownSeconds()), serverTick);
            return false;
        }

        campManager.teardownCamp(key);
        discardMountInLevel(dying.level(), key);
        idleLife.release(key);
        npcNavStates.remove(key);
        HumanAiState state = active.remove(key);
        if (state != null) {
            navigator.dismountAndRemoveTempMount(dying, state.navSession);
            String killer = "unknown";
            Entity src = source.getEntity();
            boolean directPlayerKill = (src instanceof ServerPlayer kp && !isFakeOrManagedPlayer(kp));
            double playerDmg = state.telemetry.playerMeleeDmg + state.telemetry.playerRangedDmg;
            double otherDmg = state.telemetry.playerOtherDmg;
            // Include the lethal hit itself (ALLOW_DEATH fires before AFTER_DAMAGE)
            float lethal = FightStatePolicy.deadlyBlow(damageAmount, state.healthSeen);
            if (src instanceof ServerPlayer) {
                state.telemetry.struckFrom(src.distanceTo(dying));
            }
            state.telemetry.recordKill(source.type().msgId(), lethal);
            if (directPlayerKill) {
                playerDmg += lethal;
                killer = ((ServerPlayer) src).getScoreboardName();
                if (source.getDirectEntity() != null && source.getDirectEntity() != src) {
                    state.telemetry.playerRangedDmg += lethal;
                } else {
                    state.telemetry.playerMeleeDmg += lethal;
                }
            } else {
                otherDmg += lethal;
                state.telemetry.playerOtherDmg += lethal;
                if (state.targetName != null && !state.targetName.isBlank()) {
                    killer = state.targetName;
                } else {
                    killer = "env";
                }
            }
            double totalDmg = playerDmg + otherDmg;
            double playerRatio = (totalDmg > 0.01) ? (playerDmg / totalDmg) : 0.0;

            String lootMode;
            if (!directPlayerKill && playerRatio <= 0.50) {
                // Died to fall/mob/other NPC/environment without player dealing majority damage -> NO drops
                lootMode = "NONE";
            } else if (!directPlayerKill || playerRatio <= 0.50) {
                // Player dealt majority damage, OR last-hit after environment did majority -> BASIC scraps ONLY
                lootMode = "BASIC_ONLY";
            } else {
                // Legitimate player victory (direct kill + majority damage) -> FULL loot & Nemesis rewards
                lootMode = "FULL";
            }

            int unusedGapples = HumanAiController.countHotbarItem(dying, Items.GOLDEN_APPLE);
            if (!state.telemetry.reportSent && !killer.equals("unknown") && !killer.equals("env")) {
                state.telemetry.reportSent = true;
                String json = state.telemetry.toJson(
                        state.botName, killer, false, serverTick, unusedGapples, state.policy.adaptationLevel
                );
                LOGGER.info("[MC1-HUMAN-AI] MATCH_REPORT {}", json);
            }

            // Clear full-durability inventory so ai-director's rare worn loot controls drops (and Graves won't spawn!)
            dying.getInventory().clearContent();
            if (dying instanceof ServerPlayerInterface spi) {
                spi.getActionPack().stopAll();
            }

            // Alert surviving squadmates with ALLY_DOWN bark cue (HT.3)
            String fallenSquad = state.policy.squadId;
            if (!state.isCompanion && fallenSquad != null && !fallenSquad.isBlank() && !fallenSquad.equalsIgnoreCase("none")) {
                for (HumanAiState mate : active.values()) {
                    if (!mate.isCompanion && fallenSquad.equals(mate.policy.squadId)) {
                        mate.pendingTickCues.add(HtCombatBarkPolicy.CueCode.ALLY_DOWN);
                    }
                }
            }
            if (!state.isCompanion) {
                creditCompanions(dying, source, H5CompanionPolicy.NPC_DEED);
            }
            // Clear duelMode on any skirmish opponent that was dueling this bot!
            for (HumanAiState other : active.values()) {
                if (other.duelMode && dying.getUUID().equals(other.targetUuid)) {
                    other.endDuel();
                }
            }
            HumanAiState ally = src instanceof ServerPlayer sp ? getState(sp.getScoreboardName()) : null;
            boolean lastByAlly = ally != null && ally.isCompanion && ally.ownerName != null;
            countShare(state, dying, directPlayerKill ? (ServerPlayer) src : null, src, state.shares.deadlyDamage(damageAmount));
            LOGGER.info("[MC1-HUMAN-AI] FIGHT_SHARES {}", state.shares.toJson(
                    state.botName, directPlayerKill ? killer : lastByAlly ? ally.ownerName : "", lastByAlly));
            String dimId = dying.level().dimension().identifier().toString();
            LOGGER.info(String.format(
                    Locale.ROOT,
                    "[MC1-HUMAN-AI] KILLED %s BY %s MODE %s AT %.2f %.2f %.2f DIM %s",
                    state.botName, killer, lootMode, dying.getX(), dying.getY(), dying.getZ(), dimId
            ));
            return true;
        }

        // Case A2: Managed Merchant OR Guild Builder Fake Player died -> never drop items & never die for active Builder!
        if (builderManager.isManagedBuilder(key)) {
            dying.setHealth(dying.getMaxHealth());
            dying.getAbilities().invulnerable = true;
            dying.onUpdateAbilities();
            return false;
        }
        if (key.equals("bram")) {
            dying.getInventory().clearContent();
            if (dying instanceof ServerPlayerInterface spi) {
                spi.getActionPack().stopAll();
            }
            return true;
        }
        if (merchantBindings.containsKey(key) && isRaided(dying)) {
            // Bandits beat him badly but keep him alive: there is always time to come to his rescue
            dying.setHealth(dying.getMaxHealth() * 0.25f);
            return false;
        }
        if (merchantBindings.containsKey(key)) {
            dying.getInventory().clearContent();
            if (dying instanceof ServerPlayerInterface spi) {
                spi.getActionPack().stopAll();
            }
            return true;
        }

        // Case B: Real player died while fighting one of our AI Fake Players -> NEMESIS VICTORY!
        if (!isFakeOrManagedPlayer(dying)) {
            // If holding a Totem of Undying and damage does not bypass invulnerability, let vanilla pop the Totem
            // without emitting NPC_VICTORY/MATCH_REPORT or consuming Second Wind!
            boolean holdingTotem = dying.getMainHandItem().is(Items.TOTEM_OF_UNDYING)
                    || dying.getOffhandItem().is(Items.TOTEM_OF_UNDYING);
            if (holdingTotem && !source.is(DamageTypeTags.BYPASSES_INVULNERABILITY)) {
                return true;
            }
            if (mercies.spares(dying, source, true)) {
                return false;
            }
            HumanAiState victor = null;
            Entity src = source.getEntity();
            if (src instanceof ServerPlayer killerBot) {
                victor = active.get(killerBot.getScoreboardName().toLowerCase(Locale.ROOT));
            }
            if (victor == null) {
                // Also credit an active hostile bot directly targeting this player (e.g. fire aspect/knockback kill)
                for (HumanAiState cand : active.values()) {
                    if (cand.stance == HumanAiState.Stance.HOSTILE
                            && dying.getUUID().equals(cand.targetUuid)
                            && cand.telemetry.botDamageDealt > 0.0f) {
                        victor = cand;
                        break;
                    }
                }
            }
            if (victor != null) {
                String victimName = dying.getScoreboardName();
                if (isUnresponsive(dying, victor)) {
                    // AFK / Auto-Farm Death Guard: DO NOT emit MATCH_REPORT or promote Nemesis!
                    LOGGER.info("[MC1-HUMAN-AI] NPC_VICTORY_AFK {} OVER {}", victor.botName, victimName);
                } else {
                    if (src instanceof ServerPlayer) {
                        victor.telemetry.botDamageDealt += Math.min(damageAmount, dying.getMaxHealth());
                        victor.telemetry.botHitsLanded++;
                    }
                    String json = victor.telemetry.toJson(
                            victor.botName, victimName, true, serverTick, 0, victor.policy.adaptationLevel
                    );
                    LOGGER.info("[MC1-HUMAN-AI] MATCH_REPORT {}", json);
                    LOGGER.info("[MC1-HUMAN-AI] NPC_VICTORY {} OVER {}", victor.botName, victimName);
                }
                endFightWith(dying.getUUID(), victimName, victor);
            } else if (!(src instanceof ServerPlayer)
                    && !isBossDeathSource(source)
                    && secondWindArmed.remove(key)) {
                // v3.9 Second Wind Miracle (ONLY for high-Devotion players vs non-PvP mob/fall/lava; NEVER vs Boss/PvP!)
                dying.setHealth(Math.min(dying.getMaxHealth(), 6.0f));
                dying.fallDistance = 0.0f;
                dying.clearFire();
                dying.addEffect(new MobEffectInstance(MobEffects.FIRE_RESISTANCE, 200, 0));
                dying.addEffect(new MobEffectInstance(MobEffects.SLOW_FALLING, 200, 0));
                dying.addEffect(new MobEffectInstance(MobEffects.RESISTANCE, 80, 1));
                dying.level().sendParticles(ParticleTypes.TOTEM_OF_UNDYING, dying.getX(), dying.getY() + 1.0, dying.getZ(), 42, 0.7, 0.9, 0.7, 0.15);
                dying.sendSystemMessage(
                        net.minecraft.network.chat.Component.literal("✦ Second Wind spared you from death.")
                                .withStyle(net.minecraft.ChatFormatting.AQUA, net.minecraft.ChatFormatting.BOLD),
                        true
                );
                LOGGER.info("[MC1-HUMAN-AI] GOD_SECOND_WIND {}", dying.getScoreboardName());
                return false;
            }
        }
        return true;
    }

    /** The person for whom this hired companion fights, if he is online. */
    private ServerPlayer employerOf(Entity attacker) {
        HumanAiState ally = attacker instanceof ServerPlayer sp ? getState(sp.getScoreboardName()) : null;
        return ally == null || !ally.isCompanion || ally.ownerUuid == null || !(attacker.level() instanceof ServerLevel level) ? null
                : level.getServer().getPlayerList().getPlayer(ally.ownerUuid);
    }

    /** Away from the keyboard: he stood still and never struck back. */
    boolean isUnresponsive(ServerPlayer p, HumanAiState foe) {
        PlayerActivity act = playerActivities.get(p.getUUID());
        double struck = foe.telemetry.playerMeleeDmg + foe.telemetry.playerRangedDmg + foe.telemetry.playerOtherDmg;
        return struck < 0.5 && act != null && (
                act.manualAfk
                || (serverTick - Math.max(act.lastLookTick, act.lastChatTick)) >= 30L * 20L
                || (serverTick - Math.max(act.anchorSinceTick, act.lastChatTick)) >= 120L * 20L
        );
    }

    private static final net.minecraft.resources.Identifier CROWD = net.minecraft.resources.Identifier.fromNamespaceAndPath("mc1", "crowd");

    /** One more enemy: the NPC stands up to him with more health and harder blows. */
    private void faceOneMore(HumanAiState st, ServerPlayer bot, String who, ServerPlayer hears, double health, double damage) {
        AttributeInstance most = bot.getAttribute(Attributes.MAX_HEALTH), blow = bot.getAttribute(Attributes.ATTACK_DAMAGE);
        if (!bot.isAlive() || most == null || blow == null) return;
        if (st.policy.squadId != null && st.policy.squadId.startsWith(SquadPolicy.BRAWL)) return; // the sides are even already
        if (st.soloHealth <= 0.0) {
            st.soloHealth = most.getBaseValue();
            if (hears != null) SignatureMoves.shout(bot, hears, "You bring company? Then I hold nothing back!");
        }
        double more = st.soloHealth * health;
        most.setBaseValue(most.getBaseValue() + more);
        bot.setHealth(bot.getHealth() + (float) more);
        st.crowdDamage += damage;
        blow.removeModifier(CROWD);
        blow.addTransientModifier(new net.minecraft.world.entity.ai.attributes.AttributeModifier(
                CROWD, st.crowdDamage, net.minecraft.world.entity.ai.attributes.AttributeModifier.Operation.ADD_MULTIPLIED_TOTAL));
        LOGGER.info("[MC1-HUMAN-AI] FIGHT_JOINED {} BY {}", st.botName, who);
    }

    /** Whose damage this was; everybody who joins the fight makes the NPC stronger. */
    private void countShare(HumanAiState st, ServerPlayer bot, ServerPlayer by, Entity attacker, double damage) {
        if (st.isCompanion) return;
        HumanAiState ally = by == null && attacker instanceof ServerPlayer sp ? getState(sp.getScoreboardName()) : null;
        if (by != null && !by.isCreative()) {
            if (st.shares.addOwn(by.getScoreboardName(), damage)) {
                faceOneMore(st, bot, by.getScoreboardName(), by, FightSharePolicy.HEALTH_PER_PLAYER, FightSharePolicy.DAMAGE_PER_PLAYER);
            }
        } else if (ally != null && ally.isCompanion && ally.ownerName != null) {
            if (st.shares.addAlly(ally.ownerName, ally.botName, damage)) {
                faceOneMore(st, bot, ally.botName, employerOf(attacker), FightSharePolicy.HEALTH_PER_ALLY, FightSharePolicy.DAMAGE_PER_ALLY);
            }
        } else {
            st.shares.addOther(damage);
        }
        st.shares.setHealthLeft(bot.getHealth());
    }

    private void turnHostile(HumanAiState st, ServerPlayer by, float damage) {
        st.threatTable.addThreat(by.getUUID(), Math.max(0.5, damage));
        if (st.targetUuid == null) {
            st.targetUuid = by.getUUID();
            st.targetName = by.getScoreboardName();
        }
        if (st.stance != HumanAiState.Stance.HOSTILE) {
            endRaid(st); // the player has its attention now
            LOGGER.info("[MC1-HUMAN-AI] PROVOKED {} BY {} FROM {}", st.botName, by.getScoreboardName(), st.stance.name());
            st.stance = HumanAiState.Stance.HOSTILE;
        }
    }

    /** Monsters that a boss calls never turn on him or his allies (to them he is a player): they hunt the one he fights. */
    public LivingEntity minionTarget(net.minecraft.world.entity.Mob mob, LivingEntity target) {
        if (target != null && mob.entityTags().contains(SignatureMoves.BEAST)) return signatures.preyOf(mob);
        if (!(target instanceof ServerPlayer npc) || !mob.entityTags().contains("mc1_minion")) return target;
        HumanAiState st = getState(npc.getScoreboardName());
        if (st == null || st.isCompanion) return target;
        return st.targetUuid == null ? null : mob.level().getPlayerByUUID(st.targetUuid);
    }

    /** Everyone who fought this player with the victor walks away, unless another player really fights them. */
    private void endFightWith(UUID fallen, String fallenName, HumanAiState victor) {
        String squad = victor.policy.squadId;
        for (HumanAiState st : active.values()) {
            boolean sameSquad = squad != null && !squad.isBlank() && squad.equals(st.policy.squadId);
            if (st.isCompanion || st.duelMode || st.stance != HumanAiState.Stance.HOSTILE
                    || !(st == victor || sameSquad || fallen.equals(st.targetUuid))) {
                continue;
            }
            st.threatTable.remove(fallen);
            if (fallen.equals(st.targetUuid)) {
                st.targetUuid = null;
                st.targetName = null;
            }
            if (st.threatTable.isEmpty()) {
                st.walkingAwayTicks = HpCombatPolicy.VICTORY_WAIT_TICKS + HpCombatPolicy.WALK_AWAY_TICKS;
                st.walkAwayStartTick = serverTick + 1L; // the deadly blow itself does not call it back
                st.walkAwayTargetName = fallenName;
                st.walkAwayReason = HpCombatPolicy.LEAVE_AFTER_VICTORY;
            }
        }
    }

    private static boolean isBossDeathSource(DamageSource source) {
        if (source == null) return false;
        return isVanillaBossEntity(source.getEntity()) || isVanillaBossEntity(source.getDirectEntity());
    }

    private static boolean isVanillaBossEntity(Entity e) {
        if (e == null) return false;
        String path = BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).getPath();
        return path.equals("wither")
                || path.equals("wither_skull")
                || path.equals("ender_dragon")
                || path.equals("dragon_fireball")
                || path.equals("warden");
    }
}
