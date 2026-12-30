package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.DustParticleOptions;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.network.chat.Component;
import net.minecraft.network.protocol.game.ClientboundRemoveEntitiesPacket;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.HashMap;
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
    static final int AREA_TICKS = 400;
    private static final int AIM_TICKS = 1200;
    private static final int MAX_AREA_POINTS = 1500;
    private static final Map<String, DustParticleOptions> COLORS = Map.of(
            "field", new DustParticleOptions(0x55FF55, 1.5f), "pen", new DustParticleOptions(0xFFAA00, 1.5f),
            "area", new DustParticleOptions(0x55FFFF, 1.5f), "tunnel", new DustParticleOptions(0xFFFFFF, 1.5f));
    private static final double LABEL_NEAR = 60.0;
    private static final double BOX_NEAR = 200.0;
    private static final int BEAM_BLOCKS = 40;
    private static final int MAX_MARKS = 60;

    /** A chest to be shown: a box in this colour, these words above it, and a beam that is seen from afar. */
    record Mark(BlockPos pos, int color, String text, boolean beam) {
    }

    private static final class Shown {
        String dimId = "";
        List<Mark> marks = List.of();
        final Map<Mark, Integer> labels = new HashMap<>(); // the words his client shows now, by entity id
        List<WorkerContractManager.WorkArea> areas = List.of();
        int ticks;
        int aimTicks;
        BlockPos aimedAt;
    }

    private final Map<UUID, Shown> players = new ConcurrentHashMap<>();
    private int tick;

    /** Shows these chests for ten seconds. The question which one to take is answered by that. */
    public void show(ServerPlayer player, Collection<BlockPos> chests) {
        show(player, dimOf(player.level()), chests.stream().distinct().map(p -> new Mark(p, 0xFFFFFF, "", false)).toList(), List.of(), SHOWN_TICKS);
    }

    /** Shows these chests and the edges of these work areas. */
    void show(ServerPlayer player, String dimId, List<Mark> marks, List<WorkerContractManager.WorkArea> areas, int ticks) {
        Shown shown = new Shown();
        shown.dimId = dimId;
        shown.marks = marks.stream().sorted(Comparator.comparingDouble(m -> m.pos().distSqr(player.blockPosition()))).limit(MAX_MARKS).toList();
        shown.areas = areas;
        shown.ticks = ticks;
        Shown old = players.put(player.getUUID(), shown);
        if (old != null) unlabel(player, old);
    }

    void forget(ServerPlayer player) {
        players.remove(player.getUUID());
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
            if (player == null) return true;
            boolean here = shown.dimId.equals(dimOf(player.level()));
            if (!here) shown.labels.clear(); // his client forgot them on the way
            if (shown.ticks <= 0) unlabel(player, shown);
            if (shown.ticks <= 0 && shown.aimTicks <= 0) return true;
            if (shown.ticks > 0 && here) {
                for (Mark mark : shown.marks) draw(player, shown, mark);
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

    private static void draw(ServerPlayer player, Shown shown, Mark mark) {
        double far = Math.sqrt(mark.pos().distSqr(player.blockPosition()));
        if (far <= BOX_NEAR) draw(player, new DustParticleOptions(mark.color(), 0.8f), box(player.level(), mark.pos()));
        if (mark.beam()) {
            List<double[]> beam = new ArrayList<>();
            for (int up = 2; up < BEAM_BLOCKS; up++) beam.add(new double[]{mark.pos().getX() + 0.5, mark.pos().getY() + up, mark.pos().getZ() + 0.5});
            draw(player, new DustParticleOptions(mark.color(), 2.5f), beam);
        }
        Integer label = shown.labels.get(mark);
        if (label == null && far <= LABEL_NEAR && !mark.text().isEmpty()) {
            List<BlockPos> halves = halves(player.level(), mark.pos());
            BlockPos other = halves.get(halves.size() - 1);
            Vec3 at = new Vec3((mark.pos().getX() + other.getX()) / 2.0 + 0.5, mark.pos().getY() + 1.3, (mark.pos().getZ() + other.getZ()) / 2.0 + 0.5);
            shown.labels.put(mark, VillagerMoveManager.tag(player, at, Component.literal(mark.text()).withStyle(s -> s.withColor(mark.color()).withBold(true))));
        } else if (label != null && far > LABEL_NEAR + 10) {
            player.connection.send(new ClientboundRemoveEntitiesPacket(label));
            shown.labels.remove(mark);
        }
    }

    private static void unlabel(ServerPlayer player, Shown shown) {
        for (int id : shown.labels.values()) player.connection.send(new ClientboundRemoveEntitiesPacket(id));
        shown.labels.clear();
    }

    private static void draw(ServerPlayer player, List<double[]> points) {
        draw(player, ParticleTypes.END_ROD, points);
    }

    private static void draw(ServerPlayer player, ParticleOptions particle, List<double[]> points) {
        for (double[] p : points) {
            player.level().sendParticles(player, particle, true, true, p[0], p[1], p[2], 1, 0, 0, 0, 0);
        }
    }

    private static List<BlockPos> halves(ServerLevel level, BlockPos pos) {
        return level.isLoaded(pos) ? WorkerContractManager.chestHalves(level, pos) : List.of(pos);
    }

    private static List<double[]> box(ServerLevel level, BlockPos pos) {
        List<BlockPos> halves = halves(level, pos);
        BlockPos a = halves.get(0), b = halves.get(halves.size() - 1);
        return BuildPreviewPolicy.chestBox(Math.min(a.getX(), b.getX()), a.getY(), Math.min(a.getZ(), b.getZ()),
                Math.max(a.getX(), b.getX()), Math.max(a.getZ(), b.getZ()));
    }

    private static String dimOf(ServerLevel level) {
        return level.dimension().identifier().toString();
    }
}
