package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.BedBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BedPart;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** The ground of an Ascension Trial: what the opener sees when he looks around, and where NPCs change no block. */
final class TrialArena {
    private static final int HOUSE_RADIUS = 24;

    private record Zone(ServerLevel level, BlockPos center, int radius, long until) {}

    private static final List<Zone> ZONES = new ArrayList<>();

    private TrialArena() {}

    /** NPCs neither break nor place a block here for `seconds`; 0 ends it. One zone per centre. */
    static String hold(ServerLevel level, BlockPos center, int radius, int seconds) {
        long now = level.getServer().getTickCount();
        ZONES.removeIf(z -> z.until <= now || z.level == level && z.center.equals(center));
        if (seconds > 0) {
            ZONES.add(new Zone(level, center, radius, now + seconds * 20L));
        }
        return "ARENA_HOLD " + ZONES.size();
    }

    static boolean holds(ServerLevel level, BlockPos pos) {
        for (Zone z : ZONES) {
            if (z.level == level && z.until > level.getServer().getTickCount()
                    && Math.abs(pos.getX() - z.center.getX()) <= z.radius && Math.abs(pos.getZ() - z.center.getZ()) <= z.radius) {
                return true;
            }
        }
        return false;
    }

    /**
     * Columns within `radius`: `open` = reached on foot from the centre, `drop` = a fall of more than 5 blocks at their edge,
     * `lava` and `water` = such a column near this height. `built` and `beds` = player-made blocks within 24.
     */
    static String check(ServerLevel level, BlockPos center, int radius) {
        for (int dx = -HOUSE_RADIUS; dx <= HOUSE_RADIUS; dx += HOUSE_RADIUS) {
            for (int dz = -HOUSE_RADIUS; dz <= HOUSE_RADIUS; dz += HOUSE_RADIUS) {
                if (!level.isLoaded(center.offset(dx, 0, dz))) {
                    return "ERR unloaded";
                }
            }
        }
        int columns = 0, lava = 0, water = 0, built = 0, beds = 0;
        BlockPos.MutableBlockPos p = new BlockPos.MutableBlockPos();
        for (int dx = -HOUSE_RADIUS; dx <= HOUSE_RADIUS; dx++) {
            for (int dz = -HOUSE_RADIUS; dz <= HOUSE_RADIUS; dz++) {
                boolean inside = dx * dx + dz * dz <= radius * radius;
                boolean hot = false, wet = false;
                for (int dy = -4; dy <= 6; dy++) {
                    BlockState bs = level.getBlockState(p.set(center.getX() + dx, center.getY() + dy, center.getZ() + dz));
                    if (bs.isAir()) {
                        continue;
                    }
                    if (inside && dy <= 3) {
                        hot |= bs.getFluidState().is(net.minecraft.tags.FluidTags.LAVA);
                        wet |= bs.getFluidState().is(net.minecraft.tags.FluidTags.WATER);
                    }
                    if (bs.getBlock() instanceof BedBlock) {
                        beds += bs.getValue(BlockStateProperties.BED_PART) == BedPart.HEAD ? 1 : 0;
                    } else if (NpcCampManager.isPlayerBuiltBlock(bs.getBlock())) {
                        built++;
                    }
                }
                columns += inside ? 1 : 0;
                lava += hot ? 1 : 0;
                water += wet ? 1 : 0;
            }
        }
        int[] walk = walkable(level, center, radius);
        return "ARENA columns=" + columns + " open=" + walk[0] + " drop=" + walk[1] + " lava=" + lava + " water=" + water
                + " built=" + built + " beds=" + beds;
    }

    private static int[] walkable(ServerLevel level, BlockPos center, int radius) {
        Map<Long, Integer> floor = new HashMap<>();
        ArrayDeque<BlockPos> todo = new ArrayDeque<>();
        int start = floorAt(level, center.getX(), center.getY() + 1, center.getZ(), 5);
        if (start == Integer.MIN_VALUE) {
            return new int[]{0, 0};
        }
        todo.add(new BlockPos(center.getX(), start, center.getZ()));
        floor.put(key(center.getX(), center.getZ()), start);
        int open = 0, drop = 0;
        while (!todo.isEmpty()) {
            BlockPos at = todo.poll();
            open++;
            for (net.minecraft.core.Direction dir : net.minecraft.core.Direction.Plane.HORIZONTAL) {
                int x = at.getX() + dir.getStepX(), z = at.getZ() + dir.getStepZ();
                int dx = x - center.getX(), dz = z - center.getZ();
                if (dx * dx + dz * dz > radius * radius || floor.containsKey(key(x, z))) {
                    continue;
                }
                int y = floorAt(level, x, at.getY() + 1, z, 6);
                if (y != Integer.MIN_VALUE) {
                    floor.put(key(x, z), y);
                    todo.add(new BlockPos(x, y, z));
                } else if (free(level, new BlockPos(x, at.getY(), z)) && free(level, new BlockPos(x, at.getY() + 1, z))
                        && level.getFluidState(new BlockPos(x, at.getY() - 1, z)).isEmpty()) {
                    floor.put(key(x, z), Integer.MIN_VALUE);
                    drop++;
                }
            }
        }
        return new int[]{open, drop};
    }

    /** Height of the feet of someone who stands in this column, looked for from `top` down; MIN_VALUE = nowhere. */
    private static int floorAt(ServerLevel level, int x, int top, int z, int depth) {
        for (int y = top; y > top - depth - 1; y--) {
            BlockPos feet = new BlockPos(x, y, z);
            if (!level.getFluidState(feet).isEmpty()) {
                return Integer.MIN_VALUE;
            }
            if (free(level, feet) && free(level, feet.above()) && !free(level, feet.below())) {
                return y;
            }
        }
        return Integer.MIN_VALUE;
    }

    private static boolean free(ServerLevel level, BlockPos pos) {
        return level.getBlockState(pos).getCollisionShape(level, pos).isEmpty();
    }

    private static long key(int x, int z) {
        return ((long) x << 32) ^ (z & 0xffffffffL);
    }
}
