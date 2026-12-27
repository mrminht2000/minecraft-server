package dev.nguyenngocminh.mc1.humanai;

/** Zero-dependency test for the prices in a merchant's trade window. */
public final class MerchantPricePolicyTest {

    public static void main(String[] args) {
        MerchantPricePolicy.Quote plain = MerchantPricePolicy.parse("7-5-64", -1, 0, "");
        check(MerchantPricePolicy.priceDiff(plain, false, 0, 6, 64) == 1, "surcharge");
        check(MerchantPricePolicy.priceDiff(plain, false, 1, 6, 64) == -1, "discount");
        check(MerchantPricePolicy.priceDiff(plain, false, 2, 6, 16) == 10, "never more than one stack");
        check(MerchantPricePolicy.priceDiff(plain, false, 3, 6, 64) == 0, "unknown ware keeps its list price");
        check(MerchantPricePolicy.priceDiff(null, false, 0, 6, 64) == 0, "no quote keeps the list price");

        MerchantPricePolicy.Quote deal = MerchantPricePolicy.parse("7-5", 0, 4, "t1");
        check(6 + MerchantPricePolicy.priceDiff(deal, false, 0, 6, 64) == 4, "special deal");
        check(6 + MerchantPricePolicy.priceDiff(deal, true, 0, 6, 64) == 7, "usual price once the deal is used");
        check(6 + MerchantPricePolicy.priceDiff(deal, false, 1, 6, 64) == 5, "the deal is for one ware only");

        for (String bad : new String[] {"", "0-5", "65", "7--5", "-7", "7-x", "7-5-"}) {
            check(MerchantPricePolicy.parse(bad, -1, 0, "") == null, "refuses '" + bad + "'");
        }
        check(MerchantPricePolicy.parse("7-5", 2, 4, "t1") == null, "deal on an unknown ware");
        check(MerchantPricePolicy.parse("7-5", 0, 0, "t1") == null, "deal below 1");
        check(MerchantPricePolicy.parse("7-5", 0, 4, " ") == null, "deal without a token");
        System.out.println("MerchantPricePolicyTest passed");
    }

    private static void check(boolean ok, String what) {
        if (!ok) {
            throw new AssertionError(what);
        }
    }
}
