package dev.nguyenngocminh.mc1.humanai;

public final class MercyPolicyTest {
    private static int checks;

    private static void eq(Object want, Object got, String what) {
        checks++;
        if (!want.equals(got)) throw new AssertionError(what + ": expected " + want + ", got " + got);
    }

    public static void main(String[] args) {
        eq(true, MercyPolicy.isItsDoing(true, true, "player", 9999), "its own blow");
        eq(true, MercyPolicy.isItsDoing(false, false, "onFire", 40), "the fire of its sword");
        eq(true, MercyPolicy.isItsDoing(false, false, "fall", 40), "knocked off a cliff");
        eq(false, MercyPolicy.isItsDoing(false, false, "onFire", 200), "an old fire");
        eq(false, MercyPolicy.isItsDoing(false, false, "lava", 10), "lava is lava");
        eq(false, MercyPolicy.isItsDoing(false, false, "outOfWorld", 10), "the void");
        eq(false, MercyPolicy.isItsDoing(false, true, "mob", 10), "a zombie");

        eq(false, MercyPolicy.sparesNow(false, true, true, 0), "no promise: the game goes its way");
        eq(false, MercyPolicy.sparesNow(true, true, false, 4.5f), "still fit to fight");
        eq(true, MercyPolicy.sparesNow(true, true, false, 4.0f), "two hearts left");
        eq(true, MercyPolicy.sparesNow(true, true, true, 0), "a deadly blow from more health");
        eq(false, MercyPolicy.sparesNow(true, false, true, 0), "somebody else's blow");

        eq(true, MercyPolicy.stops(false, "wolves", "wolves"), "a squad mate without a promise stops too");
        eq(false, MercyPolicy.stops(false, "", ""), "two loners are no squad");
        eq(false, MercyPolicy.stops(false, "wolves", "ravens"), "somebody else's squad fights on");

        eq(MercyPolicy.Blow.IGNORED, MercyPolicy.blowByPlayer(false, 10), "already on its way");
        eq(MercyPolicy.Blow.REFUSES, MercyPolicy.blowByPlayer(false, 60), "an answer with the sword");
        eq(MercyPolicy.Blow.BETRAYS, MercyPolicy.blowByPlayer(true, 60), "a stab in the back");
        System.out.println("MercyPolicyTest: " + checks + " assertions passed");
    }
}
