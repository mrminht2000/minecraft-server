package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;

/** What one customer pays for each ware in a merchant's trade window (no Minecraft types, so it can be tested). */
public final class MerchantPricePolicy {

    private static final int MAX_WARES = 32;

    /** Prices in the order of the wares; {@code dealIndex} is the ware of today's single special deal, or -1. */
    public record Quote(List<Integer> prices, int dealIndex, int dealPrice, String dealToken) {
    }

    private MerchantPricePolicy() {
    }

    /** @param csv prices as "7-5-4"; null when anything is out of range, so the window keeps its list prices. */
    public static Quote parse(String csv, int dealIndex, int dealPrice, String dealToken) {
        List<Integer> prices = new ArrayList<>();
        for (String part : csv.split("-", -1)) {
            if (!part.matches("[0-9]{1,2}") || !inRange(Integer.parseInt(part)) || prices.size() >= MAX_WARES) {
                return null;
            }
            prices.add(Integer.parseInt(part));
        }
        if (dealIndex < 0) {
            return new Quote(List.copyOf(prices), -1, 0, "");
        }
        if (dealIndex >= prices.size() || !inRange(dealPrice) || dealToken.isBlank()) {
            return null;
        }
        return new Quote(List.copyOf(prices), dealIndex, dealPrice, dealToken);
    }

    private static boolean inRange(int price) {
        return price >= 1 && price <= 64;
    }

    /** What to add to a ware's list price so that the window shows, and takes, the quoted one. Never below 1 in total. */
    public static int priceDiff(Quote quote, boolean dealUsed, int index, int listPrice, int maxStack) {
        if (quote == null || index < 0 || index >= quote.prices().size()) {
            return 0;
        }
        int price = index == quote.dealIndex() && !dealUsed ? quote.dealPrice() : quote.prices().get(index);
        return Math.clamp(price, 1, Math.max(1, maxStack)) - listPrice;
    }
}
