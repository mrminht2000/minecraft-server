package dev.nguyenngocminh.mc1.humanai;

public final class PlayerMobCapPolicyTest {
    private static final double RANGE = 128;
    private static final int CAP = 70;
    private static int checks;

    private static void eq(Object want, Object got, String what) {
        checks++;
        if (!want.equals(got)) throw new AssertionError(what + ": want " + want + ", got " + got);
    }

    private static double[] distances(double[] at, double[]... players) {
        double[] d = new double[players.length];
        for (int i = 0; i < d.length; i++) {
            double dx = at[0] - players[i][0], dy = at[1] - players[i][1], dz = at[2] - players[i][2];
            d[i] = dx * dx + dy * dy + dz * dz;
        }
        return d;
    }

    /** Spawns at one place until there is no room left; returns how many mobs were added. */
    private static int fill(double[] at, int[] counts, double[]... players) {
        double[] d = distances(at, players);
        int n = 0;
        while (n < 1000 && PlayerMobCapPolicy.hasRoom(d, RANGE, counts, CAP)) {
            PlayerMobCapPolicy.addMob(d, RANGE, counts);
            n++;
        }
        return n;
    }

    public static void main(String[] args) {
        double[] farmer = {0, 200, 0};
        double[] farm = {0, 170, 30};
        double[] miner = {90, 20, 0};
        double[] cave = {90, 10, 40};

        int[] counts = new int[2];
        eq(70, fill(cave, counts, farmer, miner), "the caves around the miner fill up to the miner's cap");
        eq(0, counts[0], "cave mobs far below the farmer do not count for the farmer");
        eq(70, fill(farm, counts, farmer, miner), "the farm still has its whole cap");
        eq(0, fill(cave, counts, farmer, miner), "no more mobs in the caves once the miner is full");

        // The farm kills everything: the room it frees must not go to the caves.
        counts[0] = 0;
        eq(0, fill(cave, counts, farmer, miner), "an empty farm does not overfill the caves");

        int[] together = new int[3];
        eq(70, fill(farm, together, farmer, farmer, farmer), "players at one spot share one cap, as in the normal game");

        eq(false, PlayerMobCapPolicy.hasRoom(new double[]{129 * 129}, RANGE, new int[1], CAP), "out of range");
        eq(true, PlayerMobCapPolicy.hasRoom(new double[]{128 * 128}, RANGE, new int[1], CAP), "edge of the range");
        eq(false, PlayerMobCapPolicy.applies(1), "alone: normal rules");
        eq(true, PlayerMobCapPolicy.applies(2), "two players");
        eq(true, PlayerMobCapPolicy.parseEnabled(null), "default on");
        eq(true, PlayerMobCapPolicy.parseEnabled(""), "empty is on");
        eq(false, PlayerMobCapPolicy.parseEnabled(" False "), "off");
        System.out.println("PlayerMobCapPolicyTest: " + checks + " checks passed");
    }
}
