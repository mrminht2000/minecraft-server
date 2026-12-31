package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.world.phys.Vec3;

import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;

/**
 * Per-Fake-Player 20 TPS runtime brain state (v3.0 with 12-Param Policy, Companion AI & Human Life).
 */
public final class HumanAiState {

    public enum Stance {
        PATROL,
        WARNING,
        HOSTILE,
        COMPANION_FOLLOW,
        COMPANION_GUARD;

        public static Stance parse(String raw) {
            if (raw == null || raw.isBlank()) {
                return PATROL;
            }
            return switch (raw.trim().toLowerCase(Locale.ROOT)) {
                case "warning", "standoff", "bandit" -> WARNING;
                case "hostile", "combat", "attack" -> HOSTILE;
                case "follow", "companion_follow" -> COMPANION_FOLLOW;
                case "guard", "companion_guard" -> COMPANION_GUARD;
                default -> PATROL;
            };
        }
    }

    public final String key;       // lowercase player name
    public String botName;         // actual ServerPlayer scoreboard name
    public CombatStyle style;
    public Stance stance;
    public Vec3 homePos;
    boolean goingHome = false; // fell far below it
    public final TacticalPolicy policy;
    public final CombatTelemetry telemetry = new CombatTelemetry();

    // Companion ownership (for Sera, Finn, Elara, Garrick hired via Mercenary Guild)
    public boolean isCompanion;
    public UUID ownerUuid;
    public String ownerName;
    public H5CompanionPolicy.Tier companionTier = H5CompanionPolicy.Tier.VETERAN;
    public H5CompanionPolicy.Role companionRole = H5CompanionPolicy.Role.SERA;
    public int companionGearTier = 2;
    public int companionLevel = 1;
    public int companionDeeds; // experience from fights since this NPC was attached
    public UUID ownerAttackTargetUuid;
    public long ownerAttackTargetTick = -1000L;
    public UUID ownerAttackerUuid;
    public long ownerAttackerTick = -1000L;
    public Vec3 companionTacticalPos = null;
    public H5CompanionPolicy.Tactic companionTactic = H5CompanionPolicy.Tactic.AGGRESSIVE;
    public UUID struckByUuid; // who hit this companion last
    public long struckByTick = -1000L;
    public long lastCompanionPosScoreTick = -100L;

    // Target tracking (player or hostile mob) + Phase I5 Threat Table
    public UUID targetUuid;
    public String targetName;
    public final ThreatTable threatTable = new ThreatTable();
    public int threatDecayTickCounter;
    public UUID mobTargetUuid;
    public UUID quarryUuid;      // the player this outlaw came for: he walks up to him from afar
    public boolean holdsGround;  // he had his say: whoever walks off now is not followed
    public UUID raidTargetUuid; // the merchant this bandit attacks during an ambush
    public int mobNoLosTicks;
    public Vec3 lastTargetPos;

    // Smooth human look interpolation
    public float currentYaw;
    public float currentPitch;
    public float idleLookYawOffset;
    public float idleLookPitch;
    public int idleLookTimer;

    // Patrol navigation, A* path cache, walk requests & human emotes
    public Vec3 waypoint;
    public int pauseTicks;
    public int waypointTimeoutTicks;
    public List<BlockPos> navPath = List.of();
    public int navIndex;
    public long lastPathTick = -100L;
    public BlockPos lastPathGoal;
    public int unstuckCooldownTicks;
    public UUID walkRequestTargetUuid;
    public int walkRequestTicks;
    public final Set<UUID> greetedPlayers = new HashSet<>();
    public int greetWaveTicks;

    // Combat micro-behaviors
    public int strafeDir = 1;
    public int strafeFlipTicks = 25;
    public int wTapTicks;
    public int jumpCooldownTicks;
    public int shieldTicks;
    public int shieldCooldownTicks;
    public int shieldReactionDelayTicks;
    public int pendingShieldDuration;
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
    public int cobwebCooldownTicks;
    public int waterCooldownTicks;
    public int windChargeCooldownTicks;
    public int crossbowCooldownTicks;
    public int archerShots;         // since the last look into the quiver
    public int archerReloadTicks;
    public int baitTicks;
    public int doorCooldownTicks;
    public int crouchEmoteTicks;
    public int stuckTicks;
    public int anchorStuckTicks;
    public Vec3 stuckAnchorPos;
    public Vec3 lastPos;
    public int tickAge;

