package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.Function;

/**
 * Pure Java policy engine for HO Odette Merchant Broker (zero Minecraft dependencies).
 */
public final class HoOdettePolicy {

    public static final int MAX_ZONE_X = 128;
    public static final int MAX_ZONE_Y = 64;
    public static final int MAX_ZONE_Z = 128;
    public static final int DEFAULT_MAX_VILLAGERS = 40;
    public static final int DEFAULT_MAX_PRICE_PCT = 150;
    public static final int DEFAULT_ENCOUNTER_CHANCE_PCT = 10;
    public static final long DAY_TICKS = 24_000L;
    public static final long DECLINE_COOLDOWN_TICKS = 72_000L; // 3 game days
    public static final long IGNORE_COOLDOWN_TICKS = 24_000L;  // 1 game day
    public static final int MIN_CLAIMED_BEDS_48 = 5;
    public static final int MIN_JOB_VILLAGERS_16 = 3;
    public static final long VILLAGER_COOLDOWN_TICKS = 40L;    // 2 seconds
    public static final int TIER5_QUEST_FEE_FREE_EMERALDS = 64;
    public static final int DAILY_TRADE_AFFINITY_BONUS = 20;
    public static final long SEVEN_REAL_DAYS_MS = 7L * 24L * 60L * 60L * 1000L;
    public static final long SCAN_INTERVAL_TICKS = 1_200L;     // chests and villagers are re-read once per minute
    public static final long RESTOCK_WAIT_TICKS = 12_000L;     // HO.4: 10 minutes for villagers to restock
    public static final long ARRIVAL_TICKS = 100L;             // chunks and villagers around her load first
    public static final long GREETING_TICKS = 26_400L;         // one game day of waiting plus walking and answer time
    public static final int STACK_SIZE = 64;

    public record TierSpec(int tier, int minPoints, int feePct, int dailyCap) {
    }

    public static final List<TierSpec> DEFAULT_TIERS = List.of(
            new TierSpec(1, 0, 30, 32),
            new TierSpec(2, 500, 30, 64),
            new TierSpec(3, 2_000, 20, 128),
            new TierSpec(4, 8_000, 20, 256),
            new TierSpec(5, 25_000, 15, 0) // 0 = unlimited daily cap
    );

    public record FeeSplit(int playerNet, int feeCharged, int debtAfter, int feeFreeAfter) {
    }

    public static final class FeeLedger {
        public int feeDebtCents;
        public int feeFreeRemaining;

        public FeeLedger(int feeDebtCents, int feeFreeRemaining) {
            this.feeDebtCents = Math.max(0, feeDebtCents);
            this.feeFreeRemaining = Math.max(0, feeFreeRemaining);
        }

        /**
         * Exact integer fee accounting per Emerald earned:
         * - While feeFreeRemaining > 0: 0% fee, Emerald goes straight to playerNet.
         * - Otherwise add feePct to feeDebtCents; whenever >= 100, subtract 100 and retain 1 fee Emerald.
         * Guarantee: grossEmeralds == playerNet + feeCharged (zero rounding loss).
         */
        public FeeSplit applyEarnedEmeralds(int grossEmeralds, int feePct) {
            int g = Math.max(0, grossEmeralds);
            int pct = Math.max(0, Math.min(90, feePct));
            int net = 0;
            int fee = 0;
            for (int i = 0; i < g; i++) {
                if (feeFreeRemaining > 0) {
                    feeFreeRemaining--;
                    net++;
                } else {
                    feeDebtCents += pct;
                    if (feeDebtCents >= 100) {
                        feeDebtCents -= 100;
                        fee++;
                    } else {
                        net++;
                    }
                }
            }
            return new FeeSplit(net, fee, feeDebtCents, feeFreeRemaining);
        }
    }

    public record CandidateOffer(int offerIdx, String costItemId, int actualCostCount, int emeraldsOut) {
        public double emeraldsPerItem() {
            return actualCostCount <= 0 ? 0.0 : (emeraldsOut / (double) actualCostCount);
        }
    }

    private HoOdettePolicy() {
    }

