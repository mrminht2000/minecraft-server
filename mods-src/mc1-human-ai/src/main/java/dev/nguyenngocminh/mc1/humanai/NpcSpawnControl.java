package dev.nguyenngocminh.mc1.humanai;

import carpet.patches.EntityPlayerMPFake;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.core.UUIDUtil;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.players.NameAndId;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.level.storage.LevelResource;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;

/** Server-thread-only authority for director commands and scoped NPC removal. */
public final class NpcSpawnControl {
    public static NpcSpawnControl INSTANCE;
    public static final String OWNED = "mc1_owned";
    private final HumanAiManager manager;
    public final NpcSpawnPolicy policy = new NpcSpawnPolicy();
    private final Set<String> reserved = new HashSet<>();
    private final NpcSpawnRequests spawning = new NpcSpawnRequests();
    private String directorSpawnName;
    private Path namesFile;
    private boolean settled;

    public NpcSpawnControl(HumanAiManager manager) { this.manager = manager; INSTANCE = this; }

    public void load(MinecraftServer server) {
        Path root = server.getWorldPath(LevelResource.ROOT);
        policy.load(root.resolve("mc1-spawn-mode.txt"));
        namesFile = root.resolve("mc1-npc-names.txt");
        reserved.clear();
        spawning.clear();
        settled = false;
        try {
            String names;
            try (var input = NpcSpawnControl.class.getResourceAsStream("/mc1-npc-names.txt")) {
                if (input == null) throw new java.io.IOException("bundled NPC names missing");
                names = new String(input.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            }
            if (Files.exists(namesFile)) names += "," + Files.readString(namesFile);
            for (String n : names.strip().split(",")) {
                n = n.strip();
                if (!n.matches("[A-Za-z0-9_]{1,16}")) throw new java.io.IOException("invalid NPC name");
                reserved.add(n.toLowerCase(Locale.ROOT));
            }
        } catch (Exception ex) {
            policy.failClosed();
            HumanAiManager.LOGGER.error("NPC names unavailable: {}", ex.toString());
        }
    }

    public String names(String csv) {
        try {
            Set<String> next = new HashSet<>();
            for (String n : csv.split(",")) {
                if (!n.matches("[A-Za-z0-9_]{1,16}")) return "ERR NPC_NAMES";
                next.add(n.toLowerCase(Locale.ROOT));
            }
            next.addAll(reserved); // the director sends one name at a time: keep those before it
            Path tmp = namesFile.resolveSibling(namesFile.getFileName() + ".tmp");
            Files.writeString(tmp, String.join(",", next));
            Files.move(tmp, namesFile, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            reserved.addAll(next);
            return "NPC_NAMES_OK";
        } catch (Exception ex) { return "ERR NPC_NAMES " + ex.getMessage(); }
    }

    public void fakeSpawnFailed(String name) { spawning.failed(name); }

    public boolean beginFakeSpawn(MinecraftServer server, String name) {
        boolean fromDirector = name.equalsIgnoreCase(directorSpawnName);
        directorSpawnName = null;
        boolean ours = reserved.contains(name.toLowerCase(Locale.ROOT));
        if (!spawning.begin(name, ours, fromDirector, policy)) return false;
        // Somebody at Mojang may own this name, written another way ("odette"): the server would look that account up
        // and show its spelling. An offline entry in the name cache answers first, so our own spelling stays.
        if (ours) server.services().nameToIdCache().add(new NameAndId(UUIDUtil.createOfflinePlayerUUID(name), name));
        return true;
    }

    public boolean owns(ServerPlayer p) {
        return NpcSpawnPolicy.ownedFake(p instanceof EntityPlayerMPFake, p.entityTags().contains(OWNED),
                manager.isRegisteredProjectNpc(p));
    }

    public static boolean auxiliary(Entity e) {
        // Never inspect players through entity tags: a human must never be discarded.
        return NpcSpawnPolicy.ownedAuxiliary(e instanceof ServerPlayer, e.entityTags());
    }

    /** addFreshEntity is creation, not chunk deserialization. Never refresh an old stamp. */
    public boolean prepareAuxiliarySpawn(Entity e) {
        if (!auxiliary(e)) return true;
        if (policy.suppressed()) return false;
        if (NpcSpawnPolicy.auxiliaryStamped(e.entityTags())) {
            return policy.permitsAuxiliaryLoad(false, e.entityTags());
        }
        return e.addTag(policy.auxiliaryStamp());
    }

    /** Applies even while OFF: the removal watermark outlives chunks and restarts. */
    public void entityLoaded(Entity e) {
        if (manager.getSignatures().isLeftOver(e)) { // the server went down in the middle of a strong move
            e.discard();
            return;
        }
        if (!auxiliary(e)) return;
        if (e.entityTags().contains(DorinCaveManager.MARK_TAG) && !manager.getCaveManager().isMark(e.getUUID())) {
            e.discard(); // left over from before a restart, or from a chunk that was not loaded when its time was up
            return;
        }
        if (e.entityTags().contains(BoatRaceManager.TAG) && !manager.getRaces().isOwn(e.getUUID())) {
            e.discard();
            return;
        }
        if (!policy.permitsAuxiliaryLoad(false, e.entityTags())) {
            e.discard();
        } else if (!NpcSpawnPolicy.auxiliaryStamped(e.entityTags()) && !e.addTag(policy.auxiliaryStamp())) {
            e.discard();
        }
    }

    public void joined(ServerPlayer p) {
        if (!(p instanceof EntityPlayerMPFake fake)) return;
        NpcSpawnRequests.Request request = spawning.complete(p.getScoreboardName());
        if (request != null) {
            // Native requests capture time, not ownership by name. Persisted tags/
            // registrations still establish ownership before any removal.
            boolean owned = request.owned(owns(p));
            if (owned) p.addTag(OWNED);
            if (owned && request.stale(policy)) fake.kill(Component.literal("NPC spawn cancelled"));
        } else if (policy.suppressed() && owns(p)) {
            fake.kill(Component.literal("NPC spawning disabled"));
        }
    }

    public String change(MinecraftServer server, String mode) {
        if (mode.equals("status")) return policy.status();
        try {
            if (!Set.of("on", "off", "toggle").contains(mode)) return "ERR use on|off|status";
            policy.set(mode.equals("toggle") ? !policy.suppressed() : mode.equals("on"));
            if (policy.suppressed()) {
                settled = false;
                settle(server);
            }
            return policy.status();
        } catch (Exception ex) { return "ERR SPAWNMODE " + ex.getMessage() + " | " + policy.status(); }
    }

    public String acknowledge(MinecraftServer server, long epoch) {
        try {
            settle(server);
            if (!settled) return "ERR NPC_SETTLEMENT";
            policy.acknowledge(epoch);
            return policy.status();
        } catch (Exception ex) { return "ERR NPC_SETTLEMENT " + ex.getMessage(); }
    }

    private void settle(MinecraftServer server) {
        if (!policy.healthy() || !policy.suppressed()) return;
        for (ServerPlayer p : server.getPlayerList().getPlayers()) if (owns(p)) p.addTag(OWNED);
        try { manager.cancelNpcWork(server); }
        finally { sweep(server); }
        // Existing SaveGuard hooks flush changed world chunks before the worker/builder ledgers.
        server.saveEverything(false, true, true);
        settled = manager.npcSettlementSaved(server);
    }

    public void sweep(MinecraftServer server) {
        for (ServerPlayer p : java.util.List.copyOf(server.getPlayerList().getPlayers())) {
            if (!owns(p)) continue;
            String name = p.getScoreboardName();
            manager.detach(server, name);
            manager.unbindMerchant(name);
            manager.unbindGodHover(name);
            ((EntityPlayerMPFake) p).kill(Component.literal("NPC spawning disabled"));
        }
        for (var level : server.getAllLevels()) {
            for (Entity e : level.getAllEntities()) if (auxiliary(e)) e.discard();
        }
    }

    public void tick(MinecraftServer server) {
        if (!policy.suppressed()) return;
        if (!settled && policy.healthy()) {
            try { settle(server); } catch (Exception ex) {
                HumanAiManager.LOGGER.error("NPC settlement pending: {}", ex.toString());
            }
        }
        sweep(server);
        manager.getWorkerManager().returnSuppressedHoldings(server);
        manager.getKestrelManager().returnSuppressedHoldings(server);
    }

    public int execute(CommandSourceStack source, long epoch, String command) {
        if (!policy.permits(epoch)) {
            source.sendFailure(Component.literal("ERR NPC_SUPPRESSED_OR_STALE"));
            return 0;
        }
        String spawnName = null;
        String[] parts = command.split(" ");
        if (parts.length >= 3 && parts[0].equals("player")) {
            ServerPlayer current = manager.findOnlinePlayer(source.getServer(), parts[1]);
            if (current != null && !owns(current)) {
                source.sendFailure(Component.literal("ERR NPC_NAME_OCCUPIED"));
                return 0;
            }
            if (parts[2].equals("spawn")) {
                if (!reserved.contains(parts[1].toLowerCase(Locale.ROOT))) {
                    source.sendFailure(Component.literal("ERR NPC_UNKNOWN_NAME"));
                    return 0;
                }
                if (spawning.contains(parts[1])) {
                    source.sendFailure(Component.literal("ERR NPC_SPAWN_PENDING"));
                    return 0;
                }
                spawnName = parts[1];
            }
        }
        // Same server-thread turn as the policy check, but a command given inside a command is queued and runs only
        // after this method has returned: the name waits for `beginFakeSpawn`, and the next command replaces it.
        directorSpawnName = spawnName;
        source.getServer().getCommands().performPrefixedCommand(source, command);
        return 1;
    }
}
