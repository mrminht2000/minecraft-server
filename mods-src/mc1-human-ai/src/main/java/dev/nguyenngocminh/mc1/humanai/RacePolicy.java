package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Random;

/** Course and pace of a boat race (no Minecraft classes). */
public final class RacePolicy {

    /** Open water at this column: a boat floats here and nothing hangs over it. */
    public interface Water {
        boolean at(int x, int z);
    }

    public static final int MARKS = 5;
    public static final int LEG = 26;
    public static final double PASS_RADIUS = 5.0;
    public static final int COUNTDOWN_TICKS = 60;
    public static final int MAX_TICKS = 3 * 60 * 20;
    public static final int OUT_OF_BOAT_TICKS = 200;
    public static final double MAX_AWAY = 150.0;
    public static final double HER_SPEED = 0.34;        // blocks a tick; a boat rowed straight ahead makes 0.4
    private static final int CLEAR = 2;                 // free water to both sides of the way
    private static final int[] TURNS = {0, 25, -25, 50, -50, 70, -70};

    private RacePolicy() {
    }

    /** Marks one after another over open water, each a leg from the one before; null when the water is too small. */
    public static List<int[]> course(int x, int z, Water water, Random random) {
        List<Integer> headings = new ArrayList<>();
        for (int h = 0; h < 360; h += 20) {
            headings.add(h);
        }
        Collections.shuffle(headings, random);
        for (int heading : headings) {
            List<int[]> marks = new ArrayList<>();
            if (extend(x, z, heading, true, water, random, marks)) {
                return marks;
            }
        }
        return null;
    }

    private static boolean extend(int x, int z, int heading, boolean first, Water water, Random random, List<int[]> marks) {
        if (marks.size() == MARKS) {
            return true;
        }
        List<Integer> turns = new ArrayList<>();
        for (int t : TURNS) {
            turns.add(t);
        }
        Collections.shuffle(turns, random);
        for (int turn : first ? List.of(0) : turns) {
            int h = heading + turn;
            int nx = x + (int) Math.round(Math.cos(Math.toRadians(h)) * LEG);
            int nz = z + (int) Math.round(Math.sin(Math.toRadians(h)) * LEG);
            if (isClear(x, z, nx, nz, water)) {
                marks.add(new int[]{nx, nz});
                if (extend(nx, nz, h, false, water, random, marks)) {
                    return true;
                }
                marks.remove(marks.size() - 1);
            }
        }
        return false;
    }

    static boolean isClear(int x1, int z1, int x2, int z2, Water water) {
        double length = Math.hypot(x2 - x1, z2 - z1);
        double dx = (x2 - x1) / length, dz = (z2 - z1) / length;
        for (double at = 0; at <= length; at += 2.0) {
            for (int side = -CLEAR; side <= CLEAR; side += CLEAR) {
                if (!water.at((int) Math.floor(x1 + dx * at - dz * side), (int) Math.floor(z1 + dz * at + dx * side))) {
                    return false;
                }
            }
        }
        return true;
    }

    public static boolean passes(double x, double z, int[] mark) {
        return Math.hypot(mark[0] + 0.5 - x, mark[1] + 0.5 - z) <= PASS_RADIUS;
    }
}
