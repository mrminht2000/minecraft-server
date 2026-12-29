package dev.nguyenngocminh.mc1.humanai;

import java.util.HashSet;
import java.util.Set;

public final class BlueprintPainterTest {

    private static int passed = 0;

    private static void check(String name, boolean ok) {
        if (!ok) throw new AssertionError(name);
        passed++;
    }

    private static Set<Integer> colors(byte[] map) {
        Set<Integer> out = new HashSet<>();
        for (byte b : map) out.add(b & 0xFF);
        return out;
    }

    public static void main(String[] args) {
        BlueprintPainter.Look stone = new BlueprintPainter.Look(11, 0, 0, 0, 1, 1, 1), slab = new BlueprintPainter.Look(13, 0, 0, 0, 1, 0.5, 1);
        BlueprintPainter.Look glass = new BlueprintPainter.Look(0, 0, 0, 0, 1, 1, 1);
        BlueprintPainter.Look[] looks = {stone, slab, glass};

        byte[] cube = new BlueprintPainter(1, 1, 1, new short[]{1}, looks).paint(0);
        check("three sides in three shades on paper", colors(cube).equals(Set.of(0, 44, 45, 46)));
        check("the middle is drawn, the corners are paper", cube[64 * 128 + 64] != 0 && cube[0] == 0 && cube[128 * 128 - 1] == 0);
        check("the top is bright and above", (cube[30 * 128 + 64] & 0xFF) == 46);

        int full = 0, half = 0;
        for (byte b : cube) if (b != 0) full++;
        for (byte b : new BlueprintPainter(1, 1, 1, new short[]{2}, looks).paint(0)) if (b != 0) half++;
        check("a slab is lower than a block", half < full && half > full / 2);
        check("what has no colour is seen through", colors(new BlueprintPainter(1, 1, 1, new short[]{3}, looks).paint(2)).equals(Set.of(0)));

        // a red block at the south-east foot of a tall wall: seen from there, hidden from the opposite corner
        short[] cells = new short[4 * 4 * 4];
        for (int y = 0; y < 4; y++) for (int i = 0; i < 4; i++) {
            cells[BlueprintPainter.index(4, 4, 2, y, i)] = 1;
            cells[BlueprintPainter.index(4, 4, i, y, 2)] = 1;
        }
        cells[BlueprintPainter.index(4, 4, 3, 0, 3)] = 2;
        BlueprintPainter yard = new BlueprintPainter(4, 4, 4, cells, looks);
        check("seen from its own corner", colors(yard.paint(0)).contains(13 * 4 + 2));
        check("hidden from the other side", !colors(yard.paint(2)).contains(13 * 4 + 2));
        for (int c = 0; c < 4; c++) check("four pictures", yard.paint(c).length == 128 * 128);
        System.out.println("PASS: BlueprintPainterTest (" + passed + " assertions)");
    }
}