    // v3.4 Anti-Trap, Tactical Retreat & Recovery + Attitude Emotes
    public int retreatTicks;
    public int retreatCooldownTicks;
    public int retreatCount;
    public long lastVehicleEscapeTick = -200L;
    public long lastBotHitTick = -1L; // HP.2 (P-5): initialized to -1 (set on combat start, never 0!)
    public long combatStartTick = -1L;
    public long lastCombatDamageTick = -1L;
    public long lastTargetWithin64Tick = -1L;
    public long lastHitByRealPlayerTick = -100000L;
    public long lastFriendlyWarningTick = -100000L; // a friendly NPC forgave a hit by a player
    public long lastCompanionThreatTick = -100000L;
    public long lastLavaKnockbackPlayerTick = -100000L;
    public HpCombatPolicy.CounterSituation activeSituation = HpCombatPolicy.CounterSituation.NORMAL;
    public HpCombatPolicy.CounterTactic activeTactic = null;
    public int tacticRotationIdx = 0;
    public int tacticTimerTicks = 0;
    public int tacticsTriedMask = 0;
    public Vec3 coverTargetPos = null;
    public int healRetreatsUsed = 0;
    public long lastBaitTick = -100000L;
    public int walkingAwayTicks = 0;
    public String walkAwayTargetName = "";
    public String walkAwayReason = "";
    public long walkAwayStartTick = -1L;
    public long lastPillarTick = -100000L;
    public Vec3 combatShore = null;
    public long combatShoreScanTick = -100000L;
    public final Set<BlockPos> combatPlacedBlocks = java.util.concurrent.ConcurrentHashMap.newKeySet();
    public final NpcWaterHelper.WaterTracker waterTracker = new NpcWaterHelper.WaterTracker();
    // Separate dig progress: the air-supply block clears waterTracker every tick the NPC is not digging for air
    public final NpcWaterHelper.WaterTracker cageDig = new NpcWaterHelper.WaterTracker();
    public boolean mustDigBeforeBlink; // recomputed every hostile tick, false in every other branch
    public final NpcWaterHelper.WaterTracker trapDig = new NpcWaterHelper.WaterTracker();
    public final NpcNavigator.NavSession navSession = new NpcNavigator.NavSession();
    public int directWayTick = -100;    // tickAge of the last look at the ground between NPC and opponent
    public boolean directWaySafe;
    public float unretaliatedDmgAccum;
    public int emoteTicks;
    public String activeEmote = "";
    public UUID emoteTargetUuid;
    public UUID lookFocusTargetUuid;
    public int lookFocusTicks;
    public String nemesisWeakness = ""; // fire | ranged | water | crit | daylight

    // v3.6 MC 26.4.1 PvP Mechanics (Mace Aerial Smash, Kinetic Spear Charge, Crossbow Charge, Shield-Bait, Duel Arena)
    public int spearChargeTicks;
    public int spearChargeCooldownTicks;
    public int maceCooldownTicks;
    public int crossbowChargeTicks;
    public int shieldDisabledTargetTicks;
    public int tridentCooldownTicks;
    public int fireChargeCooldownTicks;
    public int companionHealCooldownTicks;
    public int companionBuffCooldownTicks;
    public boolean duelMode;
    // What this NPC did before the duel; it goes back to it afterwards
    public Stance stanceBeforeDuel = Stance.PATROL;
    public UUID targetUuidBeforeDuel;
    public String targetNameBeforeDuel;
    public UUID testTargetUuid;

    // v3.7 Anti-Magic Milk Cleanse & End Anti-Void Guard
    public int milkCooldownTicks;
    public int voidSaveCooldownTicks;

