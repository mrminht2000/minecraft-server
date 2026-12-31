package dev.nguyenngocminh.mc1.humanai;

import com.mojang.authlib.GameProfile;
import net.fabricmc.fabric.api.entity.FakePlayer;
import net.fabricmc.fabric.api.event.player.PlayerBlockBreakEvents;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.core.BlockPos;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.players.NameAndId;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.Level;

import java.lang.reflect.Method;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/**
 * Asked before an NPC changes a block or opens a container or a door: may the player it works for do that there himself?
 * Spawn protection, the world border and claim mods count. A null name means that nobody ordered it, as in a fight.
 * MC1_NPC_CLAIM_GUARD=false turns it off. Only for the server thread.
 */
public final class EditGuard {

    private static final boolean ENABLED = !"false".equalsIgnoreCase(System.getenv("MC1_NPC_CLAIM_GUARD"));
    private static final NameAndId NOBODY = new NameAndId(FakePlayer.DEFAULT_UUID, "[NPC]");
    private static final int MAX_ASKERS = 64;

    private static final EditGuardPolicy.Memory MEMORY = new EditGuardPolicy.Memory();
    private static final Map<String, Optional<NameAndId>> OFFLINE = new HashMap<>();
    private static final Map<List<Object>, Asker> ASKERS = new HashMap<>();
    private static ClaimMods claimMods;
    private static long lastErrorMs;

    private EditGuard() {
    }

    public static boolean mayEdit(ServerLevel level, BlockPos pos, String onBehalfOf) {
        return !ENABLED || ask(level, pos, onBehalfOf,
                level.getBlockState(pos).canBeReplaced() ? EditGuardPolicy.Act.PLACE : EditGuardPolicy.Act.BREAK);
    }

    /** For containers, both halves of a double chest, and for doors. */
    public static boolean mayUse(ServerLevel level, BlockPos pos, String onBehalfOf) {
        if (!ENABLED) return true;
        for (BlockPos half : WorkerContractManager.chestHalves(level, pos)) {
            if (!ask(level, half, onBehalfOf, EditGuardPolicy.Act.USE)) return false;
        }
        return true;
    }

    private static boolean ask(ServerLevel level, BlockPos pos, String onBehalfOf, EditGuardPolicy.Act act) {
        String who = onBehalfOf == null ? "" : onBehalfOf.toLowerCase(Locale.ROOT);
        MinecraftServer server = level.getServer();
        BlockPos at = pos.immutable();
        return MEMORY.ask(new EditGuardPolicy.Question(level.dimension(), at.asLong(), who, act), server.getTickCount(), () -> {
            NameAndId known = who.isEmpty() ? null : person(server, onBehalfOf);
            NameAndId id = known == null ? NOBODY : known; // a name nobody knows has the rights of a stranger
            return EditGuardPolicy.allows(known != null, act,
                    () -> level.mayInteract(asker(level, id), at),
                    () -> claimMods() == null || claimMods.allow(level, at, id, act),
                    () -> claimMods() != null && claimMods.claimed(level, at),
                    () -> PlayerBlockBreakEvents.BEFORE.invoker().beforeBlockBreak(
                            level, asker(level, id), at, level.getBlockState(at), level.getBlockEntity(at)),
                    EditGuard::failed);
        });
    }

    private static void failed(Throwable ex) {
        long now = System.currentTimeMillis();
        if (now - lastErrorMs < 60_000L) return;
        lastErrorMs = now;
        HumanAiManager.LOGGER.error("[MC1-HUMAN-AI] CLAIM_CHECK_FAILED, so NPCs leave that block alone. MC1_NPC_CLAIM_GUARD=false turns the checks off", ex);
    }

    /** Workers go on while their employer is away, so the name has to do. Null when the server does not know it. */
    private static NameAndId person(MinecraftServer server, String name) {
        ServerPlayer online = server.getPlayerList().getPlayerByName(name);
        if (online != null) return new NameAndId(online.getUUID(), online.getScoreboardName());
        return OFFLINE.computeIfAbsent(name.toLowerCase(Locale.ROOT), k -> server.services().nameToIdCache().get(name)).orElse(null);
    }

    /**
     * Stands in for the player, there or not, when a question wants one. Never the player himself: other mods would act on
     * what he holds or tell him off. Empty-handed and creative, so that no vein miner takes the question for a real blow.
     */
    private static final class Asker extends FakePlayer {
        Asker(ServerLevel level, GameProfile profile) {
            super(level, profile);
        }

        @Override
        public GameType gameMode() {
            return GameType.CREATIVE;
        }
    }

    private static Asker asker(ServerLevel level, NameAndId id) {
        if (ASKERS.size() >= MAX_ASKERS) ASKERS.clear();
        return ASKERS.computeIfAbsent(List.of(level, id.id()), k -> new Asker(level, new GameProfile(id.id(), id.name())));
    }

    /** Null without the Common Protection API, which many claim mods answer to. Other mods bring it along inside their jar. */
    private static ClaimMods claimMods() {
        if (claimMods == null && FabricLoader.getInstance().isModLoaded("common-protection-api")) claimMods = new ClaimMods();
        return claimMods;
    }

    /** eu.pb4:common-protection-api by reflection: this mod neither needs nor ships it. */
    private static final class ClaimMods {
        private final Method claimed;
        private final Map<EditGuardPolicy.Act, Method> may = new HashMap<>();

        ClaimMods() {
            try {
                Class<?> api = Class.forName("eu.pb4.common.protection.api.CommonProtection");
                claimed = api.getMethod("isProtected", Level.class, BlockPos.class);
                may.put(EditGuardPolicy.Act.BREAK, find(api, "canBreakBlock"));
                may.put(EditGuardPolicy.Act.PLACE, find(api, "canPlaceBlock"));
                may.put(EditGuardPolicy.Act.USE, find(api, "canInteractBlock"));
            } catch (ReflectiveOperationException ex) {
                throw new IllegalStateException(ex);
            }
        }

        /** Who asks was a GameProfile in older versions and is a NameAndId in newer ones. */
        private static Method find(Class<?> api, String name) throws NoSuchMethodException {
            try {
                return api.getMethod(name, Level.class, BlockPos.class, NameAndId.class, Player.class);
            } catch (NoSuchMethodException older) {
                return api.getMethod(name, Level.class, BlockPos.class, GameProfile.class, Player.class);
            }
        }

        boolean claimed(ServerLevel level, BlockPos pos) {
            return call(claimed, level, pos);
        }

        boolean allow(ServerLevel level, BlockPos pos, NameAndId id, EditGuardPolicy.Act act) {
            Method ask = may.get(act);
            UUID who = id.id();
            return call(ask, level, pos, ask.getParameterTypes()[2] == NameAndId.class ? id : new GameProfile(who, id.name()),
                    level.getServer().getPlayerList().getPlayer(who));
        }

        private static boolean call(Method method, Object... args) {
            try {
                return (boolean) method.invoke(null, args);
            } catch (ReflectiveOperationException ex) {
                throw new IllegalStateException(ex);
            }
        }
    }
}
