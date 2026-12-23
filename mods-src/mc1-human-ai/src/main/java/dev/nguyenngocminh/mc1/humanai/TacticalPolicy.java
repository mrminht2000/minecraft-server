package dev.nguyenngocminh.mc1.humanai;

/**
 * Evolvable 12-Parameter Tactical Genome driven by ai-director's Self-Learning Combat Harness v3.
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
    // v3 Extended Tactical Genome (6 new evolvable counters!)
    public boolean useCobwebTrap;
    public boolean useWaterMlg;
    public boolean useWindCharge;
    public boolean useCrossbowBurst;
    public boolean baitAndRetreat;
    public float flankAggression;
    public int adaptationLevel; // Lv.0 -> Lv.10
    public String squadId;

    public TacticalPolicy(CombatStyle style) {
        this.gappleHpThreshold = 0.45f;
        this.critJumpChance = style.critJumpChance;
        this.strafeFlipTicks = (style.minStrafeFlipTicks + style.maxStrafeFlipTicks) / 2;
        this.axeShieldBreak = (style == CombatStyle.REAVER || style == CombatStyle.KNIGHT);
        this.useEnderPearl = (style == CombatStyle.VOIDWALKER);
        this.antiPillarBow = (style == CombatStyle.VOIDWALKER || style == CombatStyle.ARCHER);
        this.useChorusDodge = (style == CombatStyle.VOIDWALKER);
        this.useCobwebTrap = (style == CombatStyle.HEXBLADE);
        this.useWaterMlg = (style == CombatStyle.KNIGHT || style == CombatStyle.VOIDWALKER);
        this.useWindCharge = false;
        this.useCrossbowBurst = (style == CombatStyle.ARCHER);
        this.baitAndRetreat = (style == CombatStyle.ROGUE || style == CombatStyle.HEXBLADE || style == CombatStyle.VOIDWALKER);
        this.flankAggression = (style == CombatStyle.ROGUE || style == CombatStyle.ARCHER || style == CombatStyle.HEXBLADE) ? 0.70f : 0.30f;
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
        this.gappleHpThreshold = Math.clamp(gappleHp, 0.30f, 0.68f);
        this.critJumpChance = Math.clamp(critChance, 0.12f, 0.68f);
        this.strafeFlipTicks = Math.clamp(strafeFlip, 9, 42);
        this.axeShieldBreak = axeBreak;
        this.useEnderPearl = pearl;
        this.antiPillarBow = antiPillar;
        this.adaptationLevel = Math.clamp(adaptLvl, 0, 10);
        this.squadId = (squad == null || squad.equalsIgnoreCase("none")) ? "" : squad.trim();
    }

    public void applyExtended(
            boolean cobweb,
            boolean waterMlg,
            boolean windCharge,
            boolean crossbow,
            boolean bait,
            float flank
    ) {
        this.useCobwebTrap = cobweb;
        this.useWaterMlg = waterMlg;
        this.useWindCharge = windCharge;
        this.useCrossbowBurst = crossbow;
        this.baitAndRetreat = bait;
        this.flankAggression = Math.clamp(flank, 0.0f, 1.0f);
    }
}
