package dev.nguyenngocminh.mc1.humanai;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Standalone pure-Java unit test suite for BuildPreviewPolicy. */
public final class BuildPreviewPolicyTest {
    private static int passed = 0;

    private static void check(String what, boolean ok) {
        if (!ok) throw new AssertionError("FAIL: " + what);
        passed++;
    }

    private static double[] range(List<double[]> points, int axis) {
        return new double[]{points.stream().mapToDouble(p -> p[axis]).min().orElseThrow(),
                points.stream().mapToDouble(p -> p[axis]).max().orElseThrow()};
    }

    public static void main(String[] args) {
        Map<String, Integer> need = Map.of("oak_log", 50, "torch", 4, "stone", 64);
        check("largest first, only the gap", BuildPreviewPolicy.missingField(need, Map.of("oak_log", 10, "stone", 64, "dirt", 9))
                .equals("missing=oak_log:40,torch:4 missing_kinds=2"));
        check("all there", BuildPreviewPolicy.missingField(need, Map.of("oak_log", 50, "torch", 99, "stone", 64)).equals("missing=none"));
        Map<String, Integer> many = new HashMap<>();
        for (int i = 1; i <= 245; i++) many.put("kind_" + i, i);
        String line = BuildPreviewPolicy.missingField(many, Map.of());
        check("short list", line.startsWith("missing=kind_245:245,") && line.endsWith("kind_234:234 missing_kinds=245"));

        List<double[]> small = BuildPreviewPolicy.box(0, 60, 0, 4, 69, 4);
        check("box from block to block", range(small, 0)[0] == 0 && range(small, 0)[1] == 5 && range(small, 2)[1] == 5
                && Math.abs(range(small, 1)[1] - 70) < 1e-9);
        List<double[]> large = BuildPreviewPolicy.box(-48, 60, -48, 47, 131, 47);
        check("few points for a large box", large.size() <= BuildPreviewPolicy.OUTLINE_POINTS + 24 && large.size() > 150);
        check("on the edges", large.stream().allMatch(p -> (p[0] == -48 || p[0] == 48 ? 1 : 0) + (p[2] == -48 || p[2] == 48 ? 1 : 0)
                + (Math.abs(p[1] - 60.1) < 1e-9 || Math.abs(p[1] - 132) < 1e-9 ? 1 : 0) >= 2));

        List<double[]> chest = BuildPreviewPolicy.chestBox(4, 64, 7, 5, 7);
        check("around both halves of a chest", range(chest, 0)[0] == 4 && range(chest, 0)[1] == 6 && range(chest, 2)[1] == 8
                && Math.abs(range(chest, 1)[1] - 65.02) < 1e-9 && chest.size() > 40 && chest.size() < 100);

        List<double[]> west = BuildPreviewPolicy.bridge(new int[]{10, 64, 5, -10, 60, 8});
        check("bridge covers both banks", range(west, 0)[0] == -10 && range(west, 0)[1] == 11);
        check("bridge follows its slope", range(west, 1)[0] < 61 && range(west, 1)[1] > 66);
        check("bridge width", range(west, 2)[0] == 3 && range(west, 2)[1] == 11);
        check("a long bridge stays cheap", BuildPreviewPolicy.bridge(new int[]{0, 64, 0, 0, 64, 5000}).size() <= 264);
        int[] field = {0, 63, 0, 255, 78, 255};
        List<double[]> inside = BuildPreviewPolicy.areaEdges(field, 20, 64, 20);
        check("a huge field stays cheap", inside.size() > 200 && inside.size() < 900);
        check("on the edges of the field", inside.stream().allMatch(p -> p[0] == 0 || p[0] == 256 || p[2] == 0 || p[2] == 256));
        check("all sides of it", range(inside, 0)[0] == 0 && range(inside, 0)[1] == 256 && range(inside, 2)[1] == 256);
        check("never in the ground or above it", range(inside, 1)[0] >= 64 && range(inside, 1)[1] <= 79);
        check("at the player's height", inside.stream().filter(p -> Math.abs(p[1] - 65) < 1e-9).count() > 100);
        List<double[]> above = BuildPreviewPolicy.areaEdges(field, 20, 150, 20);
        check("seen from above it is the top ring", range(above, 1)[1] == 79);
        check("a flat area still shows", BuildPreviewPolicy.areaEdges(new int[]{0, 64, 0, 3, 64, 3}, 1, 65, 1).size() >= 8);
        System.out.println("[OK] BuildPreviewPolicyTest passed " + passed + " checks.");
    }
}
