package dev.nguyenngocminh.mc1.humanai;

/** Standalone pure-Java unit test suite for BondPolicy. */
public final class BondPolicyTest {
    private static int passed = 0;

    private static void check(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError("FAIL: " + msg);
        }
        passed++;
    }

    private static int total(int ticks, int level, int times) {
        BondPolicy.Pace pace = new BondPolicy.Pace();
        int sum = 0;
        for (int i = 0; i < times; i++) sum += pace.ticks(ticks, level);
        return sum;
    }

    public static void main(String[] args) {
        // Levels
        int[][] table = {{0, 0}, {31, 0}, {32, 1}, {127, 1}, {128, 2}, {383, 2}, {384, 3}, {1023, 3}, {1024, 4}, {1_000_000, 4}};
        for (int[] row : table) check(BondPolicy.level(row[0]) == row[1], row[0] + " Emeralds are level " + row[1]);
        check(BondPolicy.level(-5) == 0, "never below the first level");
        check(BondPolicy.nextAt(0) == 32 && BondPolicy.nextAt(3) == 1024 && BondPolicy.nextAt(4) == 0, "where the next level begins");
        for (int l = 0; l <= 4; l++) {
            check(BondPolicy.priceOff(l) == 5 * l && BondPolicy.faster(l) == 10 * l, "what level " + l + " brings");
        }

        // Pay, refund, pay again: no loop gains anything, and nothing goes below zero
        int points = 0;
        for (int i = 0; i < 50; i++) points = BondPolicy.points(BondPolicy.points(points, 100), -100);
        check(points == 0, "paying and taking back leaves nothing");
        check(BondPolicy.points(3, -10) == 0, "a refund of older money stops at zero");

        // Price: whole units, never dearer than configured, never cheaper than the discount
        check(BondPolicy.unitsPerEmerald(128, 1.0, 0) == 128, "a stranger pays the configured price");
        check(BondPolicy.unitsPerEmerald(128, 1.0, 1) == 134 && BondPolicy.unitsPerEmerald(128, 1.0, 4) == 160, "128 blocks at 5% and 20% off");
        check(BondPolicy.unitsPerEmerald(54, 1.0, 4) == 67, "67.5 stacks are 67");
        check(BondPolicy.unitsPerEmerald(128, 1.5, 0) == 85, "the dearer second worker without a discount");
        check(BondPolicy.unitsPerEmerald(128, 1.5, 4) == 106, "the dearer second worker with 20% off");
        check(BondPolicy.unitsPerEmerald(1, 9.0, 0) == 1 && BondPolicy.unitsPerEmerald(0, 1.0, 0) == 1, "at least one unit");
        check(BondPolicy.unitsPerEmerald(999_999_999, 1.0, 4) == 1_249_999_998, "no overflow");
        for (int base = 1; base <= 300; base++) {
            for (int l = 1; l <= 4; l++) {
                int units = BondPolicy.unitsPerEmerald(base, 1.0, l);
                check(units >= BondPolicy.unitsPerEmerald(base, 1.0, l - 1), "a higher level never costs more: " + base);
                check(units * (100 - BondPolicy.priceOff(l)) <= base * 100, "never more than the discount: " + base);
            }
        }

        // Speed: exact over many blocks, although a tick cannot be split
        check(total(5, 0, 100) == 500, "a stranger's time is unchanged");
        check(Math.abs(total(5, 1, 1100) - 5000) <= 1, "10% faster also at 5 ticks a block");
        check(Math.abs(total(5, 4, 1400) - 5000) <= 1, "40% faster at 5 ticks a block");
        check(Math.abs(total(24, 4, 140) - 2400) <= 1, "40% faster at 24 ticks a block");
        check(total(1, 4, 100) == 100, "what breaks at once stays one tick");
        check(total(0, 4, 100) == 0, "no work, no time");
        check(total(2, 4, 140) == 200, "two ticks still get faster");

        // Dorin's own pickaxe
        String stone = "minecraft:stone";
        double[] speeds = {6.0, 16.0, 18.0, 34.0, 35.0};
        for (int l = 0; l <= 4; l++) check(BondPolicy.pickaxeSpeed(l, stone) == speeds[l], "pickaxe speed at level " + l);
        check(BondPolicy.pickaxeSpeed(4, "minecraft:dirt") == 1.0, "a pickaxe is no shovel");

        // Bram: the better of what he was hired with and what he brings for a friend
        check(H6BramPolicy.TOOL_EFFICIENCY.length == 5, "one set of tools for each level");
        check(Math.max(H6BramPolicy.toolLevel("grandmaster"), BondPolicy.level(32)) == 3, "a low level takes no tool away");
        check(Math.max(H6BramPolicy.toolLevel("apprentice"), BondPolicy.level(1024)) == 4, "sworn: netherite, whatever the rank");

        System.out.println("BondPolicyTest passed: " + passed + " checks");
    }
}
