package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderSet;
import net.minecraft.core.Registry;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.core.registries.Registries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.entity.EntitySpawnReason;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.animal.equine.Horse;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.MapItem;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.structure.Structure;
import net.minecraft.world.level.material.MapColor;
import net.minecraft.world.level.saveddata.maps.MapDecorationType;
import net.minecraft.world.level.saveddata.maps.MapDecorationTypes;
import net.minecraft.world.level.saveddata.maps.MapItemSavedData;
import net.minecraft.world.level.storage.LevelResource;
import net.minecraft.world.phys.Vec3;

import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Live Minecraft integration for H4 Kestrel (and extra Wren) Cartographer & Scout.
 *
 * Strictly enforces:
 * - Persisted trips across server restarts (`data/mc1_kestrel_trips.dat` saved at AFTER_SAVE).
 * - Global 60s locate throttle with dimension-aware caching (incl. Nether fortress/bastion & End city).
 * - Advancement OR affinity unlock gating; zero charge when locked.
 * - Deterministic per-(player, structure) ±150m fuzzy rounded distances (no coords leaked on scout hints).
 * - Real vanilla filled explorer/treasure maps (`MapItem.create` + `MapItemSavedData.addTargetDecoration`).
 * - Chunk-throttled 256×256 map fill (<= 2 chunks/sec, paused when MSPT > 40).
 * - Physical `NpcNavigator` guide escort waiting whenever player lags > 24m.
 * - Not-found refund = paidEmeralds - 1 plus the empty map. What does not fit in the inventory stays owed.
 * - A guide trip leads only in the target's dimension, only while its owner is online, and within a time limit.
 */
public final class KestrelScoutManager {

    private static final String DATA_FILE = "mc1_kestrel_trips.dat";
    private static final String BOT_NAME = "Kestrel";
    private static final long NOTICE_GAP_MS = 30_000L;
    private static final long CALL_GAP_MS = 60_000L;

    public static final class ScoutTrip {
        public final String id;
        public String ownerName;
        public String ownerLower;
        public H4KestrelPolicy.ServiceType service;
        public String target;
        public String dimId;
        public int originX;
        public int originY;
        public int originZ;
        public int targetX;
        public int targetY;
        public int targetZ;
        public boolean found;
        public int paidEmeralds;
        public long departAtMs;
        public long readyAtMs;
        public H4KestrelPolicy.TravelMode travelMode;
        public boolean delivered;
        public int mapFillCursor;
        public boolean wakeEmitted;
        public boolean returnWakeEmitted;
        public long lastNoticeMs;
        public long lastMapTick;
        /** The map being drawn or waiting to be handed over; made once and saved with the trip. */
        public ItemStack pendingMap = ItemStack.EMPTY;
        /** Set once the trip ends in a refund (not_found, guide_timeout, cancelled); the debt below is then paid off. */
        public String closeReason = "";
        public int refundTotal;
        public int refundOwed;
        public boolean mapReturned;
        public boolean mapOwed;
        public long guideTicks;
        public int guideRemaining = -1;
        public long deliveredAtMs;

        public ScoutTrip(String id, String ownerName, H4KestrelPolicy.ServiceType service, String target, String dimId) {
            this.id = id;
            this.ownerName = ownerName;
            this.ownerLower = ownerName.toLowerCase(Locale.ROOT);
            this.service = service;
            this.target = target;
            this.dimId = dimId;
            this.travelMode = H4KestrelPolicy.TravelMode.FOOT_BOAT;
        }
    }

    private record LocateCacheKey(String dimId, String target, int regionX, int regionZ) {
    }

    private record LocateCacheVal(boolean found, int x, int y, int z, long cachedAtMs) {
    }

    private final Map<String, ScoutTrip> trips = new ConcurrentHashMap<>();
    private final Map<String, Integer> affinity = new ConcurrentHashMap<>();
    private final Map<LocateCacheKey, LocateCacheVal> locateCache = new ConcurrentHashMap<>();
    private final Map<String, NpcNavigator.NavSession> guideSessions = new ConcurrentHashMap<>();
    private final AtomicInteger tripSeq = new AtomicInteger(1);
    private volatile boolean flagEnabled = false;
    private volatile boolean dirty = false;
    private volatile long lastLocateMs = 0L;
    private long lastMapFillTick = 0L;
    private String activeGuideId = null;
    private String lastOwnerName = BOT_NAME;
    private int idleTicks = 0;
    private long lastLogoutCallMs = 0L;
    private long lastWakeCallMs = 0L;
    private boolean flagWasOn = false;
    private HumanAiManager manager;

    public void setManager(HumanAiManager manager) {
        this.manager = manager;
    }

    public boolean isFlagEnabled() {
        return flagEnabled;
    }

    public String setFlag(boolean enabled) {
        this.flagEnabled = enabled;
        return "KESTREL_FLAG=" + enabled;
    }

    public String setAffinity(String playerName, int value) {
        String key = playerName.trim().toLowerCase(Locale.ROOT);
        affinity.put(key, Math.max(0, value));
        dirty = true;
        return "KESTREL_AFFINITY player=" + playerName + " value=" + affinity.get(key);
    }

    public int getAffinity(String playerName) {
        return affinity.getOrDefault(playerName.trim().toLowerCase(Locale.ROOT), 0);
    }

    public String affinityLine(String playerName) {
        return "KESTREL_AFFINITY player=" + playerName + " value=" + getAffinity(playerName);
    }

    public String spawnProtectedMount(MinecraftServer server, String botName) {
        if (server == null || manager == null) return "ERR no_server";
        ServerPlayer bot = manager.findOnlinePlayer(server, botName);
        if (bot == null || bot.isRemoved()) return "ERR bot_offline";
        Horse horse = EntityTypes.HORSE.create(bot.level(), EntitySpawnReason.COMMAND);
        if (horse == null) return "ERR spawn_failed";
        horse.setPos(bot.getX(), bot.getY(), bot.getZ());
        horse.setTamed(true);
        horse.setPermanentlyInvulnerable(true);
        horse.addTag("mc1_kestrel_mount");
        horse.addTag(H0NavigatorPolicy.TEMP_MOUNT_TAG);
        bot.level().addFreshEntity(horse);
        bot.startRiding(horse, true, false);
        return "KESTREL_MOUNT_OK uuid=" + horse.getUUID();
    }

