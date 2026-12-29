package dev.nguyenngocminh.mc1.humanai;

/**
 * Draws a building on a Minecraft map, seen from above one of its four corners (zero MC dependencies). One ray per pixel
 * walks through the blocks until it meets one; which side it meets decides the shade, as with light from above.
 */
public final class BlueprintPainter {

    public static final int SIZE = 128;
    private static final int MARGIN = 4;
    /** Map shades: a map colour takes four numbers, dark, normal, bright and darkest. */
    private static final int DARK = 0, NORMAL = 1, BRIGHT = 2;

    /** What stands in a cell: its map colour (0 = nothing to see) and the box it fills, in parts of the cell. */
    public record Look(int color, double x1, double y1, double z1, double x2, double y2, double z2) {
        boolean fillsCell() {
            return x1 <= 0 && y1 <= 0 && z1 <= 0 && x2 >= 1 && y2 >= 1 && z2 >= 1;
        }
    }

    private final int sx, sy, sz;
    private final short[] cells; // index into looks + 1; 0 is air
    private final Look[] looks;

    public BlueprintPainter(int sx, int sy, int sz, short[] cells, Look[] looks) {
        this.sx = sx;
        this.sy = sy;
        this.sz = sz;
        this.cells = cells;
        this.looks = looks;
    }

    public static int index(int sx, int sz, int x, int y, int z) {
        return (y * sz + z) * sx + x;
    }

    /** corner 0-3: from the south-east, south-west, north-west and north-east. 0 in the result is bare paper. */
    public byte[] paint(int corner) {
        // The way the eye looks, down onto the building; right and up span the picture
        double lookX = corner == 0 || corner == 3 ? -1 : 1, lookZ = corner == 0 || corner == 1 ? -1 : 1, lookY = -0.9;
        double len = Math.sqrt(lookX * lookX + lookY * lookY + lookZ * lookZ);
        double[] d = {lookX / len, lookY / len, lookZ / len};
        double flat = Math.sqrt(2.0);
        double[] right = {-lookZ / flat, 0, lookX / flat};
        double[] up = {right[1] * d[2] - right[2] * d[1], right[2] * d[0] - right[0] * d[2], right[0] * d[1] - right[1] * d[0]};
        double[] mid = {sx / 2.0, sy / 2.0, sz / 2.0};
        double halfW = 0, halfH = 0;
        for (int i = 0; i < 8; i++) {
            double[] c = {(i & 1) * sx - mid[0], (i >> 1 & 1) * sy - mid[1], (i >> 2) * sz - mid[2]};
            halfW = Math.max(halfW, Math.abs(dot(c, right)));
            halfH = Math.max(halfH, Math.abs(dot(c, up)));
        }
        double scale = 2 * Math.max(halfW, halfH) / (SIZE - 2 * MARGIN);
        double back = sx + sy + sz;
        byte[] out = new byte[SIZE * SIZE];
        for (int row = 0; row < SIZE; row++) {
            for (int col = 0; col < SIZE; col++) {
                double u = (col + 0.5 - SIZE / 2.0) * scale, v = (SIZE / 2.0 - row - 0.5) * scale;
                double[] from = new double[3];
                for (int k = 0; k < 3; k++) from[k] = mid[k] + right[k] * u + up[k] * v - d[k] * back;
                out[row * SIZE + col] = ray(from, d);
            }
        }
        return out;
    }

    private static double dot(double[] a, double[] b) {
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    }

    private byte ray(double[] from, double[] d) {
        int[] size = {sx, sy, sz};
        double in = 0, out = Double.MAX_VALUE;
        int axis = 1;
        for (int k = 0; k < 3; k++) {
            double a = -from[k] / d[k], b = (size[k] - from[k]) / d[k];
            if (Math.min(a, b) > in) {
                in = Math.min(a, b);
                axis = k;
            }
            out = Math.min(out, Math.max(a, b));
        }
        if (in >= out) return 0;
        int[] cell = new int[3], step = new int[3];
        double[] next = new double[3];
        for (int k = 0; k < 3; k++) {
            step[k] = d[k] > 0 ? 1 : -1;
            cell[k] = Math.max(0, Math.min(size[k] - 1, (int) Math.floor(from[k] + d[k] * (in + 1e-7))));
            next[k] = ((step[k] > 0 ? cell[k] + 1 : cell[k]) - from[k]) / d[k];
        }
        while (true) {
            int what = cells[index(sx, sz, cell[0], cell[1], cell[2])];
            if (what != 0) {
                Look look = looks[what - 1];
                int face = look.color() == 0 ? -1 : look.fillsCell() ? axis : hit(look, from, d, cell);
                if (face >= 0) return (byte) (look.color() * 4 + (face == 1 ? BRIGHT : face == 0 ? NORMAL : DARK));
            }
            axis = next[0] < next[1] ? (next[0] < next[2] ? 0 : 2) : (next[1] < next[2] ? 1 : 2);
            cell[axis] += step[axis];
            if (cell[axis] < 0 || cell[axis] >= size[axis]) return 0;
            next[axis] += step[axis] / d[axis];
        }
    }

    /** The side on which the ray meets a block smaller than its cell, or -1 when it passes by. */
    private static int hit(Look look, double[] from, double[] d, int[] cell) {
        double[] lo = {look.x1(), look.y1(), look.z1()}, hi = {look.x2(), look.y2(), look.z2()};
        double in = -Double.MAX_VALUE, out = Double.MAX_VALUE;
        int axis = 1;
        for (int k = 0; k < 3; k++) {
            double a = (cell[k] + lo[k] - from[k]) / d[k], b = (cell[k] + hi[k] - from[k]) / d[k];
            if (Math.min(a, b) > in) {
                in = Math.min(a, b);
                axis = k;
            }
            out = Math.min(out, Math.max(a, b));
        }
        return in < out ? axis : -1;
    }
}
