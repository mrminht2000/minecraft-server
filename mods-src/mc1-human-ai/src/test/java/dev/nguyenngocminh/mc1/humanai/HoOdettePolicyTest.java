package dev.nguyenngocminh.mc1.humanai;

import java.util.List;
import java.util.Map;
import java.util.Random;

/**
 * Pure Java tests for HO Odette Merchant Broker policy rules (zero Minecraft deps).
 */
public final class HoOdettePolicyTest {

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
        // 1. Tier validation & selection
        check("default_tiers_valid", HoOdettePolicy.validateTiers(HoOdettePolicy.DEFAULT_TIERS));
        check("reject_empty_tiers", !HoOdettePolicy.validateTiers(List.of()));
        check("reject_first_nonzero", !HoOdettePolicy.validateTiers(List.of(new HoOdettePolicy.TierSpec(1, 10, 30, 32))));
        check("reject_non_increasing", !HoOdettePolicy.validateTiers(List.of(
                new HoOdettePolicy.TierSpec(1, 0, 30, 32),
                new HoOdettePolicy.TierSpec(2, 0, 20, 64)
        )));
        check("reject_fee_91", !HoOdettePolicy.validateTiers(List.of(new HoOdettePolicy.TierSpec(1, 0, 91, 32))));
        check("reject_negative_fee", !HoOdettePolicy.validateTiers(List.of(new HoOdettePolicy.TierSpec(1, 0, -1, 32))));
        check("reject_negative_cap", !HoOdettePolicy.validateTiers(List.of(new HoOdettePolicy.TierSpec(1, 0, 10, -1))));
        check("accept_fee_0_and_90", HoOdettePolicy.validateTiers(List.of(
                new HoOdettePolicy.TierSpec(1, 0, 0, 10),
                new HoOdettePolicy.TierSpec(2, 100, 90, 0)
        )));

        checkEq("tier_0", 1, HoOdettePolicy.tierForAffinity(0, HoOdettePolicy.DEFAULT_TIERS).tier());
        checkEq("tier_499", 1, HoOdettePolicy.tierForAffinity(499, HoOdettePolicy.DEFAULT_TIERS).tier());
        checkEq("tier_500", 2, HoOdettePolicy.tierForAffinity(500, HoOdettePolicy.DEFAULT_TIERS).tier());
        checkEq("tier_2000", 3, HoOdettePolicy.tierForAffinity(2_000, HoOdettePolicy.DEFAULT_TIERS).tier());
        checkEq("tier_8000", 4, HoOdettePolicy.tierForAffinity(8_000, HoOdettePolicy.DEFAULT_TIERS).tier());
        checkEq("tier_25000", 5, HoOdettePolicy.tierForAffinity(25_000, HoOdettePolicy.DEFAULT_TIERS).tier());
        checkEq("tier5_unlimited_cap", 0, HoOdettePolicy.tierForAffinity(30_000, HoOdettePolicy.DEFAULT_TIERS).dailyCap());
        checkEq("next_tier_from_0", 500, HoOdettePolicy.nextTierMinPoints(0, HoOdettePolicy.DEFAULT_TIERS));
        checkEq("next_tier_from_25000", -1, HoOdettePolicy.nextTierMinPoints(25_000, HoOdettePolicy.DEFAULT_TIERS));
        checkEq("quest_reward_t1", 150, HoOdettePolicy.questRewardForTier(1));
        checkEq("quest_reward_t2", 300, HoOdettePolicy.questRewardForTier(2));
        checkEq("quest_reward_t3", 800, HoOdettePolicy.questRewardForTier(3));
        checkEq("quest_reward_t4", 1_500, HoOdettePolicy.questRewardForTier(4));
        checkEq("quest_reward_t5", 0, HoOdettePolicy.questRewardForTier(5));

