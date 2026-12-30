package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.DustParticleOptions;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * A glowing box around chests, seen by one player only: around those just set or listed, and, while a worker waits to be
 * shown a chest, around the one the player looks at. Work areas get coloured edges.
 */
public final class ChestGlow {

    private static final int EVERY_TICKS = 20;
    private static final int SHOWN_TICKS = 200;
    private static final int AREA_TICKS = 400;
    private static final int AIM_TICKS = 1200;
    private static final int MAX_AREA_POINTS = 1500;
    private static final Map<String, DustParticleOptions> COLORS = Map.of(
            "field", new DustParticleOptions(0x55FF55, 1.5f), "pen", new DustParticleOptions(0xFFAA00, 1.5f),
            "area", new DustParticleOptions(0x55FFFF, 1.5f), "tunnel", new DustParticleOptions(0xFFFFFF, 1.5f));
    private static final int MAX_CHESTS = 32;

    private static final class Shown {
        String dimId = "";
        List<double[]> points = List.of();
        List<WorkerContractManager.WorkArea> areas = List.of();
        int ticks;
        int aimTicks;
        BlockPos aimedAt;
    }

    private final Map<UUID, Shown> players = new ConcurrentHashMap<>();
    private int tick;

    /** Shows these chests for ten seconds. The question which one to take is answered by that. */
    public void show(ServerPlayer player, Collection<BlockPos> chests) {
        show(player, chests, List.of());
    }

    /** The same with the edges of these work areas, for twenty seconds. */
    void show(ServerPlayer player, Collection<BlockPos> chests, List<WorkerContractManager.WorkArea> areas) {
        ServerLevel level = player.level();
        List<double[]> points = new ArrayList<>();
        chests.stream().filter(level::isLoaded).distinct().limit(MAX_CHESTS).forEach(pos -> points.addAll(box(level, pos)));
        Shown shown = new Shown();
        shown.dimId = dimOf(level);
        shown.points = points;
        shown.areas = areas;
        shown.ticks = areas.isEmpty() ? SHOWN_TICKS : AREA_TICKS;
        players.put(player.getUUID(), shown);
    }

    /** For a minute the chest in this player's sight glows, so he sees which one he is about to choose. */
    public void aim(ServerPlayer player) {
        players.computeIfAbsent(player.getUUID(), k -> new Shown()).aimTicks = AIM_TICKS;
    }

    public void tick(MinecraftServer server) {
        if (players.isEmpty() || ++tick % EVERY_TICKS != 0) return;
        players.entrySet().removeIf(e -> {
            ServerPlayer player = server.getPlayerList().getPlayer(e.getKey());
            Shown shown = e.getValue();
            shown.ticks -= EVERY_TICKS;
            shown.aimTicks -= EVERY_TICKS;
            if (player == null || (shown.ticks <= 0 && shown.aimTicks <= 0)) return true;
            if (shown.ticks > 0 && shown.dimId.equals(dimOf(player.level()))) {
                draw(player, shown.points);
                int left = MAX_AREA_POINTS;
                for (WorkerContractManager.WorkArea area : shown.areas) {
                    List<double[]> edges = BuildPreviewPolicy.areaEdges(area.box(), player.getX(), player.getY(), player.getZ());
                    draw(player, COLORS.get(area.kind()), edges.subList(0, Math.min(left, edges.size())));
                    left -= Math.min(left, edges.size());
                }
            }
            if (shown.aimTicks > 0) {
                BlockPos seen = WorkerContractManager.blockInSight(player);
                BlockPos chest = seen == null ? null : MiraStorageManager.chestBehind(player.level(), seen);
                boolean rests = chest != null && chest.equals(shown.aimedAt); // not every chest his eyes pass over
                shown.aimedAt = chest;
                if (rests && WorkerContractManager.openChest(player.level(), chest) != null) draw(player, box(player.level(), chest));
            }
            return false;
        });
    }

    private static void draw(ServerPlayer player, List<double[]> points) {
        draw(player, ParticleTypes.END_ROD, points);
    }

    private static void draw(ServerPlayer player, ParticleOptions particle, List<double[]> points) {
        for (double[] p : points) {
            player.level().sendParticles(player, particle, true, true, p[0], p[1], p[2], 1, 0, 0, 0, 0);
        }
    }

    private static List<double[]> box(ServerLevel level, BlockPos pos) {
        List<BlockPos> halves = WorkerContractManager.chestHalves(level, pos);
        BlockPos a = halves.get(0), b = halves.get(halves.size() - 1);
        return BuildPreviewPolicy.chestBox(Math.min(a.getX(), b.getX()), a.getY(), Math.min(a.getZ(), b.getZ()),
                Math.max(a.getX(), b.getX()), Math.max(a.getZ(), b.getZ()));
    }

    private static String dimOf(ServerLevel level) {
        return level.dimension().identifier().toString();
    }
}
