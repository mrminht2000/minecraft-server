package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** Names, colours and order of the chests of hired NPCs, as players see them (zero MC dependencies). */
public final class ChestPanelPolicy {

    public static final int SHOWN_TICKS = 60 * 20;
    public static final int PICK_TICKS = 60 * 20;
    public static final int LINES_PER_PAGE = 8;
    /** Of the chests that only carry a label of Mira's; a storehouse may have hundreds. */
    public static final int MAX_LABELLED = 60;
    public static final String LABEL = "label";

    private static final Map<String, Integer> COLORS = Map.of(
            "pay", 0xFFAA00, "produce", 0x55FF55, "seeds", 0xFFFF55, "supply", 0x5599FF, "output", 0xC77DFF,
            "drop", 0x55FFFF, "stock", 0xFF77AA, "far", 0xFFFFFF, LABEL, 0xFFFFFF);

    /** The fighters of Captain Thorne: they need nothing but their pay. */
    public static final List<String> FIGHTERS = List.of("sera", "finn", "elara", "garrick");

    private ChestPanelPolicy() {
    }

    public static boolean isRole(String role) {
        return COLORS.containsKey(role);
    }

    public static int color(String role) {
        return COLORS.getOrDefault(role, 0xFFFFFF);
    }

    public static String name(String role, String workerType) {
        return switch (role) {
            case "pay" -> "Pay";
            case "produce" -> "Harvest";
            case "seeds" -> "Seeds";
            case "supply" -> "bram".equals(workerType) ? "Materials" : "Supplies";
            case "output" -> "Output";
            case "drop" -> "Shared";
            case "stock" -> "Stock";
            default -> "Sorted goods";
        };
    }

    /** The order counts: when the first of them is full or empty, the next one is used. */
    public static boolean isRanked(String role) {
        return List.of("pay", "produce", "seeds", "supply", "output").contains(role);
    }

    /** What a player may add with a click. A label for Mira needs words. */
    public static List<String> addable(String workerType) {
        return switch (workerType) {
            case "tomas" -> List.of("produce", "seeds", "supply");
            case "dorin" -> List.of("output", "supply");
            case "odette" -> List.of("stock", "pay");
            case "mira" -> List.of("drop");
            case "bram" -> List.of("supply");
            default -> List.of();
        };
    }

    /** Without a chest of each of these the NPC does not work. */
    public static List<String> needed(String workerType) {
        return switch (workerType) {
            case "tomas" -> List.of("pay", "produce");
            case "dorin" -> List.of("pay", "output");
            case "odette" -> List.of("pay", "stock");
            case "mira" -> List.of("pay", "drop");
            default -> FIGHTERS.contains(workerType) ? List.of("pay") : List.of();
        };
    }

    public static String ordinal(int n) {
        String end = n % 100 / 10 == 1 ? "th" : switch (n % 10) {
            case 1 -> "st";
            case 2 -> "nd";
            case 3 -> "rd";
            default -> "th";
        };
        return n + end;
    }

    /** The list with this entry one place earlier; the same when it is the first or not in it. */
    public static <T> List<T> movedUp(List<T> list, T entry) {
        List<T> out = new ArrayList<>(list);
        int i = out.indexOf(entry);
        if (i > 0) {
            out.set(i, out.get(i - 1));
            out.set(i - 1, entry);
        }
        return out;
    }

    /** The list with `fresh` in the place of `old`, and nowhere else. */
    public static <T> List<T> replaced(List<T> list, T old, T fresh) {
        List<T> out = new ArrayList<>(list);
        if (!old.equals(fresh)) out.remove(fresh);
        int i = out.indexOf(old);
        if (i >= 0) out.set(i, fresh);
        return out;
    }

    /** "12 blocks north-east, 5 up"; "right here" within reach. */
    public static String way(int dx, int dy, int dz) {
        int far = (int) Math.round(Math.hypot(dx, dz));
        String height = Math.abs(dy) < 3 ? "" : ", " + Math.abs(dy) + (dy > 0 ? " up" : " down");
        if (far < 4) return height.isEmpty() ? "right here" : "right here" + height;
        String[] names = {"south", "south-west", "west", "north-west", "north", "north-east", "east", "south-east"};
        int eighth = (int) Math.round(Math.atan2(-dx, dz) / (Math.PI / 4));
        return far + " blocks " + names[Math.floorMod(eighth, 8)] + height;
    }

    /** What a refusal of the contract manager means. */
    public static String refusal(String error) {
        String code = error.replaceFirst("^ERR ", "");
        if (code.startsWith("claimed_by")) return "That chest belongs to someone else.";
        return switch (code) {
            case "no_permit" -> "You may not open that chest yourself.";
            case "too_far" -> "That is too far from the work site: " + H0WorkerPolicy.CHEST_REACH_BLOCKS + " blocks at most. Mira can carry goods farther.";
            case "same_as_pay" -> "That is a pay chest. Its Emeralds would be sorted away.";
            case "same_as_drop" -> "Mira empties that chest, and the wages with it.";
            case "loot_table_chest" -> "That chest is still untouched. Open it yourself first.";
            case "too_many_chests" -> "There are enough chests of that kind. Remove one first.";
            case "not_container", "no_chest_in_sight" -> "Only a chest, a trapped chest or a barrel will do.";
            case "overworld_only" -> "That chest is in another dimension.";
            default -> "That did not work. Nothing was changed.";
        };
    }
}