        // 2. HO-6: 10,000 random trades across all 5 tiers (exact conservation & fee drift < 1 Emerald)
        Random rng = new Random(20261225L);
        for (HoOdettePolicy.TierSpec spec : HoOdettePolicy.DEFAULT_TIERS) {
            HoOdettePolicy.FeeLedger ledger = new HoOdettePolicy.FeeLedger(0, 0);
            long totalGross = 0L;
            long totalNet = 0L;
            long totalFee = 0L;
            for (int i = 0; i < 2_000; i++) {
                int gross = 1 + rng.nextInt(16);
                HoOdettePolicy.FeeSplit split = ledger.applyEarnedEmeralds(gross, spec.feePct());
                if (split.playerNet() + split.feeCharged() != gross) {
                    throw new AssertionError("FAIL: HO-6 conservation gross=" + gross);
                }
                passed++;
                totalGross += gross;
                totalNet += split.playerNet();
                totalFee += split.feeCharged();
            }
            checkEq("ho6_total_conservation_t" + spec.tier(), totalGross, totalNet + totalFee);
            double theoreticalFee = totalGross * (spec.feePct() / 100.0);
            double drift = Math.abs(totalFee - theoreticalFee);
            check("ho6_drift_lt_1_t" + spec.tier(), drift < 1.0);
        }

        // 3. HO-19: Tier 5 quest gives 64 fee-free, then 100 Emeralds -> 64 free + 36 @ 15% = 5 fee, 95 net, 40 debt
        HoOdettePolicy.FeeLedger t5 = new HoOdettePolicy.FeeLedger(0, HoOdettePolicy.TIER5_QUEST_FEE_FREE_EMERALDS);
        HoOdettePolicy.FeeSplit s19 = t5.applyEarnedEmeralds(100, 15);
        checkEq("ho19_fee_5", 5, s19.feeCharged());
        checkEq("ho19_net_95", 95, s19.playerNet());
        checkEq("ho19_debt_40", 40, s19.debtAfter());
        checkEq("ho19_free_0", 0, s19.feeFreeAfter());

        // 4. HO-7 & HO-8: 24,000-tick gameTime day buckets & Tier 5 unlimited cap
        checkEq("day_bucket_0", 0L, HoOdettePolicy.dayBucket(0L));
        checkEq("day_bucket_23999", 0L, HoOdettePolicy.dayBucket(23_999L));
        checkEq("day_bucket_24000", 1L, HoOdettePolicy.dayBucket(24_000L));
        check("cap_allows_exact", HoOdettePolicy.canEarnGross(30, 2, 32));
        check("cap_blocks_over", !HoOdettePolicy.canEarnGross(30, 3, 32));
        check("tier5_unlimited_cap", HoOdettePolicy.canEarnGross(10_000, 500, 0));

        // 5. HO-10 & HO-12: sell-only single-input Emerald offers, item guards, reserve & 150% price cap
        check("sell_emerald_ok", HoOdettePolicy.isSellOnlyEmeraldOffer("minecraft:emerald", false));
        check("reject_buy_offer", !HoOdettePolicy.isSellOnlyEmeraldOffer("minecraft:diamond_sword", false));
        check("reject_two_input", !HoOdettePolicy.isSellOnlyEmeraldOffer("minecraft:emerald", true));
        check("price_150_ok", HoOdettePolicy.isPriceAcceptable(15, 10, 150));
        check("price_160_reject", !HoOdettePolicy.isPriceAcceptable(16, 10, 150));
        check("price_zero_reject", !HoOdettePolicy.isPriceAcceptable(0, 10, 150));

        Map<String, Integer> allow = Map.of("minecraft:wheat", 128, "minecraft:paper", 0);
        check("item_ok", HoOdettePolicy.isItemEligibleForSale("wheat", false, false, false, false, allow, 160, 20));
        check("item_enchanted_reject", !HoOdettePolicy.isItemEligibleForSale("wheat", true, false, false, false, allow, 160, 20));
        check("item_renamed_reject", !HoOdettePolicy.isItemEligibleForSale("wheat", false, true, false, false, allow, 160, 20));
        check("item_damaged_reject", !HoOdettePolicy.isItemEligibleForSale("wheat", false, false, true, false, allow, 160, 20));
        check("item_container_reject", !HoOdettePolicy.isItemEligibleForSale("wheat", false, false, false, true, allow, 160, 20));
        check("item_not_allowed_reject", !HoOdettePolicy.isItemEligibleForSale("carrot", false, false, false, false, allow, 160, 20));
        check("item_below_reserve_reject", !HoOdettePolicy.isItemEligibleForSale("wheat", false, false, false, false, allow, 140, 20));
        check("item_exact_reserve_ok", HoOdettePolicy.isItemEligibleForSale("wheat", false, false, false, false, allow, 148, 20));

