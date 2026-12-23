package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.world.phys.Vec3;

import java.util.Locale;
import java.util.UUID;

/**
 * Per-Fake-Player 20 TPS runtime brain state (v2.0 with TacticalPolicy & CombatTelemetry).
 */
public final class HumanAiState {

    public enum Stance {
        PATROL,
        WARNING,
        HOSTILE;

        public static Stance parse(String raw) {
            if (raw == null || raw.isBlank()) {
                return PATROL;
            }
            return switch (raw.trim().toLowerCase(Locale.ROOT)) {
                case "warning", "standoff", "bandit" -> WARNING;
                case "hostile", "combat", "attack" -> HOSTILE;
                default -> PATROL;
            };
        }
    }

    public final String key;       // lowercase player name
    public String botName;         // actual ServerPlayer scoreboard name
    public CombatStyle style;
    public Stance stance;
    public Vec3 homePos;
    public final TacticalPolicy policy;
    public final CombatTelemetry telemetry = new CombatTelemetry();

    // Target tracking
    public UUID targetUuid;
    public String targetName;
    public Vec3 lastTargetPos;

    // Smooth human look interpolation
    public float currentYaw;
    public float currentPitch;
    public float idleLookYawOffset;
    public float idleLookPitch;
    public int idleLookTimer;

    // Patrol navigation
    public Vec3 waypoint;
    public int pauseTicks;
    public int waypointTimeoutTicks;

    // Combat micro-behaviors
    public int strafeDir = 1;
    public int strafeFlipTicks = 25;
    public int wTapTicks;
    public int jumpCooldownTicks;
    public int shieldTicks;
    public int shieldCooldownTicks;
    public int eatingTicks;
    public boolean isEatingGapple;
    public boolean isEatingChorus;
    public int gapplesUsed;
    public int bowDrawTicks;
    public int bowTargetDrawTicks = 20;
    public int bowCooldownTicks;
    public int pearlCooldownTicks;
    public int chorusCooldownTicks;
    public int potionCooldownTicks;
    public int crouchEmoteTicks;
    public int stuckTicks;
    public Vec3 lastPos;
    public int tickAge;

    public HumanAiState(String botName, CombatStyle style, Stance stance, Vec3 homePos, float initialYaw, float initialPitch) {
        this.key = botName.toLowerCase(Locale.ROOT);
        this.botName = botName;
        this.style = style;
        this.stance = stance;
        this.homePos = homePos;
        this.policy = new TacticalPolicy(style);
        this.currentYaw = initialYaw;
        this.currentPitch = initialPitch;
        this.lastPos = homePos;
    }
}
