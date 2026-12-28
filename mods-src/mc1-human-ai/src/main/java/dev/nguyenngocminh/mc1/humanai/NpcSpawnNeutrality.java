package dev.nguyenngocminh.mc1.humanai;

import carpet.patches.EntityPlayerMPFake;
import java.util.Arrays;
import java.util.List;
import java.util.Set;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.stats.Stats;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.ExperienceOrb;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.Level;

/**
 * NPC bots are players to the game. For mob spawning and despawning they must count for nothing: no mobs spawn because
 * an NPC is around, and an NPC next to a mob farm neither blocks it nor keeps its mobs from despawning.
 */
public final class NpcSpawnNeutrality {
    /** Test servers only: comma separated bot names that count as real players, e.g. to measure a mob farm. */
    private static final Set<String> TEST_PLAYERS = Set.copyOf(Arrays.asList(
            System.getProperty("mc1.test.realPlayers", "").split(",")));

    private NpcSpawnNeutrality() {
    }

    public static boolean isNpc(Player player) {
        return player instanceof EntityPlayerMPFake && !TEST_PLAYERS.contains(player.getScoreboardName());
    }

    /** The people of a dimension: patrols, traders and sieges choose among them, never among NPCs. */
    public static List<ServerPlayer> realPlayers(ServerLevel level) {
        return level.players().stream().filter(p -> !isNpc(p)).toList();
    }

    /** NPCs take neither experience nor items: only Dorin may, that is how he gets torches. What others took would be lost. */
    public static boolean leavesOnGround(Player player, Entity entity) {
        return isNpc(player) && (entity instanceof ExperienceOrb || (entity instanceof ItemEntity
                && !java.util.Set.of("dorin", "brokk").contains(WorkerContractManager.workerIdOf(player.getScoreboardName()))));
    }

    /** Closest player who is neither an NPC nor a spectator, or null when there is none in this dimension. */
    public static Player nearestRealPlayer(Level level, double x, double y, double z) {
        Player best = null;
        double bestSqr = Double.MAX_VALUE;
        for (Player p : level.players()) {
            if (isNpc(p) || p.isSpectator()) continue;
            double sqr = p.distanceToSqr(x, y, z);
            if (sqr < bestSqr) {
                bestSqr = sqr;
                best = p;
            }
        }
        return best;
    }

    /** Squared distance to that player; {@code Double.MAX_VALUE} when there is none. */
    public static double nearestRealDistanceSqr(Level level, double x, double y, double z) {
        Player nearest = nearestRealPlayer(level, x, y, z);
        return nearest == null ? Double.MAX_VALUE : nearest.distanceToSqr(x, y, z);
    }

    /** Phantoms look for players who have not slept; an NPC never does. */
    public static void keepRested(Iterable<ServerPlayer> players) {
        for (ServerPlayer p : players) {
            if (isNpc(p)) {
                p.getStats().setValue(p, Stats.CUSTOM.get(Stats.TIME_SINCE_REST), 0);
            }
        }
    }
}
