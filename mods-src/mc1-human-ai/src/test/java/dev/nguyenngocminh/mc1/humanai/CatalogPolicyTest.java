package dev.nguyenngocminh.mc1.humanai;

import java.util.List;
import java.util.Map;

public final class CatalogPolicyTest {

    private static int passed = 0;

    private static void check(String name, boolean ok) {
        if (!ok) throw new AssertionError(name);
        passed++;
    }

    public static void main(String[] args) {
        // Numbers of `_compute_builder_fee`; tests/test_catalog.py checks the same ones on the other side
        check("small jobs cost the minimum", CatalogPolicy.fee(1, 0, 0) == 4 && CatalogPolicy.fee(169, 1, 0) == 8 && CatalogPolicy.fee(5, 2, 0) == 14);
        check("by the block", CatalogPolicy.fee(5712, 0, 0) == 143 && CatalogPolicy.fee(5712, 1, 0) == 229 && CatalogPolicy.fee(5712, 2, 0) == 408);
        check("discount rounds up for Bram", CatalogPolicy.fee(5712, 1, 30) == 161 && CatalogPolicy.fee(1400, 2, 10) == 90);
        check("no more than 40 percent off", CatalogPolicy.fee(5712, 1, 90) == CatalogPolicy.fee(5712, 1, 40) && CatalogPolicy.fee(5712, 1, -5) == 229);

        check("time", CatalogPolicy.seconds(1200, 0, 12, 0) == 720 && CatalogPolicy.seconds(1200, 100, 12, 20) == 620);
        check("spans", CatalogPolicy.span(20).equals("1 min") && CatalogPolicy.span(720).equals("12 min") && CatalogPolicy.span(9000).equals("2.5 hours"));

        check("titles", CatalogPolicy.title("old_trading_hall").equals("Old Trading Hall") && CatalogPolicy.title("medium-house_2").equals("Medium House 2"));
        check("filter", CatalogPolicy.matches("", "tower") && CatalogPolicy.matches(null, "tower") && CatalogPolicy.matches("House medium", "medium_house_2")
                && !CatalogPolicy.matches("castle", "medium_house"));
        check("pages", CatalogPolicy.pages(List.of(1, 2, 3, 4, 5), 2).equals(List.of(List.of(1, 2), List.of(3, 4), List.of(5))) && CatalogPolicy.pages(List.of(), 3).isEmpty());
        check("most needed first", CatalogPolicy.byNeed(Map.of("b", 5, "a", 5, "c", 9)).stream().map(Map.Entry::getKey).toList().equals(List.of("c", "a", "b")));
        System.out.println("PASS: CatalogPolicyTest (" + passed + " assertions)");
    }
}
