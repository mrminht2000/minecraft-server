package dev.nguyenngocminh.mc1.humanai;

/**
 * Order of work on a large site (zero MC dependencies). Row by row the builder would run back across the whole site
 * after every row. In strips as wide as he can reach, each walked the other way round, he always goes on next to where
 * he stopped, also from one layer to the next. Digging, he takes several layers along on one pass.
 */
public final class BuildOrderPolicy {

    private static final int STRIP = 6;

    private final int minX, strips, firstY, perPass;

    /** firstY: the layer to begin with; the farther a layer is from it, the later it comes. */
    public BuildOrderPolicy(int minX, int maxX, int firstY) {
        this(minX, maxX, firstY, 1);
    }

    /** perPass: layers done on one walk across the site, the first of them first at every step. */
    public BuildOrderPolicy(int minX, int maxX, int firstY, int perPass) {
        this.minX = minX;
        this.strips = (maxX - minX) / STRIP + 1;
        this.firstY = firstY;
        this.perPass = perPass;
    }

    public int compare(int xa, int ya, int za, int xb, int yb, int zb) {
        int layerA = Math.abs(ya - firstY), layerB = Math.abs(yb - firstY), pass = layerA / perPass;
        int c = Integer.compare(pass, layerB / perPass);
        if (c != 0) return c;
        int turn = turn(pass, xa);
        c = Integer.compare(turn, turn(pass, xb));
        if (c != 0) return c;
        c = Integer.compare(za, zb);
        if (c != 0) return (((long) pass * strips + turn) & 1L) == 0L ? c : -c;
        c = Integer.compare(layerA, layerB);
        return c != 0 ? c : Integer.compare(xa, xb);
    }

    /** Which strip of its pass x belongs to, counted in walking order. */
    private int turn(int pass, int x) {
        int strip = (x - minX) / STRIP;
        return (pass & 1) == 0 ? strip : strips - 1 - strip;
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
