package dev.nguyenngocminh.mc1.humanai;

import java.util.List;

/** Plain main() test: names, turns and directions in the list of an NPC's chests. */
public final class ChestPanelPolicyTest {
    private static int passed;

    private static void eq(String what, Object want, Object got) {
        if (!want.equals(got)) throw new AssertionError(what + ": wanted " + want + ", got " + got);
        passed++;
    }

    public static void main(String[] args) {
        for (String type : List.of("mira", "tomas", "odette", "dorin", "bram")) {
            for (String role : ChestPanelPolicy.addable(type)) eq("known role", true, ChestPanelPolicy.isRole(role));
            eq("pay first", true, ChestPanelPolicy.needed(type).isEmpty() || "pay".equals(ChestPanelPolicy.needed(type).get(0)));
        }
        eq("colours differ", 7L, List.of("pay", "produce", "seeds", "supply", "output", "drop", "stock").stream().map(ChestPanelPolicy::color).distinct().count());
        eq("bram", "Materials", ChestPanelPolicy.name("supply", "bram"));
        eq("tomas", "Supplies", ChestPanelPolicy.name("supply", "tomas"));
        for (String s : List.of("1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd")) {
            eq("ordinal", s, ChestPanelPolicy.ordinal(Integer.parseInt(s.replaceAll("\\D", ""))));
        }
        eq("up", List.of("b", "a", "c"), ChestPanelPolicy.movedUp(List.of("a", "b", "c"), "b"));
        eq("first stays", List.of("a", "b"), ChestPanelPolicy.movedUp(List.of("a", "b"), "a"));
        eq("unknown stays", List.of("a", "b"), ChestPanelPolicy.movedUp(List.of("a", "b"), "x"));
        eq("replaced in place", List.of("a", "x", "c"), ChestPanelPolicy.replaced(List.of("a", "b", "c", "x"), "b", "x"));
        eq("replaced by itself", List.of("a", "b"), ChestPanelPolicy.replaced(List.of("a", "b"), "b", "b"));
        eq("already gone", List.of("a"), ChestPanelPolicy.replaced(List.of("a", "x"), "b", "x"));
        eq("south", "10 blocks south", ChestPanelPolicy.way(0, 0, 10));
        eq("north", "10 blocks north", ChestPanelPolicy.way(0, 2, -10));
        eq("east", "7 blocks east, 5 up", ChestPanelPolicy.way(7, 5, 0));
        eq("west", "7 blocks west, 9 down", ChestPanelPolicy.way(-7, -9, 1));
        eq("north-east", "14 blocks north-east", ChestPanelPolicy.way(10, 0, -10));
        eq("south-west", "14 blocks south-west", ChestPanelPolicy.way(-10, 0, 10));
        eq("here", "right here", ChestPanelPolicy.way(1, 0, -2));
        eq("below", "right here, 12 down", ChestPanelPolicy.way(1, -12, -2));
        for (String code : List.of("too_far", "claimed_by:Bob", "same_as_pay", "same_as_drop", "loot_table_chest", "too_many_chests", "not_container", "overworld_only", "brand_new")) {
            String text = ChestPanelPolicy.refusal("ERR " + code);
            eq("no raw code", false, text.contains("_") || text.contains("Bob"));
        }
        System.out.println("PASS: ChestPanelPolicyTest (" + passed + " assertions)");
    }
}
