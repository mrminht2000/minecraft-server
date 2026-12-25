package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderSet;
import net.minecraft.core.Registry;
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
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.animal.equine.Horse;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.MapItem;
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

    public String forceCompleteTrip(MinecraftServer server, String tripId) {
        ScoutTrip t = trips.get(tripId);
        if (t == null) return "ERR not_found";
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

        for (ScoutTrip t : trips.values()) {
            if (t.delivered) continue;
            if (t.service == H4KestrelPolicy.ServiceType.GUIDE) {
                if (serverTick - lastGuideTick >= 2L) {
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

        if (!t.found) {
            int refund = H4KestrelPolicy.refundIfNotFound(t.paidEmeralds);
            if (refund > 0) {
                owner.getInventory().add(new ItemStack(Items.EMERALD, refund));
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
            owner.getInventory().add(mapStack);
            owner.sendSystemMessage(Component.literal(
                    "Kestrel: here is your marked map to " + shortLabel(t.target) + "."
            ));
            t.delivered = true;
            dirty = true;
            affinity.merge(t.ownerLower, 8, Integer::sum);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_MAP_GIVEN {} {} {}", t.id, t.ownerName, t.target);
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
        // 256×256 region = 16×16 chunks
        int cxOff = t.mapFillCursor % 16;
        int czOff = t.mapFillCursor / 16;
        int baseX = t.originX - 128 + cxOff * 16;
        int baseZ = t.originZ - 128 + czOff * 16;
        if (lvl.isLoaded(new BlockPos(baseX + 8, 64, baseZ + 8))) {
            for (int lx = 0; lx < 16; lx += 2) {
                for (int lz = 0; lz < 16; lz += 2) {
                    int wx = baseX + lx;
                    int wz = baseZ + lz;
                    int wy = lvl.getHeight(Heightmap.Types.WORLD_SURFACE, wx, wz) - 1;
                    MapColor mc = lvl.getBlockState(new BlockPos(wx, wy, wz)).getMapColor(lvl, new BlockPos(wx, wy, wz));
                    int px = (cxOff * 16 + lx) / 2;
                    int pz = (czOff * 16 + lz) / 2;
                    if (px >= 0 && px < 128 && pz >= 0 && pz < 128 && mc != null) {
                        data.setColor(px, pz, mc.getPackedId(MapColor.Brightness.NORMAL));
                    }
                }
            }
            data.setDirty();
        }
        t.mapFillCursor++;
        dirty = true;
        if (t.mapFillCursor >= 256) {
            ServerPlayer owner = manager.findOnlinePlayer(server, t.ownerName);
            if (owner != null) {
                owner.getInventory().add(t.pendingMap.copy());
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
            return; // Wait patiently when player lags > 24m (SPEC H4)
        }
        Vec3 dest = new Vec3(t.targetX + 0.5, t.targetY, t.targetZ + 0.5);
        if (bot.position().distanceTo(dest) <= 6.0) {
            t.delivered = true;
            dirty = true;
            owner.sendSystemMessage(Component.literal("Kestrel: we have arrived at " + shortLabel(t.target) + "."));
            guideSessions.remove(t.id);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] KESTREL_GUIDE_ARRIVED {} {}", t.id, t.ownerName);
            return;
        }
        NpcNavigator.NavSession ns = guideSessions.computeIfAbsent(t.id, k -> new NpcNavigator.NavSession());
        manager.getNavigator().stepToward(bot, ns, dest, 4.0, true, false, t.ownerLower, manager, serverTick);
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
