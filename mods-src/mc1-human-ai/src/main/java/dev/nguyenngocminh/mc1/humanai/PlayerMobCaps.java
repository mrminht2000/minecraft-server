package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.MobCategory;
import net.minecraft.world.level.ChunkPos;

/**
 * Keeps a mob farm working while other players are online elsewhere. The game shares one cap over all loaded chunks and
 * counts mobs for a player by horizontal distance only, so mobs in the caves around one player use up the room of
 * another player's farm. See {@link PlayerMobCapPolicy}.
 *
 * <p>Levels tick one after the other on the server thread: the counts always belong to the level being ticked.
 */
public final class PlayerMobCaps {
    private static final boolean ENABLED = PlayerMobCapPolicy.parseEnabled(System.getenv("MC1_PLAYER_MOB_CAPS"));

    private static List<ServerPlayer> players = List.of();
    private static int[] counts = new int[0];

    private PlayerMobCaps() {
    }

    /** Called once per level and tick, before the game decides what may spawn. */
    public static void recount(ServerLevel level) {
        players = List.of();
        if (!ENABLED) return;
        List<ServerPlayer> real = new ArrayList<>();
        for (ServerPlayer p : level.players()) {
            if (!NpcSpawnNeutrality.isNpc(p) && !p.isSpectator()) real.add(p);
        }
        if (!PlayerMobCapPolicy.applies(real.size())) return;
        players = real;
        counts = new int[real.size()];
        for (Entity e : level.getAllEntities()) {
            if (e instanceof Mob mob) add(mob);
        }
    }

    public static boolean handles(MobCategory category) {
        return category == MobCategory.MONSTER && !players.isEmpty();
    }

    /** Same exceptions as the game: mobs that never despawn do not count. */
    public static void add(Mob mob) {
        if (!handles(mob.getType().getCategory()) || mob.isPersistenceRequired() || mob.requiresCustomPersistence()) {
            return;
        }
        double[] distanceSqr = new double[players.size()];
        for (int i = 0; i < distanceSqr.length; i++) {
            distanceSqr[i] = players.get(i).distanceToSqr(mob.getX(), mob.getY(), mob.getZ());
        }
        PlayerMobCapPolicy.addMob(distanceSqr, MobCategory.MONSTER.getDespawnDistance(), counts);
    }

    /** Quick check for a whole chunk: is there a player above, below or beside it with room left? */
    public static boolean chunkHasRoom(ChunkPos pos) {
        double[] distanceSqr = new double[players.size()];
        for (int i = 0; i < distanceSqr.length; i++) {
            double dx = players.get(i).getX() - pos.getMiddleBlockX();
            double dz = players.get(i).getZ() - pos.getMiddleBlockZ();
            distanceSqr[i] = dx * dx + dz * dz;
        }
        return hasRoom(distanceSqr);
    }

    public static boolean positionHasRoom(double x, double y, double z) {
        double[] distanceSqr = new double[players.size()];
        for (int i = 0; i < distanceSqr.length; i++) {
            distanceSqr[i] = players.get(i).distanceToSqr(x, y, z);
        }
        return hasRoom(distanceSqr);
    }

    private static boolean hasRoom(double[] distanceSqr) {
        return PlayerMobCapPolicy.hasRoom(distanceSqr, MobCategory.MONSTER.getDespawnDistance(), counts,
                MobCategory.MONSTER.getMaxInstancesPerChunk());
    }
}
