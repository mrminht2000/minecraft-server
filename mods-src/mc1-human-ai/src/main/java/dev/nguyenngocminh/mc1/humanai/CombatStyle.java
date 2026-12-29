package dev.nguyenngocminh.mc1.humanai;

import java.util.Locale;

/**
 * Distinct human-like movement and PvP combat styles for Carpet Fake Players.
 */
public enum CombatStyle {
    ROGUE(false, false, false, 1, 0.35f, 16, 30, 24.0f, 0.18f, 0.10f),
    SWORDSMAN(false, true, false, 1, 0.32f, 20, 38, 24.0f, 0.16f, 0.09f),
    ARCHER(true, false, false, 1, 0.18f, 18, 34, 22.0f, 0.14f, 0.08f),
    KNIGHT(false, true, false, 2, 0.38f, 24, 42, 22.0f, 0.12f, 0.06f),
    REAVER(false, false, false, 2, 0.40f, 18, 34, 25.0f, 0.22f, 0.12f),
    VOIDWALKER(false, false, false, 2, 0.42f, 14, 26, 26.0f, 0.10f, 0.05f),
    CLERIC(false, false, true, 2, 0.20f, 22, 36, 22.0f, 0.18f, 0.10f),
    HEXBLADE(false, false, true, 2, 0.36f, 15, 28, 25.0f, 0.15f, 0.08f),
    LANCER(false, true, false, 2, 0.34f, 18, 32, 24.0f, 0.14f, 0.07f),
    /** Only one announced leaping blow at a time, then out of breath (Pip). */
    SQUIRE(false, false, false, 0, 0.0f, 26, 44, 20.0f, 0.10f, 0.05f),
    /** A plain axe fighter with an announced heavy blow (Brute). */
    BRUISER(false, false, false, 2, 0.20f, 24, 40, 20.0f, 0.16f, 0.12f),
    /** Crouches, leaps and comes down with the mace; open for a moment after a miss (Talon). */
    SMASHER(false, false, false, 2, 0.30f, 18, 34, 25.0f, 0.14f, 0.08f);

    public final boolean prefersBow;
    public final boolean usesShield;
    public final boolean isCleric;
    public final int maxGapples;
    public final float critJumpChance;
    public final int minStrafeFlipTicks;
    public final int maxStrafeFlipTicks;
    public final float combatTurnSpeedDeg;
    public final float aimJitterRad;
    public final float meleeMissChance;

    CombatStyle(
            boolean prefersBow,
            boolean usesShield,
            boolean isCleric,
            int maxGapples,
            float critJumpChance,
            int minStrafeFlipTicks,
            int maxStrafeFlipTicks,
            float combatTurnSpeedDeg,
            float aimJitterRad,
            float meleeMissChance
    ) {
        this.prefersBow = prefersBow;
        this.usesShield = usesShield;
        this.isCleric = isCleric;
        this.maxGapples = maxGapples;
        this.critJumpChance = critJumpChance;
        this.minStrafeFlipTicks = minStrafeFlipTicks;
        this.maxStrafeFlipTicks = maxStrafeFlipTicks;
        this.combatTurnSpeedDeg = combatTurnSpeedDeg;
        this.aimJitterRad = aimJitterRad;
        this.meleeMissChance = meleeMissChance;
    }

    public static CombatStyle parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return SWORDSMAN;
        }
        return switch (raw.trim().toLowerCase(Locale.ROOT)) {
            case "rogue", "cutpurse", "assassin" -> ROGUE;
            case "archer", "ranger", "bow", "marksman" -> ARCHER;
            case "knight", "boss", "paladin", "lord", "vanguard" -> KNIGHT;
            case "reaver", "berserker", "axe", "brute" -> REAVER;
            case "voidwalker", "ender", "void" -> VOIDWALKER;
            case "cleric", "healer", "acolyte", "support" -> CLERIC;
            case "hexblade", "witch", "morrigan", "warlock" -> HEXBLADE;
            case "squire" -> SQUIRE;
            case "bruiser" -> BRUISER;
            case "smasher" -> SMASHER;
            case "lancer", "spear", "spearman", "pikeman" -> LANCER;
            default -> SWORDSMAN;
        };
    }
}