    public static boolean validateTiers(List<TierSpec> tiers) {
        if (tiers == null || tiers.isEmpty()) {
            return false;
        }
        int prevMin = -1;
        for (int i = 0; i < tiers.size(); i++) {
            TierSpec t = tiers.get(i);
            if (t == null) {
                return false;
            }
            if (i == 0 && t.minPoints() != 0) {
                return false;
            }
            if (i > 0 && t.minPoints() <= prevMin) {
                return false;
            }
            if (t.feePct() < 0 || t.feePct() > 90) {
                return false;
            }
            if (t.dailyCap() < 0) {
                return false;
            }
            prevMin = t.minPoints();
        }
        return true;
    }

    public static List<TierSpec> sanitizeTiers(List<TierSpec> tiers) {
        return validateTiers(tiers) ? tiers : DEFAULT_TIERS;
    }

    public static TierSpec tierForAffinity(int affinity, List<TierSpec> tiers) {
        List<TierSpec> safe = sanitizeTiers(tiers);
        int pts = Math.max(0, affinity);
        TierSpec best = safe.get(0);
        for (TierSpec t : safe) {
            if (pts >= t.minPoints()) {
                best = t;
            } else {
                break;
            }
        }
        return best;
    }

    public static int nextTierMinPoints(int affinity, List<TierSpec> tiers) {
        List<TierSpec> safe = sanitizeTiers(tiers);
        int pts = Math.max(0, affinity);
        for (TierSpec t : safe) {
            if (t.minPoints() > pts) {
                return t.minPoints();
            }
        }
        return -1;
    }

    public static int questRewardForTier(int tier) {
        return switch (tier) {
            case 1 -> 150;
            case 2 -> 300;
            case 3 -> 800;
            case 4 -> 1_500;
            default -> 0; // Tier 5 grants TIER5_QUEST_FEE_FREE_EMERALDS instead of points
        };
    }

    public static long dayBucket(long gameTime) {
        return Math.floorDiv(Math.max(0L, gameTime), DAY_TICKS);
    }

    public static boolean canEarnGross(int earnedToday, int grossThisTrade, int dailyCap) {
        if (grossThisTrade <= 0) {
            return false;
        }
        if (dailyCap <= 0) {
            return true;
        }
        return (Math.max(0, earnedToday) + grossThisTrade) <= dailyCap;
    }

    public static boolean isSellOnlyEmeraldOffer(String resultItemId, boolean hasCostB) {
        if (hasCostB || resultItemId == null || resultItemId.isBlank()) {
            return false;
        }
        String norm = normalizeItemId(resultItemId);
        return "minecraft:emerald".equals(norm);
    }

    public static boolean isPriceAcceptable(int actualCostCount, int baseCostCount, int maxPricePct) {
        if (actualCostCount <= 0 || baseCostCount <= 0) {
            return false;
        }
        int maxPct = Math.max(100, maxPricePct);
        int maxAllowed = Math.max(1, (int) Math.floor(baseCostCount * (maxPct / 100.0)));
        return actualCostCount <= maxAllowed;
    }

    public static boolean isItemEligibleForSale(
            String itemId,
            boolean enchanted,
            boolean renamed,
            boolean damaged,
            boolean hasContainerContents,
            Map<String, Integer> allowlistReserves,
            int chestStock,
            int neededCount
    ) {
        if (enchanted || renamed || damaged || hasContainerContents) {
            return false;
        }
        if (itemId == null || itemId.isBlank() || allowlistReserves == null || neededCount <= 0) {
            return false;
        }
        String norm = normalizeItemId(itemId);
        Integer reserveObj = allowlistReserves.get(norm);
        if (reserveObj == null) {
            return false;
        }
        int reserve = Math.max(0, reserveObj);
        return (chestStock - neededCount) >= reserve;
    }

    public static CandidateOffer pickBestOffer(List<CandidateOffer> offers) {
        if (offers == null || offers.isEmpty()) {
            return null;
        }
        CandidateOffer best = null;
        double bestRatio = -1.0;
        for (CandidateOffer c : offers) {
            if (c == null || c.actualCostCount() <= 0 || c.emeraldsOut() <= 0) {
                continue;
            }
            double ratio = c.emeraldsPerItem();
            if (best == null
                    || ratio > bestRatio + 1e-12
                    || (Math.abs(ratio - bestRatio) <= 1e-12 && c.offerIdx() < best.offerIdx())) {
                best = c;
                bestRatio = ratio;
            }
        }
        return best;
    }

