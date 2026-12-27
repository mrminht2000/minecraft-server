package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Walks every tested bridge from bank to bank and checks that nobody can fall off or has to jump. */
public final class BridgePlanTest {
    private static int passed = 0;

    private static void check(String name, boolean ok) {
        if (!ok) throw new AssertionError(name);
        passed++;
    }

    private static long key(int x, int z) {
        return ((long) x << 32) ^ (z & 0xffffffffL);
    }

    private static void walk(String name, int x1, int y1, int z1) {
        BridgePlan plan = new BridgePlan(0, 64, 0, x1, y1, z1);
        check(name + " can be built", plan.problem().isEmpty());
        Map<Long, Integer> surface = new HashMap<>(); // walkway height in half blocks
        Set<String> rails = new HashSet<>();
        Set<String> used = new HashSet<>();
        Set<Long> edge = new HashSet<>();
        for (int i = 0; i < plan.columns(); i++) {
            for (BridgePlan.Cell c : plan.column(i)) {
                String at = c.x() + "," + c.y() + "," + c.z();
                check(name + " column " + i + " knows itself", plan.columnOf(c.x(), c.z()) == i);
                int[] stand = plan.stand(c.x(), c.z());
                check(name + " in reach", HpSwimPolicy.isBuildOpInReach(
                        Math.hypot(c.x() - stand[0], c.z() - stand[2]) + 1.0, c.y() + 0.5 - (stand[1] + 1.0)));
                if (c.kind() == BridgePlan.Kind.CLEAR) continue;
                check(name + " no cell twice " + at, used.add(at));
                if (c.kind() == BridgePlan.Kind.RAIL) {
                    rails.add(at);
                    edge.add(key(c.x(), c.z()));
                }
                if (c.kind() == BridgePlan.Kind.SLAB) surface.put(key(c.x(), c.z()), 2 * c.y() + 1);
                if (c.kind() == BridgePlan.Kind.BLOCK) surface.putIfAbsent(key(c.x(), c.z()), 2 * c.y() + 2);
            }
        }
        surface.keySet().removeAll(edge);
        // Walk without jumping: neighbours differ by at most half a block
        Set<Long> seen = new HashSet<>(Set.of(key(0, 0)));
        ArrayDeque<int[]> todo = new ArrayDeque<>(List.of(new int[]{0, 0}));
        while (!todo.isEmpty()) {
            int[] p = todo.poll();
            int here = surface.get(key(p[0], p[1]));
            for (int[] d : new int[][]{{1, 0}, {-1, 0}, {0, 1}, {0, -1}}) {
                int x = p[0] + d[0], z = p[1] + d[1];
                Integer next = surface.get(key(x, z));
                if (next != null) {
                    check(name + " no jump", Math.abs(next - here) <= 1);
                    if (seen.add(key(x, z))) todo.add(new int[]{x, z});
                    continue;
                }
                int last = plan.columns() - 1, from = plan.columnOf(p[0], p[1]), to = plan.columnOf(x, z);
                if (from == 0 || from == last || to == 0 || to == last) continue; // the ends lie on the banks and stay open
                int feet = Math.floorDiv(here, 2);
                check(name + " rail beside " + p[0] + "," + p[1], rails.contains(x + "," + feet + "," + z)
                        || rails.contains(x + "," + (feet + 1) + "," + z));
            }
        }
        check(name + " reaches the far bank", seen.contains(key(x1, z1)) && surface.get(key(x1, z1)) == 2 * y1 + 2);
        // Rails touch their neighbours at the same height, so there is no gap to slip through
        for (String r : rails) {
            String[] s = r.split(",");
            int x = Integer.parseInt(s[0]), y = Integer.parseInt(s[1]), z = Integer.parseInt(s[2]);
            int links = 0;
            for (int[] d : new int[][]{{1, 0}, {-1, 0}, {0, 1}, {0, -1}}) {
                for (int dy = -1; dy <= 1; dy++) {
                    if (rails.contains((x + d[0]) + "," + (y + dy) + "," + (z + d[1]))) {
                        links++;
                        break;
                    }
                }
            }
            int col = plan.columnOf(x, z);
            check(name + " rail joined at " + r, links >= (col <= 1 || col >= plan.columns() - 2 ? 1 : 2));
        }
    }

    public static void main(String[] args) {
        walk("level", 20, 64, 0);
        walk("backwards along z", 0, 64, -37);
        walk("uphill", 40, 84, 0);
        walk("downhill below zero", -60, 40, 7);
        walk("gentle", 50, 67, -3);
        walk("diagonal", 33, 64, 33);
        walk("steep diagonal", -48, 88, 41);
        walk("very long", 5_000, 90, -1_234);
        walk("shortest", 3, 65, 1);

        check("too steep", "too_steep".equals(new BridgePlan(0, 64, 0, 10, 70, 0).problem()));
        check("steepest allowed", new BridgePlan(0, 64, 0, 10, 69, 0).problem().isEmpty());
        check("too short", "too_short".equals(new BridgePlan(0, 64, 0, 2, 64, 0).problem()));
        int[] ends = {5, 6, -7, 80, 9, -10};
        check("survives saving", java.util.Arrays.equals(ends,
                new BridgePlan(ends[0], ends[1], ends[2], ends[3], ends[4], ends[5]).toArray()));

        check("oak", BridgePlan.materials("oak").equals(List.of(new BridgePlan.Material("oak_planks", "oak_slab", "oak_fence"))));
        check("stone bricks", BridgePlan.materials("stone_bricks").equals(
                List.of(new BridgePlan.Material("stone_bricks", "stone_brick_slab", "stone_brick_wall"))));
        check("any", BridgePlan.materials(BridgePlan.ANY_WOOD).size() == 12 && BridgePlan.materials(BridgePlan.ANY_STONE).size() == 10);
        check("unknown", BridgePlan.materials("tnt").isEmpty());
        System.out.println("PASS: BridgePlanTest (" + passed + " assertions)");
    }
}
