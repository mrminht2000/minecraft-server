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
        // The first page of the biggest design there may be: its name, three buttons and the numbers fit on one page
        String name = CatalogPolicy.oneLine("Japanese Medium House With Garden", true);
        check("name on one line", name.endsWith(".") && CatalogPolicy.lines(name, true) == 1 && CatalogPolicy.oneLine("Colosseum", true).equals("Colosseum"));
        for (int blocks : new int[]{60, 9_800, 61_725, 250_000}) {
            int[] fees = new int[3], seconds = new int[3];
            for (int t = 0; t < 3; t++) {
                fees[t] = CatalogPolicy.fee(blocks, t, 0);
                seconds[t] = CatalogPolicy.seconds(blocks, blocks, 12 - 4 * t, 0);
            }
            String facts = CatalogPolicy.facts(188, 120, 188, blocks, fees, seconds);
            check("design page fits: " + facts, 4 + CatalogPolicy.lines(facts, false) <= CatalogPolicy.LINES_PER_PAGE);
        }
        check("words wrap", CatalogPolicy.lines("Hello there, this is a rather long line", false) == 2 && CatalogPolicy.lines("a\nb\n\nc", false) == 4);
        System.out.println("PASS: CatalogPolicyTest (" + passed + " assertions)");
    }
}