    public static boolean isNearVillagers(int claimedBedsIn48, int adultJobVillagersIn16) {
        return claimedBedsIn48 >= MIN_CLAIMED_BEDS_48 || adultJobVillagersIn16 >= MIN_JOB_VILLAGERS_16;
    }

    public static boolean canOfferEncounter(
            boolean flagEnabled,
            boolean isOverworld,
            boolean isDaytime,
            boolean nearVillagers,
            boolean everTradedRealVillager,
            boolean notAfk,
            boolean outOfCombat30s,
            boolean noActiveContract,
            boolean notTraitor,
            boolean serverNotHeavy,
            long gameTime,
            long cooldownUntilTick
    ) {
        return flagEnabled
                && isOverworld
                && isDaytime
                && nearVillagers
                && everTradedRealVillager
                && notAfk
                && outOfCombat30s
                && noActiveContract
                && notTraitor
                && serverNotHeavy
                && gameTime >= cooldownUntilTick;
    }

    public static int applyAffinityGain(int current, int delta) {
        return Math.max(0, current) + Math.max(0, delta);
    }

    /** Exact replica of vanilla MC 26.4.1 Villager.updateSpecialPrices(Player) math. */
    public static int computeVanillaSpecialPriceDiff(
            int baseCostCount,
            float priceMultiplier,
            int ownerReputation,
            double heroDiscountRatio
    ) {
        int diff = 0;
        if (ownerReputation != 0) {
            diff -= (int) Math.floor(ownerReputation * priceMultiplier);
        }
        if (heroDiscountRatio > 0.0) {
            int heroCut = (int) Math.floor(heroDiscountRatio * baseCostCount);
            diff -= Math.max(heroCut, 1);
        }
        return diff;
    }

    public static boolean isValidZoneDims(int dx, int dy, int dz) {
        return dx >= 1 && dy >= 1 && dz >= 1
                && dx <= MAX_ZONE_X && dy <= MAX_ZONE_Y && dz <= MAX_ZONE_Z;
    }

    public static boolean shouldSleepForInactivity(long lastSaleMs, long nowMs) {
        return lastSaleMs > 0L && (nowMs - lastSaleMs) >= SEVEN_REAL_DAYS_MS;
    }

    /** The 7-day clock is cleared while paused, so any way of calling Odette back starts it again. */
    public static long inactivityClock(boolean paused, long lastSaleMs, long nowMs) {
        if (paused) {
            return 0L;
        }
        return lastSaleMs > 0L ? lastSaleMs : nowMs;
    }

    public static boolean resumesWhenPayboxHasRoom(String pauseReason) {
        return "paybox_full".equals(pauseReason) || "no_paybox".equals(pauseReason);
    }

    /**
     * A paused contract (or a disabled flag) sends the bot home, unless the same bot is working for
     * another owner or is out greeting a player.
     */
    public static boolean shouldLogoutWhilePaused(
            boolean botOnline,
            boolean botNeededElsewhere,
            long ticksSinceGreeting,
            long ticksSinceLastLogout
    ) {
        return botOnline
                && !botNeededElsewhere
                && ticksSinceGreeting >= GREETING_TICKS
                && ticksSinceLastLogout >= SCAN_INTERVAL_TICKS;
    }

    /** Delay before chests and villagers are read again after nothing could be sold. */
    public static long nextScanDelayTicks(String stopReason, boolean loggedOut) {
        return loggedOut && "villagers_out_of_stock".equals(stopReason) ? RESTOCK_WAIT_TICKS : SCAN_INTERVAL_TICKS;
    }

    /**
     * Unloaded stock chests cannot be read from afar, so she comes to look herself, at most once per restock wait.
     * Nothing to look for while selling is not possible anyway (daily cap, no chest, no allowed item).
     */
    public static boolean shouldVisitToLook(boolean maySell, boolean stockLoaded, long ticksSinceLastLook) {
        return maySell && !stockLoaded && ticksSinceLastLook >= RESTOCK_WAIT_TICKS;
    }

