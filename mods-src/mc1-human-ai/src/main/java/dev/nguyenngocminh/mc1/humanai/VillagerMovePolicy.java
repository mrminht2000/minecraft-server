package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

/** What Odette charges for bringing villagers somewhere else, and how many she takes along. No Minecraft types. */
public final class VillagerMovePolicy {

    public static final int MAX_VILLAGERS = 10;
    public static final int FEE = 5;
    public static final int BLOCKS_PER_EXTRA_EMERALD = 100;
    /** A choice that nobody goes on with is forgotten after this time. */
    public static final long CHOICE_TICKS = 20L * 60L * 15L;
    /** She walks up to a villager for so long, then she is simply there: he may sit in a cage without a door. */
    public static final int WALK_TICKS = 20 * 20;
    /** Waiting for the chunk of a villager who is far away. */
    public static final int LOAD_TICKS = 20 * 15;

    private VillagerMovePolicy() {
    }

    public static int fee(double blocks) {
        return FEE + (int) (Math.max(0.0, blocks) / BLOCKS_PER_EXTRA_EMERALD);
    }

    public static int total(List<Double> ways) {
        return ways.stream().mapToInt(VillagerMovePolicy::fee).sum();
    }

    /**
     * Which cell a click on a block means. side: 1 on top, -1 from below, 0 on a wall. Free cells are asked for as steps
     * into the block's far side (behind a wall, under a roof) or towards the player.
     */
    public static boolean goesThrough(int side, boolean sneaking) {
        return side == 0 ? !sneaking : side > 0 && sneaking;
    }
}
