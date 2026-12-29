package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** What a player gets to see before he says yes to Bram: the materials still missing and the outline (zero MC dependencies). */
public final class BuildPreviewPolicy {

    /** Longest list a chat line can carry; a big blueprint needs hundreds of kinds. */
    public static final int MISSING_SHOWN = 12;
    /** Particles per round for an outline of any size: the spacing grows with it. */
    public static final int OUTLINE_POINTS = 240;
    public static final int OUTLINE_TICKS = 500;
    public static final int OUTLINE_EVERY_TICKS = 40; // an end rod particle glows for about three seconds

    private BuildPreviewPolicy() {
    }

    /** "missing=none", or the largest gaps first: "missing=oak_log:40,torch:3 missing_kinds=2". */
    public static String missingField(Map<String, Integer> need, Map<String, Integer> have) {
        List<Map.Entry<String, Integer>> gaps = new ArrayList<>();
        need.forEach((item, n) -> {
            int gap = n - have.getOrDefault(item, 0);
            if (gap > 0) gaps.add(Map.entry(item, gap));
        });
        if (gaps.isEmpty()) return "missing=none";
        gaps.sort(Map.Entry.<String, Integer>comparingByValue().reversed().thenComparing(Map.Entry.comparingByKey()));
        StringBuilder sb = new StringBuilder("missing=");
        for (Map.Entry<String, Integer> gap : gaps.subList(0, Math.min(MISSING_SHOWN, gaps.size()))) {
            if (sb.charAt(sb.length() - 1) != '=') sb.append(',');
            sb.append(gap.getKey()).append(':').append(gap.getValue());
        }
        return sb.append(" missing_kinds=").append(gaps.size()).toString();
    }

    /** Outline of all blocks from min to max. */
    public static List<double[]> box(int minX, int minY, int minZ, int maxX, int maxY, int maxZ) {
        return edges(new double[]{minX, minY + 0.1, minZ},
                new double[]{maxX + 1 - minX, 0, 0}, new double[]{0, 0, maxZ + 1 - minZ}, new double[]{0, maxY + 0.9 - minY, 0});
    }

    /** Close outline of one chest, or of both halves of a double one. */
    public static List<double[]> chestBox(int minX, int y, int minZ, int maxX, int maxZ) {
        return edges(new double[]{minX, y + 0.02, minZ},
                new double[]{maxX + 1 - minX, 0, 0}, new double[]{0, 0, maxZ + 1 - minZ}, new double[]{0, 1, 0}, 0.34);
    }

    /** Where somebody shall stand: one block wide, two high. */
    public static List<double[]> standBox(int x, int y, int z) {
        return edges(new double[]{x + 0.05, y + 0.05, z + 0.05}, new double[]{0.9, 0, 0}, new double[]{0, 0, 0.9}, new double[]{0, 1.9, 0}, 0.3);
    }

    /** Outline of a bridge: a slanted bar from bank to bank, five wide with its rails. */
    public static List<double[]> bridge(int[] ends) {
        int dx = ends[3] - ends[0], dy = ends[4] - ends[1], dz = ends[5] - ends[2];
        boolean alongX = Math.abs(dx) >= Math.abs(dz);
        int sign = Integer.signum(alongX ? dx : dz), back = sign < 0 ? 1 : 0;
        return edges(
                new double[]{ends[0] + (alongX ? back : -2), ends[1] + 0.1, ends[2] + (alongX ? -2 : back)},
                new double[]{dx + (alongX ? sign : 0), dy, dz + (alongX ? 0 : sign)},
                alongX ? new double[]{0, 0, 5} : new double[]{5, 0, 0}, new double[]{0, 3, 0});
    }

    /** Points along the twelve edges of the body that u, v and w span from one corner. */
    private static List<double[]> edges(double[] corner, double[] u, double[] v, double[] w) {
        return edges(corner, u, v, w, Math.max(1.0, 4 * (length(u) + length(v) + length(w)) / OUTLINE_POINTS));
    }

    private static List<double[]> edges(double[] corner, double[] u, double[] v, double[] w, double step) {
        double[][] sides = {u, v, w};
        List<double[]> out = new ArrayList<>();
        for (int s = 0; s < 3; s++) {
            double[] a = sides[(s + 1) % 3], b = sides[(s + 2) % 3];
            int parts = Math.max(1, (int) Math.ceil(length(sides[s]) / step));
            for (int edge = 0; edge < 4; edge++) {
                for (int i = 0; i <= parts; i++) {
                    double[] p = new double[3];
                    for (int k = 0; k < 3; k++) {
                        p[k] = corner[k] + sides[s][k] * i / parts + (edge & 1) * a[k] + (edge >> 1) * b[k];
                    }
                    out.add(p);
                }
            }
        }
        return out;
    }

    private static double length(double[] v) {
        return Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
    }
}