        // 6. Best-offer selection (highest Emerald/item ratio)
        HoOdettePolicy.CandidateOffer best = HoOdettePolicy.pickBestOffer(List.of(
                new HoOdettePolicy.CandidateOffer(0, "minecraft:wheat", 20, 1),
                new HoOdettePolicy.CandidateOffer(1, "minecraft:wheat", 10, 1),
                new HoOdettePolicy.CandidateOffer(2, "minecraft:paper", 24, 1)
        ));
        checkEq("best_offer_idx_1", 1, best.offerIdx());

        // 7. HO-1, HO-2, HO-3: encounter gating & cooldowns
        check("near_5_beds", HoOdettePolicy.isNearVillagers(5, 0));
        check("near_3_job_villagers", HoOdettePolicy.isNearVillagers(0, 3));
        check("not_near_4_beds_2_v", !HoOdettePolicy.isNearVillagers(4, 2));
        check("enc_all_ok", HoOdettePolicy.canOfferEncounter(true, true, true, true, true, true, true, true, true, true, 1000L, 0L));
        check("enc_flag_off", !HoOdettePolicy.canOfferEncounter(false, true, true, true, true, true, true, true, true, true, 1000L, 0L));
        check("enc_no_real_trade", !HoOdettePolicy.canOfferEncounter(true, true, true, true, false, true, true, true, true, true, 1000L, 0L));
        check("enc_cooldown_active", !HoOdettePolicy.canOfferEncounter(true, true, true, true, true, true, true, true, true, true, 71_999L, HoOdettePolicy.DECLINE_COOLDOWN_TICKS));
        check("enc_cooldown_done", HoOdettePolicy.canOfferEncounter(true, true, true, true, true, true, true, true, true, true, 72_000L, HoOdettePolicy.DECLINE_COOLDOWN_TICKS));
        check("enc_ignore_cd_24000", !HoOdettePolicy.canOfferEncounter(true, true, true, true, true, true, true, true, true, true, 23_999L, HoOdettePolicy.IGNORE_COOLDOWN_TICKS));

        // 8. Affinity monotonicity & vanilla specialPriceDiff formula
        checkEq("affinity_monotonic_no_drop", 500, HoOdettePolicy.applyAffinityGain(500, -100));
        checkEq("affinity_gain", 520, HoOdettePolicy.applyAffinityGain(500, 20));
        checkEq("vanilla_cured_discount", -4, HoOdettePolicy.computeVanillaSpecialPriceDiff(20, 0.2f, 20, 0.0));
        checkEq("vanilla_hero_discount", -6, HoOdettePolicy.computeVanillaSpecialPriceDiff(20, 0.05f, 0, 0.3));
        checkEq("vanilla_cured_plus_hero", -10, HoOdettePolicy.computeVanillaSpecialPriceDiff(20, 0.2f, 20, 0.3));

        // 9. Zone & 7-real-day inactivity sleep
        check("zone_max_ok", HoOdettePolicy.isValidZoneDims(128, 64, 128));
        check("zone_129_reject", !HoOdettePolicy.isValidZoneDims(129, 64, 128));
        check("sleep_after_7d", HoOdettePolicy.shouldSleepForInactivity(1_000L, 1_000L + HoOdettePolicy.SEVEN_REAL_DAYS_MS));
        check("no_sleep_before_7d", !HoOdettePolicy.shouldSleepForInactivity(1_000L, 1_000L + HoOdettePolicy.SEVEN_REAL_DAYS_MS - 1L));

        // 10. MC 26.4.1 maxStackSize clamp & HO.4 idle logout vs offline restock wait
        checkEq("clamp_16_stackable", 16, HoOdettePolicy.clampModifiedCostCount(14, 2, 0.2f, 2, 16));
        checkEq("clamp_1_unstackable", 1, HoOdettePolicy.clampModifiedCostCount(1, 5, 0.2f, 0, 1));
        checkEq("clamp_64_normal", 20, HoOdettePolicy.clampModifiedCostCount(20, 0, 0.2f, 0, 64));
        checkEq("clamp_floor_1", 1, HoOdettePolicy.clampModifiedCostCount(4, 0, 0.2f, -10, 64));
        check("logout_daily_cap_offline", HoOdettePolicy.shouldLogoutOnStop("daily_cap", 0));
        check("logout_no_stock_offline", HoOdettePolicy.shouldLogoutOnStop("no_stock", 0));
        check("logout_no_stock_chest_offline", HoOdettePolicy.shouldLogoutOnStop("no_stock_chest", 0));
        check("stay_villagers_oos_offline", !HoOdettePolicy.shouldLogoutOnStop("villagers_out_of_stock", 0));
        check("logout_villagers_oos_online", HoOdettePolicy.shouldLogoutOnStop("villagers_out_of_stock", 1));

