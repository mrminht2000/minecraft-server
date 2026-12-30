package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure Java tests for H5 Combat Companions v2 policy rules & 200-bout solo tier sim.
 */
public final class H5CompanionPolicyTest {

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
        // 1. Pricing & 25% wild_rangers discount (>= 15)
        checkEq("cost_recruit_base", 8, H5CompanionPolicy.unitCost(H5CompanionPolicy.Tier.RECRUIT, 0));
        checkEq("cost_veteran_base", 16, H5CompanionPolicy.unitCost(H5CompanionPolicy.Tier.VETERAN, 14));
        checkEq("cost_elite_base", 32, H5CompanionPolicy.unitCost(H5CompanionPolicy.Tier.ELITE, 14));
        checkEq("cost_recruit_disc", 6, H5CompanionPolicy.unitCost(H5CompanionPolicy.Tier.RECRUIT, 15));
        checkEq("cost_veteran_disc", 12, H5CompanionPolicy.unitCost(H5CompanionPolicy.Tier.VETERAN, 15));
        checkEq("cost_elite_disc", 24, H5CompanionPolicy.unitCost(H5CompanionPolicy.Tier.ELITE, 40));

        // 1b. Neutral mobs are left alone; rest heals slowly and only after 10 quiet seconds
        check("neutral_enderman", H5CompanionPolicy.isNeutralMob("enderman") && H5CompanionPolicy.isNeutralMob("zombified_piglin"));
        check("hostile_zombie", !H5CompanionPolicy.isNeutralMob("zombie") && !H5CompanionPolicy.isNeutralMob("piglin_brute"));
        check("rest_heals", H5CompanionPolicy.healsNow(200L, 300, 1));
        check("no_heal_in_fight", !H5CompanionPolicy.healsNow(199L, 300, 1));
        check("no_heal_every_tick", !H5CompanionPolicy.healsNow(5000L, 301, 1));

        // 2. Bilingual tier parsing
        checkEq("parse_rec_vi", H5CompanionPolicy.Tier.RECRUIT, H5CompanionPolicy.Tier.parse("tân binh"));
        checkEq("parse_vet_vi", H5CompanionPolicy.Tier.VETERAN, H5CompanionPolicy.Tier.parse("lão luyện"));
        checkEq("parse_eli_vi", H5CompanionPolicy.Tier.ELITE, H5CompanionPolicy.Tier.parse("tinh nhuệ"));
        checkEq("parse_role_garrick", H5CompanionPolicy.Role.GARRICK, H5CompanionPolicy.Role.parse("garrick"));
        checkEq("parse_role_elara", H5CompanionPolicy.Role.ELARA, H5CompanionPolicy.Role.parse("elara"));

        // 3. Gear tier scaling & cap 5 + Elite +1 enchant
        checkEq("gear_rec_min1", 1, H5CompanionPolicy.effectiveGearTier(1, H5CompanionPolicy.Tier.RECRUIT));
        checkEq("gear_rec_sub1", 3, H5CompanionPolicy.effectiveGearTier(4, H5CompanionPolicy.Tier.RECRUIT));
        checkEq("gear_vet_match", 4, H5CompanionPolicy.effectiveGearTier(4, H5CompanionPolicy.Tier.VETERAN));
        checkEq("gear_eli_cap5", 5, H5CompanionPolicy.effectiveGearTier(7, H5CompanionPolicy.Tier.ELITE));
        checkEq("ench_rec", 0, H5CompanionPolicy.enchantLevelBonus(H5CompanionPolicy.Tier.RECRUIT));
        checkEq("ench_vet", 0, H5CompanionPolicy.enchantLevelBonus(H5CompanionPolicy.Tier.VETERAN));
        checkEq("ench_eli", 1, H5CompanionPolicy.enchantLevelBonus(H5CompanionPolicy.Tier.ELITE));

        // 4. Prepaid Emerald/Block ledger + refund
        checkEq("blocks_to_em", 29, H5CompanionPolicy.emeraldsFromBlocks(2, 3));
        checkEq("renew_ok", 16, H5CompanionPolicy.consumeRenewal(32, 16));
        checkEq("renew_fail", -1, H5CompanionPolicy.consumeRenewal(15, 16));
        checkEq("refund_exact", 45, H5CompanionPolicy.refundOnDismiss(45));
        int[] split = H5CompanionPolicy.splitBlocksAndEmeralds(29);
        checkEq("split_blocks", 3, split[0]);
        checkEq("split_loose", 2, split[1]);

