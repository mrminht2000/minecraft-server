package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Random;

/**
 * Pure Java RED->GREEN tests for H0.3 / H0.4 worker contract, pay-chest, rotate/multiple scheduler,
 * MSPT load brake, and ItemEscrow conservation rules (zero Minecraft dependencies).
 */
public final class H0WorkerPolicyTest {

    private static int passed = 0;

    private static void check(String name, boolean cond) {
        if (!cond) {
            throw new AssertionError("FAIL: " + name);
        }
        passed++;
    }

    private static void checkEq(String name, Object expected, Object actual) {
        if (expected == null ? actual != null : !expected.equals(actual)) {
            throw new AssertionError("FAIL: " + name + " expected=" + expected + " actual=" + actual);
        }
        passed++;
    }

    public static void main(String[] args) {
        // 0. Contract ID must be Brigadier StringArgumentType.word()-safe (no colons!)
        checkEq("contract_id_word_safe", "mira-alice", H0WorkerPolicy.contractId("Mira", "Alice"));
        check("contract_id_no_colon", !H0WorkerPolicy.contractId("Mira", "Alice").contains(":"));
        check("contract_id_word_chars", H0WorkerPolicy.contractId("Tomas", "Player_01").matches("[a-z0-9_-]+"));

        // 1. Wage & Emerald Block deduction (exact conservation)
        H0WorkerPolicy.PayState ps = new H0WorkerPolicy.PayState(0, 0, 0);
        H0WorkerPolicy.ChestInv chest = new H0WorkerPolicy.ChestInv(3, 1); // 3E + 1 Block (= 12E total)
        int startTotal = chest.totalEmeralds() + ps.creditBalance;
        check("deduct_1_from_loose", H0WorkerPolicy.deductOneEmerald(chest, ps));
        checkEq("after_1_loose_em", 2, chest.looseEmeralds);
        checkEq("after_1_credits_0", 0, ps.creditBalance);
        check("deduct_2_from_loose", H0WorkerPolicy.deductOneEmerald(chest, ps));
        check("deduct_3_from_loose", H0WorkerPolicy.deductOneEmerald(chest, ps));
        checkEq("loose_empty", 0, chest.looseEmeralds);
        // Next deduction breaks 1 Block -> +9 credits -> -1 -> 8 credits!
        check("deduct_4_breaks_block", H0WorkerPolicy.deductOneEmerald(chest, ps));
        checkEq("blocks_empty", 0, chest.emeraldBlocks);
        checkEq("credits_8_after_block_break", 8, ps.creditBalance);
        checkEq("total_wages_recorded_4", 4, ps.wagesPaid);
        checkEq("conservation_simple", startTotal, chest.totalEmeralds() + ps.creditBalance + ps.wagesPaid);

        // Drain remaining 8 credits, then 13th deduction must fail cleanly with zero negative balance
        for (int i = 0; i < 8; i++) {
            check("drain_credit_" + i, H0WorkerPolicy.deductOneEmerald(chest, ps));
        }
        check("deduct_when_empty_fails", !H0WorkerPolicy.deductOneEmerald(chest, ps));
        checkEq("balance_never_negative", 0, ps.creditBalance);
        checkEq("wages_capped_at_12", 12, ps.wagesPaid);

        // 2. 1,000 randomized deductions interleaved with deposits/withdrawals
        Random rng = new Random(42L);
        H0WorkerPolicy.ChestInv rChest = new H0WorkerPolicy.ChestInv(20, 5);
        H0WorkerPolicy.PayState rPay = new H0WorkerPolicy.PayState(0, 0, 0);
        int netExternal = rChest.totalEmeralds();
        for (int step = 0; step < 1000; step++) {
            int action = rng.nextInt(10);
            if (action < 6) {
                H0WorkerPolicy.deductOneEmerald(rChest, rPay);
            } else if (action < 8) {
                int addE = rng.nextInt(4);
                int addB = rng.nextInt(2);
                rChest.looseEmeralds += addE;
                rChest.emeraldBlocks += addB;
                netExternal += addE + addB * 9;
            } else {
                int takeE = Math.min(rChest.looseEmeralds, rng.nextInt(3));
                rChest.looseEmeralds -= takeE;
                netExternal -= takeE;
            }
            check("rand_non_negative_step_" + step, rPay.creditBalance >= 0 && rChest.looseEmeralds >= 0 && rChest.emeraldBlocks >= 0);
            int curTotal = rChest.totalEmeralds() + rPay.creditBalance + rPay.wagesPaid;
            checkEq("rand_conservation_step_" + step, netExternal, curTotal);
        }

        // 3. Low-balance warning (10m once), 7-real-day auto-end, 3 chest+sign kits/day
        check("low_bal_triggers_once", H0WorkerPolicy.shouldWarnLowBalance(2, 10.0, false));
        check("low_bal_suppressed_second_time", !H0WorkerPolicy.shouldWarnLowBalance(2, 10.0, true));
        check("low_bal_silent_when_plenty", !H0WorkerPolicy.shouldWarnLowBalance(120, 10.0, false));
        long sevenDaysMs = 7L * 24L * 3600L * 1000L;
        check("unpaid_6d_stays_alive", !H0WorkerPolicy.isUnpaidExpired(1000L, 1000L + sevenDaysMs - 1L));
        check("unpaid_7d_expires", H0WorkerPolicy.isUnpaidExpired(1000L, 1000L + sevenDaysMs));
        check("kit_limit_allows_1_to_3", H0WorkerPolicy.canIssuePayChestKit(0) && H0WorkerPolicy.canIssuePayChestKit(2));
        check("kit_limit_blocks_4th", !H0WorkerPolicy.canIssuePayChestKit(3));

        // 4. Multiple multiplier math (floor units/E, ceil trip price, downward-only on quit)
        checkEq("mult_0_existing_is_1x", 1.0, H0WorkerPolicy.priceMultiplier(0, 50));
        checkEq("mult_1_existing_is_1_5x", 1.5, H0WorkerPolicy.priceMultiplier(1, 50));
        checkEq("mult_2_existing_is_2x", 2.0, H0WorkerPolicy.priceMultiplier(2, 50));
        checkEq("units_128_at_1x", 128, H0WorkerPolicy.effectiveUnitsPerEmerald(128, 1.0));
        checkEq("units_128_at_1_5x_is_85", 85, H0WorkerPolicy.effectiveUnitsPerEmerald(128, 1.5));
        checkEq("units_128_at_2x_is_64", 64, H0WorkerPolicy.effectiveUnitsPerEmerald(128, 2.0));
        checkEq("units_floor_never_zero", 1, H0WorkerPolicy.effectiveUnitsPerEmerald(1, 5.0));
        checkEq("trip_price_ceil_1_5x", 5, H0WorkerPolicy.effectiveTripCost(3, 1.5)); // 4.5 -> 5
        checkEq("trip_price_1x", 3, H0WorkerPolicy.effectiveTripCost(3, 1.0));
        checkEq("recalc_only_decreases", 1.0, H0WorkerPolicy.recalcDownwardOnly(1.5, 1.0));
        checkEq("recalc_never_increases", 1.5, H0WorkerPolicy.recalcDownwardOnly(1.5, 2.0));

        // 5. MSPT load brake & extra-worker spawn gate (35 / 45 for 30s / < 40)
        check("extra_allowed_at_35", H0WorkerPolicy.canSpawnExtraWorker(35.0, 35.0, 1, 2, 2, 6));
        check("extra_blocked_at_36_queues_rotate", !H0WorkerPolicy.canSpawnExtraWorker(36.0, 35.0, 1, 2, 2, 6));
        check("extra_blocked_at_type_cap", !H0WorkerPolicy.canSpawnExtraWorker(20.0, 35.0, 2, 2, 2, 6));
        check("extra_blocked_at_global_cap", !H0WorkerPolicy.canSpawnExtraWorker(20.0, 35.0, 1, 2, 6, 6));
        checkEq("brake_hold_below_30s", H0WorkerPolicy.BrakeAction.NONE, H0WorkerPolicy.updateMsptBrake(46.0, 29_999L, false));
        checkEq("brake_pause_at_30s_above_45", H0WorkerPolicy.BrakeAction.PAUSE_EXTRA_THEN_FARTHEST, H0WorkerPolicy.updateMsptBrake(46.0, 30_000L, false));
        checkEq("brake_stay_paused_at_42", H0WorkerPolicy.BrakeAction.STAY_PAUSED, H0WorkerPolicy.updateMsptBrake(42.0, 40_000L, true));
        checkEq("brake_resume_below_40", H0WorkerPolicy.BrakeAction.RESUME, H0WorkerPolicy.updateMsptBrake(39.9, 5_000L, true));

        // 6. Rotate scheduler: 3 owners, 5m turn -> all 3 served within 12m; early switch when idle; queue ETA
        List<H0WorkerPolicy.RotateSlot> slots = new ArrayList<>();
        slots.add(new H0WorkerPolicy.RotateSlot("alice", true, true));
        slots.add(new H0WorkerPolicy.RotateSlot("bob", true, true));
        slots.add(new H0WorkerPolicy.RotateSlot("carol", true, true));
        H0WorkerPolicy.RotateScheduler rot = new H0WorkerPolicy.RotateScheduler(5 * 60_000L);
        long t = 0L;
        List<String> served = new ArrayList<>();
        for (int min = 0; min <= 12; min++) {
            long now = t + min * 60_000L;
            String cur = rot.pickActive(slots, now);
            if (cur != null && (served.isEmpty() || !served.get(served.size() - 1).equals(cur))) {
                served.add(cur);
            }
        }
        check("rotate_serves_all_3_in_12m", served.contains("alice") && served.contains("bob") && served.contains("carol"));
        // Queue position & ETA while alice active on a fresh scheduler at t=0
        H0WorkerPolicy.RotateScheduler rot2 = new H0WorkerPolicy.RotateScheduler(5 * 60_000L);
        checkEq("fresh_active_alice", "alice", rot2.pickActive(slots, 0L));
        checkEq("queue_pos_bob_1", 1, rot2.queuePosition(slots, "bob"));
        checkEq("queue_pos_carol_2", 2, rot2.queuePosition(slots, "carol"));
        check("queue_eta_carol_positive", rot2.etaMinutes(slots, "carol", 60_000L) >= 5);
        // Early switch when alice runs out of work
        slots.get(0).hasWork = false;
        checkEq("rotate_switches_early_when_idle", "bob", rot2.pickActive(slots, 1000L));

        // 7. Live mode switch multiple -> rotate merges without losing balance
        checkEq("switch_to_rotate_resets_mult_to_1", 1.0, H0WorkerPolicy.multiplierAfterModeSwitch("rotate", 2.0));
        checkEq("stay_multiple_keeps_mult", 2.0, H0WorkerPolicy.multiplierAfterModeSwitch("multiple", 2.0));

        // 8. Pure escrow component-preservation accounting
        H0WorkerPolicy.EscrowCounter ec = new H0WorkerPolicy.EscrowCounter();
        ec.add("minecraft:diamond_pickaxe#eff5", 1);
        ec.add("minecraft:cobblestone", 64);
        ec.add("minecraft:cobblestone", 32);
        checkEq("escrow_total_count", 97, ec.totalCount());
        checkEq("escrow_pickaxe_component", 1, ec.countOf("minecraft:diamond_pickaxe#eff5"));
        checkEq("escrow_cobble_merged", 96, ec.countOf("minecraft:cobblestone"));
        check("escrow_take_ok", ec.take("minecraft:cobblestone", 50));
        check("escrow_take_over_fails", !ec.take("minecraft:cobblestone", 50));
        checkEq("escrow_cobble_rem_46", 46, ec.countOf("minecraft:cobblestone"));

        // 9. Config clamping (rotate minutes 5..240, extra percent 0..500)
        checkEq("clamp_rot_min", 5, H0WorkerPolicy.clampRotateMinutes(1));
        checkEq("clamp_rot_max", 240, H0WorkerPolicy.clampRotateMinutes(999));
        checkEq("clamp_extra_min", 0, H0WorkerPolicy.clampExtraPercent(-10));
        checkEq("clamp_extra_max", 500, H0WorkerPolicy.clampExtraPercent(900));

        System.out.println("PASS: H0WorkerPolicyTest (" + passed + " assertions)");
    }
}
