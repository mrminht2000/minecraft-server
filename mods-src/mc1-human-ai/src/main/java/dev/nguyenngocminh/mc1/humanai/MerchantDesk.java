package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.npc.villager.Villager;
import net.minecraft.world.item.trading.MerchantOffer;
import net.minecraft.world.item.trading.MerchantOffers;
import net.minecraft.world.level.block.BedBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BedPart;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.levelgen.Heightmap;

import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * The Guild merchants' trade window with each customer's own prices, and the beds for those who settle.
 * The director decides the prices; without them the window keeps the list prices. All calls come from the server thread.
 */
public final class MerchantDesk {

    private static final String ROLE_TAG = "mc1_role_";
    private static final int MAX_BEDS = 24;

    private static final Map<String, MerchantPricePolicy.Quote> QUOTES = new ConcurrentHashMap<>();
    private static final Set<String> USED_DEALS = ConcurrentHashMap.newKeySet();
    private static final Set<String> STALE = ConcurrentHashMap.newKeySet(); // windows that show an old price

    private MerchantDesk() {
    }

    private static String key(String villagerTag, String player) {
        return villagerTag + "|" + player.toLowerCase(Locale.ROOT);
    }

    static String setQuote(String villagerTag, String player, String prices, int dealIndex, int dealPrice, String dealToken) {
        MerchantPricePolicy.Quote quote = MerchantPricePolicy.parse(prices, dealIndex, dealPrice, dealToken);
        if (quote == null) {
            return "ERR bad_prices";
        }
        String key = key(villagerTag, player);
        if (!quote.equals(QUOTES.put(key, quote))) {
            STALE.add(key);
        }
        return USED_DEALS.contains(quote.dealToken()) ? "PRICES deal_used" : "PRICES set";
    }

    /** Opens the native trade window. The price the client shows is the one the server takes. */
    static void open(ServerPlayer customer, Villager backing, String villagerTag) {
        String key = key(villagerTag, customer.getScoreboardName());
        STALE.remove(key);
        MerchantPricePolicy.Quote quote = QUOTES.get(key);
        boolean dealUsed = quote != null && USED_DEALS.contains(quote.dealToken());
        backing.setTradingPlayer(customer);
        MerchantOffers offers = backing.getOffers();
        for (int i = 0; i < offers.size(); i++) {
            MerchantOffer offer = offers.get(i);
            offer.resetUses();
            offer.setSpecialPriceDiff(MerchantPricePolicy.priceDiff(
                    quote, dealUsed, i, offer.getBaseCostA().getCount(), offer.getBaseCostA().getMaxStackSize()));
        }
        backing.openTradingScreen(customer, backing.getDisplayName(), 5);
    }

    /** Shows the new prices to a customer whose window is still open. */
    static void refresh(Villager backing, String villagerTag) {
        if (backing.getTradingPlayer() instanceof ServerPlayer customer
                && STALE.contains(key(villagerTag, customer.getScoreboardName()))) {
            customer.closeContainer(); // gives back what lies in the trade slots
            open(customer, backing, villagerTag);
        }
    }

    /** A special deal is good for one trade: the ware then sells out until the window opens again at the usual price. */
    public static void onTrade(Villager backing, ServerPlayer customer, MerchantOffer offer) {
        for (String tag : backing.entityTags()) {
            if (!tag.startsWith(ROLE_TAG)) {
                continue;
            }
            String key = key(tag, customer.getScoreboardName());
            MerchantPricePolicy.Quote quote = QUOTES.get(key);
            MerchantOffers offers = backing.getOffers();
            if (quote != null && quote.dealIndex() >= 0 && quote.dealIndex() < offers.size()
                    && offers.get(quote.dealIndex()) == offer && USED_DEALS.add(quote.dealToken())) {
                while (!offer.isOutOfStock()) { // a shift-click must not go on at a price the customer has not seen
                    offer.increaseUses();
                }
                STALE.add(key);
            }
            return;
        }
    }

    /** "BEDS x,y,z,occupied ..." for every bed under a roof, or ERR while part of the area is not loaded. */
    static String listBeds(ServerLevel level, BlockPos center, int radius) {
        for (int dx = -radius; dx <= radius; dx += radius) {
            for (int dz = -radius; dz <= radius; dz += radius) {
                if (!level.isLoaded(center.offset(dx, 0, dz))) {
                    return "ERR unloaded";
                }
            }
        }
        StringBuilder out = new StringBuilder("BEDS");
        int found = 0;
        for (int dx = -radius; dx <= radius; dx++) {
            for (int dz = -radius; dz <= radius; dz++) {
                for (int dy = -4; dy <= 4 && found < MAX_BEDS; dy++) {
                    BlockPos p = center.offset(dx, dy, dz);
                    BlockState state = level.getBlockState(p);
                    if (state.getBlock() instanceof BedBlock
                            && state.getValue(BlockStateProperties.BED_PART) == BedPart.HEAD
                            && level.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, p.getX(), p.getZ()) > p.getY() + 1) {
                        out.append(' ').append(p.getX()).append(',').append(p.getY()).append(',').append(p.getZ())
                                .append(state.getValue(BlockStateProperties.OCCUPIED) ? ",1" : ",0");
                        found++;
                    }
                }
            }
        }
        return out.toString();
    }
}
