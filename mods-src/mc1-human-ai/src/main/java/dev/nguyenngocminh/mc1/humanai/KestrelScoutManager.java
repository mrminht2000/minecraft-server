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
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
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
 * - Not-found refund = paidEmeralds - 1.
 */
public final class KestrelScoutManager {

    private static final String DATA_FILE = "mc1_kestrel_trips.dat";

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
        public long lastFullNoticeMs;
        public long lastMapTick;
        public ItemStack pendingMap = ItemStack.EMPTY;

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
    private volatile long lastGuideTick = -100L;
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
        if (!flagEnabled) return "ERR flag_off";
        String dimId = "minecraft:overworld";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, dimId);
        if (lvl == null) return "ERR bad_dim";
        ServerPlayer sp = manager.findOnlinePlayer(server, playerName);
        int ox = sp != null ? sp.blockPosition().getX() : 0;
        int oy = sp != null ? sp.blockPosition().getY() : 64;
        int oz = sp != null ? sp.blockPosition().getZ() : 0;
        long nowMs = System.currentTimeMillis();
        int dist = (int) Math.round(Math.hypot(tx - ox, tz - oz));
        int charge = Math.max(0, paidEmeralds > 0 ? paidEmeralds : H4KestrelPolicy.serviceCost(H4KestrelPolicy.ServiceType.GUIDE, dist));
        H4KestrelPolicy.TravelMode mode = H4KestrelPolicy.selectTravelMode(getAffinity(playerName), false);
        String tid = "kt-" + tripSeq.getAndIncrement() + "-" + (nowMs % 100000);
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
                "KESTREL_DISPATCH id=%s service=%s target=%s dim=%s found=%s dist=%d mode=%s durSec=%d readyAt=%d cost=%d",
                tid, trip.service.name(), trip.target, dimId, true, dist, mode.name(), 0, trip.readyAtMs, charge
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
        int ox = sp != null ? sp.blockPosition().getX() : 0;
        int oy = sp != null ? sp.blockPosition().getY() : 64;
        int oz = sp != null ? sp.blockPosition().getZ() : 0;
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
            LocateCacheKey ck = new LocateCacheKey(dimId, target, ox >> 8, oz >> 8);
            LocateCacheVal cv = locateCache.get(ck);
            if (cv != null && (nowMs - cv.cachedAtMs()) < 3_600_000L) {
                found = cv.found();
                tx = cv.x();
                ty = cv.y();
                tz = cv.z();
            } else {
                if (!H4KestrelPolicy.canRunLocate(lastLocateMs, nowMs)) {
                    long remSec = Math.max(1L, (H4KestrelPolicy.GLOBAL_LOCATE_COOLDOWN_MS - (nowMs - lastLocateMs)) / 1000L);
                    return "ERR locate_cooldown sec=" + remSec;
                }
                lastLocateMs = nowMs;
                BlockPos hit = locateStructureSafe(lvl, target, new BlockPos(ox, oy, oz));
                if (hit != null) {
                    found = true;
                    tx = hit.getX();
                    ty = Math.max(lvl.getMinY() + 2, hit.getY());
                    tz = hit.getZ();
                }
                locateCache.put(ck, new LocateCacheVal(found, tx, ty, tz, nowMs));
            }
        }

        int dist = (int) Math.round(Math.hypot(tx - ox, tz - oz));
        int expectedCost = H4KestrelPolicy.serviceCost(service, dist);
        int charge = Math.max(0, paidEmeralds > 0 ? paidEmeralds : expectedCost);
        H4KestrelPolicy.TravelMode mode = H4KestrelPolicy.selectTravelMode(aff, hasElytraAdv);
        int durSec = (service == H4KestrelPolicy.ServiceType.GUIDE || service == H4KestrelPolicy.ServiceType.MAP_FILL)
                ? 0
                : H4KestrelPolicy.tripDurationSeconds(dist, mode);
        String tid = "kt-" + tripSeq.getAndIncrement() + "-" + (nowMs % 100000);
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
                "KESTREL_DISPATCH id=%s service=%s target=%s dim=%s found=%s dist=%d mode=%s durSec=%d readyAt=%d cost=%d",
                tid, service.name(), target, dimId, found, dist, mode.name(), durSec, trip.readyAtMs, charge
        );
    }

    public String cancelTrip(MinecraftServer server, String tripId) {
        ScoutTrip t = trips.get(tripId);
        if (t == null) return "ERR not_found";
        t.delivered = true;
        dirty = true;
        NpcNavigator.NavSession ns = guideSessions.remove(t.id);
        if (ns != null && server != null && manager != null) {
            ServerPlayer bot = manager.findOnlinePlayer(server, "Kestrel");
            if (bot != null) {
                manager.getNavigator().dismountAndRemoveTempMount(bot, ns);
            }
        }
        return "KESTREL_CANCELLED id=" + tripId;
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
                "KESTREL id=%s owner=%s service=%s target=%s dim=%s found=%s mode=%s readyAt=%d delivered=%s cursor=%d tx=%d tz=%d",
                t.id, t.ownerName, t.service.name(), t.target, t.dimId, t.found, t.travelMode.name(),
                t.readyAtMs, t.delivered, t.mapFillCursor, t.targetX, t.targetZ
        );
    }

    public String listTrips() {
        return "KESTREL_COUNT=" + trips.size() + " flag=" + flagEnabled;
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
        if (server == null || manager == null || !flagEnabled) return;
        long nowMs = System.currentTimeMillis();
        double avgMspt = server.getAverageTickTimeNanos() / 1_000_000.0;

        // Enforce at most ONE active physical GUIDE escort at a time (FIFO queue by departAtMs)
        ScoutTrip activeGuide = null;
        for (ScoutTrip t : trips.values()) {
            if (t.delivered || t.service != H4KestrelPolicy.ServiceType.GUIDE) continue;
            if (activeGuide == null || t.departAtMs < activeGuide.departAtMs
                    || (t.departAtMs == activeGuide.departAtMs && t.id.compareTo(activeGuide.id) < 0)) {
                activeGuide = t;
            }
        }

        for (ScoutTrip t : trips.values()) {
            if (t.delivered) continue;
            if (t.service == H4KestrelPolicy.ServiceType.GUIDE) {
                if (t == activeGuide) {
                    tickGuideTrip(server, t, serverTick);
                }
                continue;
            }
            if (t.service == H4KestrelPolicy.ServiceType.MAP_FILL && t.mapFillCursor < 256) {
                if (H4KestrelPolicy.canFillMapChunk(avgMspt) && (serverTick - t.lastMapTick) >= 10L) {
                    t.lastMapTick = serverTick;
                    tickMapFillChunk(server, t);
                }
                continue;
            }
            if (nowMs >= t.readyAtMs) {
                deliverTripIfReady(server, t, nowMs);
            } else if (!t.wakeEmitted) {
                ServerPlayer bot = manager.findOnlinePlayer(server, "Kestrel");
                if (bot != null && isBeyondLogoutDistance(server, bot)) {
                    t.wakeEmitted = true;
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT kestrel {} kestrel", t.ownerName);
                }
            }
        }
        if (serverTick - lastGuideTick >= 2L) {
            lastGuideTick = serverTick;
        }
    }

    private void deliverTripIfReady(MinecraftServer server, ScoutTrip t, long nowMs) {
        if (t.delivered || nowMs < t.readyAtMs) return;
        ServerPlayer owner = manager.findOnlinePlayer(server, t.ownerName);
        if (owner == null || owner.isRemoved()) return;

        if (t.wakeEmitted && !t.returnWakeEmitted && manager.findOnlinePlayer(server, "Kestrel") == null) {
            t.returnWakeEmitted = true;
            dirty = true;
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE kestrel {} kestrel", t.ownerName);
        }

        if (!t.found) {
            int refund = H4KestrelPolicy.refundIfNotFound(t.paidEmeralds);
            if (refund > 0) {
                boolean added = owner.getInventory().add(new ItemStack(Items.EMERALD, refund));
                if (!added) {
                    notifyInventoryFull(owner, t, nowMs);
                    return;
                }
            }
            owner.sendSystemMessage(Component.literal(
                    "Kestrel: could not locate " + shortLabel(t.target) + " — refunded " + refund + " Emeralds (1E fee kept)."
            ));
            t.delivered = true;
            dirty = true;
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_TRIP_DONE {} {} not_found refund={}", t.id, t.ownerName, refund);
            return;
        }

        if (t.service == H4KestrelPolicy.ServiceType.SCOUT_HINT) {
            double dx = t.targetX - t.originX;
            double dz = t.targetZ - t.originZ;
            int realDist = (int) Math.round(Math.hypot(dx, dz));
            int fuzzy = H4KestrelPolicy.fuzzyRoundedDistance(t.ownerName, t.target, realDist);
            String dir = H4KestrelPolicy.compassDirection(dx, dz);
            owner.sendSystemMessage(Component.literal(
                    "Kestrel: " + shortLabel(t.target) + " lies roughly " + fuzzy + " blocks " + dir + "."
            ));
            t.delivered = true;
            dirty = true;
            affinity.merge(t.ownerLower, 5, Integer::sum);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_HINT {} {} {} {}", t.id, t.ownerName, dir, fuzzy);
            return;
        }

        if (t.service == H4KestrelPolicy.ServiceType.EXPLORER_MAP || t.service == H4KestrelPolicy.ServiceType.TREASURE_MAP) {
            ServerLevel targetLvl = WorkerContractManager.resolveLevelPublic(server, t.dimId);
            if (targetLvl == null) return;
            ItemStack mapStack = createMarkedMap(targetLvl, t);
            boolean added = owner.getInventory().add(mapStack);
            if (!added) {
                notifyInventoryFull(owner, t, nowMs);
                return;
            }
            owner.sendSystemMessage(Component.literal(
                    "Kestrel: here is your marked map to " + shortLabel(t.target) + "."
            ));
            t.delivered = true;
            dirty = true;
            affinity.merge(t.ownerLower, 8, Integer::sum);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_MAP_GIVEN {} {} {}", t.id, t.ownerName, t.target);
        }
    }

    private void notifyInventoryFull(ServerPlayer owner, ScoutTrip t, long nowMs) {
        if (nowMs - t.lastFullNoticeMs >= 30_000L) {
            t.lastFullNoticeMs = nowMs;
            owner.sendSystemMessage(Component.literal(
                    "Kestrel: your inventory is full — free a slot to receive your delivery."
            ));
        }
    }

    private void tickMapFillChunk(MinecraftServer server, ScoutTrip t) {
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, t.dimId);
        if (lvl == null) return;
        if (t.pendingMap.isEmpty()) {
            t.pendingMap = MapItem.create(lvl, t.originX, t.originZ, (byte) 1, true, true);
        }
        MapItemSavedData data = MapItem.getSavedData(t.pendingMap, lvl);
        if (data == null) return;
        if (t.mapFillCursor < 256) {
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
        if (t.mapFillCursor >= 256) {
            ServerPlayer owner = manager.findOnlinePlayer(server, t.ownerName);
            if (owner != null) {
                boolean added = owner.getInventory().add(t.pendingMap.copy());
                if (!added) {
                    notifyInventoryFull(owner, t, System.currentTimeMillis());
                    return;
                }
                owner.sendSystemMessage(Component.literal("Kestrel: your 256×256 survey map is complete!"));
                t.delivered = true;
                dirty = true;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_MAP_GIVEN {} {} map_fill", t.id, t.ownerName);
            }
        }
    }

    private void tickGuideTrip(MinecraftServer server, ScoutTrip t, long serverTick) {
        ServerPlayer owner = manager.findOnlinePlayer(server, t.ownerName);
        ServerPlayer bot = manager.findOnlinePlayer(server, "Kestrel");
        if (owner == null || bot == null) return;
        double ownerDist = bot.position().distanceTo(owner.position());
        if (H4KestrelPolicy.shouldGuideWait(ownerDist)) {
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
            return; // Wait patiently when player lags > 24m (SPEC H4)
        }
        double rem = Math.hypot((t.targetX + 0.5) - bot.getX(), (t.targetZ + 0.5) - bot.getZ());
        if (rem <= 6.0) {
            NpcNavigator.NavSession doneNs = guideSessions.remove(t.id);
            if (doneNs != null) {
                manager.getNavigator().dismountAndRemoveTempMount(bot, doneNs);
            }
            t.delivered = true;
            dirty = true;
            owner.sendSystemMessage(Component.literal("Kestrel: we have arrived at " + shortLabel(t.target) + "."));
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
        if (H4KestrelPolicy.shouldGuideProgressBlink(ns.noProgressTicks)) {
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

    private BlockPos locateStructureSafe(ServerLevel lvl, String normTarget, BlockPos origin) {
        try {
            if (normTarget.startsWith("biome:")) {
                Identifier biomeId = Identifier.parse(normTarget.substring(6));
                ResourceKey<Biome> key = ResourceKey.create(Registries.BIOME, biomeId);
                var pair = lvl.findClosestBiome3d(holder -> holder.is(key), origin, 6400, 32, 64);
                return pair != null ? pair.getFirst() : null;
            }
            Registry<Structure> reg = lvl.getServer().registryAccess().lookupOrThrow(Registries.STRUCTURE);
            Identifier id = Identifier.parse(normTarget);
            Optional<Holder.Reference<Structure>> ref = reg.get(ResourceKey.create(Registries.STRUCTURE, id));
            if (ref.isEmpty()) return null;
            return lvl.findNearestMapStructure(HolderSet.direct(ref.get()), origin, 100, false);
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

    private static String shortLabel(String target) {
        int colon = target.indexOf(':');
        String s = colon >= 0 ? target.substring(colon + 1) : target;
        return s.replace('_', ' ');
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
                trips.put(id, st);
            }
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] Loaded {} persisted Kestrel trips.", trips.size());
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading Kestrel trips: {}", ex.toString());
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