    public String dispatchGuideToCoords(
            MinecraftServer server,
            String playerName,
            int tx,
            int ty,
            int tz,
            int paidEmeralds
    ) {
        if (server == null || manager == null) return "ERR no_server";
        if (manager.spawnControl.policy.suppressed()) return "ERR NPC_SUPPRESSED_OR_STALE";
        if (!flagEnabled) return "ERR flag_off";
        String dimId = "minecraft:overworld";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, dimId);
        if (lvl == null) return "ERR bad_dim";
        ServerPlayer sp = manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR owner_offline";
        if (!dimId.equals(dimensionOf(sp))) return "ERR wrong_dimension need=" + dimId;
        int ox = sp.blockPosition().getX();
        int oy = sp.blockPosition().getY();
        int oz = sp.blockPosition().getZ();
        long nowMs = System.currentTimeMillis();
        int dist = (int) Math.round(Math.hypot(tx - ox, tz - oz));
        int charge = Math.max(0, paidEmeralds);
        H4KestrelPolicy.TravelMode mode = H4KestrelPolicy.selectTravelMode(getAffinity(playerName), false);
        String tid = newTripId(nowMs);
        ScoutTrip trip = new ScoutTrip(tid, playerName, H4KestrelPolicy.ServiceType.GUIDE, "guide_coords", dimId);
        trip.originX = ox;
        trip.originY = oy;
        trip.originZ = oz;
        trip.targetX = tx;
        trip.targetY = ty;
        trip.targetZ = tz;
        trip.found = true;
        trip.paidEmeralds = charge;
        trip.departAtMs = nowMs;
        trip.readyAtMs = nowMs;
        trip.travelMode = mode;
        trips.put(tid, trip);
        dirty = true;
        return String.format(
                Locale.ROOT,
                "KESTREL_DISPATCH id=%s service=%s target=%s dim=%s found=%s dist=%d mode=%s durSec=%d readyAt=%d cost=%d price=%d",
                tid, trip.service.name(), trip.target, dimId, true, dist, mode.name(), 0, trip.readyAtMs, charge, guidePrice(dist)
        );
    }

    public String dispatchTrip(
            MinecraftServer server,
            String playerName,
            String serviceRaw,
            String targetRaw,
            boolean hasAdvancement,
            boolean hasElytraAdv,
            int paidEmeralds
    ) {
        if (server == null || manager == null) return "ERR no_server";
        if (manager.spawnControl.policy.suppressed()) return "ERR NPC_SUPPRESSED_OR_STALE";
        if (!flagEnabled) return "ERR flag_off";
        H4KestrelPolicy.ServiceType service = H4KestrelPolicy.parseService(serviceRaw);
        String target = H4KestrelPolicy.normalizeTarget(targetRaw);
        int aff = getAffinity(playerName);
        if (service != H4KestrelPolicy.ServiceType.MAP_FILL
                && !H4KestrelPolicy.isTargetUnlocked(target, hasAdvancement, aff)) {
            return "ERR locked adv=" + H4KestrelPolicy.requiredAdvancement(target)
                    + " aff=" + H4KestrelPolicy.requiredAffinity(target);
        }
        String dimId = (service == H4KestrelPolicy.ServiceType.MAP_FILL)
                ? "minecraft:overworld"
                : H4KestrelPolicy.dimensionForTarget(target);
        ServerPlayer sp = manager.findOnlinePlayer(server, playerName);
        if (sp == null) return "ERR owner_offline";
        String ownerDim = dimensionOf(sp);
        if (service == H4KestrelPolicy.ServiceType.GUIDE && !dimId.equals(ownerDim)) {
            return "ERR wrong_dimension need=" + dimId;
        }
        int ox = H4KestrelPolicy.scaleCoord(sp.blockPosition().getX(), ownerDim, dimId);
        int oy = sp.blockPosition().getY();
        int oz = H4KestrelPolicy.scaleCoord(sp.blockPosition().getZ(), ownerDim, dimId);
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, dimId);
        if (lvl == null) return "ERR bad_dim";

        long nowMs = System.currentTimeMillis();
        boolean found = false;
        int tx = ox;
        int ty = oy;
        int tz = oz;

        if (service == H4KestrelPolicy.ServiceType.MAP_FILL) {
            found = true;
            tx = ox;
            tz = oz;
            ty = oy;
        } else {
            // Every treasure map leads to a chest no earlier map led to, so its answer is used once, never shared
            boolean fresh = service == H4KestrelPolicy.ServiceType.TREASURE_MAP;
            StringBuilder refused = new StringBuilder();
            LocateCacheVal cv = locate(lvl, dimId, target, new BlockPos(ox, oy, oz), fresh, nowMs, refused);
            if (cv == null) return refused.toString();
            found = cv.found();
            tx = cv.x();
            ty = cv.y();
            tz = cv.z();
        }

        int dist = (int) Math.round(Math.hypot(tx - ox, tz - oz));
        int charge = Math.max(0, paidEmeralds);
        H4KestrelPolicy.TravelMode mode = H4KestrelPolicy.selectTravelMode(aff, hasElytraAdv);
        int durSec = (service == H4KestrelPolicy.ServiceType.GUIDE || service == H4KestrelPolicy.ServiceType.MAP_FILL)
                ? 0
                : H4KestrelPolicy.tripDurationSeconds(dist, mode);
        String tid = newTripId(nowMs);
        ScoutTrip trip = new ScoutTrip(tid, playerName, service, target, dimId);
        trip.originX = ox;
        trip.originY = oy;
        trip.originZ = oz;
        trip.targetX = tx;
        trip.targetY = ty;
        trip.targetZ = tz;
        trip.found = found;
        trip.paidEmeralds = charge;
        trip.departAtMs = nowMs;
        trip.readyAtMs = nowMs + (durSec * 1000L);
        trip.travelMode = mode;
        trips.put(tid, trip);
        dirty = true;
        return String.format(
                Locale.ROOT,
                "KESTREL_DISPATCH id=%s service=%s target=%s dim=%s found=%s dist=%d mode=%s durSec=%d readyAt=%d cost=%d price=%d",
                tid, service.name(), target, dimId, found, dist, mode.name(), durSec, trip.readyAtMs, charge,
                service == H4KestrelPolicy.ServiceType.GUIDE && found ? guidePrice(dist) : charge
        );
    }

    /** From the cache, or one search a minute for the whole server. null: `refused` says why. */
    private LocateCacheVal locate(
            ServerLevel lvl, String dimId, String target, BlockPos from, boolean fresh, long nowMs, StringBuilder refused
    ) {
        LocateCacheKey ck = new LocateCacheKey(dimId, fresh ? target + "#fresh" : target, from.getX() >> 8, from.getZ() >> 8);
        LocateCacheVal cv = fresh ? locateCache.remove(ck) : locateCache.get(ck);
        if (cv != null && (nowMs - cv.cachedAtMs()) < 3_600_000L) return cv;
        if (!H4KestrelPolicy.canRunLocate(lastLocateMs, nowMs)) {
            refused.append("ERR locate_cooldown sec=").append(
                    Math.max(1L, (H4KestrelPolicy.GLOBAL_LOCATE_COOLDOWN_MS - (nowMs - lastLocateMs)) / 1000L));
            return null;
        }
        lastLocateMs = nowMs;
        BlockPos hit = locateStructureSafe(lvl, target, from, fresh);
        LocateCacheVal found = hit == null ? new LocateCacheVal(false, from.getX(), from.getY(), from.getZ(), nowMs)
                : new LocateCacheVal(true, hit.getX(), Math.max(lvl.getMinY() + 2, hit.getY()), hit.getZ(), nowMs);
        boolean tooSlow = H4KestrelPolicy.isLocateTooSlow(System.currentTimeMillis() - nowMs);
        if (!fresh || tooSlow) locateCache.put(ck, found);
        if (tooSlow) { // the caller may have given up and refunded already: answered from the cache next time
            refused.append("ERR locate_slow");
            return null;
        }
        return found;
    }

    /** The nearest shipwreck, with the same cache and the same limit as every other search. */
    String findWreck(MinecraftServer server, String playerName) {
        ServerPlayer p = manager.findOnlinePlayer(server, playerName);
        if (p == null) return "ERR offline";
        if (!"minecraft:overworld".equals(dimensionOf(p))) return "ERR wrong_dimension";
        StringBuilder refused = new StringBuilder();
        LocateCacheVal at = locate(p.level(), "minecraft:overworld", H4KestrelPolicy.normalizeTarget("shipwreck"), p.blockPosition(),
                false, System.currentTimeMillis(), refused);
        return at == null ? refused.toString() : at.found() ? "WRECK " + at.x() + " " + at.z() : "ERR not_found";
    }

    private String newTripId(long nowMs) {
        String tid;
        do {
            tid = "kt-" + tripSeq.getAndIncrement() + "-" + (nowMs % 100000);
        } while (trips.containsKey(tid));
        return tid;
    }

    private int guidePrice(int dist) {
        return H4KestrelPolicy.guideCost(dist, manager.getWorkerManager().getSyncedPrice(
                "kestrel", "guide_blocks_per_emerald", H4KestrelPolicy.GUIDE_BLOCKS_PER_EMERALD));
    }

    private static String dimensionOf(ServerPlayer p) {
        return p.level().dimension().identifier().toString();
    }

    /** Ends a trip early and pays back the part not done. The caller must not refund on its own. */
    public void cancelForSpawnToggle(MinecraftServer server) {
        for (ScoutTrip t : trips.values()) {
            if (!t.delivered && t.closeReason.isEmpty()) {
                ServerPlayer bot = manager.findOnlinePlayer(server, BOT_NAME);
                if (bot instanceof carpet.patches.EntityPlayerMPFake) bot.addTag(NpcSpawnControl.OWNED);
                int refund = t.service == H4KestrelPolicy.ServiceType.GUIDE ? guideRefund(t) : t.paidEmeralds;
                closeWithRefund(server, t, "spawn_toggle", refund);
            }
        }
    }

    public void returnSuppressedHoldings(MinecraftServer server) {
        for (ScoutTrip t : trips.values()) {
            if (!t.closeReason.isEmpty()) deliverTripIfReady(server, t, System.currentTimeMillis());
        }
    }

    public String cancelTrip(MinecraftServer server, String tripId) {
        ScoutTrip t = trips.get(tripId);
        if (t == null) return "ERR not_found";
        if (t.delivered || !t.closeReason.isEmpty()) return "ERR already_closed";
        if (t.service == H4KestrelPolicy.ServiceType.GUIDE) {
            closeWithRefund(server, t, "cancelled", guideRefund(t));
        } else if (t.service == H4KestrelPolicy.ServiceType.MAP_FILL && t.mapFillCursor < 256) {
            closeWithRefund(server, t, "cancelled", H4KestrelPolicy.proportionalRefund(t.paidEmeralds, 256 - t.mapFillCursor, 256));
        } else if (System.currentTimeMillis() < t.readyAtMs) {
            closeWithRefund(server, t, "cancelled", H4KestrelPolicy.refundIfNotFound(t.paidEmeralds));
        } else {
            return "ERR ready";
        }
        deliverTripIfReady(server, t, System.currentTimeMillis());
        return "KESTREL_CANCELLED id=" + tripId;
    }

    private static int guideDistance(ScoutTrip t) {
        return (int) Math.round(Math.hypot(t.targetX - t.originX, t.targetZ - t.originZ));
    }

    private static int guideRefund(ScoutTrip t) {
        int total = guideDistance(t);
        return H4KestrelPolicy.proportionalRefund(t.paidEmeralds, t.guideRemaining < 0 ? total : t.guideRemaining, total);
    }

    /** Turns the trip into a debt; deliverTripIfReady pays it off, over several ticks or sessions if needed. */
    private void closeWithRefund(MinecraftServer server, ScoutTrip t, String reason, int emeralds) {
        endGuide(server, t.id);
        t.pendingMap = ItemStack.EMPTY;
        t.closeReason = reason;
        t.refundTotal = emeralds;
        t.refundOwed = emeralds;
        t.mapReturned = H4KestrelPolicy.requiresEmptyMap(t.service);
        t.mapOwed = t.mapReturned;
        dirty = true;
    }

    private void endGuide(MinecraftServer server, String tripId) {
        if (tripId == null) return;
        if (tripId.equals(activeGuideId)) activeGuideId = null;
        stopLeading(server, tripId);
    }

    private void stopLeading(MinecraftServer server, String tripId) {
        NpcNavigator.NavSession ns = guideSessions.remove(tripId);
        ServerPlayer bot = (ns == null || server == null) ? null : manager.findOnlinePlayer(server, BOT_NAME);
        if (bot instanceof carpet.patches.EntityPlayerMPFake) {
            manager.getNavigator().dismountAndRemoveTempMount(bot, ns);
            standStill(bot);
        }
    }

    static void standStill(ServerPlayer bot) {
        if (bot instanceof carpet.fakes.ServerPlayerInterface spi) {
            var p = spi.getActionPack();
            p.setForward(0.0f);
            p.setStrafing(0.0f);
            p.setSprinting(false);
        }
        if (bot.isPassenger() && bot.getVehicle() != null) {
            Vec3 v = bot.getVehicle().getDeltaMovement();
            bot.getVehicle().setDeltaMovement(0.0, v.y, 0.0);
        }
    }

    private void finishTrip(ScoutTrip t, long nowMs) {
        t.delivered = true;
        t.deliveredAtMs = nowMs;
        t.pendingMap = ItemStack.EMPTY;
        dirty = true;
    }

    public String forceCompleteTrip(MinecraftServer server, String tripId) {
        ScoutTrip t = trips.get(tripId);
        if (t == null) return "ERR not_found";
        if (t.service == H4KestrelPolicy.ServiceType.GUIDE) {
            cancelTrip(server, tripId);
            return statusLine(tripId);
        }
        t.readyAtMs = System.currentTimeMillis() - 1000L;
        dirty = true;
        deliverTripIfReady(server, t, System.currentTimeMillis());
        return statusLine(tripId);
    }

    public String statusLine(String tripId) {
        ScoutTrip t = trips.get(tripId);
        if (t == null) return "ERR not_found";
        return String.format(
                Locale.ROOT,
                "KESTREL id=%s owner=%s service=%s target=%s dim=%s found=%s mode=%s readyAt=%d delivered=%s cursor=%d tx=%d tz=%d leading=%s owed=%d",
                t.id, t.ownerName, t.service.name(), t.target, t.dimId, t.found, t.travelMode.name(),
                t.readyAtMs, t.delivered, t.mapFillCursor, t.targetX, t.targetZ,
                t.id.equals(activeGuideId), t.refundOwed
        );
    }

    public String listTrips() {
        long open = trips.values().stream().filter(t -> !t.delivered).count();
        return "KESTREL_COUNT=" + open + " flag=" + flagEnabled;
    }

    public String hintFor(String playerName, String targetRaw, int realDist, double dx, double dz) {
        int fuzzy = H4KestrelPolicy.fuzzyRoundedDistance(playerName, targetRaw, realDist);
        String dir = H4KestrelPolicy.compassDirection(dx, dz);
        return String.format(Locale.ROOT, "KESTREL_HINT player=%s dir=%s dist=%d", playerName, dir, fuzzy);
    }

    public static boolean isProtectedKestrelMount(LivingEntity entity) {
        return entity instanceof Horse && entity.entityTags().contains("mc1_kestrel_mount");
    }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null || manager == null) return;
        long nowMs = System.currentTimeMillis();
        if (!flagEnabled) {
            if (flagWasOn) {
                // Trips stay saved and go on when the flag is back; only the body leaves
                flagWasOn = false;
                endGuide(server, activeGuideId);
                if (manager.findOnlinePlayer(server, BOT_NAME) != null) logOutBot(lastOwnerName);
            }
            return;
        }
        flagWasOn = true;
        double avgMspt = server.getAverageTickTimeNanos() / 1_000_000.0;
        if (serverTick % 1200L == 0L
                && trips.values().removeIf(t -> H4KestrelPolicy.canPrune(t.delivered, t.deliveredAtMs, nowMs))) {
            dirty = true;
        }

        // At most ONE physical guide at a time; an owner who left does not hold up the others
        List<H4KestrelPolicy.GuideSlot> guides = new ArrayList<>();
        boolean tripOpen = false;
        for (ScoutTrip t : trips.values()) {
            if (t.delivered) continue;
            tripOpen = true;
            lastOwnerName = t.ownerName;
            if (isGuiding(t)) {
                guides.add(new H4KestrelPolicy.GuideSlot(
                        t.id, manager.findOnlinePlayer(server, t.ownerName) != null, t.departAtMs));
            }
        }
        String guideId = H4KestrelPolicy.nextGuide(guides, activeGuideId);
        if (activeGuideId != null && !activeGuideId.equals(guideId)) endGuide(server, activeGuideId);
        activeGuideId = guideId;

        Map<String, Long> mapFills = new HashMap<>();
        for (ScoutTrip t : trips.values()) {
            if (t.delivered) continue;
            if (isGuiding(t)) {
                if (t.id.equals(guideId)) tickGuideTrip(server, t, serverTick, nowMs);
            } else if (t.service == H4KestrelPolicy.ServiceType.MAP_FILL && t.closeReason.isEmpty() && t.mapFillCursor < 256) {
                mapFills.put(t.id, t.lastMapTick);
            } else {
                deliverTripIfReady(server, t, nowMs);
            }
        }
        String fillId = H4KestrelPolicy.canFillMapChunk(avgMspt)
                ? H4KestrelPolicy.nextMapFill(mapFills, serverTick - lastMapFillTick) : null;
        if (fillId != null) {
            ScoutTrip t = trips.get(fillId);
            lastMapFillTick = serverTick;
            t.lastMapTick = serverTick;
            tickMapFillChunk(server, t);
        }
        tickIdleLogout(server, guideId != null, tripOpen);
    }

    private static boolean isGuiding(ScoutTrip t) {
        return t.service == H4KestrelPolicy.ServiceType.GUIDE && t.found && t.closeReason.isEmpty();
    }

    /** Timed trips run on the clock, so his body is only needed while he leads somebody. */
    private void tickIdleLogout(MinecraftServer server, boolean guiding, boolean tripOpen) {
        ServerPlayer bot = guiding ? null : manager.findOnlinePlayer(server, BOT_NAME);
        if (bot == null) {
            idleTicks = 0;
            return;
        }
        idleTicks++;
        if (!H4KestrelPolicy.shouldIdleLogout(idleTicks, tripOpen, isBeyondLogoutDistance(server, bot))) return;
        idleTicks = 0;
        for (ScoutTrip t : trips.values()) {
            if (!t.delivered && !t.wakeEmitted) {
                t.wakeEmitted = true;
                dirty = true;
            }
        }
        logOutBot(lastOwnerName);
    }

    private static void logOutBot(String ownerName) {
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT kestrel {} kestrel", ownerName);
    }

    /** Hands over whatever is due: a refund, a hint or a finished map. Anything that does not fit waits. */
    private void deliverTripIfReady(MinecraftServer server, ScoutTrip t, long nowMs) {
        if (t.delivered || server == null) return;
        ServerPlayer owner = manager.findOnlinePlayer(server, t.ownerName);
        if (owner == null || owner.isRemoved()
                || !H4KestrelPolicy.canTakeItems(owner.isAlive(), owner.isCreative(), owner.isSpectator())) return;
        if (!t.closeReason.isEmpty()) {
            payRefund(owner, t, nowMs);
            return;
        }
        if (nowMs < t.readyAtMs) return;

        if (t.wakeEmitted && !t.returnWakeEmitted && manager.findOnlinePlayer(server, BOT_NAME) == null) {
            t.returnWakeEmitted = true;
            dirty = true;
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE kestrel {} kestrel", t.ownerName);
        }

        if (!t.found) {
            closeWithRefund(server, t, "not_found", H4KestrelPolicy.refundIfNotFound(t.paidEmeralds));
            payRefund(owner, t, nowMs);
            return;
        }

        String place = H4KestrelPolicy.placeName(t.target);
        if (t.service == H4KestrelPolicy.ServiceType.SCOUT_HINT) {
            double dx = t.targetX - t.originX;
            double dz = t.targetZ - t.originZ;
            int realDist = (int) Math.round(Math.hypot(dx, dz));
            int fuzzy = H4KestrelPolicy.fuzzyRoundedDistance(t.ownerName, t.target, realDist);
            String dir = H4KestrelPolicy.compassDirection(dx, dz);
            say(owner, H4KestrelPolicy.text("hint", place, fuzzy,
                    dir, H4KestrelPolicy.dimensionSuffix(t.dimId)));
            finishTrip(t, nowMs);
            affinity.merge(t.ownerLower, 5, Integer::sum);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_HINT {} {} {} {}", t.id, t.ownerName, dir, fuzzy);
            return;
        }

        boolean filled = t.service == H4KestrelPolicy.ServiceType.MAP_FILL;
        if (filled && t.mapFillCursor < 256) return;
        if (t.pendingMap.isEmpty()) {
            if (filled) {
                t.mapFillCursor = 0; // trip saved by an older build that lost the drawing: draw it again
                return;
            }
            ServerLevel targetLvl = WorkerContractManager.resolveLevelPublic(server, t.dimId);
            if (targetLvl == null) return;
            t.pendingMap = createMarkedMap(targetLvl, t);
            dirty = true;
        }
        if (!give(owner, t.pendingMap.copy()).isEmpty()) {
            notice(owner, t, nowMs, H4KestrelPolicy.text("full"));
            return;
        }
        finishTrip(t, nowMs);
        say(owner, filled ? H4KestrelPolicy.text("map_fill") : H4KestrelPolicy.text("map", place));
        if (!filled) affinity.merge(t.ownerLower, 8, Integer::sum);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_MAP_GIVEN {} {} {}", t.id, t.ownerName, filled ? "map_fill" : t.target);
    }

    private void payRefund(ServerPlayer owner, ScoutTrip t, long nowMs) {
        while (t.refundOwed > 0) {
            int offered = Math.min(64, t.refundOwed);
            int leftover = give(owner, new ItemStack(Items.EMERALD, offered)).getCount();
            t.refundOwed = H4KestrelPolicy.stillOwed(t.refundOwed, offered, leftover);
            if (leftover < offered) dirty = true;
            if (leftover > 0) {
                notice(owner, t, nowMs, H4KestrelPolicy.text("full"));
                return;
            }
        }
        if (t.mapOwed) {
            if (!give(owner, new ItemStack(Items.MAP)).isEmpty()) {
                notice(owner, t, nowMs, H4KestrelPolicy.text("full"));
                return;
            }
            t.mapOwed = false;
        }
        finishTrip(t, nowMs);
        if (t.paidEmeralds == 0 && "cancelled".equals(t.closeReason)) return; // only asked for a price
        String place = H4KestrelPolicy.placeName(t.target);
        boolean nothingBack = t.refundTotal == 0 && !t.mapReturned && "not_found".equals(t.closeReason);
        say(owner, nothingBack
                ? H4KestrelPolicy.text("not_found_none", place)
                : H4KestrelPolicy.text(t.closeReason, place, H4KestrelPolicy.refundText(t.refundTotal, t.mapReturned)));
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_TRIP_DONE {} {} {} refund={}", t.id, t.ownerName, t.closeReason, t.refundTotal);
    }

    /** Returns what did not fit. Inventory.add takes part of a stack and still answers false, so only the rest counts. */
    private static ItemStack give(ServerPlayer owner, ItemStack stack) {
        owner.getInventory().add(stack);
        return stack;
    }

    private static void say(ServerPlayer owner, String line) {
        owner.sendSystemMessage(Component.literal(line));
    }

    private static void notice(ServerPlayer owner, ScoutTrip t, long nowMs, String line) {
        if (nowMs - t.lastNoticeMs >= NOTICE_GAP_MS) {
            t.lastNoticeMs = nowMs;
            say(owner, line);
        }
    }

    private void tickMapFillChunk(MinecraftServer server, ScoutTrip t) {
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, t.dimId);
        if (lvl == null) return;
        if (t.pendingMap.isEmpty()) {
            t.pendingMap = MapItem.create(lvl, t.originX, t.originZ, (byte) 1, true, true);
            t.mapFillCursor = 0;
        }
        MapItemSavedData data = MapItem.getSavedData(t.pendingMap, lvl);
        if (data == null) return;
        // 256×256 region = 16×16 chunks aligned to vanilla snapped centerX/centerZ
        int step = 1 << data.scale;
        int halfSpan = 64 * step;
        int cxOff = t.mapFillCursor % 16;
        int czOff = t.mapFillCursor / 16;
        int baseX = data.centerX - halfSpan + cxOff * 16;
        int baseZ = data.centerZ - halfSpan + czOff * 16;
        // Explicitly load this single chunk (throttled <= 2 chunks/s and paused when MSPT > 40 in tick())
        lvl.getChunk(baseX >> 4, baseZ >> 4);
        for (int lx = 0; lx < 16; lx += step) {
            for (int lz = 0; lz < 16; lz += step) {
                int wx = baseX + lx;
                int wz = baseZ + lz;
                int wy = lvl.getHeight(Heightmap.Types.WORLD_SURFACE, wx, wz) - 1;
                BlockPos samplePos = new BlockPos(wx, wy, wz);
                MapColor mc = lvl.getBlockState(samplePos).getMapColor(lvl, samplePos);
                int px = (cxOff * 16 + lx) / step;
                int pz = (czOff * 16 + lz) / step;
                if (px >= 0 && px < 128 && pz >= 0 && pz < 128 && mc != null) {
                    data.setColor(px, pz, mc.getPackedId(MapColor.Brightness.NORMAL));
                }
            }
        }
        data.setDirty();
        t.mapFillCursor++;
        dirty = true;
    }

    private void tickGuideTrip(MinecraftServer server, ScoutTrip t, long serverTick, long nowMs) {
        ServerPlayer owner = manager.findOnlinePlayer(server, t.ownerName);
        if (owner == null) return;
        if (++t.guideTicks % 200L == 0L) dirty = true;
        if (t.guideTicks > H4KestrelPolicy.guideTimeLimitTicks(guideDistance(t))) {
            closeWithRefund(server, t, "guide_timeout", guideRefund(t));
            return;
        }
        ServerPlayer bot = manager.findOnlinePlayer(server, BOT_NAME);
        if (!t.dimId.equals(dimensionOf(owner))) {
            if (bot != null) standStill(bot);
            notice(owner, t, nowMs, H4KestrelPolicy.text("guide_dimension",
                    H4KestrelPolicy.placeName(t.target), H4KestrelPolicy.dimensionName(t.dimId)));
            return;
        }
        if (bot == null) {
            if (nowMs - lastWakeCallMs >= CALL_GAP_MS) {
                lastWakeCallMs = nowMs;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE kestrel {} kestrel", t.ownerName);
            }
            return;
        }
        double ownerDist = bot.position().distanceTo(owner.position());
        if (bot.level() != owner.level() || ownerDist > H4KestrelPolicy.LOGOUT_AWAY_DISTANCE) {
            // Too far to walk back: log out, then the wake above brings him to the owner
            stopLeading(server, t.id);
            if (nowMs - lastLogoutCallMs >= CALL_GAP_MS) {
                lastLogoutCallMs = nowMs;
                logOutBot(t.ownerName);
            }
            return;
        }
        if (H4KestrelPolicy.shouldGuideWait(ownerDist)) {
            // Wait patiently when player lags > 24m (SPEC H4)
            standStill(bot);
            String dir = H4KestrelPolicy.compassDirection(bot.getX() - owner.getX(), bot.getZ() - owner.getZ());
            notice(owner, t, nowMs, H4KestrelPolicy.text("guide_wait", dir));
            return;
        }
        double rem = Math.hypot((t.targetX + 0.5) - bot.getX(), (t.targetZ + 0.5) - bot.getZ());
        t.guideRemaining = (int) Math.min(rem, t.guideRemaining < 0 ? guideDistance(t) : t.guideRemaining);
        if (rem <= 6.0) {
            endGuide(server, t.id);
            finishTrip(t, nowMs);
            say(owner, H4KestrelPolicy.text("arrived", H4KestrelPolicy.placeName(t.target)));
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_GUIDE_ARRIVED {} {}", t.id, t.ownerName);
            return;
        }
        NpcNavigator.NavSession ns = guideSessions.computeIfAbsent(t.id, k -> new NpcNavigator.NavSession());
        if (H4KestrelPolicy.hasGuideNetProgress(ns.bestLongGoalDist, rem)) {
            ns.bestLongGoalDist = rem;
            ns.noProgressTicks = 0;
        } else {
            ns.noProgressTicks++;
        }
        if (H4KestrelPolicy.shouldGuideProgressBlink(ns.noProgressTicks)
                && (!ns.way.busy() || ns.noProgressTicks >= H4KestrelPolicy.GUIDE_LONG_WAY_TICKS)) {
            manager.getNavigator().dismountAndRemoveTempMount(bot, ns);
            ServerLevel lvl = bot.level();
            double ux = ((t.targetX + 0.5) - bot.getX()) / Math.max(1e-6, rem);
            double uz = ((t.targetZ + 0.5) - bot.getZ()) / Math.max(1e-6, rem);
            BlockPos chosen = null;
            for (double rawJump : new double[]{14.0, 10.0, 18.0, 6.0}) {
                double jump = Math.min(rawJump, rem);
                int bx = (int) Math.floor(bot.getX() + ux * jump);
                int bz = (int) Math.floor(bot.getZ() + uz * jump);
                for (int r = 0; r <= 3 && chosen == null; r++) {
                    for (int ox = -r; ox <= r && chosen == null; ox++) {
                        for (int oz = -r; oz <= r && chosen == null; oz++) {
                            if (r > 0 && Math.abs(ox) != r && Math.abs(oz) != r) continue;
                            int cx = bx + ox;
                            int cz = bz + oz;
                            if (!lvl.isLoaded(new BlockPos(cx, bot.blockPosition().getY(), cz))) continue;
                            int wy = Math.max(lvl.getMinY() + 1, lvl.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, cx, cz));
                            BlockPos feet = new BlockPos(cx, wy, cz);
                            if (HumanPathfinder.isDangerousBlock(lvl.getBlockState(feet.below()))
                                    || HumanPathfinder.isDangerousBlock(lvl.getBlockState(feet))) {
                                continue;
                            }
                            if (BuilderJobManager.isBuildOwnershipEnabled()
                                    && manager.getBuilderManager().findOtherOwnerAt(lvl, feet, t.ownerLower) != null) {
                                continue;
                            }
                            chosen = feet;
                        }
                    }
                }
                if (chosen != null) break;
            }
            if (chosen != null) {
                double fromX = bot.getX(), fromY = bot.getY(), fromZ = bot.getZ();
                double destX = chosen.getX() + 0.5, destY = chosen.getY() + 0.05, destZ = chosen.getZ() + 0.5;
                double distJ = Math.hypot(Math.hypot(destX - fromX, destY - fromY), destZ - fromZ);
                bot.setPos(destX, destY, destZ);
                bot.setDeltaMovement(Vec3.ZERO);
                bot.fallDistance = 0.0f;
                lvl.sendParticles(ParticleTypes.END_ROD, destX, destY + 1.0, destZ, 10, 0.3, 0.5, 0.3, 0.02);
                lvl.playSound(null, chosen.getX(), chosen.getY(), chosen.getZ(),
                        SoundEvents.ENDERMAN_TELEPORT, SoundSource.PLAYERS, 0.55f, 1.15f);
                manager.recordTeleport("kestrel", HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK);
                HumanAiManager.LOGGER.info(String.format(
                        Locale.ROOT,
                        "[MC1-HUMAN-AI] TELEPORT Kestrel move=EMERGENCY_BLINK combat=false cd_ticks=100 dist=%.1f tick=%d",
                        distJ, serverTick
                ));
                ns.resetPath();
                ns.resetStuck();
                ns.noProgressTicks = 0;
                ns.bestLongGoalDist = Math.hypot((t.targetX + 0.5) - bot.getX(), (t.targetZ + 0.5) - bot.getZ());
                return;
            }
        }
        double step = Math.min(28.0, rem);
        int wx = (int) Math.floor(bot.getX() + ((t.targetX + 0.5) - bot.getX()) * (step / Math.max(1e-6, rem)));
        int wz = (int) Math.floor(bot.getZ() + ((t.targetZ + 0.5) - bot.getZ()) * (step / Math.max(1e-6, rem)));
        int wy = bot.level().isLoaded(new BlockPos(wx, bot.blockPosition().getY(), wz))
                ? bot.level().getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, wx, wz)
                : bot.blockPosition().getY();
        Vec3 legDest = new Vec3(wx + 0.5, wy, wz + 0.5);
        ns.rescueAnchor = legDest;
        boolean hasMount = (t.travelMode == H4KestrelPolicy.TravelMode.HORSE || t.travelMode == H4KestrelPolicy.TravelMode.ELYTRA);
        manager.getNavigator().stepToward(bot, ns, legDest, 3.0, true, hasMount, t.ownerLower, manager, serverTick);
    }

    private ItemStack createMarkedMap(ServerLevel lvl, ScoutTrip t) {
        ItemStack mapStack = MapItem.create(lvl, t.targetX, t.targetZ, (byte) 2, true, true);
        MapItem.renderBiomePreviewMap(lvl, mapStack);
        Holder<MapDecorationType> deco = MapDecorationTypes.TARGET_POINT;
        if (t.service == H4KestrelPolicy.ServiceType.TREASURE_MAP || t.target.contains("buried_treasure")) {
            deco = MapDecorationTypes.RED_X;
        } else if (t.target.contains("monument")) {
            deco = MapDecorationTypes.OCEAN_MONUMENT;
        } else if (t.target.contains("mansion")) {
            deco = MapDecorationTypes.WOODLAND_MANSION;
        }
        MapItemSavedData.addTargetDecoration(mapStack, new BlockPos(t.targetX, t.targetY, t.targetZ), "+", deco);
        return mapStack;
    }

    private BlockPos locateStructureSafe(ServerLevel lvl, String normTarget, BlockPos origin, boolean skipKnown) {
        try {
            if (normTarget.startsWith("biome:")) {
                Identifier biomeId = Identifier.parse(normTarget.substring(6));
                ResourceKey<Biome> key = ResourceKey.create(Registries.BIOME, biomeId);
                var pair = lvl.findClosestBiome3d(holder -> holder.is(key), origin, 6400, 32, 64);
                return pair != null ? pair.getFirst() : null;
            }
            Registry<Structure> reg = lvl.getServer().registryAccess().lookupOrThrow(Registries.STRUCTURE);
            List<Holder<Structure>> wanted = new ArrayList<>();
            for (String name : H4KestrelPolicy.structuresFor(normTarget)) {
                reg.get(ResourceKey.create(Registries.STRUCTURE, Identifier.parse(name))).ifPresent(wanted::add);
            }
            if (wanted.isEmpty()) return null;
            return lvl.findNearestMapStructure(HolderSet.direct(wanted), origin, 100, skipKnown);
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Kestrel locate failed for {}: {}", normTarget, ex.toString());
            return null;
        }
    }

    private boolean isBeyondLogoutDistance(MinecraftServer server, ServerPlayer bot) {
        double limSq = H4KestrelPolicy.LOGOUT_AWAY_DISTANCE * H4KestrelPolicy.LOGOUT_AWAY_DISTANCE;
        for (ServerPlayer sp : server.getPlayerList().getPlayers()) {
            if (sp == bot || manager.isFakeOrManagedPlayer(sp)) continue;
            if (sp.distanceToSqr(bot) <= limSq) return false;
        }
        return true;
    }

    private static Path dataPath(MinecraftServer server) {
        return server.getWorldPath(LevelResource.ROOT).resolve("data").resolve(DATA_FILE);
    }

    public synchronized void loadTrips(MinecraftServer server) {
        if (server == null) return;
        try {
            Path p = dataPath(server);
            if (!Files.exists(p)) return;
            CompoundTag root = NbtIo.readCompressed(p, NbtAccounter.unlimitedHeap());
            lastLocateMs = root.getLong("lastLocateMs").orElse(0L);
            affinity.clear();
            CompoundTag affTag = root.getCompound("affinity").orElse(new CompoundTag());
            for (String k : affTag.keySet()) {
                affinity.put(k, affTag.getInt(k).orElse(0));
            }
            trips.clear();
            ListTag list = root.getList("trips").orElse(new ListTag());
            for (int i = 0; i < list.size(); i++) {
                CompoundTag t = list.getCompound(i).orElse(null);
                if (t == null) continue;
                String id = t.getString("id").orElse("");
                if (id.isEmpty()) continue;
                ScoutTrip st = new ScoutTrip(
                        id,
                        t.getString("ownerName").orElse(""),
                        H4KestrelPolicy.parseService(t.getString("service").orElse("scout_hint")),
                        t.getString("target").orElse(""),
                        t.getString("dimId").orElse("minecraft:overworld")
                );
                st.originX = t.getInt("originX").orElse(0);
                st.originY = t.getInt("originY").orElse(64);
                st.originZ = t.getInt("originZ").orElse(0);
                st.targetX = t.getInt("targetX").orElse(0);
                st.targetY = t.getInt("targetY").orElse(64);
                st.targetZ = t.getInt("targetZ").orElse(0);
                st.found = t.getBoolean("found").orElse(false);
                st.paidEmeralds = t.getInt("paidEmeralds").orElse(0);
                st.departAtMs = t.getLong("departAtMs").orElse(0L);
                st.readyAtMs = t.getLong("readyAtMs").orElse(0L);
                try {
                    st.travelMode = H4KestrelPolicy.TravelMode.valueOf(t.getString("travelMode").orElse("FOOT_BOAT"));
                } catch (IllegalArgumentException ignored) { }
                st.delivered = t.getBoolean("delivered").orElse(false);
                st.mapFillCursor = t.getInt("mapFillCursor").orElse(0);
                st.wakeEmitted = t.getBoolean("wakeEmitted").orElse(false);
                st.returnWakeEmitted = t.getBoolean("returnWakeEmitted").orElse(false);
                st.closeReason = t.getString("closeReason").orElse("");
                st.refundTotal = t.getInt("refundTotal").orElse(0);
                st.refundOwed = t.getInt("refundOwed").orElse(0);
                st.mapReturned = t.getBoolean("mapReturned").orElse(false);
                st.mapOwed = t.getBoolean("mapOwed").orElse(false);
                st.guideTicks = t.getLong("guideTicks").orElse(0L);
                st.guideRemaining = t.getInt("guideRemaining").orElse(-1);
                st.deliveredAtMs = t.getLong("deliveredAtMs").orElse(0L);
                ItemEscrow mapWrap = new ItemEscrow();
                mapWrap.load(t.getList("pendingMap").orElse(new ListTag()), server.registryAccess());
                List<ItemStack> maps = mapWrap.drainAll();
                if (!maps.isEmpty()) st.pendingMap = maps.get(0);
                trips.put(id, st);
            }
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] Loaded {} persisted Kestrel trips.", trips.size());
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading Kestrel trips: {}", ex.toString());
            // Paid trips are in there: set the file aside instead of letting the next save overwrite it
            try {
                Path p = dataPath(server);
                Files.move(p, p.resolveSibling(DATA_FILE + ".corrupt-" + System.currentTimeMillis()));
            } catch (Exception moveEx) {
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Could not set aside the Kestrel trips file: {}", moveEx.toString());
            }
        }
    }

    public synchronized boolean saveTrips(MinecraftServer server) {
        if (server == null || !dirty) return true;
        try {
            Path target = dataPath(server);
            Files.createDirectories(target.getParent());
            Path tmp = target.resolveSibling(target.getFileName().toString() + ".tmp");
            CompoundTag root = new CompoundTag();
            root.putLong("lastLocateMs", lastLocateMs);
            CompoundTag affTag = new CompoundTag();
            for (Map.Entry<String, Integer> e : affinity.entrySet()) {
                affTag.putInt(e.getKey(), e.getValue());
            }
            root.put("affinity", affTag);
            ListTag list = new ListTag();
            for (ScoutTrip st : trips.values()) {
                CompoundTag t = new CompoundTag();
                t.putString("id", st.id);
                t.putString("ownerName", st.ownerName);
                t.putString("service", st.service.name());
                t.putString("target", st.target);
                t.putString("dimId", st.dimId);
                t.putInt("originX", st.originX);
                t.putInt("originY", st.originY);
                t.putInt("originZ", st.originZ);
                t.putInt("targetX", st.targetX);
                t.putInt("targetY", st.targetY);
                t.putInt("targetZ", st.targetZ);
                t.putBoolean("found", st.found);
                t.putInt("paidEmeralds", st.paidEmeralds);
                t.putLong("departAtMs", st.departAtMs);
                t.putLong("readyAtMs", st.readyAtMs);
                t.putString("travelMode", st.travelMode.name());
                t.putBoolean("delivered", st.delivered);
                t.putInt("mapFillCursor", st.mapFillCursor);
                t.putBoolean("wakeEmitted", st.wakeEmitted);
                t.putBoolean("returnWakeEmitted", st.returnWakeEmitted);
                t.putString("closeReason", st.closeReason);
                t.putInt("refundTotal", st.refundTotal);
                t.putInt("refundOwed", st.refundOwed);
                t.putBoolean("mapReturned", st.mapReturned);
                t.putBoolean("mapOwed", st.mapOwed);
                t.putLong("guideTicks", st.guideTicks);
                t.putInt("guideRemaining", st.guideRemaining);
                t.putLong("deliveredAtMs", st.deliveredAtMs);
                if (!st.pendingMap.isEmpty()) {
                    ItemEscrow mapWrap = new ItemEscrow();
                    mapWrap.add(st.pendingMap);
                    t.put("pendingMap", mapWrap.save(server.registryAccess()));
                }
                list.add(t);
            }
            root.put("trips", list);
            NbtIo.writeCompressed(root, tmp);
            try {
                Files.move(tmp, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            } catch (AtomicMoveNotSupportedException ignored) {
                Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING);
            }
            dirty = false;
            return true;
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed saving Kestrel trips: {}", ex.toString());
            return false;
        }
    }
}
