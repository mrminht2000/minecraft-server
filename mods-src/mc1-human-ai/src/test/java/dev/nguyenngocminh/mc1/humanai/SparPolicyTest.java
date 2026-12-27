package dev.nguyenngocminh.mc1.humanai;

import java.util.UUID;

public final class SparPolicyTest {
    private static int checks;

    private static void eq(Object want, Object got, String what) {
        checks++;
        if (!want.equals(got)) throw new AssertionError(what + ": expected " + want + ", got " + got);
    }

    public static void main(String[] args) {
        UUID player = new UUID(0, 1), npc = new UUID(0, 2), other = new UUID(0, 3), wolf = new UUID(0, 4);
        eq(true, SparPolicy.allowsDamage(player, npc, player, npc), "the NPC hits the player");
        eq(true, SparPolicy.allowsDamage(player, npc, npc, player), "the player hits the NPC");
        eq(true, SparPolicy.allowsDamage(player, npc, player, player), "own explosion");
        eq(true, SparPolicy.allowsDamage(player, npc, player, null), "a fall");
        eq(false, SparPolicy.allowsDamage(player, npc, player, other), "a stranger or mob hits the player");
        eq(false, SparPolicy.allowsDamage(player, npc, npc, wolf), "a pet or companion hits the NPC");
        eq(false, SparPolicy.allowsDamage(player, npc, other, player), "the protected player hits somebody else");
        eq(false, SparPolicy.allowsDamage(player, npc, other, npc), "the NPC hits a bystander");
        eq(true, SparPolicy.allowsDamage(player, npc, other, wolf), "a fight elsewhere");

        eq(false, SparPolicy.mustReturnToStart(true, true, false, 0.5), "beaten on firm ground: stays");
        eq(true, SparPolicy.mustReturnToStart(true, false, false, 0), "drowned, burnt or fell");
        eq(true, SparPolicy.mustReturnToStart(true, true, true, 0), "beaten in lava");
        eq(true, SparPolicy.mustReturnToStart(false, true, false, 40), "won while falling into the void");
        eq(false, SparPolicy.mustReturnToStart(false, true, false, 0), "won on the ground");

        eq(-1, SparPolicy.remainingEffectTicks(true, 0, 9999), "endless stays endless");
        eq(200, SparPolicy.remainingEffectTicks(false, 1200, 1000), "the time of the duel counts");
        eq(0, SparPolicy.remainingEffectTicks(false, 600, 1000), "no duel makes a potion last longer");

        eq(6.0f, SparPolicy.healthAfter(true, 1.0f, 0.0f), "beaten: enough to walk away");
        eq(1.0f, SparPolicy.healthAfter(false, 1.0f, 1.0f), "giving up heals nobody");
        eq(18.0f, SparPolicy.healthAfter(false, 18.0f, 3.0f), "the duel costs no health");
        System.out.println("SparPolicyTest: " + checks + " assertions passed");
    }
}
