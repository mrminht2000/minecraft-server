package dev.nguyenngocminh.mc1.humanai;

/**
 * Order of work on a large site (zero MC dependencies). Row by row the builder would run back across the whole site
 * after every row. In strips as wide as he can reach, each walked the other way round, he always goes on next to where
 * he stopped, also from one layer to the next.
 */
public final class BuildOrderPolicy {

    private static final int STRIP = 6;

    private final int minX, strips, firstY;

    /** firstY: the layer to begin with; the farther a layer is from it, the later it comes. */
    public BuildOrderPolicy(int minX, int maxX, int firstY) {
        this.minX = minX;
        this.strips = (maxX - minX) / STRIP + 1;
        this.firstY = firstY;
    }

    public int compare(int xa, int ya, int za, int xb, int yb, int zb) {
        int layer = Math.abs(ya - firstY);
        int c = Integer.compare(layer, Math.abs(yb - firstY));
        if (c != 0) return c;
        int turn = turn(layer, xa);
        c = Integer.compare(turn, turn(layer, xb));
        if (c != 0) return c;
        c = Integer.compare(za, zb);
        if (c != 0) return (((long) layer * strips + turn) & 1L) == 0L ? c : -c;
        return Integer.compare(xa, xb);
    }

    /** Which strip of its layer x belongs to, counted in walking order. */
    private int turn(int layer, int x) {
        int strip = (x - minX) / STRIP;
        return (layer & 1) == 0 ? strip : strips - 1 - strip;
    }

    /** Ground distance a builder covers who walks only as far as he must to reach the next block. */
    public static final class Walk {
        private double x, z, length;
        private boolean started;

        public void to(int blockX, int blockZ) {
            if (!started) {
                started = true;
                x = blockX;
                z = blockZ;
                return;
            }
            double dist = Math.hypot(blockX - x, blockZ - z);
            if (dist <= HpSwimPolicy.BUILD_REACH_HORIZ) return;
            double step = dist - HpSwimPolicy.BUILD_REACH_HORIZ + 1.0; // he stops a little inside his reach
            x += (blockX - x) * step / dist;
            z += (blockZ - z) * step / dist;
            length += step;
        }

        public double length() {
            return length;
        }
    }
}