    // HP.3 Shared Teleport Cooldown, Telegraph & Post-Blink Attack Lock
    public long lastTeleportTick = -100000L;
    public HpBlinkPolicy.TeleportMove lastTeleportMove = HpBlinkPolicy.TeleportMove.NONE;
    public int pendingBlinkTicks = 0;
    public HpBlinkPolicy.TeleportMove pendingBlinkMove = HpBlinkPolicy.TeleportMove.NONE;
    public Vec3 pendingBlinkLanding = null;
    public Vec3 pendingBlinkDest = null;
    public int postBlinkAttackLockTicks = 0;
    public final BigMovePolicy bigMove = new BigMovePolicy();
    public SignaturePolicy.Move signature; // the strong move he is about to do
    public SignaturePolicy.Move lastSignature;
    public int signaturePause;
    public int signatureTurn;
    SignatureMoves.Flight flight = SignatureMoves.Flight.NO;
    int flightTicks;
    Vec3 flightAim = Vec3.ZERO;
    SignaturePolicy.Move held;       // a move he is busy with for some seconds: shooting, riding
    int heldTicks;
    int heldPhase;
    Vec3 roundAim;                   // the next point on the way round the foe to that place
    int signatureUntil;              // tickAge after which a wind-up nobody finished is forgotten
    int squadSide;                   // -1 or 1: which way round the foe his place in the group is, 0: wherever he likes
    Vec3 moveAim;                    // the direction a move has chosen
    net.minecraft.world.entity.Entity steed; // the horse he called for one charge
    double strikePower = 7.0;        // attack damage with his own weapon
    net.minecraft.world.item.ItemStack flightChest; // his own chestplate while he wears an Elytra
    public float healthSeen; // at the start of this tick, before anybody struck
    public int wayTick = -100; // tickAge of the last look for a way to the opponent
    public boolean wayOpen = true;
    public int blindRideTicks; // on its horse, the enemy near but out of sight
    public int idleRideTicks; // on its horse, the enemy far or out of sight, and it does not get on
    public net.minecraft.world.phys.Vec3 idleRideAt;
    public int weaveTicks = 0;
    public float weaveDir = 1.0f;
    public final FightStatePolicy.Patience patience = new FightStatePolicy.Patience();
    public Vec3 waitSpot;              // where it waits while it refuses the bait
    public long waitSince = -1L;
    public boolean foundOut;           // was hit where it waits
    public final List<BlockPos> badGround = new java.util.ArrayList<>(); // places of this fight where it could not fight
    public int badGroundTicks;
    public Vec3 leaveGroundTo;
    public int leaveGroundTicks;
    public long lastBlowTick = -100000L; // last blow between this NPC and a player, either way
    public double closestDist = Double.MAX_VALUE;
    public Vec3 closestAt = Vec3.ZERO; // where the enemy stood then
    public UUID closestTo;             // and who that was: with a new enemy it starts anew
    public int challengeTicks;         // how long a traveller did not answer its challenge
    public long lastChallengeTick = -100000L;
    public final FightSharePolicy shares = new FightSharePolicy();
    public int blowTicks;            // in the leap of an announced blow
    public int blowCooldownTicks;
    public Vec3 blowAim;             // where he strikes: fixed just before the leap, so whoever steps aside is missed
    public int windedTicks;          // out of breath or off balance: he does nothing
    public float yieldShare;         // gives up at this share of his health; 0 = never
    public boolean surrendered;      // beaten and walking off: nobody hurts him, he hurts nobody
    public boolean peaceful;         // came to offer a duel: a blow is an answer, not a wound
    public final Set<String> mercyFor = new HashSet<>(); // players (lowercase) it would spare in this fight
    public double soloHealth; // its health against one person, once somebody joined
    public double crowdDamage; // how much harder it strikes since then
    public UUID sparing; // it waits while this player decides about the ransom

    // HT.3 / HT.4 Combat Bark & Snapshot runtime state
    public long lastBarkTick = -100000L;
    public final long[] lastBarkCodeTick = new long[HtCombatBarkPolicy.CueCode.values().length];
    public int barkSeenMask = 0;
    public int fleeingTicks = 0;
    public Vec3 fleeStartPos = null;
    public boolean wasFleeing = false;
    public int targetShieldedTicks = 0;
    public boolean targetWasHealing = false;
    public int consecutiveBotHits = 0;
    public long lastLongFightBarkTick = -1L;
    public long lastSnapshotEmitTick = -1L;
    public boolean prevBoxedInForBark = false;
    public final Set<HtCombatBarkPolicy.CueCode> pendingTickCues = java.util.concurrent.ConcurrentHashMap.newKeySet();

    /** The duel is over: a companion guards its owner again, a bandit goes back to its standoff or fight. */
    public void endDuel() {
        duelMode = false;
        stance = stanceBeforeDuel;
        targetUuid = targetUuidBeforeDuel;
        targetName = targetNameBeforeDuel;
    }

    public void resetCombatBarkState() {
        java.util.Arrays.fill(lastBarkCodeTick, -100000L);
        barkSeenMask = 0;
        fleeingTicks = 0;
        wasFleeing = false;
        targetShieldedTicks = 0;
        targetWasHealing = false;
        consecutiveBotHits = 0;
        lastLongFightBarkTick = -1L;
        lastSnapshotEmitTick = -1L;
        prevBoxedInForBark = false;
        pendingTickCues.clear();
    }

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
        java.util.Arrays.fill(this.lastBarkCodeTick, -100000L);
    }
}