        // 11. HO.4 Emerald compaction only converts what provably fits
        int[] fullStack = {64};
        checkEq("compact_no_room_keeps_loose", 0, HoOdettePolicy.emeraldBlocksThatFit(fullStack, 0, 0));
        checkEq("compact_into_empty_slot", 7, HoOdettePolicy.emeraldBlocksThatFit(fullStack, 1, 0));
        checkEq("compact_exact_stack_frees_its_slot", 7, HoOdettePolicy.emeraldBlocksThatFit(new int[]{63}, 0, 0));
        checkEq("compact_into_partial_block_stack", 3, HoOdettePolicy.emeraldBlocksThatFit(fullStack, 0, 3));
        checkEq("compact_two_stacks_free_one_slot", 14, HoOdettePolicy.emeraldBlocksThatFit(new int[]{64, 64}, 0, 0));
        checkEq("compact_below_nine", 0, HoOdettePolicy.emeraldBlocksThatFit(new int[]{8}, 5, 64));
        checkEq("compact_no_emeralds", 0, HoOdettePolicy.emeraldBlocksThatFit(new int[0], 5, 0));
        for (int i = 0; i < 20_000; i++) {
            int[] stacks = new int[rng.nextInt(28)];
            for (int s = 0; s < stacks.length; s++) stacks[s] = 1 + rng.nextInt(64);
            int empty = rng.nextInt(4);
            int room = rng.nextInt(64);
            int blocks = HoOdettePolicy.emeraldBlocksThatFit(stacks, empty, room);
            int toRemove = blocks * 9;
            int free = empty;
            for (int s : stacks) {
                int take = Math.min(s, toRemove);
                toRemove -= take;
                if (take == s) free++;
            }
            if (toRemove != 0 || blocks > room + free * 64) {
                throw new AssertionError("FAIL: compaction would lose Emeralds, blocks=" + blocks);
            }
        }
        passed++;

        // 12. Both halves of a double chest count once
        java.util.function.Function<Integer, List<Integer>> halves = p -> p >= 10 ? List.of(p, p ^ 1) : List.of(p);
        checkEq("double_chest_once", List.of(10, 3, 12), HoOdettePolicy.onePerChest(List.of(10, 3, 11, 12, 3), halves));
        checkEq("double_chest_other_half_first", List.of(11), HoOdettePolicy.onePerChest(List.of(11, 10), halves));

        // 13. The 7-day clock restarts whenever a paused contract is called back
        long now = 10L * HoOdettePolicy.SEVEN_REAL_DAYS_MS;
        long old = now - HoOdettePolicy.SEVEN_REAL_DAYS_MS;
        check("clock_old_sale_sleeps", HoOdettePolicy.shouldSleepForInactivity(HoOdettePolicy.inactivityClock(false, old, now), now));
        long whilePaused = HoOdettePolicy.inactivityClock(true, old, now);
        long calledBack = HoOdettePolicy.inactivityClock(false, whilePaused, now);
        checkEq("clock_restarts_when_called_back", now, calledBack);
        check("called_back_stays_awake", !HoOdettePolicy.shouldSleepForInactivity(calledBack, now + HoOdettePolicy.SEVEN_REAL_DAYS_MS - 1L));
        check("called_back_sleeps_after_7d_more", HoOdettePolicy.shouldSleepForInactivity(calledBack, now + HoOdettePolicy.SEVEN_REAL_DAYS_MS));

