package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;

/** Measures how far the builder walks on a large site, in strips and row by row. */
public final class BuildOrderPolicyTest {
    private static int passed = 0;

    private static void check(String name, boolean ok) {
        if (!ok) throw new AssertionError(name);
        passed++;
    }

    private static double walk(List<int[]> cells) {
        BuildOrderPolicy.Walk w = new BuildOrderPolicy.Walk();
        for (int[] c : cells) w.to(c[0], c[2]);
        return w.length();
    }

    private static List<int[]> site(int width, int layers, int depth) {
        List<int[]> cells = new ArrayList<>();
        for (int y = 0; y < layers; y++) {
            for (int x = 0; x < width; x++) {
                for (int z = 0; z < depth; z++) cells.add(new int[]{x - 40, y + 60, z - 7});
            }
        }
        return cells;
    }

    private static void strips(List<int[]> cells, int width, int firstY) {
        BuildOrderPolicy order = new BuildOrderPolicy(-40, width - 41, firstY);
        cells.sort((a, b) -> order.compare(a[0], a[1], a[2], b[0], b[1], b[2]));
    }

    public static void main(String[] args) {
        List<int[]> layer = site(96, 1, 96);
        double rows = walk(layer);
        strips(layer, 96, 60);
        double strips = walk(layer);
        check("one layer: " + strips + " instead of " + rows, strips < 1_900 && rows > 16_000);

        List<int[]> house = site(83, 3, 107);
        strips(house, 83, 60);
        check("no way back between layers: " + walk(house), walk(house) < 3 * 14 * 125);
        check("bottom layer first", house.get(0)[1] == 60 && house.get(house.size() - 1)[1] == 62);
        check("nothing lost", new HashSet<>(house.stream().map(java.util.Arrays::toString).toList()).size() == 83 * 3 * 107);
        strips(house, 83, 62);
        check("digging starts at the top", house.get(0)[1] == 62 && house.get(house.size() - 1)[1] == 60);

        // Three layers dug on one walk, at every step from the top down
        List<int[]> hill = site(32, 9, 32);
        BuildOrderPolicy one = new BuildOrderPolicy(-40, -9, 68), three = new BuildOrderPolicy(-40, -9, 68, 3);
        hill.sort((a, b) -> one.compare(a[0], a[1], a[2], b[0], b[1], b[2]));
        double layers = walk(hill);
        hill.sort((a, b) -> three.compare(a[0], a[1], a[2], b[0], b[1], b[2]));
        check("a third of the way: " + walk(hill) + " instead of " + layers, walk(hill) < layers * 0.4);
        java.util.Map<String, Integer> last = new java.util.HashMap<>();
        for (int[] c : hill) {
            Integer above = last.put(c[0] + "," + c[2], c[1]);
            check("top down in every column", above == null || above == c[1] + 1);
        }

        // Two ops of one block (a double slab) keep their order
        List<int[]> pair = new ArrayList<>(List.of(new int[]{5, 60, 5, 1}, new int[]{0, 60, 0, 0}, new int[]{5, 60, 5, 2}));
        strips(pair, 96, 60);
        check("same block stays in order", pair.get(1)[3] == 1 && pair.get(2)[3] == 2 || pair.get(0)[3] == 1 && pair.get(1)[3] == 2);

        BuildOrderPolicy order = new BuildOrderPolicy(-40, 55, 60);
        Comparator<int[]> cmp = (a, b) -> order.compare(a[0], a[1], a[2], b[0], b[1], b[2]);
        for (int i = 0; i + 1 < layer.size(); i++) {
            check("consistent", cmp.compare(layer.get(i), layer.get(i + 1)) == -cmp.compare(layer.get(i + 1), layer.get(i)));
        }
        System.out.println("PASS: BuildOrderPolicyTest (" + passed + " assertions)");
    }
}
