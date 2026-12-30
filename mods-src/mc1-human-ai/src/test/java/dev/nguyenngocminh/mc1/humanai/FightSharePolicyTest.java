package dev.nguyenngocminh.mc1.humanai;

public final class FightSharePolicyTest {
    private static int checks;

    private static void eq(Object want, Object got, String what) {
        checks++;
        if (!want.equals(got)) throw new AssertionError(what + ": expected " + want + ", got " + got);
    }

    public static void main(String[] args) {
        FightSharePolicy s = new FightSharePolicy();
        eq(false, s.addOwn("Ann", 30), "the first person brings no extra health");
        eq(false, s.addOwn("Ben", 2), "a stray arrow is no help");
        eq(true, s.addOwn("Ben", 3), "the second person joins");
        eq(false, s.addOwn("Ben", 30), "and joins only once");
        eq(true, s.addOwn("Cid", 5), "third");
        eq(true, s.addOwn("Dot", 5), "fourth");
        eq(false, s.addOwn("Eve", 5), "a fifth changes nothing");

        FightSharePolicy f = new FightSharePolicy();
        f.addOwn("Ann", 12);
        eq(false, f.addAlly("Ann", "Sera", 3), "a scratch by a hired fighter");
        eq(true, f.addAlly("Ann", "Sera", 3), "now she is part of the fight");
        eq(false, f.addAlly("Ann", "Finn", 2), "the other one not yet");
        eq(false, f.addAlly("Ann", "Sera", 0), "a missed blow");
        f.addOther(4);
        eq("{\"bot\":\"Garrett\",\"total\":24.0,\"last\":\"Ann\",\"lastAlly\":true,\"own\":{\"Ann\":12.0},\"ally\":{\"Ann\":8.0}}",
                f.toJson("Garrett", "Ann", true), "the report");
        eq(60.0, f.deadlyDamage(60), "health unknown: the blow as it is");
        f.setHealthLeft(3);
        eq(3.0, f.deadlyDamage(60), "never more than the health that was left");
        System.out.println("FightSharePolicyTest: " + checks + " assertions passed");
    }
}
