package dev.nguyenngocminh.mc1.humanai;

import dev.nguyenngocminh.mc1.humanai.BellZonePolicy.Notice;

public final class BellZonePolicyTest {
    private static int checks;

    private static void eq(Object want, Object got, String what) {
        checks++;
        if (!want.equals(got)) throw new AssertionError(what + ": want " + want + ", got " + got);
    }

    public static void main(String[] args) {
        BellZonePolicy z = new BellZonePolicy();
        eq(Notice.NONE, z.update(false, 0), "outside from the start");
        eq(Notice.ENTER, z.update(true, 60), "enter");
        eq(true, z.isInside(), "inside after enter");
        eq(Notice.NONE, z.update(true, 120), "stay");

        eq(Notice.NONE, z.update(false, 2000), "one check outside is not leaving");
        eq(true, z.isInside(), "still inside after one check");
        eq(Notice.NONE, z.update(true, 2060), "back in without a second enter message");
        eq(Notice.NONE, z.update(false, 2120), "the outside count starts again");
        eq(Notice.LEAVE, z.update(false, 2180), "leave after two checks");
        eq(false, z.isInside(), "outside");

        eq(Notice.NONE, z.update(true, 2240), "enter again too soon: silent");
        eq(true, z.isInside(), "but the icon is back at once");
        int notices = 0;
        for (long t = 10_000; t < 10_000 + 12_000; t += 60) {
            if (z.update((t / 180) % 2 == 0, t) != Notice.NONE) notices++;
        }
        eq(true, notices <= 10, "10 minutes on the border gives at most one message a minute, got " + notices);
        eq(true, notices >= 5, "messages still come through");
        eq(true, BellZonePolicy.ICON_TICKS > 2 * 60, "icon must survive a late check");

        for (Notice n : new Notice[]{Notice.ENTER, Notice.LEAVE}) {
            for (boolean vi : new boolean[]{true, false}) {
                eq(true, !BellZonePolicy.text(n, vi).isBlank() && BellZonePolicy.text(n, vi).length() <= 60, n + " text");
            }
        }
        System.out.println("BellZonePolicyTest: " + checks + " assertions passed");
    }
}