        // 14. Paused contracts: who resumes alone, and when the bot goes home
        check("resume_paybox_full", HoOdettePolicy.resumesWhenPayboxHasRoom("paybox_full"));
        check("resume_no_paybox", HoOdettePolicy.resumesWhenPayboxHasRoom("no_paybox"));
        for (String r : List.of("inactive_7d", "traitor", "manual", "mspt_brake", "")) {
            check("no_auto_resume_" + r, !HoOdettePolicy.resumesWhenPayboxHasRoom(r));
        }
        check("paused_logs_out", HoOdettePolicy.shouldLogoutWhilePaused(true, false, HoOdettePolicy.GREETING_TICKS, 1_200L));
        check("paused_offline_no_event", !HoOdettePolicy.shouldLogoutWhilePaused(false, false, HoOdettePolicy.GREETING_TICKS, 1_200L));
        check("paused_bot_works_for_other_owner", !HoOdettePolicy.shouldLogoutWhilePaused(true, true, HoOdettePolicy.GREETING_TICKS, 1_200L));
        check("paused_bot_is_greeting", !HoOdettePolicy.shouldLogoutWhilePaused(true, false, HoOdettePolicy.DAY_TICKS, 1_200L));
        check("paused_event_not_repeated_each_tick", !HoOdettePolicy.shouldLogoutWhilePaused(true, false, HoOdettePolicy.GREETING_TICKS, 1_199L));

        // 15. Chests and villagers are re-read once a minute, 10 minutes after leaving to let villagers restock
        checkEq("scan_no_stock", 1_200L, HoOdettePolicy.nextScanDelayTicks("no_stock", true));
        checkEq("scan_restock_logged_out", 12_000L, HoOdettePolicy.nextScanDelayTicks("villagers_out_of_stock", true));
        checkEq("scan_restock_waiting_in_village", 1_200L, HoOdettePolicy.nextScanDelayTicks("villagers_out_of_stock", false));

        // 16. Unloaded stock chests: she comes to look every 10 minutes, never sooner and never without a reason
        check("visit_after_10_min", HoOdettePolicy.shouldVisitToLook(true, false, 12_000L));
        check("visit_not_sooner", !HoOdettePolicy.shouldVisitToLook(true, false, 11_999L));
        check("no_visit_when_chests_are_readable", !HoOdettePolicy.shouldVisitToLook(true, true, 24_000L));
        check("no_visit_when_selling_is_over", !HoOdettePolicy.shouldVisitToLook(false, false, 24_000L));

        // 17. Why nothing was sold
        checkEq("reason_buyer_busy", "villagers_out_of_stock", HoOdettePolicy.noTradeReason(true, true, true));
        checkEq("reason_nobody_buys_that", "no_buyer", HoOdettePolicy.noTradeReason(false, true, false));
        checkEq("reason_sold_out", "no_stock", HoOdettePolicy.noTradeReason(false, false, false));
        checkEq("reason_too_few_for_a_trade", "no_stock", HoOdettePolicy.noTradeReason(false, true, true));
        check("no_buyer_goes_home", HoOdettePolicy.shouldLogoutOnStop("no_buyer", 0));

        // 18. The end of an order is told once; the next sale begins a new one
        HoOdettePolicy.SaleTally tally = new HoOdettePolicy.SaleTally();
        check("nothing_sold_nothing_to_tell", !tally.finish("no_stock", true));
        tally.sold("minecraft:wheat", 20, 1);
        tally.sold("minecraft:wheat", 20, 0);
        tally.sold("minecraft:paper", 24, 1);
        check("unread_chest_is_not_sold_out", !tally.finish("no_stock", false));
        check("no_buyer_is_not_the_end", !tally.finish("no_buyer", true));
        check("sold_out_is_told", tally.finish("no_stock", true));
        check("not_told_twice", !tally.finish("no_stock", true));
        checkEq("tally_goods", "minecraft:paper*24,minecraft:wheat*40", tally.goodsText());
        checkEq("tally_net", 2, tally.playerNet);
        tally.told();
        check("silent_after_the_report", !tally.finish("no_stock", true) && !tally.finish("daily_cap", true));
        checkEq("goods_kept_for_status", 2, tally.goods.size());
        tally.sold("minecraft:paper", 24, 1);
        checkEq("new_order", "minecraft:paper*24", tally.goodsText());
        check("cap_is_told_unread", tally.finish("daily_cap", false));

        System.out.println("PASS: HoOdettePolicyTest (" + passed + " assertions)");
    }
}