    /**
     * Largest number of Emerald Blocks that can replace loose Emeralds without overflowing the chest.
     * Emeralds are removed from {@code looseStacks} in order, so only stacks emptied that way free a slot.
     */
    public static int emeraldBlocksThatFit(int[] looseStacks, int emptySlots, int roomInBlockStacks) {
        int total = 0;
        for (int s : looseStacks) {
            total += s;
        }
        for (int blocks = total / 9; blocks > 0; blocks--) {
            int toRemove = blocks * 9;
            int freed = 0;
            for (int s : looseStacks) {
                if (toRemove < s) {
                    break;
                }
                toRemove -= s;
                freed++;
            }
            if (blocks <= roomInBlockStacks + (emptySlots + freed) * STACK_SIZE) {
                return blocks;
            }
        }
        return 0;
    }

    /** Keeps one position per physical chest: both halves of a double chest hold the same items. */
    public static <P> List<P> onePerChest(List<P> positions, Function<P, List<P>> halvesOf) {
        Set<P> seen = new HashSet<>();
        List<P> out = new ArrayList<>();
        for (P pos : positions) {
            if (seen.contains(pos)) {
                continue;
            }
            seen.add(pos);
            seen.addAll(halvesOf.apply(pos));
            out.add(pos);
        }
        return out;
    }

    /** Exact replica of vanilla MC 26.4.1 MerchantOffer.getModifiedCostCount(ItemCost) clamp. */
    public static int clampModifiedCostCount(
            int baseCostCount,
            int demand,
            float priceMultiplier,
            int specialPriceDiff,
            int maxStackSize
    ) {
        int demandDiff = Math.max(0, (int) Math.floor(baseCostCount * demand * priceMultiplier));
        int maxStack = Math.max(1, maxStackSize);
        long raw = (long) baseCostCount + demandDiff + specialPriceDiff;
        if (raw < 1L) return 1;
        if (raw > maxStack) return maxStack;
        return (int) raw;
    }

    /** What was sold for the present order, and whether the owner has heard that it is done. */
    public static final class SaleTally {
        public static final String TOLD = "told";
        public final Map<String, Integer> goods = new TreeMap<>();
        public int playerNet = 0;
        /** "" while she sells, the reason once the order is done, "told" when its owner knows. */
        public String done = "";

        /** The first sale after a told report begins a new order. */
        public void sold(String itemId, int count, int net) {
            if (TOLD.equals(done)) {
                goods.clear();
                playerNet = 0;
                done = "";
            }
            goods.merge(itemId, count, Integer::sum);
            playerNet += net;
        }

        /** True once per order: nothing is left to sell, or the daily limit is reached, and something was sold. */
        public boolean finish(String reason, boolean stockRead) {
            boolean over = "daily_cap".equals(reason) || ("no_stock".equals(reason) && stockRead);
            if (!over || goods.isEmpty() || TOLD.equals(done) || reason.equals(done)) return false;
            done = reason;
            return true;
        }

        public void told() {
            if (!done.isEmpty()) done = TOLD;
        }

        public String goodsText() {
            List<String> out = new ArrayList<>();
            goods.forEach((item, n) -> out.add(item + "*" + n));
            return out.isEmpty() ? "none" : String.join(",", out);
        }
    }

    /** Why nothing was sold: a buyer is asleep or sold out, no goods are left, or nobody in the zone buys them. */
    public static String noTradeReason(boolean buyerBusy, boolean goodsLeft, boolean buyerInZone) {
        if (buyerBusy) return "villagers_out_of_stock";
        return goodsLeft && !buyerInZone ? "no_buyer" : "no_stock";
    }

    /**
     * HO.4 idle logout policy:
     * - daily_cap, no_stock_chest, no_stock, no_buyer, paybox_full -> always logout so server can pause.
     * - villagers_out_of_stock -> logout if >=1 real player online; stay in village if 0 online
     *   so the server does not pause and villagers can restock.
     */
    public static boolean shouldLogoutOnStop(String reason, int realPlayersOnline) {
        if ("villagers_out_of_stock".equals(reason)) {
            return realPlayersOnline > 0;
        }
        return "daily_cap".equals(reason)
                || "no_stock_chest".equals(reason)
                || "stock_missing".equals(reason)
                || "no_stock".equals(reason)
                || "no_buyer".equals(reason)
                || "paybox_full".equals(reason);
    }

    public static String normalizeItemId(String raw) {
        String s = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        if (!s.isEmpty() && !s.contains(":")) {
            s = "minecraft:" + s;
        }
        return s;
    }
}
