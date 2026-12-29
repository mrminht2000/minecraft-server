package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

/**
 * Pure Java RED->GREEN tests for H0.2 Navigator policy (zero Minecraft dependencies).
 */
public final class H0NavigatorPolicyTest {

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

    private static void checkMove(String name, float forward, float strafe, float[] got) {
        check(name, got[0] == forward && got[1] == strafe);
    }

    public static void main(String[] args) {
        // 1. Multi-leg slicing: 32..48 block legs
        double[] shortGoal = H0NavigatorPolicy.computeSubGoal(0, 64, 0, 20, 64, 0, 40.0);
        checkEq("short_goal_direct_x", 20.0, shortGoal[0]);
        checkEq("short_goal_direct_z", 0.0, shortGoal[2]);

        double[] longGoal = H0NavigatorPolicy.computeSubGoal(0, 64, 0, 200, 64, 0, 40.0);
        check("long_goal_leg_min_32", Math.hypot(longGoal[0], longGoal[2]) >= 32.0);
        check("long_goal_leg_max_48", Math.hypot(longGoal[0], longGoal[2]) <= 48.0);
        check("long_goal_direction", longGoal[0] > 39.9 && Math.abs(longGoal[2]) < 0.01);

        double[] diagGoal = H0NavigatorPolicy.computeSubGoal(10, 64, 10, 110, 64, 110, 44.0);
        double diagDist = Math.hypot(diagGoal[0] - 10.0, diagGoal[2] - 10.0);
        check("diag_leg_clamped", diagDist >= 32.0 && diagDist <= 48.0);

        double[] clampedSmall = H0NavigatorPolicy.computeSubGoal(0, 64, 0, 200, 64, 0, 10.0);
        check("leg_min_clamped_to_32", Math.hypot(clampedSmall[0], clampedSmall[2]) >= 31.99);
        double[] clampedBig = H0NavigatorPolicy.computeSubGoal(0, 64, 0, 200, 64, 0, 99.0);
        check("leg_max_clamped_to_48", Math.hypot(clampedBig[0], clampedBig[2]) <= 48.01);

        // 2. Shared global per-tick A* node budget
        H0NavigatorPolicy.TickNodeBudget budget = new H0NavigatorPolicy.TickNodeBudget(1200);
        check("budget_first_npc_allowed", budget.tryConsume(100L, 500));
        check("budget_second_npc_allowed", budget.tryConsume(100L, 600));
        check("budget_third_npc_denied", !budget.tryConsume(100L, 200));
        checkEq("budget_remaining_100", 100, budget.remaining(100L));
        check("budget_exact_fit_allowed", budget.tryConsume(100L, 100));
        check("budget_exhausted_denied", !budget.tryConsume(100L, 1));
        check("budget_resets_next_tick", budget.tryConsume(101L, 1200));
        checkEq("budget_zero_after_full_tick", 0, budget.remaining(101L));
        check("budget_rejects_negative", !budget.tryConsume(102L, -5));

        // 3. Transport selection (out of combat vs entering combat)
        checkEq("swim_short_water",
                H0NavigatorPolicy.TransportMode.SWIM,
                H0NavigatorPolicy.chooseTransport(12.0, true, true, false, false, false, false, false, false));
        checkEq("boat_long_open_water",
                H0NavigatorPolicy.TransportMode.BOAT,
                H0NavigatorPolicy.chooseTransport(20.0, true, true, false, false, false, false, false, false));
        checkEq("boat_closed_water_falls_back_swim",
                H0NavigatorPolicy.TransportMode.SWIM,
                H0NavigatorPolicy.chooseTransport(25.0, true, false, false, false, false, false, false, false));
        checkEq("horse_flat_land_48m_with_mount",
                H0NavigatorPolicy.TransportMode.HORSE,
                H0NavigatorPolicy.chooseTransport(60.0, false, false, true, true, false, false, false, false));
        checkEq("foot_if_not_flat_land",
                H0NavigatorPolicy.TransportMode.FOOT,
                H0NavigatorPolicy.chooseTransport(60.0, false, false, false, true, false, false, false, false));
        checkEq("foot_if_no_mount_unlocked",
                H0NavigatorPolicy.TransportMode.FOOT,
                H0NavigatorPolicy.chooseTransport(60.0, false, false, true, false, false, false, false, false));
        checkEq("elytra_kestrel_96m_open_sky",
                H0NavigatorPolicy.TransportMode.ELYTRA,
                H0NavigatorPolicy.chooseTransport(120.0, false, false, false, true, true, true, true, false));
        checkEq("elytra_blocked_no_sky",
                H0NavigatorPolicy.TransportMode.HORSE,
                H0NavigatorPolicy.chooseTransport(120.0, false, false, true, true, true, false, true, false));
        checkEq("elytra_blocked_no_landing",
                H0NavigatorPolicy.TransportMode.FOOT,
                H0NavigatorPolicy.chooseTransport(120.0, false, false, false, false, true, true, false, false));
        checkEq("combat_forces_dismount_temp_boat",
                true,
                H0NavigatorPolicy.shouldDismountForCombat(true, true, false));
        checkEq("combat_keeps_warhorse",
                false,
                H0NavigatorPolicy.shouldDismountForCombat(true, false, true));
        checkEq("combat_transport_stays_foot",
                H0NavigatorPolicy.TransportMode.FOOT,
                H0NavigatorPolicy.chooseTransport(120.0, true, true, true, true, true, true, true, true));

        // 4. 5-tier stuck escalation (<= 200 ticks / 10s total, honors blink cooldown)
        checkEq("not_stuck_under_30_ticks",
                H0NavigatorPolicy.UnstuckTier.NONE,
                H0NavigatorPolicy.selectUnstuckTier(25, 0, true, false));
        checkEq("tier1_repath_at_30t",
                H0NavigatorPolicy.UnstuckTier.REPATH_AVOID,
                H0NavigatorPolicy.selectUnstuckTier(30, 0, true, false));
        checkEq("tier2_jump_open_door_after_t1",
                H0NavigatorPolicy.UnstuckTier.JUMP_OPEN_DOOR,
                H0NavigatorPolicy.selectUnstuckTier(60, 1, true, false));
        checkEq("tier3_temp_block_after_t2",
                H0NavigatorPolicy.UnstuckTier.TEMP_BLOCK,
                H0NavigatorPolicy.selectUnstuckTier(90, 2, true, false));
        checkEq("tier4_waits_if_blink_on_cd",
                H0NavigatorPolicy.UnstuckTier.NONE,
                H0NavigatorPolicy.selectUnstuckTier(130, 3, false, false));
        checkEq("tier4_path_blink_when_ready",
                H0NavigatorPolicy.UnstuckTier.PATH_BLINK,
                H0NavigatorPolicy.selectUnstuckTier(130, 3, true, false));
        checkEq("tier5_rescue_blink_at_200t_cap",
                H0NavigatorPolicy.UnstuckTier.RESCUE_BLINK,
                H0NavigatorPolicy.selectUnstuckTier(200, 4, false, false));
        checkEq("tier5_forces_rescue_even_from_lower_tier_at_200t",
                H0NavigatorPolicy.UnstuckTier.RESCUE_BLINK,
                H0NavigatorPolicy.selectUnstuckTier(200, 1, false, false));
        checkEq("tier5_respects_already_rescued_wait",
                H0NavigatorPolicy.UnstuckTier.NONE,
                H0NavigatorPolicy.selectUnstuckTier(205, 5, true, false));
        check("total_stuck_cap_is_200_ticks", H0NavigatorPolicy.MAX_STUCK_TICKS == 200L);
        check("tier_window_is_30_ticks", H0NavigatorPolicy.STUCK_STEP_TICKS == 30L);

        // 5. Door / fence gate auto-close scheduler
        H0NavigatorPolicy.DoorCloseTracker tracker = new H0NavigatorPolicy.DoorCloseTracker(20L);
        tracker.recordOpened("overworld", 10, 64, 12, 100L);
        tracker.recordOpened("overworld", 10, 64, 12, 105L); // deduplicates & extends
        checkEq("door_not_due_at_120", 0, tracker.drainDue(120L).size());
        List<H0NavigatorPolicy.DoorKey> due = tracker.drainDue(125L);
        checkEq("door_due_at_125", 1, due.size());
        checkEq("door_due_x", 10, due.get(0).x());
        checkEq("door_due_z", 12, due.get(0).z());
        checkEq("door_drained_empty", 0, tracker.drainDue(200L).size());

        // 6. Temporary mount cleanup marker
        check("temp_mount_tag_matches_spec", "mc1_mount".equals(H0NavigatorPolicy.TEMP_MOUNT_TAG));

        // 7. Stair/ladder/trapdoor vertical move cost helpers
        check("ladder_climbable_cost_finite", H0NavigatorPolicy.climbableStepCost(true) < 5.0);
        check("non_climbable_rejected", Double.isInfinite(H0NavigatorPolicy.climbableStepCost(false)));

        // 8. A6: repath pacing — "no path" must wait as well
        check("fresh_state_paths_at_once", H0NavigatorPolicy.shouldRepath(true, true, 100L, 7));
        for (int salt = -20; salt <= 20; salt++) {
            check("empty_result_waits_at_least_12", !H0NavigatorPolicy.shouldRepath(true, true, 11L, salt));
            check("empty_result_retries_by_20", H0NavigatorPolicy.shouldRepath(true, false, 20L, salt));
        }
        check("empty_retry_is_staggered", H0NavigatorPolicy.shouldRepath(true, false, 12L, 0)
                && !H0NavigatorPolicy.shouldRepath(true, false, 12L, 8));
        check("moving_goal_waits_5", !H0NavigatorPolicy.shouldRepath(false, true, 4L, 0));
        check("moving_goal_repaths_at_5", H0NavigatorPolicy.shouldRepath(false, true, 5L, 0));
        check("steady_goal_waits_12", !H0NavigatorPolicy.shouldRepath(false, false, 11L, 0));
        check("steady_goal_repaths_at_12", H0NavigatorPolicy.shouldRepath(false, false, 12L, 0));

        // 9. What legs can do: a block is climbed, a fence is not; gaps are jumped, lava only when it is one block wide
        check("full_block_is_a_step", H0NavigatorPolicy.canRise(64.0, 65.0));
        check("fence_is_not_a_step", !H0NavigatorPolicy.canRise(64.0, 65.5));
        check("fence_from_a_slab_or_block_is_a_step", H0NavigatorPolicy.canRise(64.5, 65.5) && H0NavigatorPolicy.canRise(65.0, 65.5));
        check("wider_gap_costs_more", H0NavigatorPolicy.leapCost(1, false) < H0NavigatorPolicy.leapCost(2, false)
                && H0NavigatorPolicy.leapCost(2, false) < H0NavigatorPolicy.leapCost(3, false));
        check("no_leap_over_four", Double.isInfinite(H0NavigatorPolicy.leapCost(4, false)));
        check("lava_one_block_only", !Double.isInfinite(H0NavigatorPolicy.leapCost(1, true))
                && Double.isInfinite(H0NavigatorPolicy.leapCost(2, true)));

        // 10. Circling an enemy beside lava: other side, straight, sideways, stand still
        checkMove("safe_as_wanted", 0.8f, 0.9f, H0NavigatorPolicy.safeMove(0.8f, 0.9f, new boolean[]{false, true, true, true}));
        checkMove("other_side", 0.8f, -0.9f, H0NavigatorPolicy.safeMove(0.8f, 0.9f, new boolean[]{true, false, false, false}));
        checkMove("straight", 0.8f, 0.0f, H0NavigatorPolicy.safeMove(0.8f, 0.9f, new boolean[]{true, true, false, false}));
        checkMove("sideways", 0.0f, 0.9f, H0NavigatorPolicy.safeMove(0.8f, 0.9f, new boolean[]{true, true, true, false}));
        checkMove("stand_still", 0.0f, 0.0f, H0NavigatorPolicy.safeMove(0.8f, 0.0f, new boolean[]{true, false, false, false}));

        // 11. Lost in a cave: no nearer to the goal, whatever he and the goal do
        H0NavigatorPolicy.LostMeter lost = new H0NavigatorPolicy.LostMeter();
        for (int t = 0; t < 120; t++) lost.update(Math.sin(t * 0.1) * 5.0, -15.0, 0.0, 0.0, 0.0, 0.0);
        check("pacing_below_the_goal_is_lost", lost.ticks() >= H0NavigatorPolicy.LOST_TICKS);
        lost.update(0.0, -12.0, 0.0, 0.0, 0.0, 0.0);
        check("three_blocks_nearer_is_progress", lost.ticks() == 0);
        lost.reset();
        for (int t = 0; t < 300; t++) lost.update(0.0, 0.0, 0.0, 10.0 + t * 0.2, 0.0, 0.0);
        check("a_goal_that_walks_away_does_not_count", lost.ticks() == 0);
        for (int t = 0; t < 40; t++) lost.update(0.0, 0.0, 0.0, 69.8, 0.0, 0.0);
        check("it_counts_once_the_goal_stands", lost.ticks() >= 39);
        lost.update(0.0, 0.0, 0.0, 66.0, 0.0, 0.0);
        check("a_goal_that_comes_back_is_no_progress", lost.ticks() >= 39);
        lost.update(0.0, 0.0, 0.0, -20.0, 0.0, 0.0);
        check("another_goal_starts_again", lost.ticks() == 0);
        check("seek_when_lost_or_stuck", H0NavigatorPolicy.shouldSeekWayOut(100, 0, 600) && H0NavigatorPolicy.shouldSeekWayOut(0, 60, 600)
                && !H0NavigatorPolicy.shouldSeekWayOut(99, 59, 600) && !H0NavigatorPolicy.shouldSeekWayOut(400, 200, 599));
        check("climb_two_to_forty", Double.isInfinite(H0NavigatorPolicy.climbCost(1)) && Double.isInfinite(H0NavigatorPolicy.climbCost(41))
                && H0NavigatorPolicy.climbCost(20) < H0NavigatorPolicy.climbCost(30));
        check("seekers_share_the_budget", H0NavigatorPolicy.wayOutShare(0, 1000) == 500 && H0NavigatorPolicy.wayOutShare(12, 1000) == 83
                && H0NavigatorPolicy.wayOutShare(3, 20) == 20);
        check("big_search_leaves_room_for_the_others", H0NavigatorPolicy.WAY_OUT_TICK_BUDGET * 2 < H0NavigatorPolicy.DEFAULT_TICK_NODE_BUDGET);

        System.out.println("PASS: H0NavigatorPolicyTest (" + passed + " assertions)");
    }
}
