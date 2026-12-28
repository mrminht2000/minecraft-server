package dev.nguyenngocminh.mc1.humanai;

import java.util.HashSet;
import java.util.List;
import java.util.Set;

public final class CavePolicyTest {
    private static int checks;

    private static void eq(Object want, Object got, String what) {
        checks++;
        if (!want.equals(got)) throw new AssertionError(what + ": expected " + want + ", got " + got);
    }

    public static void main(String[] args) {
        // time and money
        for (int bad : new int[]{-20, 0, 19, 30, 200, Integer.MAX_VALUE}) eq(false, CavePolicy.validMinutes(bad), "minutes " + bad);
        eq(true, CavePolicy.validMinutes(20), "one period");
        eq(true, CavePolicy.validMinutes(180), "three hours");
        eq(true, CavePolicy.fitsLimit(0, 180), "three hours from nothing");
        eq(false, CavePolicy.fitsLimit(1, 180), "never more than three hours at once");
        eq(256, CavePolicy.torchesFor(40), "128 torches per period");
        eq(1, CavePolicy.minutesLeft(1), "a started minute counts");
        eq(0, CavePolicy.minutesLeft(-5), "no trip");
        eq(6, CavePolicy.refund(6, 20, 20 * 1200), "ended before it began");
        eq(3, CavePolicy.refund(6, 20, 10 * 1200 + 1199), "only full minutes");
        eq(0, CavePolicy.refund(6, 20, 3 * 1200), "less than one Emerald");
        eq(9, CavePolicy.refund(12, 40, 30 * 1200), "an extended trip");
        eq(0, CavePolicy.refund(6, 20, 0), "used up");
        eq(6, CavePolicy.refund(6, 20, Integer.MAX_VALUE), "never more than was paid");
        eq(true, CavePolicy.isCaveWorld("minecraft:the_nether"), "the Nether");
        eq(false, CavePolicy.isCaveWorld("minecraft:the_end"), "not the End");

        eq(true, CavePolicy.givesFill("minecraft:stone"), "stone leaves cobblestone to build with");
        eq(true, CavePolicy.givesFill("minecraft:deepslate"), "deepslate too");
        eq(false, CavePolicy.givesFill("minecraft:gravel"), "gravel holds nothing");

        // ore
        eq(CavePolicy.Find.ORE, CavePolicy.find("minecraft:deepslate_iron_ore"), "iron");
        eq(CavePolicy.Find.ORE, CavePolicy.find("minecraft:nether_quartz_ore"), "quartz");
        eq(CavePolicy.Find.ORE, CavePolicy.find("minecraft:nether_gold_ore"), "Nether gold");
        for (String rare : List.of("minecraft:diamond_ore", "minecraft:deepslate_emerald_ore", "minecraft:ancient_debris")) {
            eq(CavePolicy.Find.RARE, CavePolicy.find(rare), rare);
        }
        eq(CavePolicy.Find.NONE, CavePolicy.find("minecraft:diamond_block"), "somebody's treasure is no ore");
        eq(true, CavePolicy.isHeard("minecraft:deepslate_diamond_ore"), "hears diamonds");
        eq(false, CavePolicy.isHeard("minecraft:emerald_ore"), "does not hear emeralds");
        eq(CavePolicy.veinKind("minecraft:coal_ore"), CavePolicy.veinKind("minecraft:deepslate_coal_ore"), "one vein");
        eq(true, CavePolicy.isNatural("minecraft:netherrack"), "netherrack");
        eq(true, CavePolicy.isNatural("minecraft:ancient_debris"), "debris");
        for (String built : List.of("minecraft:cobblestone", "minecraft:oak_planks", "minecraft:obsidian", "minecraft:nether_bricks", "minecraft:chest")) {
            eq(false, CavePolicy.isNatural(built), built);
        }
        eq(true, CavePolicy.isRubble("minecraft:cobbled_deepslate"), "stone stays with him");
        eq(true, CavePolicy.isRubble("minecraft:gravel"), "gravel too");
        for (String goods : List.of("minecraft:raw_iron", "minecraft:diamond", "minecraft:flint", "minecraft:ancient_debris", "minecraft:iron_ore")) {
            eq(false, CavePolicy.isRubble(goods), goods + " is handed over");
        }

        // light
        eq(true, CavePolicy.needsTorch(0, 0, 99), "dark");
        eq(false, CavePolicy.needsTorch(1, 0, 99), "a torch reaches here");
        eq(false, CavePolicy.needsTorch(0, 4, 99), "daylight");
        eq(false, CavePolicy.needsTorch(0, 0, 3), "the light of the last torch has not spread yet");

        // the player's feet
        eq(true, CavePolicy.isAtFeet(0, -1, 0), "under him");
        eq(true, CavePolicy.isAtFeet(1, 0, -1), "beside his feet");
        eq(false, CavePolicy.isAtFeet(0, 2, 0), "over his head");
        eq(false, CavePolicy.isAtFeet(2, 0, 0), "a step away");

        // distance
        eq(false, CavePolicy.returns(16, false), "works in reach");
        eq(true, CavePolicy.returns(17, false), "goes back");
        eq(true, CavePolicy.returns(10, true), "all the way");
        eq(false, CavePolicy.returns(4, true), "arrived");
        eq(false, CavePolicy.isLost(32), "walks");
        eq(true, CavePolicy.isLost(33), "catches up at once");
        eq(true, CavePolicy.leaderWaits(9, false), "waits");
        eq(true, CavePolicy.leaderWaits(6, true), "until the player is close");
        eq(false, CavePolicy.leaderWaits(6, false), "leads on");
        eq("below", CavePolicy.direction(1, -9, 0), "straight down");
        eq("north", CavePolicy.direction(0, -9, -5), "north");

        // stairs
        eq(false, CavePolicy.isOut(true, 20, 63), "the bottom of a ravine");
        eq(false, CavePolicy.isOut(false, 80, 63), "inside a mountain");
        eq(true, CavePolicy.isOut(true, 61, 63), "the shore");
        // a full spiral: no step fills the room of an earlier one or digs away an earlier stair
        H3DorinPolicy.Pos feet = new H3DorinPolicy.Pos(0, 10, 0);
        H3DorinPolicy.Direction2D dir = H3DorinPolicy.Direction2D.NORTH;
        Set<H3DorinPolicy.Pos> room = new HashSet<>(), stairs = new HashSet<>();
        for (int i = 0; i < 12; i++) {
            List<H3DorinPolicy.Pos> cells = CavePolicy.stairCells(feet, dir);
            H3DorinPolicy.Pos stair = cells.get(3);
            eq(feet.y(), stair.y(), "the stair lies in front of the feet");
            eq(false, room.contains(stair), "step " + i + " keeps the way below open");
            for (H3DorinPolicy.Pos p : cells.subList(0, 3)) eq(false, stairs.contains(p), "step " + i + " keeps the stairs below");
            room.addAll(cells.subList(0, 3));
            stairs.add(stair);
            feet = new H3DorinPolicy.Pos(stair.x(), stair.y() + 1, stair.z());
            dir = CavePolicy.stairDirections(dir).get(1);
        }
        eq(22, feet.y(), "one block up per step");
        eq(4, CavePolicy.stairDirections(null).size(), "any way at first");
        eq(false, CavePolicy.stairDirections(H3DorinPolicy.Direction2D.EAST).contains(H3DorinPolicy.Direction2D.WEST), "never back");
        System.out.println("CavePolicyTest: " + checks + " assertions passed");
    }
}
