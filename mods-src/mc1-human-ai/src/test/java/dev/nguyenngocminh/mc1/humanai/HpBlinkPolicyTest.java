package dev.nguyenngocminh.mc1.humanai;

/**
 * Pure standalone unit tests for HP.3 (HpBlinkPolicy).
 */
public final class HpBlinkPolicyTest {

    private static int passed = 0;

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) throw new AssertionError("FAIL: " + msg);
        passed++;
    }

    private static void assertEquals(Object expected, Object actual, String msg) {
        if (!java.util.Objects.equals(expected, actual)) {
            throw new AssertionError("FAIL: " + msg + " (expected=" + expected + ", actual=" + actual + ")");
        }
        passed++;
    }

    public static void main(String[] args) {
        // 1. Base HP.3 combat cooldown table (20 TPS ticks)
        assertEquals(400L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.ARCANE_BLINK), "ARCANE_BLINK = 20s");
        assertEquals(320L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.SHADOW_STEP), "SHADOW_STEP = 16s");
        assertEquals(900L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK), "EMERGENCY_BLINK = 45s");
        assertEquals(120L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.VAULT), "VAULT = 6s");
        assertEquals(400L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.VEXIA_SHADOW_BLINK), "VEXIA_SHADOW_BLINK = 20s");
        assertEquals(400L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.ENDER_PEARL), "ENDER_PEARL = 20s");
        assertEquals(360L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.CHORUS_DODGE), "CHORUS_DODGE = 18s");
        assertEquals(1200L, HpBlinkPolicy.baseCombatCooldownTicks(HpBlinkPolicy.TeleportMove.VOID_SAVE), "VOID_SAVE = 60s");

        // 2. Env clamping
        assertEquals(50, HpBlinkPolicy.clampPvpCooldownPercent(20), "pvp pct clamp low 50");
        assertEquals(100, HpBlinkPolicy.clampPvpCooldownPercent(100), "pvp pct 100");
        assertEquals(200, HpBlinkPolicy.clampPvpCooldownPercent(200), "pvp pct 200");
        assertEquals(300, HpBlinkPolicy.clampPvpCooldownPercent(500), "pvp pct clamp high 300");

        assertEquals(2, HpBlinkPolicy.clampNavCooldownSeconds(1), "nav sec clamp low 2");
        assertEquals(5, HpBlinkPolicy.clampNavCooldownSeconds(5), "nav sec 5");
        assertEquals(30, HpBlinkPolicy.clampNavCooldownSeconds(99), "nav sec clamp high 30");

        // Scaled cooldown check
        assertEquals(600L, HpBlinkPolicy.combatCooldownTicks(HpBlinkPolicy.TeleportMove.ARCANE_BLINK, 150), "20s * 150% = 30s");
        assertEquals(200L, HpBlinkPolicy.combatCooldownTicks(HpBlinkPolicy.TeleportMove.ARCANE_BLINK, 50), "20s * 50% = 10s");

        // 3. Shared cooldown across ALL combat teleports (e.g. Ender Pearl locks Arcane Blink, Vault, Chorus)
        assertTrue(!HpBlinkPolicy.isTeleportReady(500L, 200L, HpBlinkPolicy.TeleportMove.ENDER_PEARL, true, 100, 5),
                "15s after ENDER_PEARL -> combat teleport still locked");
        assertTrue(HpBlinkPolicy.isTeleportReady(600L, 200L, HpBlinkPolicy.TeleportMove.ENDER_PEARL, true, 100, 5),
                "20s after ENDER_PEARL -> combat teleport ready");

        // 4. Transition from out-of-combat blink to combat switches cooldown to HP.3 table (no free first blink!)
        assertTrue(HpBlinkPolicy.isTeleportReady(200L, 100L, HpBlinkPolicy.TeleportMove.ARCANE_BLINK, false, 100, 5),
                "5s after out-of-combat blink -> ready while still out of combat");
        assertTrue(!HpBlinkPolicy.isTeleportReady(200L, 100L, HpBlinkPolicy.TeleportMove.ARCANE_BLINK, true, 100, 5),
                "5s after out-of-combat blink -> LOCKED when entering combat (needs 20s!)");

        // 5. Combat stuck-blink preconditions (moving stuck >= 40 ticks, dist > 4.5m, not intentional pause)
        assertTrue(!HpBlinkPolicy.canCombatStuckBlink(true, 50, 8.0, true), "intentionalPause blocks blink");
        assertTrue(!HpBlinkPolicy.canCombatStuckBlink(false, 39, 8.0, true), "< 40 ticks (2s) blocks blink");
        assertTrue(!HpBlinkPolicy.canCombatStuckBlink(false, 50, 4.5, true), "dist <= 4.5m blocks blink");
        assertTrue(!HpBlinkPolicy.canCombatStuckBlink(false, 50, 8.0, false), "cooldown not ready blocks blink");
        assertTrue(HpBlinkPolicy.canCombatStuckBlink(false, 40, 4.6, true), "all preconditions satisfied -> allow");

        // 6. Combat landing range & vault cap
        assertTrue(HpBlinkPolicy.isValidCombatBlinkLanding(8.0, 5.0), "8.0m jump landing 5.0m from target valid");
        assertTrue(!HpBlinkPolicy.isValidCombatBlinkLanding(8.1, 6.0), "> 8.0m jump rejected");
        assertTrue(!HpBlinkPolicy.isValidCombatBlinkLanding(5.0, 4.9), "< 5.0m from target rejected");
        assertTrue(HpBlinkPolicy.isValidVaultLanding(3.0), "3.0m vault valid");
        assertTrue(!HpBlinkPolicy.isValidVaultLanding(3.1), "> 3.0m vault rejected");

        // 7. Telegraph & post-blink attack lock
        assertEquals(10, HpBlinkPolicy.COMBAT_TELEGRAPH_TICKS, "telegraph = 0.5s (10 ticks)");
        assertEquals(15, HpBlinkPolicy.POST_BLINK_ATTACK_LOCK_TICKS, "post-blink attack lock = 0.75s (15 ticks)");

        // 8. HP.4 isNpcInCombat & out-of-combat nav blink checks
        assertTrue(HpBlinkPolicy.isNpcInCombat(true, false, false, 500L, -100000L), "hostile non-companion is in combat");
        assertTrue(HpBlinkPolicy.isNpcInCombat(false, false, false, 500L, 320L), "hit by real player 9s ago (180t) -> in combat");
        assertTrue(!HpBlinkPolicy.isNpcInCombat(false, false, false, 500L, 300L), "hit by real player 10s ago (200t) -> out of combat");
        assertTrue(!HpBlinkPolicy.isNpcInCombat(false, false, false, 500L, -100000L), "mob hit / merchant / Bram -> out of combat");
        assertTrue(HpBlinkPolicy.isNpcInCombat(false, true, true, 500L, -100000L), "companion fighting PvP NPC -> in combat");
        assertTrue(!HpBlinkPolicy.isNpcInCombat(false, true, false, 500L, -100000L), "companion fighting zombie -> out of combat");

        assertTrue(!HpBlinkPolicy.canNavBlink(true, 40, true), "intentionalPause blocks nav blink");
        assertTrue(!HpBlinkPolicy.canNavBlink(false, 29, true), "< 30 ticks (1.5s) blocks nav blink");
        assertTrue(!HpBlinkPolicy.canNavBlink(false, 30, false), "cooldown not ready blocks nav blink");
        assertTrue(HpBlinkPolicy.canNavBlink(false, 30, true), "30 ticks + not paused + ready -> allow nav blink");

        // 9. Horizontal stuck step check (jumping in place on dry ground must count as stuck!)
        assertTrue(HpBlinkPolicy.isStuckStep(0.0, 0.42, 0.0, false), "jumping in place on dry ground IS stuck");
        assertTrue(!HpBlinkPolicy.isStuckStep(0.0, 0.42, 0.0, true), "swimming/climbing vertically is real progress");
        assertTrue(!HpBlinkPolicy.isStuckStep(0.10, 0.0, 0.0, false), "horizontal walk > 0.063m/tick is NOT stuck");
        assertTrue(HpBlinkPolicy.isStuckStep(0.02, 0.0, 0.02, false), "tiny jitter < 0.004 sq IS stuck");

        // 10. 1.5m anchor no-progress check (pacing back and forth inside a sealed room IS stuck!)
        assertTrue(HpBlinkPolicy.isWithinStuckAnchor(0.0, 1.2, 1.2, false), "pacing 1.2m along z + jumping stays in anchor");
        assertTrue(!HpBlinkPolicy.isWithinStuckAnchor(1.6, 0.0, 0.0, false), "1.6m horizontal progress leaves anchor");
        assertTrue(!HpBlinkPolicy.isWithinStuckAnchor(0.0, 1.6, 0.0, true), "1.6m vertical swim/climb leaves anchor");
        assertTrue(HpBlinkPolicy.isWithinStuckAnchor(0.0, 2.5, 0.0, false), "vertical-only bounce on dry land stays in anchor");

        System.out.println("PASS: HpBlinkPolicyTest (" + passed + " assertions)");
    }
}
