package dev.nguyenngocminh.mc1.humanai;

import java.util.Locale;

/**
 * Distinct human-like movement and PvP combat styles for Carpet Fake Players.
 */
public enum CombatStyle {
    ROGUE(
            false, // prefersBow
            false, // usesShield
            1,     // maxGapples
            0.35f, // critJumpChance
            16,    // minStrafeFlipTicks
            30,    // maxStrafeFlipTicks
            24.0f  // combatTurnSpeedDeg
    ),
    SWORDSMAN(
            false,
            true,
            1,
            0.32f,
            20,
            38,
            24.0f
    ),
    ARCHER(
            true,
            false,
            1,
            0.18f,
            18,
            34,
            22.0f
    ),
    KNIGHT(
            false,
            true,
            2,
            0.38f,
            24,
            42,
            22.0f
    ),
    REAVER(
            false,
            false,
            2,
            0.40f,
            18,
            34,
            25.0f
    );

    public final boolean prefersBow;
    public final boolean usesShield;
    public final int maxGapples;
    public final float critJumpChance;
    public final int minStrafeFlipTicks;
    public final int maxStrafeFlipTicks;
    public final float combatTurnSpeedDeg;

    CombatStyle(
            boolean prefersBow,
            boolean usesShield,
            int maxGapples,
            float critJumpChance,
            int minStrafeFlipTicks,
            int maxStrafeFlipTicks,
            float combatTurnSpeedDeg
    ) {
        this.prefersBow = prefersBow;
        this.usesShield = usesShield;
        this.maxGapples = maxGapples;
        this.critJumpChance = critJumpChance;
        this.minStrafeFlipTicks = minStrafeFlipTicks;
        this.maxStrafeFlipTicks = maxStrafeFlipTicks;
        this.combatTurnSpeedDeg = combatTurnSpeedDeg;
    }

    public static CombatStyle parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return SWORDSMAN;
        }
        return switch (raw.trim().toLowerCase(Locale.ROOT)) {
            case "rogue", "cutpurse", "assassin" -> ROGUE;
            case "archer", "ranger", "bow", "marksman" -> ARCHER;
            case "knight", "boss", "paladin", "lord" -> KNIGHT;
            case "reaver", "berserker", "axe", "brute" -> REAVER;
            default -> SWORDSMAN;
        };
    }
}