        // 5. 12m tactical cell scorer
        double gBetween = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.GARRICK, 3, 64, 0, 0, 64, 0, 6, 64, 0, true, false, false, 1.0);
        double gBehind = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.GARRICK, -4, 64, 0, 0, 64, 0, 6, 64, 0, true, false, false, 1.0);
        check("garrick_between_owner_and_threat", gBetween > gBehind);

        double fIdeal = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.FINN, 12, 68, 0, 0, 64, 0, 0, 64, 0, true, false, false, 1.0);
        double fClose = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.FINN, 3, 64, 0, 0, 64, 0, 0, 64, 0, true, false, false, 1.0);
        double fNoLos = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.FINN, 12, 68, 0, 0, 64, 0, 0, 64, 0, false, false, false, 1.0);
        check("finn_prefers_10_16_high_los", fIdeal > fClose && fIdeal > fNoLos);

        double eBehind = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.ELARA, -6, 64, 0, 0, 64, 0, 6, 64, 0, true, false, false, 1.0);
        double eFront = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.ELARA, 4, 64, 0, 0, 64, 0, 6, 64, 0, true, false, false, 1.0);
        check("elara_stays_behind_owner", eBehind > eFront);

        double sFlank = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, 8, 64, 0, 0, 64, 0, 6, 64, 0, true, false, false, 1.0);
        double sFar = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, -6, 64, 0, 0, 64, 0, 6, 64, 0, true, false, false, 1.0);
        check("sera_flanks_behind_threat", sFlank > sFar);

        double safeCell = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, 8, 64, 0, 0, 64, 0, 6, 64, 0, true, false, false, 1.0);
        double cliffCell = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, 8, 64, 0, 0, 64, 0, 6, 64, 0, true, true, false, 1.0);
        double creeperNear = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, 2, 64, 0, 0, 64, 0, 0, 64, 0, true, false, true, 1.0);
        double creeperFar = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, 10, 64, 0, 0, 64, 0, 0, 64, 0, true, false, true, 1.0);
        check("hazard_avoidance", safeCell > cliffCell && creeperFar > creeperNear);

        double lowHpNear = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, 2, 64, 0, 0, 64, 0, 0, 64, 0, true, false, false, 0.25);
        double lowHpFar = H5CompanionPolicy.scoreTacticalCell(
                H5CompanionPolicy.Role.SERA, 10, 64, 0, 0, 64, 0, 0, 64, 0, true, false, false, 0.25);
        check("low_hp_retreats", lowHpFar > lowHpNear);

        // 5b. Owner hitting a villager, pet or golem is not an order to kill it
        check("assist_monster", H5CompanionPolicy.shouldAssistAgainstMob(true, false));
        check("assist_neutral_attacker", H5CompanionPolicy.shouldAssistAgainstMob(false, true));
        check("spare_villager_pet_golem", !H5CompanionPolicy.shouldAssistAgainstMob(false, false));

        // 6. Friendly-fire LOS corridor check
        check("ff_direct_blocked", H5CompanionPolicy.isLineOfFireBlockedByAlly(0, 65, 0, 14, 65, 0, 7, 65, 0, 1.35));
        check("ff_angled_blocked", H5CompanionPolicy.isLineOfFireBlockedByAlly(0, 65, 0, 14, 65, 0, 7, 65, 1.0, 1.35));
        check("ff_behind_shooter_clear", !H5CompanionPolicy.isLineOfFireBlockedByAlly(0, 65, 0, 14, 65, 0, -2, 65, 0, 1.35));
        check("ff_behind_target_clear", !H5CompanionPolicy.isLineOfFireBlockedByAlly(0, 65, 0, 14, 65, 0, 16, 65, 0, 1.35));
        check("ff_side_clear", !H5CompanionPolicy.isLineOfFireBlockedByAlly(0, 65, 0, 14, 65, 0, 7, 65, 3.0, 1.35));

        // 7. 200-bout solo simulation per tier (owner idle): winRate rises & Elite <= 60%!
        double recWr = H5CompanionPolicy.simulateSoloWinRate(H5CompanionPolicy.Tier.RECRUIT, 1, 3, 200, 42L);
        double vetWr = H5CompanionPolicy.simulateSoloWinRate(H5CompanionPolicy.Tier.VETERAN, 1, 3, 200, 42L);
        double eliWr = H5CompanionPolicy.simulateSoloWinRate(H5CompanionPolicy.Tier.ELITE, 1, 3, 200, 42L);
        System.out.printf("  [SIM-200] recruit=%.1f%% veteran=%.1f%% elite=%.1f%%%n",
                recWr * 100.0, vetWr * 100.0, eliWr * 100.0);
        check("sim_rec_lt_vet", recWr < vetWr);
        check("sim_vet_lt_eli", vetWr < eliWr);
        check("sim_eli_le_60pct", eliWr <= 0.60);

        // 8. Growth: never weaker than the plain tier, better with every level, bounded gear
        for (H5CompanionPolicy.Tier t : H5CompanionPolicy.Tier.values()) {
            for (int owner = 1; owner <= 5; owner++) {
                checkEq("level1_gear_is_plain", H5CompanionPolicy.effectiveGearTier(owner, t),
                        H5CompanionPolicy.effectiveGearTier(owner, t, 1));
                for (int lvl = 2; lvl <= 5; lvl++) {
                    int g = H5CompanionPolicy.effectiveGearTier(owner, t, lvl);
                    check("gear_never_drops", g >= H5CompanionPolicy.effectiveGearTier(owner, t, lvl - 1) && g <= 5);
                    check("ench_never_drops", H5CompanionPolicy.enchantLevelBonus(t, lvl)
                            >= H5CompanionPolicy.enchantLevelBonus(t, lvl - 1) && H5CompanionPolicy.enchantLevelBonus(t, lvl) <= 2);
                }
            }
            checkEq("level1_ench_is_plain", H5CompanionPolicy.enchantLevelBonus(t), H5CompanionPolicy.enchantLevelBonus(t, 1));
        }
        checkEq("level1_supplies", 0, H5CompanionPolicy.extraSupplies(1));
        checkEq("level1_bow", 8, H5CompanionPolicy.bowCooldownTicks(1));
        checkEq("level1_heal", 220, H5CompanionPolicy.healCooldownTicks(220, 1));
        check("level1_no_crit", H5CompanionPolicy.critJumpChance(1) == 0.0f && H5CompanionPolicy.eatBelow(0.30f, 1) == 0.30f);
        check("level5_quicker", H5CompanionPolicy.bowCooldownTicks(5) == 4 && H5CompanionPolicy.healCooldownTicks(140, 5) >= 100);
        check("level5_rests_quicker", H5CompanionPolicy.healsNow(200L, 40, 5) && !H5CompanionPolicy.healsNow(200L, 40, 1));
        checkEq("level_clamped", 5, H5CompanionPolicy.clampLevel(99));
        for (H5CompanionPolicy.Tier t : H5CompanionPolicy.Tier.values()) {
            for (int gear = 3; gear <= 5; gear += 2) {
                double fresh = H5CompanionPolicy.simulateSoloWinRate(t, 1, gear, 200, 42L);
                double grown = H5CompanionPolicy.simulateSoloWinRate(t, 5, gear, 200, 42L);
                System.out.printf("  [SIM-200] %s gear=%d level1=%.1f%% level5=%.1f%%%n", t, gear, fresh * 100.0, grown * 100.0);
                check("sim_level_helps", grown > fresh);
            }
        }

        // Tactics
        var evade = H5CompanionPolicy.Tactic.EVADE;
        var defend = H5CompanionPolicy.Tactic.DEFEND;
        var counter = H5CompanionPolicy.Tactic.COUNTER;
        check("tactic_words", H5CompanionPolicy.Tactic.parse("counter") == counter && H5CompanionPolicy.Tactic.parse(" EVADE ") == evade
                && H5CompanionPolicy.Tactic.parse("dance") == null && H5CompanionPolicy.Tactic.parse(null) == null);
        check("evade_fights_nobody", !H5CompanionPolicy.takesOn(evade, true, true, 1.0));
        check("counter_waits_for_a_blow", !H5CompanionPolicy.takesOn(counter, false, true, 1.0) && H5CompanionPolicy.takesOn(counter, true, false, 20.0));
        check("defend_near", H5CompanionPolicy.takesOn(defend, false, false, 6.0) && !H5CompanionPolicy.takesOn(defend, false, false, 9.0));
        check("defend_hunter", H5CompanionPolicy.takesOn(defend, false, true, 12.0) && !H5CompanionPolicy.takesOn(defend, true, true, 14.0));
        check("aggressive_and_unset", H5CompanionPolicy.takesOn(H5CompanionPolicy.Tactic.AGGRESSIVE, false, false, 20.0) && H5CompanionPolicy.takesOn(null, false, false, 20.0));
        check("throw_is_quick", H5CompanionPolicy.flightTicks(H5CompanionPolicy.THROW_REACH) == 10 && H5CompanionPolicy.flightTicks(3.0) == 2);

        // Pay chest: exactly the price leaves it, or the rest comes back; never more than there is
        check("chest_poor", H5CompanionPolicy.takeFromChest(6, 1, 16) == null && H5CompanionPolicy.takeFromChest(0, 0, 8) == null);
        check("chest_nothing_for_nothing", H5CompanionPolicy.takeFromChest(64, 0, 0) == null);
        for (int loose = 0; loose <= 40; loose++) {
            for (int blocks = 0; blocks <= 5; blocks++) {
                for (int cost = 1; cost <= 60; cost++) {
                    int[] take = H5CompanionPolicy.takeFromChest(loose, blocks, cost);
                    if (take == null) {
                        check("chest_enough", loose + blocks * 9 < cost);
                        continue;
                    }
                    check("chest_exact " + loose + "+" + blocks + " for " + cost,
                            take[0] >= 0 && take[1] >= 0 && take[2] >= 0 && take[2] < 9 && take[0] <= loose && take[1] <= blocks
                                    && take[0] + take[1] * 9 - take[2] == cost);
                }
            }
        }

        System.out.println("PASS: H5CompanionPolicyTest (" + passed + " assertions)");
    }
}
