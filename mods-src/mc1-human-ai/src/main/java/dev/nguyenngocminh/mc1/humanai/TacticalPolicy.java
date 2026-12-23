package dev.nguyenngocminh.mc1.humanai;

/**
 * Evolvable Tactical Genome driven by ai-director's Self-Learning Combat Harness.
 * All parameters are strictly bounded within fair human PvP limits (no speed/aimbot cheats).
 */
public final class TacticalPolicy {
    public float gappleHpThreshold;
    public float critJumpChance;
    public int strafeFlipTicks;
    public boolean axeShieldBreak;
    public boolean useEnderPearl;
    public boolean antiPillarBow;
    public boolean useChorusDodge;
    public int adaptationLevel;
    public String squadId;

    public TacticalPolicy(CombatStyle style) {
        this.gappleHpThreshold = 0.45f;
        this.critJumpChance = style.critJumpChance;
        this.strafeFlipTicks = (style.minStrafeFlipTicks + style.maxStrafeFlipTicks) / 2;
        this.axeShieldBreak = (style == CombatStyle.REAVER || style == CombatStyle.KNIGHT);
        this.useEnderPearl = (style == CombatStyle.VOIDWALKER);
        this.antiPillarBow = (style == CombatStyle.VOIDWALKER || style == CombatStyle.ARCHER);
        this.useChorusDodge = (style == CombatStyle.VOIDWALKER);
        this.adaptationLevel = 0;
        this.squadId = "";
    }

    public void apply(
            float gappleHp,
            float critChance,
            int strafeFlip,
            boolean axeBreak,
            boolean pearl,
            boolean antiPillar,
            int adaptLvl,
            String squad
    ) {
        this.gappleHpThreshold = Math.clamp(gappleHp, 0.30f, 0.65f);
        this.critJumpChance = Math.clamp(critChance, 0.12f, 0.62f);
        this.strafeFlipTicks = Math.clamp(strafeFlip, 10, 42);
        this.axeShieldBreak = axeBreak;
        this.useEnderPearl = pearl;
        this.antiPillarBow = antiPillar;
        this.adaptationLevel = Math.clamp(adaptLvl, 0, 5);
        this.squadId = (squad == null || squad.equalsIgnoreCase("none")) ? "" : squad.trim();
    }
}
