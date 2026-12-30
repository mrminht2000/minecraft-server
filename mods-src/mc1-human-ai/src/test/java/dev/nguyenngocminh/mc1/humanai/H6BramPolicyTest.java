package dev.nguyenngocminh.mc1.humanai;

/** Standalone pure-Java unit test suite for H6BramPolicy. */
public final class H6BramPolicyTest {
    private static int passed = 0;

    private static void check(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError("FAIL: " + msg);
        }
        passed++;
    }

    public static void main(String[] args) {
        check(H6BramPolicy.canBeFree("FLATTEN") && H6BramPolicy.canBeFree("blueprint") && H6BramPolicy.canBeFree("bridge"), "building may be free");
        check(!H6BramPolicy.canBeFree("MOVE") && !H6BramPolicy.canBeFree("") && !H6BramPolicy.canBeFree(null), "nothing else is");

        // 1. Zero / negative fee is a no-op success
        H0WorkerPolicy.ChestInv zSnap = new H0WorkerPolicy.ChestInv(3, 1);
        H0WorkerPolicy.PayState zPay = new H0WorkerPolicy.PayState(5, 2, 0);
        check(H6BramPolicy.deductFlatFeeFromChest(zSnap, zPay, 0), "zero fee returns true");
        check(zSnap.looseEmeralds == 3 && zSnap.emeraldBlocks == 1 && zPay.creditBalance == 5 && zPay.wagesPaid == 2,
                "zero fee does not mutate state");
        check(!H6BramPolicy.deductFlatFeeFromChest(null, zPay, 5), "null snap returns false");
        check(!H6BramPolicy.deductFlatFeeFromChest(zSnap, null, 5), "null pay returns false");

        // 2. Credit-only payment
        H0WorkerPolicy.ChestInv cSnap = new H0WorkerPolicy.ChestInv(0, 0);
        H0WorkerPolicy.PayState cPay = new H0WorkerPolicy.PayState(20, 0, 0);
        check(H6BramPolicy.deductFlatFeeFromChest(cSnap, cPay, 12), "credit-only fee succeeds");
        check(cPay.creditBalance == 8 && cPay.wagesPaid == 12, "credit-only updates balance and wagesPaid");

        // 3. Loose-only payment
        H0WorkerPolicy.ChestInv lSnap = new H0WorkerPolicy.ChestInv(15, 0);
        H0WorkerPolicy.PayState lPay = new H0WorkerPolicy.PayState(0, 3, 0);
        check(H6BramPolicy.deductFlatFeeFromChest(lSnap, lPay, 10), "loose-only fee succeeds");
        check(lSnap.looseEmeralds == 5 && lSnap.emeraldBlocks == 0 && lPay.creditBalance == 0 && lPay.wagesPaid == 13,
                "loose-only deducts exact emeralds");

        // 4. Block-only payment credits exact change
        H0WorkerPolicy.ChestInv bSnap = new H0WorkerPolicy.ChestInv(0, 2);
        H0WorkerPolicy.PayState bPay = new H0WorkerPolicy.PayState(0, 0, 0);
        check(H6BramPolicy.deductFlatFeeFromChest(bSnap, bPay, 14), "block-only fee 14 from 2 blocks succeeds");
        check(bSnap.emeraldBlocks == 0 && bSnap.looseEmeralds == 0 && bPay.creditBalance == 4 && bPay.wagesPaid == 14,
                "block-only credits 4 change to creditBalance");

        // 5. Mixed credit + loose + blocks
        H0WorkerPolicy.ChestInv mSnap = new H0WorkerPolicy.ChestInv(3, 2); // 21E
        H0WorkerPolicy.PayState mPay = new H0WorkerPolicy.PayState(2, 1, 0); // 2E credit -> total 23E
        check(H6BramPolicy.deductFlatFeeFromChest(mSnap, mPay, 20), "mixed fee 20 from 2+3+18 succeeds");
        // credit 2 -> 0 (rem 18), loose 3 -> 0 (rem 15), blocks needed = 2 (18E) -> 3 change
        check(mSnap.looseEmeralds == 0 && mSnap.emeraldBlocks == 0 && mPay.creditBalance == 3 && mPay.wagesPaid == 21,
                "mixed payment consumes credit, loose, blocks and credits exact change");

        // 6. Insufficient funds leaves state untouched
        H0WorkerPolicy.ChestInv iSnap = new H0WorkerPolicy.ChestInv(2, 1); // 11E
        H0WorkerPolicy.PayState iPay = new H0WorkerPolicy.PayState(3, 7, 0); // 14E total
        check(!H6BramPolicy.deductFlatFeeFromChest(iSnap, iPay, 15), "insufficient funds returns false");
        check(iSnap.looseEmeralds == 2 && iSnap.emeraldBlocks == 1 && iPay.creditBalance == 3 && iPay.wagesPaid == 7,
                "insufficient funds does not mutate snap or pay");

        // 7. Refund flat fee
        H6BramPolicy.refundFlatFee(bPay, 14);
        check(bPay.creditBalance == 18 && bPay.wagesPaid == 0, "refund restores credit and reduces wagesPaid");
        H6BramPolicy.refundFlatFee(bPay, 5);
        check(bPay.creditBalance == 23 && bPay.wagesPaid == 0, "refund clamps wagesPaid at 0");
        H6BramPolicy.refundFlatFee(bPay, 0);
        check(bPay.creditBalance == 23, "zero refund is a no-op");

        // 8. Offline idle logout policy
        check(!H6BramPolicy.isRegionTooLarge(false, 96, 72, 96) && H6BramPolicy.isRegionTooLarge(false, 97, 1, 1)
                && H6BramPolicy.isRegionTooLarge(false, 1, 73, 1), "building area up to 96x72x96");
        check(!H6BramPolicy.isRegionTooLarge(true, 32, 24, 32) && H6BramPolicy.isRegionTooLarge(true, 33, 1, 1), "moving keeps 32x24x32");
        check(!H6BramPolicy.isTooManyOps(false, 80_000) && H6BramPolicy.isTooManyOps(false, 80_001)
                && H6BramPolicy.isTooManyOps(true, 6_001), "80,000 blocks to build, 6,000 to move");
        check(H6BramPolicy.flattenTop(63, 63) == 71 && H6BramPolicy.flattenTop(63, 64) == 64
                && H6BramPolicy.flattenTop(63, 67) == 67, "corners on the ground take in the hill");
        check("medium_house_2".equals(H6BramPolicy.blueprintSlug("Medium House 2.nbt"))
                && "windmill".equals(H6BramPolicy.blueprintSlug("windmill")) && H6BramPolicy.blueprintSlug("../").isEmpty(),
                "file names with spaces and capitals can be asked for");
        check(!H6BramPolicy.shouldLogoutIdleBram(false, false, false, 1000L), "flag off never logs out");
        check(!H6BramPolicy.shouldLogoutIdleBram(true, true, false, 1000L), "active job keeps Bram online offline");
        check(!H6BramPolicy.shouldLogoutIdleBram(true, false, true, 1000L), "owner online keeps Bram online");
        check(!H6BramPolicy.shouldLogoutIdleBram(true, false, false, H6BramPolicy.OFFLINE_IDLE_LOGOUT_TICKS - 1),
                "below grace period stays online");
        check(H6BramPolicy.shouldLogoutIdleBram(true, false, false, H6BramPolicy.OFFLINE_IDLE_LOGOUT_TICKS),
                "at grace period logs out when idle and owner offline");

        // 8b. A cancelled job returns its unbuilt share; only a saved, waiting job of an offline owner steps aside
        check(H6BramPolicy.unbuiltShare(0, 55_431) == 10_000 && H6BramPolicy.unbuiltShare(5, 20) == 7_500, "unbuilt share is refunded");
        check(H6BramPolicy.unbuiltShare(80_000, 80_000) == 0 && H6BramPolicy.unbuiltShare(9, 7) == 0 && H6BramPolicy.unbuiltShare(0, 0) == 0,
                "nothing back for a finished or empty job");
        check(H6BramPolicy.canParkJob(true, true, false, false, false), "waiting job of an absent owner is parked");
        check(!H6BramPolicy.canParkJob(false, true, false, false, false), "v1 never parks");
        check(!H6BramPolicy.canParkJob(true, false, false, false, false), "a running job is never interrupted");
        check(!H6BramPolicy.canParkJob(true, true, true, false, false), "a job not on disk yet is not parked");
        check(!H6BramPolicy.canParkJob(true, true, false, true, false), "own job stays: resume or cancel it");
        check(!H6BramPolicy.canParkJob(true, true, false, false, true), "an online owner keeps his turn");
        check(!H6BramPolicy.isFarFromSite(true, 48.0) && H6BramPolicy.isFarFromSite(true, 48.1),
                "more than 48 blocks away counts as far");
        check(H6BramPolicy.isFarFromSite(false, 1.0), "another dimension is always far");

        // 9. Approach ground Y
        check(H6BramPolicy.computeApproachGroundY(70, new boolean[]{true, false, true}) == 70, "ground level stays 70");
        check(H6BramPolicy.computeApproachGroundY(78, new boolean[]{false, false, false, true, true}) == 75,
                "roof level snaps down to first walkable floor");
        check(H6BramPolicy.computeApproachGroundY(80, new boolean[]{false, false}) == 80, "none walkable falls back to goalY");
        check(H6BramPolicy.computeApproachGroundY(80, null) == 80, "null array falls back to goalY");

        // 10. Scaffolding reach gate (no walk-off loop when hDist > op reach)
        check(!H6BramPolicy.shouldClimbScaffolding(5.0, 5.0), "hDist 5.0 > 4.5 does not climb scaffolding");
        check(H6BramPolicy.shouldClimbScaffolding(4.5, 3.3), "hDist 4.5 and vDiff 3.3 climbs scaffolding");
        check(!H6BramPolicy.shouldClimbScaffolding(2.0, 3.0), "vDiff 3.0 <= 3.2 does not climb scaffolding");

        // 11. Builder v2 blink trigger
        check(!H6BramPolicy.shouldTriggerBuilderBlink(50, 120, false), "cooldown blocks builder blink");
        check(H6BramPolicy.shouldTriggerBuilderBlink(HpBlinkPolicy.NAV_STUCK_MIN_TICKS, 0, true),
                "stuckTicks triggers builder blink when ready");
        check(H6BramPolicy.shouldTriggerBuilderBlink(0, H6BramPolicy.BUILDER_NO_PROGRESS_BLINK_TICKS, true),
                "stuckNoProgressTicks triggers builder blink when ready");
        check(!H6BramPolicy.shouldTriggerBuilderBlink(HpBlinkPolicy.NAV_STUCK_MIN_TICKS - 1,
                H6BramPolicy.BUILDER_NO_PROGRESS_BLINK_TICKS - 1, true),
                "below thresholds does not blink");

        // 12. Digging takes the vanilla time: dirt 0.5, stone 1.5, log 2, obsidian 50
        check(H6BramPolicy.digTicks(0.5, 6, 0, true) == 3, "dirt, iron shovel");
        check(H6BramPolicy.digTicks(0.5, 6, 3, true) == 1, "dirt breaks at once with Efficiency III");
        check(H6BramPolicy.digTicks(1.5, 6, 0, true) == 8, "stone, iron pickaxe");
        check(H6BramPolicy.digTicks(1.5, 9, 5, true) == 2, "stone, netherite Efficiency V");
        check(H6BramPolicy.digTicks(50, 8, 0, true) == 188, "obsidian, diamond pickaxe");
        check(H6BramPolicy.digTicks(1.5, 1, 5, false) == 150, "stone by hand: Efficiency does not help the wrong tool");
        check(H6BramPolicy.digTicks(0, 1, 0, true) == 1, "a flower breaks at once");
        check(H6BramPolicy.digCost(1) == 1 && H6BramPolicy.digCost(8) == 13, "a pause follows a block that took time");
        check(H6BramPolicy.toolLevel("apprentice") == 0 && H6BramPolicy.toolLevel("Grandmaster") == 3 && H6BramPolicy.toolLevel(null) == 0,
                "tools by tier");

        // 13. Only a scaffold he has left comes down
        check(!H6BramPolicy.leftScaffold(0.4, -2.0) && H6BramPolicy.leftScaffold(0, 2.6) && H6BramPolicy.leftScaffold(-3, 0), "left scaffold");

        // 14. A block that would stand in a player comes later; when only such blocks are left he waits
        check(H6BramPolicy.putsOff(true, 0, 2) && H6BramPolicy.putsOff(true, 1, 2) && !H6BramPolicy.putsOff(true, 2, 2), "puts off, then waits");
        check(!H6BramPolicy.movesAside(0, 9999) && !H6BramPolicy.movesAside(1, 199) && H6BramPolicy.movesAside(1, 200),
                "only who was asked and has not stirred for ten seconds is moved");
        for (int i = 0; i < 9; i++) {
            for (String line : java.util.List.of(H6BramPolicy.grumble(i, true), H6BramPolicy.grumble(i, false), H6BramPolicy.asideLine(i))) {
                check(line.length() <= 90 && line.chars().allMatch(ch -> ch < 128), "short and English: " + line);
            }
        }
        check(!H6BramPolicy.grumble(0, false).equals(H6BramPolicy.grumble(1, false)), "never the same twice in a row");
        check(!H6BramPolicy.putsOff(false, 0, 9), "a bridge and a moved building keep their order");

        // 15. No standing still: another place to stand after three seconds near the block, the block itself after a minute
        check(H6BramPolicy.digStandScore(6, 0, 0) < H6BramPolicy.digStandScore(2, 4, 0), "along the room, not through the floor above");
        check(H6BramPolicy.digStandScore(3, 1, 0) == 3.0 && H6BramPolicy.digStandScore(3, -1, 0) == 3.0, "one step up or down is no storey");
        check(H6BramPolicy.breaksIn(20, 6, -8) && !H6BramPolicy.breaksIn(19, 6, -8), "he breaks in after a second");
        check(!H6BramPolicy.breaksIn(900, 9, 0) && !H6BramPolicy.breaksIn(900, 2, 13), "but only near the block");
        check(!H6BramPolicy.looksForPerch(40, 2) && H6BramPolicy.looksForPerch(60, 2) && !H6BramPolicy.looksForPerch(61, 2), "perch near by");
        check(!H6BramPolicy.looksForPerch(200, 20) && H6BramPolicy.looksForPerch(400, 20), "he may walk to a far one first");
        check(!H6BramPolicy.reachesOver(1199) && H6BramPolicy.reachesOver(1200), "the last resort");
        check(H6BramPolicy.fightsNow(0) && H6BramPolicy.fightsNow(399) && !H6BramPolicy.fightsNow(400) && H6BramPolicy.fightsNow(700), "no endless fight");

        System.out.println("PASS: H6BramPolicyTest (" + passed + " assertions)");
    }
}
