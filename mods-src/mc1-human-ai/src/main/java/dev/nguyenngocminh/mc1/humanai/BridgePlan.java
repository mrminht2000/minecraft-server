package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Shape of a straight bridge of any length between two bank blocks (zero MC dependencies).
 * It is worked out one column at a time, so a long bridge needs no more memory than a short one.
 * The walkway is 3 wide and rises by at most half a block per column, so nobody has to jump.
 */
public final class BridgePlan {

    public enum Kind { CLEAR, BLOCK, SLAB, RAIL, TORCH }

    public record Cell(Kind kind, int x, int y, int z) {
    }

    /** Block ids. One item of `block` pays for each block, slab and rail, so the player prepares a single material. */
    public record Material(String block, String slab, String rail) {
    }

    public static final String ANY_WOOD = "any_wood";
    public static final String ANY_STONE = "any_stone";
    private static final int TORCH_EVERY = 8;
    private static final Map<String, Material> WOODS = new LinkedHashMap<>();
    private static final Map<String, Material> STONES = new LinkedHashMap<>();

    static {
        for (String w : List.of("oak", "spruce", "birch", "jungle", "acacia", "dark_oak", "mangrove", "cherry",
                "pale_oak", "bamboo", "crimson", "warped")) {
            WOODS.put(w, new Material(w + "_planks", w + "_slab", w + "_fence"));
        }
        for (String s : List.of("cobblestone", "mossy_cobblestone", "cobbled_deepslate", "sandstone")) {
            STONES.put(s, new Material(s, s + "_slab", s + "_wall"));
        }
        for (String s : List.of("stone_brick", "mossy_stone_brick", "deepslate_brick", "polished_blackstone_brick", "brick")) {
            STONES.put(s + "s", new Material(s + "s", s + "_slab", s + "_wall"));
        }
        STONES.put("stone", new Material("stone", "stone_slab", "cobblestone_wall"));
    }

    private final int x0, y0, z0, dx, dy, dz;
    private final int span;
    private final boolean alongX;

    public BridgePlan(int x0, int y0, int z0, int x1, int y1, int z1) {
        this.x0 = x0;
        this.y0 = y0;
        this.z0 = z0;
        this.dx = x1 - x0;
        this.dy = y1 - y0;
        this.dz = z1 - z0;
        this.alongX = Math.abs(dx) >= Math.abs(dz);
        this.span = Math.max(Math.abs(dx), Math.abs(dz));
    }

    public int[] toArray() {
        return new int[]{x0, y0, z0, x0 + dx, y0 + dy, z0 + dz};
    }

    /** "" when the bridge can be built, else an error code. */
    public String problem() {
        if (span < 3) return "too_short";
        return 2L * Math.abs(dy) > span ? "too_steep" : "";
    }

    public int columns() {
        return span + 1;
    }

    /** Materials to choose from for a name: one, all woods, all stones, or none for an unknown name. */
    public static List<Material> materials(String name) {
        if (ANY_WOOD.equals(name)) return List.copyOf(WOODS.values());
        if (ANY_STONE.equals(name)) return List.copyOf(STONES.values());
        Material m = WOODS.getOrDefault(name, STONES.get(name));
        return m == null ? List.of() : List.of(m);
    }

    private static int lerp(int delta, int i, int span) {
        return (int) Math.floorDiv(2L * delta * i + span, 2L * span);
    }

    private int lateral(int i) {
        return alongX ? z0 + lerp(dz, i, span) : x0 + lerp(dx, i, span);
    }

    /** Height of the walkway in half blocks: an even value is a full block, an odd one a slab on the block above. */
    private int halves(int i) {
        return 2 * y0 + lerp(2 * dy, i, span);
    }

    private Cell cell(Kind kind, int i, int lat, int y) {
        return alongX ? new Cell(kind, x0 + Integer.signum(dx) * i, y, lat) : new Cell(kind, lat, y, z0 + Integer.signum(dz) * i);
    }

    public int columnOf(int x, int z) {
        return Math.max(0, Math.min(span, alongX ? Math.abs(x - x0) : Math.abs(z - z0)));
    }

    public int[] middle(int i) {
        Cell c = cell(Kind.CLEAR, i, lateral(i), Math.floorDiv(halves(i), 2) + 1);
        return new int[]{c.x(), c.y(), c.z()};
    }

    /** Where the builder stands to work at x, z: on the finished column before it, as close as the walkway allows. */
    public int[] stand(int x, int z) {
        int at = Math.max(0, columnOf(x, z) - 1);
        int h = halves(at);
        int lat = Math.clamp(alongX ? z : x, lateral(at) - 1, lateral(at) + 1);
        Cell c = cell(Kind.CLEAR, at, lat, Math.floorDiv(h, 2) + 1 + Math.floorMod(h, 2));
        return new int[]{c.x(), c.y(), c.z()};
    }

    /** Everything to do in one column, in working order: headroom from the top down, walkway, rails, lights. */
    public List<Cell> column(int i) {
        int mid = lateral(i);
        int h = halves(i);
        boolean slab = Math.floorMod(h, 2) == 1;
        int y = Math.floorDiv(h, 2);
        int top = slab ? y + 2 : y + 1; // first rail cell above the last one below
        List<Cell> out = new ArrayList<>();
        for (int up = y + 3; up > (slab ? y + 1 : y); up--) {
            for (int lat = mid - 1; lat <= mid + 1; lat++) out.add(cell(Kind.CLEAR, i, lat, up));
        }
        List<Integer> edges = edges(i);
        for (int lat = mid - 1; lat <= mid + 1; lat++) {
            out.add(slab ? cell(Kind.SLAB, i, lat, y + 1) : cell(Kind.BLOCK, i, lat, y));
        }
        for (int lat : edges) out.add(cell(Kind.BLOCK, i, lat, y));
        for (int lat : edges) {
            for (int r = y + 1; r <= top; r++) out.add(cell(Kind.RAIL, i, lat, r));
        }
        if (i % TORCH_EVERY == TORCH_EVERY / 2) {
            for (int lat : edges) {
                if (Math.abs(lat - mid) == 2) out.add(cell(Kind.TORCH, i, lat, top + 1));
            }
        }
        return out;
    }

    /** Rail positions: all cells touching the walkway, also diagonally, so the rail has no gap where the bridge shifts. */
    private List<Integer> edges(int i) {
        List<Integer> out = new ArrayList<>();
        if (i == 0 || i == span) return out; // both ends stay open
        int mid = lateral(i);
        for (int lat = mid - 3; lat <= mid + 3; lat++) {
            if (Math.abs(lat - mid) <= 1) continue;
            for (int j = i - 1; j <= i + 1; j++) {
                if (Math.abs(lat - lateral(j)) <= 2) {
                    out.add(lat);
                    break;
                }
            }
        }
        return out;
    }
}
