package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.helpers.EntityPlayerActionPack;
import dev.nguyenngocminh.mc1.humanai.mixin.ActionPackMoveAccessor;
import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.ItemTags;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.animal.golem.IronGolem;
import net.minecraft.world.entity.animal.wolf.Wolf;
import net.minecraft.world.entity.monster.Creeper;
import net.minecraft.world.entity.monster.Monster;
import net.minecraft.world.entity.projectile.hurtingprojectile.SmallFireball;
import net.minecraft.world.item.CrossbowItem;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.MaceItem;
import net.minecraft.world.item.component.SwingAnimation;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.DoorBlock;
import net.minecraft.world.level.block.FenceGateBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;

import java.util.List;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 20 TPS human-like movement, scouting, Squad Support, and Adaptive PvP Combat controller.
 * Features:
 * - Natural patrol & eye contact
 * - Sprint + dynamic circle-strafe + Jump-Crits + W-Tap sprint reset
 * - Active Shield blocking + real PvP Axe Shield-Break swap
 * - Retreat & visible Golden Apple eating (adaptive HP threshold)
 * - Predictive Bow archery + Anti-Pillar Bow switch
 * - Predictive Ender Pearl gap-close / anti-pillar & Chorus Fruit dodge
 * - Squad Battle Cleric throwing real Splash Potions to heal allies & debuff enemies
 * - Live Combat Telemetry sampling for Self-Learning Harness
 */
public final class HumanAiController {

    private static final double MAX_AGGRO_RANGE = 42.0;
    private static final double WARNING_RANGE = 22.0;
    private static final double QUARRY_NEAR = 11.0;
    private static final double QUARRY_FAR = 160.0;
    private static final double PATROL_EYE_CONTACT_RANGE = 14.0;
    private static final double MELEE_REACH = 3.35;
    private static final double FELL_BELOW_HOME = 5.0; // a wayfarer this far down goes home before he strolls on
    private static final double CATCH_UP_DISTANCE = 8.0; // a companion this far behind sprint-jumps

    private HumanAiController() {
    }

    public static void tickBot(ServerPlayer bot, HumanAiState state, HumanAiManager manager, long serverTick) {
        if (!bot.isAlive() || bot.isRemoved() || bot.isSpectator()) {
            return;
        }
        if (!(bot instanceof ServerPlayerInterface spi)) {
            return;
        }

        EntityPlayerActionPack pack = spi.getActionPack();
        state.tickAge++;
        state.healthSeen = bot.getHealth() + bot.getAbsorptionAmount();
        state.mustDigBeforeBlink = false;

        if (state.tickAge % 20 == 0) {
            // Keep food at 17 (allows sprinting like a real player, while DISABLING infinite free food regen!
            // NPCs must heal strictly via finite Golden Apples or Potions just like real players.)
            if (bot.getFoodData().getFoodLevel() != 17) {
                bot.getFoodData().setFoodLevel(17);
            }
            if (bot.getFoodData().getSaturationLevel() > 0.0f) {
                bot.getFoodData().setSaturation(0.0f);
            }
        }

        // Decrement timers
        if (state.jumpCooldownTicks > 0) state.jumpCooldownTicks--;
        if (state.shieldCooldownTicks > 0) state.shieldCooldownTicks--;
        if (state.bowCooldownTicks > 0) state.bowCooldownTicks--;
        if (state.pearlCooldownTicks > 0) state.pearlCooldownTicks--;
        if (state.chorusCooldownTicks > 0) state.chorusCooldownTicks--;
        if (state.potionCooldownTicks > 0) state.potionCooldownTicks--;
        if (state.cobwebCooldownTicks > 0) state.cobwebCooldownTicks--;
        if (state.waterCooldownTicks > 0) state.waterCooldownTicks--;
        if (state.windChargeCooldownTicks > 0) state.windChargeCooldownTicks--;
        if (state.crossbowCooldownTicks > 0) state.crossbowCooldownTicks--;
        if (state.archerReloadTicks > 0) state.archerReloadTicks--;
        if (state.baitTicks > 0) state.baitTicks--;
        if (state.doorCooldownTicks > 0) state.doorCooldownTicks--;
        if (state.unstuckCooldownTicks > 0) state.unstuckCooldownTicks--;
        if (state.walkRequestTicks > 0 && !state.navSession.way.busy()) state.walkRequestTicks--;
        if (state.retreatTicks > 0) state.retreatTicks--;
        if (state.retreatCooldownTicks > 0) state.retreatCooldownTicks--;
        if (state.spearChargeTicks > 0) state.spearChargeTicks--;
        if (state.spearChargeCooldownTicks > 0) state.spearChargeCooldownTicks--;
        if (state.maceLeapTicks > 0) state.maceLeapTicks--;
        if (state.maceCooldownTicks > 0) state.maceCooldownTicks--;
        if (state.blowCooldownTicks > 0) state.blowCooldownTicks--;
        if (state.shieldDisabledTargetTicks > 0) state.shieldDisabledTargetTicks--;
        if (state.tridentCooldownTicks > 0) state.tridentCooldownTicks--;
        if (state.fireChargeCooldownTicks > 0) state.fireChargeCooldownTicks--;
        if (state.companionHealCooldownTicks > 0) state.companionHealCooldownTicks--;
        if (state.companionBuffCooldownTicks > 0) state.companionBuffCooldownTicks--;
        if (state.milkCooldownTicks > 0) state.milkCooldownTicks--;
        if (state.voidSaveCooldownTicks > 0) state.voidSaveCooldownTicks--;
        if (state.postBlinkAttackLockTicks > 0) state.postBlinkAttackLockTicks--;
        if (state.signaturePause > 0) state.signaturePause--;
        if (state.stance != HumanAiState.Stance.HOSTILE) SignatureMoves.land(bot, state); // the fight ended while he was in the air

        // HP.3: Finish any pending combat blink telegraph (0.5s particles/sound -> teleport -> 0.75s attack lock!)
        if (state.pendingBlinkTicks > 0) {
            state.pendingBlinkTicks--;
            if (state.pendingBlinkTicks == 0 && state.pendingBlinkLanding != null && state.pendingBlinkMove != HpBlinkPolicy.TeleportMove.NONE) {
                HumanPathfinder.UnstuckPlan p = new HumanPathfinder.UnstuckPlan(state.pendingBlinkMove, state.pendingBlinkLanding, null);
                Vec3 dest = state.pendingBlinkDest != null ? state.pendingBlinkDest : state.pendingBlinkLanding;
                HpBlinkPolicy.TeleportMove applied = HumanPathfinder.applyUnstuckPlan(bot, dest, p, manager, true);
                if (applied != HpBlinkPolicy.TeleportMove.NONE) {
                    state.lastTeleportTick = serverTick;
                    state.lastTeleportMove = applied;
                    state.postBlinkAttackLockTicks = HpBlinkPolicy.POST_BLINK_ATTACK_LOCK_TICKS;
                    state.navPath = List.of();
                    state.navIndex = 0;
                    state.lastPathTick = -100L;
                    state.stuckTicks = 0;
                }
                state.pendingBlinkMove = HpBlinkPolicy.TeleportMove.NONE;
                state.pendingBlinkLanding = null;
                state.pendingBlinkDest = null;
            }
            return;
        }
        if (state.emoteTicks > 0) {
            state.emoteTicks--;
            if (state.emoteTicks == 0) {
                pack.setSneaking(false);
                state.activeEmote = "";
            }
        }
        if (state.lookFocusTicks > 0) {
            state.lookFocusTicks--;
            if (state.stance != HumanAiState.Stance.HOSTILE && state.lookFocusTargetUuid != null) {
                ServerPlayer focusP = bot.level().getServer().getPlayerList().getPlayer(state.lookFocusTargetUuid);
                if (focusP != null && focusP.level() == bot.level() && focusP.isAlive()) {
                    smoothLookAt(bot, pack, state, focusP.getEyePosition(), 24.0f);
                }
            } else {
                state.lookFocusTicks = 0;
                state.lookFocusTargetUuid = null;
            }
            if (state.lookFocusTicks == 0) {
                state.lookFocusTargetUuid = null;
            }
        }
        if (state.greetWaveTicks > 0) state.greetWaveTicks--;
        if (state.wTapTicks > 0) state.wTapTicks--;
        if (state.crouchEmoteTicks > 0) state.crouchEmoteTicks--;

        if (manager.getRaces().isRacing(bot)) {
            return; // the race moves her boat
        }

        // Anti-Trap #1: Instant Boat / Minecart escape (NEVER dismount own themed `mc1_mount` steed!)
        if (bot.isPassenger()) {
            Entity veh = bot.getVehicle();
            if (veh != null && !veh.entityTags().contains("mc1_mount")) {
                bot.stopRiding();
                state.telemetry.vehicleTrapCount++;
                if (!(veh instanceof LivingEntity)) {
                    if ((serverTick - state.lastVehicleEscapeTick) < 200L) {
                        veh.discard();
                    }
                }
                state.lastVehicleEscapeTick = serverTick;
                bot.push(0.0, 0.40, 0.0);
                bot.level().sendParticles(ParticleTypes.CLOUD, bot.getX(), bot.getY() + 0.5, bot.getZ(), 8, 0.3, 0.2, 0.3, 0.03);
            }
        }

        // Anti-Trap #2: Dig strictly natural blocks (dirt, stone, sand, gravel, powder snow, cobweb, leaves) out of the NPC's
        // own two cells when suffocating, freezing or webbed. A cage around it is BREAK_CAGE_BLOCKS' job.
        if (bot.isInWall() || bot.getTicksFrozen() > 15
                || bot.level().getBlockState(bot.blockPosition()).is(Blocks.COBWEB)
                || bot.level().getBlockState(bot.blockPosition()).is(Blocks.POWDER_SNOW)) {
            tryBreakNaturalTrapBlocks(bot, state, manager);
        } else {
            state.trapDig.clearDig(bot);
        }

        boolean swimUp = bot.isInWater() || bot.isInLava();
        if (swimUp && !bot.isInLava() && state.stance == HumanAiState.Stance.HOSTILE && state.targetUuid != null
                && NpcWaterHelper.hasWaterBreathing(bot)) {
            // HP.1.6: Thalassa dives after her target instead of being pushed to the surface
            ServerPlayer prey = findPlayerByUuid(bot, state.targetUuid);
            swimUp = prey == null || HpCombatPolicy.diverMustRise(prey.getY() - bot.getY());
        }
        NpcWaterHelper.setSwimUp(bot, pack, state.waterTracker, swimUp);

        // Human-like Water MLG / Fire Extinguish. The water is only shown: real water ran up to 113 blocks wide and took torches and crops along
        if ((state.policy.useWaterMlg || state.isCompanion)
                && state.waterCooldownTicks == 0
                && !bot.level().dimension().equals(net.minecraft.world.level.Level.NETHER)
                && (bot.isOnFire() || (bot.fallDistance > 4.0f && !bot.onGround()))) {
            int waterSlot = findHotbarItem(bot, Items.WATER_BUCKET);
            if (waterSlot >= 0) {
                BlockPos feet = bot.blockPosition();
                if (!TrialArena.holds(bot.level(), feet)) {
                    manager.getSignatures().ghost(bot.level(), feet, Blocks.WATER.defaultBlockState(), 22);
                    bot.level().playSound(null, feet, net.minecraft.sounds.SoundEvents.BUCKET_EMPTY, net.minecraft.sounds.SoundSource.PLAYERS, 1.0f, 1.0f);
                    bot.clearFire();
                    bot.resetFallDistance();
                    state.waterCooldownTicks = 120;
                }
            }
        }

        // v3.7 Anti-Magic Milk Cleanse Reflex (drinks finite Milk Bucket if afflicted by Poison/Wither/Slowness/Weakness!)
        if (state.milkCooldownTicks == 0 && !bot.isUsingItem()) {
            boolean debuffed = (bot.hasEffect(MobEffects.POISON) && bot.getEffect(MobEffects.POISON).getDuration() >= 30)
                    || (bot.hasEffect(MobEffects.WITHER) && bot.getEffect(MobEffects.WITHER).getDuration() >= 25)
                    || (bot.hasEffect(MobEffects.SLOWNESS) && bot.getEffect(MobEffects.SLOWNESS).getDuration() >= 40)
                    || (bot.hasEffect(MobEffects.WEAKNESS) && bot.getEffect(MobEffects.WEAKNESS).getDuration() >= 40);
            if (debuffed) {
                int milkSlot = findHotbarItem(bot, Items.MILK_BUCKET);
                if (milkSlot >= 0) {
                    bot.getInventory().setItem(milkSlot, new ItemStack(Items.BUCKET));
                    bot.removeAllEffects();
                    bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                    bot.level().sendParticles(ParticleTypes.HAPPY_VILLAGER, bot.getX(), bot.getY() + 1.2, bot.getZ(), 10, 0.4, 0.5, 0.4, 0.05);
                    state.milkCooldownTicks = 400; // 20s cooldown
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} MILK_CLEANSE", state.botName);
                }
            }
        }

        // v3.7 / HP.3 Anti-Void Guard in The End (shared HP.3 cooldown: VOID_SAVE = 60s scaled)
        if (HpBlinkPolicy.isTeleportReady(serverTick, state.lastTeleportTick, state.lastTeleportMove, true,
                    HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds())
                && bot.level().dimension().equals(net.minecraft.world.level.Level.END)
                && bot.getY() < 48.0
                && bot.getDeltaMovement().y < -0.40) {
            Vec3 safeHome = HumanPathfinder.findSafeStandNear(bot.level(), state.homePos, state.homePos, 8.0);
            if (safeHome != null && safeHome.y >= 50.0) {
                double dVoid = safeHome.distanceTo(bot.position());
                int pearlSlot = findHotbarItem(bot, Items.ENDER_PEARL);
                if (pearlSlot >= 0) {
                    bot.getInventory().getItem(pearlSlot).shrink(1);
                }
                bot.level().sendParticles(ParticleTypes.PORTAL, bot.getX(), bot.getY() + 1.0, bot.getZ(), 24, 0.5, 0.8, 0.5, 0.15);
                bot.setDeltaMovement(Vec3.ZERO);
                bot.resetFallDistance();
                bot.teleportTo(safeHome.x, safeHome.y, safeHome.z);
                bot.level().sendParticles(ParticleTypes.REVERSE_PORTAL, safeHome.x, safeHome.y + 1.0, safeHome.z, 24, 0.5, 0.8, 0.5, 0.12);
                state.lastTeleportTick = serverTick;
                state.lastTeleportMove = HpBlinkPolicy.TeleportMove.VOID_SAVE;
                state.postBlinkAttackLockTicks = HpBlinkPolicy.POST_BLINK_ATTACK_LOCK_TICKS;
                long cdVoid = HpBlinkPolicy.combatCooldownTicks(HpBlinkPolicy.TeleportMove.VOID_SAVE, HpBlinkPolicy.getConfiguredPvpCooldownPercent());
                HumanAiManager.LOGGER.info(String.format(
                        java.util.Locale.ROOT,
                        "[MC1-HUMAN-AI] TELEPORT %s move=VOID_SAVE combat=true cd_ticks=%d dist=%.1f tick=%d",
                        state.botName, cdVoid, dVoid, serverTick
                ));
                return;
            }
        }

        // Open wooden doors & fence gates naturally when moving around villages/bases
        if (state.doorCooldownTicks == 0 && state.tickAge % 5 == 0) {
            tryOpenDoorAhead(bot, state, manager, state.currentYaw);
        }

        // HP.3 (P-11): Intentional stillness (drawing bow/crossbow/trident, shielding, eating, pause, look-focus) NEVER counts as stuck!
        boolean intentionalStill = bot.isUsingItem()
                || state.bowDrawTicks > 0
                || state.crossbowChargeTicks > 0
                || state.shieldTicks > 0
                || state.isEatingGapple
                || state.isEatingChorus
                || state.pauseTicks > 0
                || state.lookFocusTicks > 0;
        Vec3 curPos = bot.position();
        boolean verticalMode = NpcNavigator.movesVertically(bot);
        if (intentionalStill) {
            state.stuckTicks = 0;
            state.anchorStuckTicks = 0;
            state.stuckAnchorPos = curPos;
        } else {
            if (state.lastPos != null && HpBlinkPolicy.isStuckStep(
                    curPos.x - state.lastPos.x,
                    curPos.y - state.lastPos.y,
                    curPos.z - state.lastPos.z,
                    verticalMode)) {
                state.stuckTicks++;
            } else {
                state.stuckTicks = 0;
            }
            if (state.stuckAnchorPos == null || !HpBlinkPolicy.isWithinStuckAnchor(
                    curPos.x - state.stuckAnchorPos.x,
                    curPos.y - state.stuckAnchorPos.y,
                    curPos.z - state.stuckAnchorPos.z,
                    verticalMode)) {
                state.stuckAnchorPos = curPos;
                state.anchorStuckTicks = 0;
            } else {
                state.anchorStuckTicks++;
            }
        }
        state.lastPos = curPos;

        // Every way out of HOSTILE ends the fight, so the next one starts with fresh leave timers
        if (state.stance != HumanAiState.Stance.HOSTILE) {
            state.combatStartTick = -1L;
        }

        // A walk request can end, or turn into a fight, in mid-water: never leave the NPC in its temporary boat
        if (manager != null && state.navSession.tempMountUuid != null && !state.isCompanion
                && (state.stance == HumanAiState.Stance.HOSTILE || state.walkRequestTicks <= 0)) {
            manager.getNavigator().dismountAndRemoveTempMount(bot, state.navSession);
        }

        // HP.4: When universal per-tick water guard is swimming this non-combat NPC ashore, don't override movement!
        if (manager != null && manager.isWaterGuardActive(state.botName)) {
            return;
        }

        switch (state.stance) {
            case HOSTILE -> tickHostile(bot, pack, state, manager, serverTick);
            case WARNING -> tickWarning(bot, pack, state, manager);
            case PATROL -> tickPatrol(bot, pack, state, manager);
            case COMPANION_FOLLOW -> tickCompanion(bot, pack, state, manager, false);
            case COMPANION_GUARD -> tickCompanion(bot, pack, state, manager, true);
        }
        if (manager == null || !manager.isWalkingNow(bot)) { // steps of a planned path are safe already and may lead down
            keepFooting(bot, pack, state);
        }
    }

    /** Circling, backing off and charging never end in lava or a pit. */
    private static void keepFooting(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state) {
        if (!bot.onGround() || bot.isPassenger() || bot.isInWater() || bot.isInLava()
                || HumanPathfinder.isDangerousBlock(bot.level().getBlockState(bot.blockPosition().below()))) {
            return;
        }
        ActionPackMoveAccessor keys = (ActionPackMoveAccessor) (Object) pack;
        float f = keys.mc1$forward();
        float s = keys.mc1$strafing();
        if ((f == 0.0f && s == 0.0f) || !isUnsafeStep(bot, f, s)) {
            return;
        }
        float[] safe = H0NavigatorPolicy.safeMove(f, s, new boolean[]{
                true, isUnsafeStep(bot, f, -s), isUnsafeStep(bot, f, 0.0f), isUnsafeStep(bot, 0.0f, s)});
        if (s != 0.0f && safe[1] == -s) {
            state.strafeDir = -state.strafeDir;
        }
        pack.setForward(safe[0]);
        pack.setStrafing(safe[1]);
        pack.setSprinting(false);
    }

    private static boolean isUnsafeStep(ServerPlayer bot, float forward, float strafe) {
        double yaw = bot.getYRot() - Math.toDegrees(Math.atan2(strafe, forward));
        return NpcNavigator.isUnsafeGroundAhead(bot, yaw, 3);
    }

    // =========================================================================
    // 1. PATROL STANCE (Friendly Wayfarers: Greet, Torch at Night, Fight Mobs!)
    // =========================================================================
    private static void tickPatrol(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager) {
        stopActiveCombatItems(bot, pack, state);
        syncNightTorch(bot, state);

        // Friendly patrollers (e.g. Rowan) defend themselves & nearby players from ANY attacking mob or Monster!
        LivingEntity nearbyMob = resolveMobThreat(bot, state, 12.0, null);
        if (nearbyMob != null) {
            pack.setSneaking(false);
            tickFightMob(bot, pack, state, nearbyMob);
            return;
        }

        selectPrimarySlot(bot, state.style.prefersBow);

        if (tickWalkRequestIfActive(bot, pack, state, manager)) {
            return;
        }
        double belowHome = state.homePos.y - bot.getY();
        state.goingHome = state.goingHome ? belowHome > 1.0 : belowHome > FELL_BELOW_HOME;
        if (state.goingHome) {
            pack.setSneaking(false);
            moveTowardPoint(bot, pack, state, manager, state.homePos, false);
            return;
        }

        ServerPlayer nearby = findNearestRealPlayer(bot, PATROL_EYE_CONTACT_RANGE, manager);
        if (nearby != null && bot.distanceTo(nearby) <= 6.0f) {
            // Iconic Minecraft double-crouch friendly greeting on first encounter!
            if (state.greetedPlayers.add(nearby.getUUID())) {
                state.greetWaveTicks = 22;
            }
            boolean crouchNow = state.greetWaveTicks > 0 && ((state.greetWaveTicks / 5) % 2 == 0);
            crouch(bot, pack, crouchNow);
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            smoothLookAt(bot, pack, state, nearby.getEyePosition(), 10.0f);
            return;
        }
        pack.setSneaking(false);
        if (manager.getIdleLife().tickPatrol(bot, state, manager, manager.getServerTick())) {
            // Resting is not being stuck: the next walk or fight must not start with a free blink
            state.stuckTicks = 0;
            state.anchorStuckTicks = 0;
            state.stuckAnchorPos = null;
            return;
        }
        runNaturalWander(bot, pack, state, nearby);
    }

    // =========================================================================
    // 1B. COMPANION STANCE (Hired Allies: Follow / Guard / Defend Owner!)
    // =========================================================================
    private static void tickCompanion(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            HumanAiManager manager,
            boolean guardMode
    ) {
        ServerPlayer owner = (state.ownerUuid != null) ? findPlayerByUuid(bot, state.ownerUuid) : null;
        float hpRatio = bot.getHealth() / Math.max(1.0f, bot.getMaxHealth());
        boolean v2 = manager.isCompanionV2Enabled();
        if (v2 && state.companionTier == H5CompanionPolicy.Tier.ELITE && (state.tickAge % 15) == 0) {
            bot.level().sendParticles(ParticleTypes.END_ROD, bot.getX(), bot.getY() + 1.0, bot.getZ(), 2, 0.25, 0.4, 0.25, 0.01);
        }

        // Self-heal with Golden Apple if injured!
        if (state.isEatingGapple) {
            tickEatConsumable(bot, pack, state, owner != null ? owner : bot, 4.0);
            return;
        }
        if (hpRatio < H5CompanionPolicy.eatBelow(v2 ? 0.30f : 0.50f, state.companionLevel)) {
            int appleSlot = findHotbarItem(bot, Items.GOLDEN_APPLE);
            if (appleSlot >= 0) {
                startEatConsumable(bot, pack, state, appleSlot, false);
                return;
            }
        }

        // Priority 0B: Companion Healer/Buffer (e.g. Elara the Dawnmender) throws finite Splash Healing & Buff Potions at Owner!
        if (state.style.isCleric && owner != null && owner.isAlive() && bot.level() == owner.level()
                && !manager.getSpars().isSparring(owner)) {
            if (tickCompanionClericSupport(bot, pack, state, owner, manager)) {
                return;
            }
        }

        if (state.companionTactic == H5CompanionPolicy.Tactic.EVADE && tickKeepOut(bot, pack, state, owner, manager)) {
            return;
        }

        // Priority 1: Defend owner / post against hostile bandits or vanilla monsters!
        LivingEntity threat = resolveCompanionThreat(bot, state, owner, manager);
        if (threat != null) {
            state.lastCompanionThreatTick = manager.getServerTick();
            pack.setSneaking(false);
            if (v2 && (manager.getServerTick() - state.lastCompanionPosScoreTick) >= H5CompanionPolicy.TACTICAL_RESCORE_TICKS) {
                state.lastCompanionPosScoreTick = manager.getServerTick();
                state.companionTacticalPos = pickCompanionTacticalPos(bot, state.companionRole, owner, threat, hpRatio);
            }
            tickFightMob(bot, pack, state, threat, owner, manager);
            return;
        }
        state.companionTacticalPos = null;
        if (hpRatio < 1.0f && H5CompanionPolicy.healsNow(
                manager.getServerTick() - state.lastCompanionThreatTick, state.tickAge, state.companionLevel)) {
            bot.setHealth(Math.min(bot.getMaxHealth(), bot.getHealth() + H5CompanionPolicy.REST_HEAL));
        }

        stopActiveCombatItems(bot, pack, state);
        syncNightTorch(bot, state);
        selectPrimarySlot(bot, state.style.prefersBow);
        pack.setSneaking(false);

        if (guardMode || owner == null) {
            if (tickWalkRequestIfActive(bot, pack, state, manager)) {
                return;
            }
            // Guard home position within 6 blocks
            double homeDist = bot.position().distanceTo(state.homePos);
            if (homeDist > 7.5) {
                moveTowardPoint(bot, pack, state, manager, state.homePos, homeDist > 12.0);
            } else {
                runNaturalWander(bot, pack, state, owner);
            }
            return;
        }

        // Follow owner smoothly; warp safely if > 32 blocks away in same dimension
        double distOwner = bot.distanceTo(owner);
        if (distOwner > 32.0 && owner.onGround()) {
            Vec3 safe = HumanPathfinder.findSafeStandNear(bot.level(), owner.position(), owner.position(), 3.0);
            if (safe != null) {
                bot.setPos(safe.x, safe.y, safe.z);
            } else {
                bot.teleportTo(owner.getX() + 1.5, owner.getY() + 0.1, owner.getZ() + 1.5);
            }
            state.homePos = owner.position();
            return;
        }
        if (distOwner > 4.2) {
            if (v2) {
                state.navSession.hurry = distOwner > CATCH_UP_DISTANCE;
                manager.getNavigator().stepToward(
                        bot, state.navSession, owner.position(), 3.2, distOwner > 6.5, false,
                        state.ownerName == null ? "" : state.ownerName.toLowerCase(java.util.Locale.ROOT),
                        manager, manager.getServerTick()
                );
            } else {
                moveTowardPoint(bot, pack, state, manager, owner.position(), distOwner > 6.5);
            }
        } else {
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            smoothLookAt(bot, pack, state, owner.getEyePosition(), 10.0f);
        }
    }

    /** Told to avoid fights: away from what comes near, behind the employer. True while there is something to avoid. */
    private static boolean tickKeepOut(
            ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer owner, HumanAiManager manager
    ) {
        long now = manager.getServerTick();
        state.mobTargetUuid = null;
        if (now - state.lastCompanionPosScoreTick >= H5CompanionPolicy.TACTICAL_RESCORE_TICKS) {
            state.lastCompanionPosScoreTick = now;
            LivingEntity danger = manager.findHostileBotNear(bot, 14.0);
            if (danger == null) danger = findNearestHostileMob(bot, 9.0, null, m -> true);
            state.companionTacticalPos = danger == null ? null
                    : pickCompanionTacticalPos(bot, H5CompanionPolicy.Role.ELARA, owner, danger, 1.0); // where a healer stands
            if (danger != null) state.lastCompanionThreatTick = now;
        }
        if (state.companionTacticalPos == null || (owner != null && bot.distanceTo(owner) > 16.0)) {
            return false; // the employer walks on: he comes along
        }
        stopActiveCombatItems(bot, pack, state);
        pack.setSneaking(false);
        manager.getNavigator().stepToward(bot, state.navSession, state.companionTacticalPos, 1.2, true, false,
                state.ownerName == null ? "" : state.ownerName.toLowerCase(java.util.Locale.ROOT), manager, now);
        return true;
    }

    /** Whether his orders let him fight this one. */
    private static boolean mayTakeOn(ServerPlayer bot, HumanAiState state, ServerPlayer owner, LivingEntity foe, HumanAiManager manager) {
        long now = manager.getServerTick();
        boolean struckUs = foe.getUUID().equals(state.struckByUuid) && now - state.struckByTick <= H5CompanionPolicy.STRUCK_TICKS
                || foe.getUUID().equals(state.ownerAttackerUuid) && now - state.ownerAttackerTick <= H5CompanionPolicy.STRUCK_TICKS;
        LivingEntity after = foe instanceof net.minecraft.world.entity.Mob mob ? mob.getTarget() : null;
        HumanAiState outlaw = foe instanceof ServerPlayer sp ? manager.getState(sp.getScoreboardName()) : null;
        boolean hunting = after != null && (after == bot || after == owner)
                || outlaw != null && outlaw.targetUuid != null && (outlaw.targetUuid.equals(state.ownerUuid) || outlaw.targetUuid.equals(bot.getUUID()))
                || foe.getUUID().equals(state.ownerAttackTargetUuid) && now - state.ownerAttackTargetTick <= H5CompanionPolicy.STRUCK_TICKS;
        boolean posted = owner == null || state.stance == HumanAiState.Stance.COMPANION_GUARD;
        double far = Math.sqrt(posted ? foe.distanceToSqr(state.homePos) : foe.distanceToSqr(owner));
        return H5CompanionPolicy.takesOn(state.companionTactic, struckUs, hunting, far);
    }

    private static LivingEntity resolveCompanionThreat(
            ServerPlayer bot,
            HumanAiState state,
            ServerPlayer owner,
            HumanAiManager manager
    ) {
        if (state.companionTactic == H5CompanionPolicy.Tactic.EVADE) {
            return null;
        }
        if (manager.isCompanionV2Enabled()) {
            long nowT = manager.getServerTick();
            if (state.ownerAttackTargetUuid != null && (nowT - state.ownerAttackTargetTick) <= 100L) {
                Entity e = bot.level().getEntity(state.ownerAttackTargetUuid);
                if (e instanceof LivingEntity le && le.isAlive() && !le.isRemoved() && bot.distanceTo(le) <= 22.0) {
                    boolean ok = !(le instanceof ServerPlayer sp && !manager.isFakeOrManagedPlayer(sp))
                            || (HumanAiManager.isCompanionPvpEnabled() && bot.level().isPvpAllowed());
                    if (ok && mayTakeOn(bot, state, owner, le, manager)) {
                        state.mobTargetUuid = le.getUUID();
                        return le;
                    }
                }
            }
            if (state.ownerAttackerUuid != null && (nowT - state.ownerAttackerTick) <= 100L) {
                Entity e = bot.level().getEntity(state.ownerAttackerUuid);
                if (e instanceof LivingEntity le && le.isAlive() && !le.isRemoved() && bot.distanceTo(le) <= 22.0) {
                    boolean ok = !(le instanceof ServerPlayer sp && !manager.isFakeOrManagedPlayer(sp))
                            || (HumanAiManager.isCompanionPvpEnabled() && bot.level().isPvpAllowed());
                    if (ok && mayTakeOn(bot, state, owner, le, manager)) {
                        state.mobTargetUuid = le.getUUID();
                        return le;
                    }
                }
            }
        }
        if (state.mobTargetUuid != null) {
            Entity e = bot.level().getEntity(state.mobTargetUuid);
            if (e instanceof LivingEntity le && le.isAlive() && !le.isRemoved() && bot.distanceTo(le) <= 22.0
                    && mayTakeOn(bot, state, owner, le, manager)) {
                if (bot.hasLineOfSight(le)) {
                    state.mobNoLosTicks = 0;
                } else if (++state.mobNoLosTicks >= 40) {
                    state.mobTargetUuid = null;
                    state.mobNoLosTicks = 0;
                    le = null;
                }
                if (le != null) {
                    if (le instanceof ServerPlayer sp && !manager.isFakeOrManagedPlayer(sp)) {
                        boolean pvpAllowed = bot.level().isPvpAllowed();
                        if (!HumanAiManager.isCompanionPvpEnabled() || !pvpAllowed) {
                            state.mobTargetUuid = null;
                            state.mobNoLosTicks = 0;
                        } else {
                            return le;
                        }
                    } else {
                        return le;
                    }
                }
            } else {
                state.mobTargetUuid = null;
                state.mobNoLosTicks = 0;
            }
        }
        // Check for active hostile Bandit Fake Players nearby!
        ServerPlayer hostileBandit = manager.findHostileBotNear(bot, 18.0);
        if (hostileBandit != null && mayTakeOn(bot, state, owner, hostileBandit, manager)) {
            return hostileBandit;
        }
        // Otherwise protect against nearby vanilla hostile monsters (staggered every 5 ticks per bot)!
        if (((state.tickAge + Math.floorMod(state.key.hashCode(), 5)) % 5) != 0) {
            return null;
        }
        LivingEntity mob = findNearestHostileMob(bot, 15.0, owner, m -> mayTakeOn(bot, state, owner, m, manager));
        if (mob != null) {
            state.mobTargetUuid = mob.getUUID();
            state.mobNoLosTicks = 0;
        }
        return mob;
    }

    private static LivingEntity resolveMobThreat(ServerPlayer bot, HumanAiState state, double scanRange, ServerPlayer owner) {
        if (state.mobTargetUuid != null) {
            Entity e = bot.level().getEntity(state.mobTargetUuid);
            if (e instanceof LivingEntity le && le.isAlive() && !le.isRemoved() && bot.distanceTo(le) <= 20.0) {
                if (bot.hasLineOfSight(le)) {
                    state.mobNoLosTicks = 0;
                    return le;
                }
                if (++state.mobNoLosTicks < 40) {
                    return le;
                }
            }
            state.mobTargetUuid = null;
            state.mobNoLosTicks = 0;
        }
        if (((state.tickAge + Math.floorMod(state.key.hashCode(), 5)) % 5) != 0) {
            return null;
        }
        LivingEntity mob = findNearestHostileMob(bot, scanRange, owner, m -> true);
        if (mob != null) {
            state.mobTargetUuid = mob.getUUID();
            state.mobNoLosTicks = 0;
        }
        return mob;
    }

    private static LivingEntity findNearestHostileMob(
            ServerPlayer bot, double range, ServerPlayer owner, java.util.function.Predicate<LivingEntity> wanted
    ) {
        List<Monster> mobs = bot.level().getEntitiesOfClass(
                Monster.class,
                bot.getBoundingBox().inflate(range),
                m -> m.isAlive() && !m.isRemoved() && isRealThreat(m) && wanted.test(m) && bot.hasLineOfSight(m)
        );
        LivingEntity best = null;
        double bestScore = Double.MAX_VALUE;
        for (Monster m : mobs) {
            double d = bot.distanceTo(m);
            if (owner != null && m.distanceTo(owner) < d) {
                d = m.distanceTo(owner) * 0.75; // prioritize threats near owner!
            }
            if (d < bestScore) {
                bestScore = d;
                best = m;
            }
        }
        // v3.7 Anti-Swarm: Also actively detect hostile tamed Wolves & Iron Golems attacking this NPC (or owner)!
        List<Wolf> hostileWolves = bot.level().getEntitiesOfClass(
                Wolf.class,
                bot.getBoundingBox().inflate(Math.min(14.0, range)),
                w -> w.isAlive() && !w.isRemoved() && wanted.test(w)
                        && (bot.equals(w.getTarget()) || (owner != null && owner.equals(w.getTarget())))
        );
        for (Wolf w : hostileWolves) {
            double d = bot.distanceTo(w) * 0.85;
            if (d < bestScore) {
                bestScore = d;
                best = w;
            }
        }
        List<IronGolem> hostileGolems = bot.level().getEntitiesOfClass(
                IronGolem.class,
                bot.getBoundingBox().inflate(Math.min(14.0, range)),
                g -> g.isAlive() && !g.isRemoved() && wanted.test(g)
                        && (bot.equals(g.getTarget()) || (owner != null && owner.equals(g.getTarget())))
        );
        for (IronGolem g : hostileGolems) {
            double d = bot.distanceTo(g) * 0.9;
            if (d < bestScore) {
                bestScore = d;
                best = g;
            }
        }
        return best;
    }

    /** Endermen and Zombified Piglins count only once they are after a player or an NPC. */
    /** Neutral mobs count only once they are after somebody. */
    static boolean isRealThreat(Monster m) {
        return m.getTarget() instanceof ServerPlayer || !H5CompanionPolicy.isNeutralMob(
                net.minecraft.core.registries.BuiltInRegistries.ENTITY_TYPE.getKey(m.getType()).getPath());
    }

    private static Vec3 pickCompanionTacticalPos(
            ServerPlayer bot,
            H5CompanionPolicy.Role role,
            ServerPlayer owner,
            LivingEntity threat,
            double hpRatio
    ) {
        ServerLevel level = bot.level();
        Vec3 ownerPos = (owner != null && owner.level() == level) ? owner.position() : bot.position();
        Vec3 threatPos = threat.position();
        BlockPos base = bot.blockPosition();
        List<Creeper> creepers = level.getEntitiesOfClass(
                Creeper.class,
                bot.getBoundingBox().inflate(H5CompanionPolicy.TACTICAL_SCAN_RADIUS + 4),
                c -> c.isAlive() && (c.isIgnited() || c.getSwellDir() > 0)
        );
        Vec3 bestPos = null;
        double bestScore = Double.NEGATIVE_INFINITY;
        int r = H5CompanionPolicy.TACTICAL_SCAN_RADIUS;
        for (int dx = -r; dx <= r; dx += 2) {
            for (int dz = -r; dz <= r; dz += 2) {
                if (dx * dx + dz * dz > r * r) continue;
                for (int dy : new int[]{0, 1, -1, 2}) {
                    BlockPos bp = base.offset(dx, dy, dz);
                    if (!level.isLoaded(bp) || !HumanPathfinder.isWalkableStand(level, bp)) continue;
                    boolean nearDanger = HumanPathfinder.isDangerousBlock(level.getBlockState(bp.below()))
                            || !level.isLoaded(bp.below(4))
                            || (level.getBlockState(bp.below(2)).isAir()
                                && level.getBlockState(bp.below(3)).isAir()
                                && level.getBlockState(bp.below(4)).isAir());
                    if (!nearDanger) {
                        for (int ox = -1; ox <= 1 && !nearDanger; ox++) {
                            for (int oz = -1; oz <= 1 && !nearDanger; oz++) {
                                if (level.getBlockState(bp.offset(ox, -1, oz)).is(Blocks.LAVA)) {
                                    nearDanger = true;
                                }
                            }
                        }
                    }
                    boolean nearCreeper = false;
                    for (Creeper c : creepers) {
                        if (c.distanceToSqr(bp.getX() + 0.5, bp.getY(), bp.getZ() + 0.5) <= 25.0) {
                            nearCreeper = true;
                            break;
                        }
                    }
                    double sc = H5CompanionPolicy.scoreTacticalCell(
                            role,
                            bp.getX() + 0.5, bp.getY(), bp.getZ() + 0.5,
                            ownerPos.x, ownerPos.y, ownerPos.z,
                            threatPos.x, threatPos.y, threatPos.z,
                            bot.hasLineOfSight(threat),
                            nearDanger,
                            nearCreeper,
                            hpRatio
                    );
                    if (sc > bestScore) {
                        bestScore = sc;
                        bestPos = new Vec3(bp.getX() + 0.5, bp.getY(), bp.getZ() + 0.5);
                    }
                    break;
                }
            }
        }
        return bestPos;
    }

    private static boolean isShotBlockedByAnyAlly(
            ServerPlayer bot,
            LivingEntity target,
            ServerPlayer owner,
            HumanAiManager manager
    ) {
        Vec3 start = bot.getEyePosition();
        Vec3 end = target.getEyePosition();
        if (owner != null && owner.isAlive() && owner.level() == bot.level()) {
            Vec3 op = owner.position().add(0, owner.getBbHeight() * 0.5, 0);
            if (H5CompanionPolicy.isLineOfFireBlockedByAlly(
                    start.x, start.y, start.z, end.x, end.y, end.z,
                    op.x, op.y, op.z, H5CompanionPolicy.FRIENDLY_FIRE_CORRIDOR_RADIUS)) {
                return true;
            }
        }
        if (manager != null) {
            for (HumanAiState st : manager.listStates()) {
                if (!st.isCompanion || st.key.equals(bot.getScoreboardName().toLowerCase(java.util.Locale.ROOT))) continue;
                ServerPlayer ally = manager.findOnlinePlayer(bot.level().getServer(), st.botName);
                if (ally == null || ally == bot || ally.level() != bot.level()) continue;
                Vec3 ap = ally.position().add(0, ally.getBbHeight() * 0.5, 0);
                if (H5CompanionPolicy.isLineOfFireBlockedByAlly(
                        start.x, start.y, start.z, end.x, end.y, end.z,
                        ap.x, ap.y, ap.z, H5CompanionPolicy.FRIENDLY_FIRE_CORRIDOR_RADIUS)) {
                    return true;
                }
            }
        }
        return false;
    }

    private static void tickFightMob(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, LivingEntity mob) {
        tickFightMob(bot, pack, state, mob, null, null);
    }

    private static void tickFightMob(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            LivingEntity mob,
            ServerPlayer owner,
            HumanAiManager manager
    ) {
        state.navSession.way.reset(); // a fight comes before the way out of a cave
        double dist = bot.distanceTo(mob);
        float hpRatio = bot.getHealth() / Math.max(1.0f, bot.getMaxHealth());
        boolean v2 = manager != null && manager.isCompanionV2Enabled();

        // Self-heal with Golden Apple if mobs chunked this NPC!
        if (state.isEatingGapple) {
            if (v2 && hpRatio < H5CompanionPolicy.LOW_HP_RETREAT_RATIO && state.companionTacticalPos != null) {
                manager.getNavigator().stepToward(bot, state.navSession, state.companionTacticalPos, 1.5, true, false,
                        state.ownerName == null ? "" : state.ownerName.toLowerCase(java.util.Locale.ROOT), manager, manager.getServerTick());
            }
            tickEatConsumable(bot, pack, state, mob, dist);
            return;
        }
        if (hpRatio < H5CompanionPolicy.eatBelow(v2 ? 0.30f : 0.45f, state.companionLevel)) {
            int appleSlot = findHotbarItem(bot, Items.GOLDEN_APPLE);
            if (appleSlot >= 0) {
                startEatConsumable(bot, pack, state, appleSlot, false);
                tickEatConsumable(bot, pack, state, mob, dist);
                return;
            }
        }

        int bowSlot = findHotbarItem(bot, Items.BOW);
        if ((state.style.prefersBow || mob instanceof Creeper) && bowSlot >= 0 && hasArrowInInventory(bot) && dist >= 4.2) {
            // H5 0-friendly-fire guard: never draw or release if owner/companion sits in line of fire!
            if (v2 && isShotBlockedByAnyAlly(bot, mob, owner, manager)) {
                if (bot.isUsingItem()) {
                    bot.stopUsingItem();
                }
                state.bowDrawTicks = 0;
                pack.setForward(0.0f);
                pack.setStrafing(state.strafeDir * 0.9f);
                pack.setSprinting(false);
                smoothLookAt(bot, pack, state, mob.getEyePosition(), 22.0f);
                return;
            }
            if (bot.getInventory().getSelectedSlot() != bowSlot) {
                bot.getInventory().setSelectedSlot(bowSlot);
            }
            smoothLookAt(bot, pack, state, mob.getEyePosition(), 22.0f);
            if (v2 && state.companionTacticalPos != null && bot.position().distanceTo(state.companionTacticalPos) > 1.8) {
                manager.getNavigator().stepToward(bot, state.navSession, state.companionTacticalPos, 1.5, dist > 16.0, false,
                        state.ownerName == null ? "" : state.ownerName.toLowerCase(java.util.Locale.ROOT), manager, manager.getServerTick());
            } else {
                float walk = dist < 7.5 ? -0.85f : (dist > 15.0 ? 0.9f : 0.0f);
                float walkYaw = walk < 0.0f ? wrapDegrees(state.currentYaw + 180.0f) : state.currentYaw;
                pack.setForward(walk != 0.0f && isHazardAhead(bot, walkYaw) ? 0.0f : walk);
                pack.setStrafing(state.strafeDir * 0.65f);
                pack.setSprinting(false);
            }
            if (!bot.isUsingItem()) {
                if (state.bowCooldownTicks == 0 && bot.hasLineOfSight(mob)) {
                    bot.gameMode.useItem(bot, bot.level(), bot.getMainHandItem(), InteractionHand.MAIN_HAND);
                    state.bowDrawTicks = 1;
                }
            } else {
                state.bowDrawTicks++;
                if (state.bowDrawTicks >= 18) {
                    if (v2 && isShotBlockedByAnyAlly(bot, mob, owner, manager)) {
                        bot.stopUsingItem();
                    } else {
                        bot.releaseUsingItem();
                    }
                    state.bowDrawTicks = 0;
                    state.bowCooldownTicks = H5CompanionPolicy.bowCooldownTicks(state.companionLevel);
                }
            }
            return;
        }

        selectPrimarySlot(bot, false);
        smoothLookAt(bot, pack, state, mob.getEyePosition(), 24.0f);
        boolean isCreeper = mob instanceof Creeper;
        if (v2 && state.companionRole == H5CompanionPolicy.Role.ELARA && state.companionTacticalPos != null
                && bot.position().distanceTo(state.companionTacticalPos) > 1.8) {
            manager.getNavigator().stepToward(bot, state.navSession, state.companionTacticalPos, 1.5, false, false,
                    state.ownerName == null ? "" : state.ownerName.toLowerCase(java.util.Locale.ROOT), manager, manager.getServerTick());
        } else if (v2 && state.companionTacticalPos != null && dist > 4.2 && bot.position().distanceTo(state.companionTacticalPos) > 1.8) {
            manager.getNavigator().stepToward(bot, state.navSession, state.companionTacticalPos, 1.5, true, false,
                    state.ownerName == null ? "" : state.ownerName.toLowerCase(java.util.Locale.ROOT), manager, manager.getServerTick());
        } else if (isCreeper && dist < 3.6 && bot.getAttackStrengthScale(0.5f) < 0.85f) {
            // Kite Creepers back immediately after hitting so they never detonate on the NPC!
            pack.setForward(-1.0f);
            pack.setStrafing(state.strafeDir * 0.5f);
            pack.setSprinting(false);
        } else if (dist > 2.8 && (isHazardAhead(bot, state.currentYaw) || !isDirectWaySafe(bot, state, mob))) {
            // Lava, a drop or a wall: look for a way around, or let the mob come
            if (manager != null) {
                moveTowardPoint(bot, pack, state, manager, mob.position(), false);
            } else {
                pack.setForward(0.0f);
                pack.setStrafing(0.0f);
                pack.setSprinting(false);
            }
        } else if (dist > 2.8) {
            pack.setForward(1.0f);
            pack.setStrafing(state.strafeDir * 0.3f);
            pack.setSprinting(dist > 4.5);
            tryObstacleJump(bot, pack, state, state.currentYaw);
        } else {
            pack.setForward(isCreeper ? -0.45f : 0.3f);
            pack.setStrafing(state.strafeDir * 0.75f);
            pack.setSprinting(false);
        }
        // An experienced companion times some blows as critical hits: jump early, strike on the way down
        if (dist <= MELEE_REACH && bot.onGround() && state.jumpCooldownTicks == 0 && !isCreeper
                && bot.getAttackStrengthScale(0.5f) >= 0.72f
                && ThreadLocalRandom.current().nextFloat() < H5CompanionPolicy.critJumpChance(state.companionLevel)) {
            triggerJump(pack, state, 15);
        }
        boolean risingForCrit = state.companionLevel > 1 && !bot.onGround() && bot.getDeltaMovement().y > 0.08;
        if (dist <= MELEE_REACH && !risingForCrit && bot.hasLineOfSight(mob) && bot.getAttackStrengthScale(0.5f) >= 0.90f) {
            bot.attack(mob);
            bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
            bot.resetAttackStrengthTicker();
            bot.resetLastActionTime();
            if (isCreeper) {
                double dx = mob.getX() - bot.getX();
                double dz = mob.getZ() - bot.getZ();
                double norm = Math.max(0.01, Math.hypot(dx, dz));
                mob.push((dx / norm) * 0.85, 0.25, (dz / norm) * 0.85);
            }
            if (!mob.isAlive()) {
                state.mobTargetUuid = null;
            }
        }
    }

    private static boolean tickWalkRequestIfActive(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            HumanAiManager manager
    ) {
        if (state.walkRequestTicks <= 0 || state.walkRequestTargetUuid == null) {
            return false;
        }
        ServerPlayer reqTarget = findPlayerByUuid(bot, state.walkRequestTargetUuid);
        if (reqTarget == null || bot.distanceTo(reqTarget) > 48.0f) {
            state.walkRequestTicks = 0;
            state.walkRequestTargetUuid = null;
            return false;
        }
        double dist = bot.distanceTo(reqTarget);
        if (dist <= 2.7) {
            state.walkRequestTicks = 0;
            state.walkRequestTargetUuid = null;
            state.homePos = bot.position();
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            smoothLookAt(bot, pack, state, reqTarget.getEyePosition(), 14.0f);
            return true;
        }
        pack.setSneaking(false);
        if (!state.isCompanion && state.stance != HumanAiState.Stance.HOSTILE) {
            boolean arrived = manager.getNavigator().stepToward(
                    bot, state.navSession, reqTarget.position(), 2.7, dist > 4.5, false, "", manager, manager.getServerTick()
            );
            if (arrived) {
                state.walkRequestTicks = 0;
                state.walkRequestTargetUuid = null;
                state.homePos = bot.position();
                smoothLookAt(bot, pack, state, reqTarget.getEyePosition(), 14.0f);
            }
            return true;
        }
        moveTowardPoint(bot, pack, state, manager, reqTarget.position(), dist > 4.5);
        return true;
    }

    private static void moveTowardPoint(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            HumanAiManager manager,
            Vec3 dest,
            boolean sprint
    ) {
        ServerLevel level = bot.level();
        NpcNavigator.NavSession nav = state.navSession;
        if (mayLeaveCave(bot, state, manager, dest)) {
            switch (manager.getNavigator().wayOut(bot, nav.way, state.navPath, state.navIndex, dest,
                    Math.max(state.stuckTicks, state.anchorStuckTicks), manager.getServerTick())) {
                case THINK -> {
                    manager.getNavigator().standStill(bot, pack, state.waterTracker);
                    return;
                }
                case ROUTE -> {
                    if (state.navPath != nav.way.route()) {
                        state.navPath = nav.way.route();
                        state.navIndex = 0;
                        state.lastPathGoal = BlockPos.containing(dest);
                    }
                    state.stuckTicks = 0;
                    state.anchorStuckTicks = 0;
                }
                case RESCUE -> {
                    if (rescueFromCave(bot, state, manager, dest)) {
                        return;
                    }
                }
                case NONE -> {
                }
            }
        } else {
            nav.way.reset();
        }
        boolean onRoute = state.navPath == nav.way.route();
        BlockPos goalBlock = BlockPos.containing(dest.x, dest.y, dest.z);
        boolean goalMoved = state.lastPathGoal == null || state.lastPathGoal.distSqr(goalBlock) > 6.25;
        if (NpcNavigator.maySearch(bot, state.navPath, state.navIndex)
                && (!onRoute || (goalMoved && manager.getServerTick() % 40L == 0L)) && H0NavigatorPolicy.shouldRepath(
                state.navPath.isEmpty(), goalMoved, state.tickAge - state.lastPathTick, state.key.hashCode())) {
            List<BlockPos> path = manager.getNavigator().findPathLoadedOnly(
                    level, NpcNavigator.walker(bot).blockPosition(), goalBlock, 1200, NpcWaterHelper.hasWaterBreathing(bot),
                    null, manager.getServerTick()
            );
            state.lastPathTick = state.tickAge;
            if (manager.getNavigator().foundWay(nav.way, onRoute) || (!onRoute && (!path.isEmpty() || state.navIndex >= state.navPath.size()))) {
                state.navPath = path;
                state.navIndex = 0;
                state.lastPathGoal = goalBlock;
            }
        }
        state.navIndex = NpcNavigator.advance(bot, state.navPath, state.navIndex);

        // Capability-based Unstuck (HP.3/HP.4): shared cooldown, out-of-combat 5s/12m instant vs combat HP.3 table/8m/telegraph!
        boolean inCombatNow = HpBlinkPolicy.isNpcInCombat(
                state.stance == HumanAiState.Stance.HOSTILE,
                state.isCompanion,
                false,
                state.tickAge,
                -100000L
        );
        // Prefer real serverTick via manager when available for shared combat cooldowns
        long nowTick = (manager != null) ? manager.getServerTick() : state.tickAge;
        inCombatNow = HpBlinkPolicy.isNpcInCombat(
                state.stance == HumanAiState.Stance.HOSTILE,
                state.isCompanion,
                state.isCompanion && state.mobTargetUuid != null && manager != null && manager.isManagedHostileBotUuid(bot.level(), state.mobTargetUuid),
                nowTick,
                state.lastHitByRealPlayerTick
        );
        boolean cdReady = HpBlinkPolicy.isTeleportReady(
                nowTick, state.lastTeleportTick, state.lastTeleportMove, inCombatNow,
                HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds()
        );
        boolean intentionalPause = bot.isUsingItem() || state.shieldTicks > 0 || state.isEatingGapple || state.isEatingChorus;
        int effectiveStuck = Math.max(state.stuckTicks, state.anchorStuckTicks);
        // HP.3 distances are to the opponent; `dest` may be cover, shore or an intercept point
        Vec3 foePos = inCombatNow ? opponentPos(bot, state) : null;
        double foeDist = (foePos != null) ? bot.position().distanceTo(foePos) : Double.MAX_VALUE;
        boolean triggerMove = inCombatNow
                ? !state.mustDigBeforeBlink && HpBlinkPolicy.canCombatStuckBlink(intentionalPause, effectiveStuck, foeDist, cdReady)
                : HpBlinkPolicy.canNavBlink(intentionalPause, effectiveStuck, cdReady) && !nav.way.undecided(nowTick);
        if (triggerMove && !onRoute && !isOwnMount(bot)) { // a blink moves the rider, not the horse: he sat down again where he was
            HumanPathfinder.UnstuckAbility ability = HumanPathfinder.resolveAbility(bot.getScoreboardName(), state.style);
            HumanPathfinder.UnstuckPlan plan = HumanPathfinder.planUnstuck(
                    bot, dest, ability, inCombatNow, foePos, state.navPath, cdReady, effectiveStuck >= 40
            );
            if (plan.move() != HpBlinkPolicy.TeleportMove.NONE && plan.landing() != null) {
                if (inCombatNow && HpBlinkPolicy.isCombatBlinkMove(plan.move())) {
                    state.pendingBlinkTicks = HpBlinkPolicy.COMBAT_TELEGRAPH_TICKS;
                    state.pendingBlinkMove = plan.move();
                    state.pendingBlinkLanding = plan.landing();
                    state.pendingBlinkDest = dest;
                    bot.level().sendParticles(ParticleTypes.PORTAL, bot.getX(), bot.getY() + 1.0, bot.getZ(), 18, 0.35, 0.6, 0.35, 0.08);
                    bot.level().playSound(null, bot.getX(), bot.getY(), bot.getZ(),
                            net.minecraft.sounds.SoundEvents.ENDERMAN_TELEPORT, net.minecraft.sounds.SoundSource.PLAYERS, 0.55f, 1.5f);
                    state.stuckTicks = 0;
                    state.anchorStuckTicks = 0;
                    state.stuckAnchorPos = null;
                    return;
                }
                HpBlinkPolicy.TeleportMove applied = HumanPathfinder.applyUnstuckPlan(bot, dest, plan, manager, inCombatNow);
                if (applied != HpBlinkPolicy.TeleportMove.NONE) {
                    if (applied != HpBlinkPolicy.TeleportMove.PILLAR_CLIMB) {
                        state.lastTeleportTick = nowTick;
                        state.lastTeleportMove = applied;
                        if (!inCombatNow && manager != null) {
                            manager.recordTeleport(state.key, applied);
                        }
                        if (inCombatNow) {
                            state.postBlinkAttackLockTicks = HpBlinkPolicy.POST_BLINK_ATTACK_LOCK_TICKS;
                        }
                    }
                    state.stuckTicks = 0;
                    state.anchorStuckTicks = 0;
                    state.stuckAnchorPos = null;
                    state.navPath = List.of();
                    state.navIndex = 0;
                    state.lastPathTick = -100L;
                    return;
                }
            }
        }

        Vec3 steer = (state.navIndex < state.navPath.size())
                ? new Vec3(state.navPath.get(state.navIndex).getX() + 0.5, state.navPath.get(state.navIndex).getY() + 0.5, state.navPath.get(state.navIndex).getZ() + 0.5)
                : dest;

        double dx = steer.x - bot.getX();
        double dz = steer.z - bot.getZ();
        float yaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        // Fighters look back at their target every tick, so a slow turn would never end; on a ladder there is no time for one
        smoothLookYawPitch(bot, pack, state, yaw, 0.0f,
                bot.onClimbable() ? 180.0f : (state.navIndex < state.navPath.size() ? 60.0f : 18.0f));

        if (bot.isPassenger() && bot.getVehicle() instanceof LivingEntity mount && mount.entityTags().contains("mc1_mount")) {
            if (Math.max(state.stuckTicks, state.anchorStuckTicks) >= FightStatePolicy.OFF_THE_HORSE_TICKS) {
                getOffTheHorse(bot, state, manager, "stuck"); // it wants to go somewhere and the horse does not
                return;
            }
            steerMountToward(bot, mount, steer, sprint);
            return;
        }

        if (state.doorCooldownTicks == 0) {
            if (manager.getNavigator().openAndTrackDoors(level, bot, state.currentYaw, manager.getServerTick())) {
                state.doorCooldownTicks = 12;
            }
        }

        boolean usingPath = state.navIndex < state.navPath.size();
        if (usingPath) {
            manager.noteWalking(bot);
            if (manager.getNavigator().climb(bot, pack, nav, state.navPath, state.navIndex, manager, manager.getServerTick())) {
                return;
            }
            if (manager.getNavigator().takeStep(bot, pack, state.waterTracker, state.navPath, state.navIndex, sprint,
                    state.isCompanion && bot.position().distanceTo(dest) > CATCH_UP_DISTANCE, state.waterTracker.swimUpActive, state.jumpCooldownTicks == 0, manager.getServerTick())) {
                state.jumpCooldownTicks = 7;
            }
            if (Math.abs(wrapDegrees(yaw - state.currentYaw)) > 50.0f && bot.onGround()) {
                pack.setForward(0.0f); // still turning: do not walk off a ledge meanwhile
            }
        } else if (!isHazardAhead(bot, state.currentYaw)) {
            pack.setForward(1.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(sprint);
            if (bot.onGround() && state.jumpCooldownTicks == 0 && bot.horizontalCollision) {
                triggerJump(pack, state, 7);
            } else {
                tryObstacleJump(bot, pack, state, state.currentYaw);
            }
        } else {
            // No way on foot. A fighter in sight of the enemy keeps moving, everybody else stands still, so that being stuck is noticed
            Entity foe = state.stance == HumanAiState.Stance.HOSTILE && state.targetUuid != null ? level.getEntity(state.targetUuid) : null;
            boolean fighting = foe != null && bot.hasLineOfSight(foe);
            pack.setForward(fighting ? 0.25f : 0.0f);
            pack.setStrafing(fighting ? state.strafeDir * 0.85f : 0.0f);
            pack.setSprinting(false);
        }
    }

    /** A fighter looks for the way out only while nobody fights him: on the way to a player he cannot see and who does not hit him. */
    private static boolean mayLeaveCave(ServerPlayer bot, HumanAiState state, HumanAiManager manager, Vec3 dest) {
        if (state.stance != HumanAiState.Stance.HOSTILE) {
            return true;
        }
        Entity foe = state.targetUuid != null ? bot.level().getEntity(state.targetUuid) : null;
        return foe != null && foe.position().distanceToSqr(dest) < 1.0
                && (state.navSession.way.busy() || (dest.y > bot.getY() + 4.0 && !bot.hasLineOfSight(foe)))
                && manager.getServerTick() - state.lastHitByRealPlayerTick >= HpBlinkPolicy.IN_COMBAT_HIT_WINDOW_TICKS;
    }

    /** Beside the goal; an enemy lands at the distance and with the warning of every other combat blink. */
    private static boolean rescueFromCave(ServerPlayer bot, HumanAiState state, HumanAiManager manager, Vec3 dest) {
        if (state.stance != HumanAiState.Stance.HOSTILE) {
            return manager.isNavBlinkReady(state.key) && manager.getNavigator().rescue(
                    bot, state.navSession, dest, state.ownerName == null ? "" : state.ownerName, manager);
        }
        Vec3 landing = HpBlinkPolicy.isTeleportReady(manager.getServerTick(), state.lastTeleportTick, state.lastTeleportMove, true,
                HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds())
                ? HumanPathfinder.findSafeStandNear(bot.level(), dest.add(HpBlinkPolicy.COMBAT_LANDING_MIN_DIST + 2.0, 0.0, 0.0), dest,
                        HpBlinkPolicy.COMBAT_LANDING_MIN_DIST + 4.0, HpBlinkPolicy.COMBAT_LANDING_MIN_DIST, dest, true) : null;
        if (landing == null) {
            return false;
        }
        state.pendingBlinkTicks = HpBlinkPolicy.COMBAT_TELEGRAPH_TICKS;
        state.pendingBlinkMove = HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK;
        state.pendingBlinkLanding = landing;
        state.pendingBlinkDest = dest;
        state.navSession.way.reset();
        return true;
    }

    private static Vec3 opponentPos(ServerPlayer bot, HumanAiState state) {
        java.util.UUID foe = state.isCompanion ? state.mobTargetUuid : state.targetUuid;
        Entity e = (foe != null) ? bot.level().getEntity(foe) : null;
        return (e != null) ? e.position() : null;
    }

    private static void syncNightTorch(ServerPlayer bot, HumanAiState state) {
        if (state.tickAge % 40 != 0) {
            return;
        }
        ItemStack off = bot.getOffhandItem();
        if (off.is(Items.SHIELD) || off.is(Items.TOTEM_OF_UNDYING)) {
            return;
        }
        boolean darkOrRain = bot.level().getMaxLocalRawBrightness(bot.blockPosition()) < 9 || bot.level().isRaining();
        if (darkOrRain && off.isEmpty()) {
            bot.setItemInHand(InteractionHand.OFF_HAND, new ItemStack(Items.TORCH, 1));
        } else if (!darkOrRain && off.is(Items.TORCH)) {
            bot.setItemInHand(InteractionHand.OFF_HAND, ItemStack.EMPTY);
        }
    }

    private static void tryOpenDoorAhead(ServerPlayer bot, HumanAiState state, HumanAiManager manager, float yawDeg) {
        if (manager.getNavigator().openAndTrackDoors(bot.level(), bot, yawDeg, manager.getServerTick())) {
            state.doorCooldownTicks = 25;
        }
    }

    private static ServerPlayer findPlayerByUuid(ServerPlayer bot, java.util.UUID uuid) {
        for (ServerPlayer p : bot.level().players()) {
            if (p.getUUID().equals(uuid) && p.isAlive() && !p.isRemoved()) {
                return p;
            }
        }
        return null;
    }

    // =========================================================================
    // 2. WARNING STANCE
    // =========================================================================
    private static void tickWarning(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager) {
        // If burning or in lava, try to climb out & heal strictly using finite Golden Apples (max allowed per NPC)
        float hpRatio = bot.getHealth() / Math.max(1.0f, bot.getMaxHealth());
        int maxAllowedGapples = state.style.maxGapples + (state.policy.adaptationLevel >= 3 ? 1 : 0);
        if (state.isEatingGapple) {
            tickEatConsumable(bot, pack, state, bot, 6.0);
            return;
        }
        if ((bot.isOnFire() || bot.isInLava()) && hpRatio < 0.55f && state.gapplesUsed < maxAllowedGapples) {
            int appleSlot = findHotbarItem(bot, Items.GOLDEN_APPLE);
            if (appleSlot >= 0) {
                startEatConsumable(bot, pack, state, appleSlot, false);
                tickEatConsumable(bot, pack, state, bot, 6.0);
                return;
            }
        }
        if (bot.isInLava()) {
            pack.setSneaking(false);
            pack.setForward(1.0f);
            pack.setSprinting(true);
            NpcWaterHelper.setSwimUp(bot, pack, state.waterTracker, true);
            return;
        }

        // Defend immediately against ANY mob/monster attacking or creeping up (prevents mob-luring cheese!)
        if (state.raidTargetUuid != null && state.mobTargetUuid == null) {
            state.mobTargetUuid = state.raidTargetUuid;
        }
        LivingEntity mobThreat = resolveMobThreat(bot, state, 7.5, null);
        if (mobThreat != null) {
            pack.setSneaking(false);
            if (mobThreat.getUUID().equals(state.raidTargetUuid) && bot.distanceTo(mobThreat) > MELEE_REACH) {
                moveTowardPoint(bot, pack, state, manager, mobThreat.position(), true);
                return;
            }
            tickFightMob(bot, pack, state, mobThreat);
            return;
        }

        stopActiveCombatItems(bot, pack, state);
        selectPrimarySlot(bot, state.style.prefersBow);

        ServerPlayer quarry = state.quarryUuid == null ? null : findPlayerByUuid(bot, state.quarryUuid);
        if (quarry != null && isValidCombatTarget(bot, quarry, manager) && bot.distanceTo(quarry) > QUARRY_NEAR && bot.distanceTo(quarry) <= QUARRY_FAR) {
            pack.setSneaking(false);
            manager.getNavigator().stepToward(bot, state.navSession, quarry.position(), QUARRY_NEAR - 1.0, true, false, "", manager, manager.getServerTick());
            return;
        }

        ServerPlayer nearby = findNearestRealPlayer(bot, WARNING_RANGE, manager);
        if (nearby == null) {
            pack.setSneaking(false);
            runNaturalWander(bot, pack, state, null);
            return;
        }

        double dist = bot.distanceTo(nearby);
        smoothLookAt(bot, pack, state, nearby.getEyePosition(), 14.0f);

        if (state.crouchEmoteTicks > 0) {
            crouch(bot, pack, true);
        } else {
            pack.setSneaking(false);
            if (dist <= 11.0 && ThreadLocalRandom.current().nextInt(140) == 0) {
                state.crouchEmoteTicks = 8 + ThreadLocalRandom.current().nextInt(7);
            }
        }

        if (state.holdsGround && dist > 9.0) {
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
        } else if (dist > 8.5) {
            if (!isHazardAhead(bot, state.currentYaw)) {
                pack.setForward(0.85f);
                pack.setStrafing(0.0f);
                pack.setSprinting(dist > 14.0);
                tryObstacleJump(bot, pack, state, state.currentYaw);
            } else {
                pack.setForward(0.0f);
                pack.setStrafing(state.strafeDir * 0.6f);
                pack.setSprinting(false);
            }
        } else if (dist < 4.8) {
            pack.setForward(-0.55f);
            pack.setStrafing(state.strafeDir * 0.45f);
            pack.setSprinting(false);
        } else {
            if (--state.strafeFlipTicks <= 0) {
                state.strafeDir = -state.strafeDir;
                state.strafeFlipTicks = 35 + ThreadLocalRandom.current().nextInt(45);
            }
            pack.setForward(0.0f);
            pack.setStrafing(state.tickAge % 80 < 35 ? state.strafeDir * 0.35f : 0.0f);
            pack.setSprinting(false);
        }
    }

    /** On the way by boat, on horseback, swimming or gliding. */
    private static boolean isTravelling(ServerPlayer p) {
        return p.isPassenger() || p.isFallFlying() || (p.isInWater() && !p.onGround());
    }

    /** A traveller who has not fought it lately: it neither strikes nor casts at him. */
    static boolean isLeftAlone(HumanAiState state, ServerPlayer target, long serverTick) {
        return !state.duelMode && FightStatePolicy.leavesAlone(isTravelling(target), serverTick - state.lastBlowTick);
    }

    /** Calls a traveller out and keeps level with him on dry ground. The fight starts when both stand on their feet. */
    private static void tickChallenge(
            ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager, ServerPlayer target, long serverTick
    ) {
        double dist = bot.distanceTo(target);
        if (gotAway(state, target, dist, serverTick)) {
            walkAway(state, "got_away", serverTick);
            return;
        }
        if (++state.challengeTicks >= FightStatePolicy.UNANSWERED_TICKS) {
            state.challengeTicks = 0;
            walkAway(state, "unanswered", serverTick);
            return;
        }
        if (serverTick - state.lastChallengeTick >= 600L && bot.hasLineOfSight(target)) {
            state.lastChallengeTick = serverTick;
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] CHALLENGE {} TO {}", state.botName, target.getScoreboardName());
        }
        stopActiveCombatItems(bot, pack, state);
        if (bot.isInWater()) {
            if (serverTick - state.combatShoreScanTick >= 20L) {
                state.combatShoreScanTick = serverTick;
                state.combatShore = NpcWaterHelper.findNearestDryShore(bot.level(), bot.blockPosition(), 16);
            }
            NpcWaterHelper.setSwimUp(bot, pack, state.waterTracker, true);
            if (state.combatShore != null) {
                moveTowardPoint(bot, pack, state, manager, state.combatShore, false);
            }
            return;
        }
        smoothLookAt(bot, pack, state, target.getEyePosition(), state.style.combatTurnSpeedDeg);
        boolean forward = dist > 9.0 && !isHazardAhead(bot, state.currentYaw) && !isWaterAhead(bot);
        pack.setForward(forward ? 1.0f : 0.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(forward && dist > 16.0);
        if (forward) {
            tryObstacleJump(bot, pack, state, state.currentYaw);
        }
    }

    private static boolean isWaterAhead(ServerPlayer bot) {
        BlockPos ahead = NpcNavigator.stepAhead(bot, bot.getYRot());
        return !bot.level().getBlockState(ahead).getFluidState().isEmpty() || !bot.level().getBlockState(ahead.below()).getFluidState().isEmpty();
    }

    private static boolean gotAway(HumanAiState state, ServerPlayer target, double dist, long serverTick) {
        if (!target.getUUID().equals(state.closestTo)) {
            state.closestTo = target.getUUID();
            state.closestDist = Double.MAX_VALUE;
            state.challengeTicks = 0;
        }
        if (dist < state.closestDist) {
            state.closestDist = dist;
            state.closestAt = target.position();
        }
        if (TrialArena.holds(target.level(), target.blockPosition())) {
            return false; // the director knows when somebody left his trial; stepping back to eat is no flight
        }
        return FightStatePolicy.gotAway(dist, state.closestDist, target.position().distanceTo(state.closestAt), serverTick - state.lastHitByRealPlayerTick);
    }

    private static boolean holdsBow(ServerPlayer p) {
        return p.getMainHandItem().is(Items.BOW) || p.getMainHandItem().is(Items.CROSSBOW);
    }

    private static void walkAway(HumanAiState state, String reason, long serverTick) {
        state.walkingAwayTicks = HpCombatPolicy.WALK_AWAY_TICKS;
        state.walkAwayStartTick = serverTick + 1L;
        state.walkAwayTargetName = (state.targetName != null && !state.targetName.isBlank()) ? state.targetName : "unknown";
        state.walkAwayReason = reason;
    }

    /**
     * Every strong move goes through here: ask each tick while it is wanted, hold its weapon, and strike on GO.
     * Meanwhile the NPC stands, bends its knees (or raises its hands for "spell_..."), roars and glows.
     */
    static BigMovePolicy.Phase warnBefore(ServerPlayer bot, HumanAiState state, int ticks, String kind) {
        boolean winding = state.bigMove.isWindingUp();
        BigMovePolicy.Phase phase = state.bigMove.ask(kind, ticks, state.tickAge);
        if (phase == BigMovePolicy.Phase.WAIT && !winding) {
            boolean spell = kind.startsWith("spell");
            bot.level().playSound(null, bot.getX(), bot.getY(), bot.getZ(),
                    spell ? net.minecraft.sounds.SoundEvents.EVOKER_PREPARE_ATTACK : net.minecraft.sounds.SoundEvents.RAVAGER_ROAR,
                    net.minecraft.sounds.SoundSource.PLAYERS, 1.0f, spell ? 1.0f : 1.4f);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BIG_MOVE {} {} WARN", state.botName, kind);
        }
        return phase;
    }

    static void sayBigMove(ServerPlayer target, HumanAiState state, String what) {
        target.sendSystemMessage(net.minecraft.network.chat.Component.literal("✦ " + state.botName + what)
                .withStyle(net.minecraft.ChatFormatting.GOLD), true);
    }

    /** One tick of the wind-up; true while the NPC does nothing else. */
    private static boolean tickBigMoveWarning(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target) {
        if (!state.bigMove.isWindingUp()) {
            return false;
        }
        String kind = state.bigMove.kind();
        BigMovePolicy.Phase phase = state.bigMove.tick(
                target != null, target != null && bot.hasLineOfSight(target), bot.getMaxHealth(), state.tickAge);
        if (phase != BigMovePolicy.Phase.WAIT) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BIG_MOVE {} {} {}", state.botName, kind,
                    phase == BigMovePolicy.Phase.GO ? "LAND" : "CANCEL");
            if (kind.equals("trident")) {
                throwTrident(bot, pack, state, phase == BigMovePolicy.Phase.GO ? target : null);
            }
            return false;
        }
        boolean spell = kind.startsWith("spell");
        crouch(bot, pack, !spell);
        pack.setForward(0.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(false);
        if (state.bigMove.ticksLeft() >= AIM_TICKS || state.blowAim == null) {
            state.blowAim = target.position();
        }
        smoothLookAt(bot, pack, state, kind.equals("blow") ? state.blowAim.add(0, 1.4, 0) : target.getEyePosition(), state.style.combatTurnSpeedDeg);
        if (state.tickAge % 4 == 0) {
            if (spell) {
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
            }
            bot.level().sendParticles(spell ? ParticleTypes.WITCH : ParticleTypes.CRIT,
                    bot.getX(), bot.getY() + 1.0, bot.getZ(), 10, 0.5, 0.7, 0.5, 0.02);
        }
        return true;
    }

    /** Lets the raised trident fly at him, or lowers it (target null). */
    private static void throwTrident(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target) {
        state.tridentCooldownTicks = 105; // 5.25 s
        if (target == null || !bot.getMainHandItem().is(Items.TRIDENT)) {
            bot.stopUsingItem();
            return;
        }
        double dist = bot.distanceTo(target);
        Vec3 vel = state.lastTargetPos == null ? Vec3.ZERO : target.position().subtract(state.lastTargetPos);
        smoothLookAt(bot, pack, state, target.getEyePosition().add(vel.scale(Math.min(7.0, dist * 0.32))).add(0, Math.min(2.2, dist * 0.08), 0), 90.0f);
        bot.setYRot(state.currentYaw);
        bot.setXRot(state.currentPitch);
        bot.releaseUsingItem();
        bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} TRIDENT_THROW target={}", state.botName, target.getScoreboardName());
    }

    // =========================================================================
    // 3. HOSTILE STANCE (Adaptive PvP + Telemetry + Squad Support)
    // =========================================================================
    private static void tickHostile(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            HumanAiManager manager,
            long serverTick
    ) {
        pack.setSneaking(false);

        ServerPlayer target = resolveCombatTarget(bot, state, manager);

        // --- Priority 0 (HP.1): breathing comes before walking away, waiting without a target or fighting a mob ---
        if (tickAirSupply(bot, pack, state, manager, target, serverTick)) {
            if (target != null) {
                state.lastTargetPos = target.position();
            }
            return;
        }

        ServerPlayer spared = manager.getMercies().sparedBy(state);
        if (spared != null) {
            stopActiveCombatItems(bot, pack, state);
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            smoothLookAt(bot, pack, state, spared.getEyePosition(), state.style.combatTurnSpeedDeg);
            return;
        }

        if (manager.getSignatures().tickFlight(bot, pack, state, target)) {
            return;
        }

        boolean spares = state.walkingAwayTicks > 0 || target != null && isLeftAlone(state, target, serverTick);
        if (tickBigMoveWarning(bot, pack, state, spares ? null : target)) {
            return;
        }
        if (target != null && state.walkingAwayTicks == 0 && isLeftAlone(state, target, serverTick)) {
            tickChallenge(bot, pack, state, manager, target, serverTick);
            return;
        }

        // D23: hit while walking away -> back to the fight
        if (state.walkingAwayTicks > 0
                && HpCombatPolicy.shouldReturnToFight(state.walkAwayStartTick, state.lastCombatDamageTick)) {
            state.walkingAwayTicks = 0;
            state.lastTargetWithin64Tick = serverTick;
        }

        // --- HP.2: Walking away neutrally after valid leave condition (60s no player within 64m, or 3m stalemate after all tactics) ---
        if (state.walkingAwayTicks > 0) {
            state.walkingAwayTicks--;
            stopActiveCombatItems(bot, pack, state);
            if (HpCombatPolicy.holdsTheField(state.walkingAwayTicks, state.walkAwayReason)) {
                if (state.mobTargetUuid != null && bot.level().getEntity(state.mobTargetUuid) instanceof LivingEntity mob
                        && mob.isAlive() && bot.distanceTo(mob) <= 6.0) {
                    tickFightMob(bot, pack, state, mob); // only what bit him
                    return;
                }
                pack.setForward(0.0f);
                pack.setStrafing(0.0f);
                pack.setSprinting(false);
                if (target != null && bot.distanceTo(target) < 24.0) smoothLookAt(bot, pack, state, target.getEyePosition(), 12.0f);
                return;
            }
            Vec3 awayDest;
            if (target != null) {
                Vec3 away = bot.position().subtract(target.position());
                double norm = Math.max(0.01, Math.hypot(away.x, away.z));
                awayDest = new Vec3(bot.getX() + (away.x / norm) * 18.0, bot.getY(), bot.getZ() + (away.z / norm) * 18.0);
            } else {
                awayDest = bot.position().add(16.0, 0.0, 0.0);
            }
            moveTowardPoint(bot, pack, state, manager, awayDest, true);
            boolean outOfSight = (target == null) || (bot.distanceTo(target) >= 24.0 && !bot.hasLineOfSight(target));
            if (HpCombatPolicy.isWalkAwayDone(state.walkingAwayTicks, outOfSight, state.walkAwayReason)) {
                String tgtName = (state.walkAwayTargetName != null && !state.walkAwayTargetName.isBlank())
                        ? state.walkAwayTargetName
                        : (target != null ? target.getScoreboardName() : "unknown");
                String reason = (state.walkAwayReason != null && !state.walkAwayReason.isBlank())
                        ? state.walkAwayReason : "no_player_60s";
                if (!state.telemetry.reportSent && !HpCombatPolicy.LEAVE_AFTER_VICTORY.equals(reason)) {
                    state.telemetry.reportSent = true; // nobody won: its own line, so that no win or loss is counted
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] MATCH_DRAW {} {}", reason, state.telemetry.toJson(state.botName, tgtName, false,
                            serverTick, countHotbarItem(bot, Items.GOLDEN_APPLE), state.policy.adaptationLevel));
                }
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DISENGAGE_NEUTRAL {} FROM {} REASON {}", state.botName, tgtName, reason);
                state.walkingAwayTicks = 0;
                state.combatPlacedBlocks.clear();
                state.combatStartTick = -1L;
                state.healRetreatsUsed = 0;
                state.tacticsTriedMask = 0;
                state.activeSituation = HpCombatPolicy.CounterSituation.NORMAL;
                state.activeTactic = null;
                state.resetCombatBarkState();
                state.stance = HumanAiState.Stance.WARNING;
                state.patience.reset();
                state.badGround.clear();
                state.closestDist = Double.MAX_VALUE;
                state.targetUuid = null;
                state.targetName = null;
                state.duelMode = false;
                state.testTargetUuid = null;
            }
            return;
        }

        // HP.2 (P-5): Initialize combat timestamps on first hostile tick so NPC is never treated as stale at tick 0
        if (state.combatStartTick < 0L) {
            state.combatStartTick = serverTick;
            state.lastBotHitTick = serverTick;
            state.lastCombatDamageTick = serverTick;
            state.lastTargetWithin64Tick = serverTick;
            state.resetCombatBarkState();
        }

        boolean anyCombatPlayer64 = hasCombatPlayerWithin64(bot, state, manager);
        if (anyCombatPlayer64) {
            state.lastTargetWithin64Tick = serverTick;
        }
        HpCombatPolicy.LeaveDecision leaveDec = HpCombatPolicy.evaluateLeaveCondition(
                serverTick,
                state.lastTargetWithin64Tick,
                lastFightDamageTick(state, manager),
                state.combatStartTick,
                HpCombatPolicy.nothingLeftToTry(target != null, state.activeSituation, state.tacticsTriedMask),
                anyCombatPlayer64
        );
        if (state.duelMode && (target == null || leaveDec != HpCombatPolicy.LeaveDecision.STAY)) {
            // Opponent logged out, changed dimension, got away, or nobody can hit the other: same end as a won duel
            stopActiveCombatItems(bot, pack, state);
            state.endDuel();
            return;
        }
        if (leaveDec != HpCombatPolicy.LeaveDecision.STAY) {
            walkAway(state, (leaveDec == HpCombatPolicy.LeaveDecision.LEAVE_NO_PLAYER) ? "no_player_60s" : "stalemate_3m", serverTick);
            return;
        }

        if (target == null) {
            stopActiveCombatItems(bot, pack, state);
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            // Wait out the leave timers while staying vigilant — do NOT clear target history prematurely!
            return;
        }

        state.telemetry.markStart(serverTick);

        if (state.windedTicks > 0) {
            tickWinded(bot, pack, state);
            return;
        }

        Vec3 targetPos = target.position();
        Vec3 targetVel = (state.lastTargetPos != null)
                ? targetPos.subtract(state.lastTargetPos)
                : target.getDeltaMovement();
        state.lastTargetPos = targetPos;

        double dist = bot.distanceTo(target);
        double heightDiff = target.getY() - bot.getY();
        float hpRatio = bot.getHealth() / Math.max(1.0f, bot.getMaxHealth());
        if (gotAway(state, target, dist, serverTick) && !state.duelMode && !state.patience.isRefusing()) {
            walkAway(state, "got_away", serverTick);
            return;
        }

        // If a hostile mob is hitting this NPC right in their face while the player hangs back, fend off the mob!
        if (state.mobTargetUuid != null && dist > 6.5) {
            Entity me = bot.level().getEntity(state.mobTargetUuid);
            if (me instanceof LivingEntity mle && mle.isAlive() && !mle.isRemoved() && bot.distanceTo(mle) <= 4.0) {
                if (state.tickAge % FightStatePolicy.SAMPLE_TICKS == 0) {
                    state.telemetry.sampleState(FightStatePolicy.State.BUSY_WITH_MOB);
                }
                tickFightMob(bot, pack, state, mle);
                return;
            }
            if (me == null || !me.isAlive() || me.isRemoved()) {
                state.mobTargetUuid = null;
            }
        }

        // One cage scan per tick, shared by the bark cues, the situation check and the digging tactic
        BlockPos cageBlock = findCageBlock(bot, state, manager, target);
        state.mustDigBeforeBlink = HpCombatPolicy.mustDigBeforeBlink(
                cageBlock != null, state.activeSituation, state.tacticRotationIdx);

        // Every 5 ticks: can it hit back, and if not, why? Damage is booked under that answer.
        if (state.tickAge % FightStatePolicy.SAMPLE_TICKS == 0) {
            Vec3 toBot = bot.position().subtract(targetPos);
            boolean sprintingAway = target.isSprinting() && dist >= 6.0 && targetVel.dot(toBot) < -0.05;
            state.telemetry.sample(dist, heightDiff, target.isBlocking(), sprintingAway, heightDiff >= 1.6 && isInPit(bot));
            boolean sees = canStrike(bot, target, dist);
            boolean canShoot = hasArrowInInventory(bot)
                    && (findHotbarItem(bot, Items.BOW) >= 0 || (state.policy.useCrossbowBurst && findHotbarItem(bot, Items.CROSSBOW) >= 0));
            boolean held = cageBlock != null || isInTrapBlock(bot) || bot.isPassenger() && !isOwnMount(bot);
            state.blindRideTicks = isOwnMount(bot) ? FightStatePolicy.blindRide(state.blindRideTicks, bot.hasLineOfSight(target), dist) : 0;
            if (state.blindRideTicks >= FightStatePolicy.OFF_THE_HORSE_TICKS) {
                getOffTheHorse(bot, state, manager, "no_sight");
            }
            // Whatever keeps the horse where it is, a wood, a treetop, a ditch: on foot he gets on
            boolean fightsHere = dist <= 6.0 || dist <= FightStatePolicy.WAS_CLOSE && bot.hasLineOfSight(target);
            if (!isOwnMount(bot) || fightsHere || state.idleRideAt == null || state.idleRideAt.distanceToSqr(bot.position()) > 2.25) {
                state.idleRideAt = bot.position();
                state.idleRideTicks = 0;
            } else if ((state.idleRideTicks += FightStatePolicy.SAMPLE_TICKS) >= FightStatePolicy.OFF_THE_HORSE_TICKS) {
                getOffTheHorse(bot, state, manager, "idle");
            }
            boolean wayOpen = isWayOpen(bot, state, manager, target, dist);
            FightStatePolicy.State now = FightStatePolicy.classify(false, held, dist, sees, MELEE_REACH + 0.4,
                    canShoot && bot.hasLineOfSight(target), wayOpen);
            if (now == FightStatePolicy.State.TOO_FAR && !wayOpen && knowsArchersNest(state, target, dist)) {
                now = FightStatePolicy.State.NO_PATH; // it does not walk into his field of fire again
            }
            state.telemetry.sampleState(now);
            noteBadGround(bot, state, target, targetPos, serverTick);
            boolean spoiled = state.badGround.stream().anyMatch(b -> b.distToCenterSqr(target.position()) <= 36.0);
            if (mayLeaveCave(bot, state, manager, target.position())) {
                state.patience.reset(); // down in a cave and left alone: he looks for the way up before he gives up on anybody
            } else if (state.patience.sample(now, spoiled, heightDiff >= 2.0, holdsBow(target))) {
                state.waitSpot = pickWaitSpot(bot, state, target, serverTick);
                state.waitSince = serverTick;
                state.foundOut = false;
                state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.HIDING);
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] SEES_THROUGH {} {} {}", state.botName, target.getScoreboardName(), now);
            }
        }

        // HT.3 / HT.4: Detect combat bark cues, flush with rate limits, and emit COMBAT_SNAPSHOT (every 60s)
        if (!state.duelMode && manager != null) {
            tickCombatBarksAndSnapshot(bot, state, target, manager, serverTick, dist, heightDiff, hpRatio, cageBlock != null);
        }

        // HP.1.7: Target deep underwater -> non-water-breathing NPCs hold on surface/shore and use ranged instead of diving!
        if (!NpcWaterHelper.hasWaterBreathing(bot) && NpcWaterHelper.isTargetDeepUnderwater(bot.level(), target)) {
            if (bot.isInWater()) {
                NpcWaterHelper.setSwimUp(bot, pack, state.waterTracker, true);
                if (serverTick - state.combatShoreScanTick >= 20L) {
                    state.combatShoreScanTick = serverTick; // "no shore" is remembered as well
                    state.combatShore = NpcWaterHelper.findNearestDryShore(bot.level(), bot.blockPosition(), 16);
                }
                if (state.combatShore != null) {
                    moveTowardPoint(bot, pack, state, manager, state.combatShore, false);
                    return;
                }
            }
            int rangedBow = findHotbarItem(bot, Items.BOW);
            if (rangedBow >= 0 && hasArrowInInventory(bot)) {
                tickBowCombat(bot, pack, state, target, targetVel, dist, rangedBow);
                return;
            }
            pack.setForward(0.0f);
            pack.setStrafing(state.strafeDir * 0.45f);
            pack.setSprinting(false);
            smoothLookAt(bot, pack, state, target.getEyePosition(), state.style.combatTurnSpeedDeg);
            return;
        }

        // --- Priority A: Continue active eating Golden Apple / Chorus Fruit ---
        if (state.isEatingGapple || state.isEatingChorus) {
            tickEatConsumable(bot, pack, state, target, dist, serverTick);
            return;
        }
        int maxAllowedGapples = state.style.maxGapples + (state.policy.adaptationLevel >= 3 ? 1 : 0);
        boolean hasHealConsumable = (state.gapplesUsed < maxAllowedGapples && findHotbarItem(bot, Items.GOLDEN_APPLE) >= 0)
                || (state.style.isCleric && findHotbarSplashPotion(bot, 1, true) >= 0);

        // --- Priority A2 (HP.2): Bounded Heal-Retreat checked BEFORE starting a fresh Golden Apple! ---
        if (state.retreatTicks > 0) {
            if (!HpCombatPolicy.shouldContinueHealRetreat(state.retreatTicks, hpRatio, hasHealConsumable)) {
                state.retreatTicks = 0;
                state.coverTargetPos = null;
            } else {
                Vec3 escapeDest = state.coverTargetPos;
                if (escapeDest == null) {
                    escapeDest = findCoverPosition(bot, targetPos, 10);
                    if (escapeDest == null) {
                        Vec3 awayDir = bot.position().subtract(targetPos);
                        double aNorm = Math.max(0.01, Math.hypot(awayDir.x, awayDir.z));
                        escapeDest = new Vec3(
                                bot.getX() + (awayDir.x / aNorm) * 10.0,
                                bot.getY(),
                                bot.getZ() + (awayDir.z / aNorm) * 10.0
                        );
                    }
                    state.coverTargetPos = escapeDest;
                }
                moveTowardPoint(bot, pack, state, manager, escapeDest, true);
                if (hpRatio < 0.70f && state.gapplesUsed < maxAllowedGapples && !state.isEatingGapple) {
                    int appleSlot = findHotbarItem(bot, Items.GOLDEN_APPLE);
                    if (appleSlot >= 0) {
                        startEatConsumable(bot, pack, state, appleSlot, false);
                    }
                }
                if (state.retreatTicks == 1) {
                    state.coverTargetPos = null;
                }
                return;
            }
        }
        boolean isBossOrMiniBoss = bot.getMaxHealth() >= 48.0f;
        if (state.retreatCooldownTicks == 0
                && HpCombatPolicy.canHealRetreat(hpRatio, hasHealConsumable, state.healRetreatsUsed, isBossOrMiniBoss)
                && (dist <= 16.0 || findCoverPosition(bot, targetPos, 10) != null)) { // from afar only behind something
            state.healRetreatsUsed++;
            state.retreatCount++;
            state.telemetry.tacticalRetreatCount++;
            state.retreatTicks = HpCombatPolicy.MAX_HEAL_RETREAT_TICKS; // <= 5s bounded heal-retreat to cover
            state.retreatCooldownTicks = 240; // 12s cooldown
            state.coverTargetPos = findCoverPosition(bot, targetPos, 10);
            bot.level().sendParticles(ParticleTypes.LARGE_SMOKE, bot.getX(), bot.getY() + 1.0, bot.getZ(), 14, 0.4, 0.5, 0.4, 0.03);
            return;
        }

        // --- Priority A (cont.): Start eating Golden Apple / Chorus Fruit outside retreat ---
        if (hpRatio < state.policy.gappleHpThreshold && state.gapplesUsed < maxAllowedGapples) {
            int appleSlot = findHotbarItem(bot, Items.GOLDEN_APPLE);
            if (appleSlot >= 0) {
                startEatConsumable(bot, pack, state, appleSlot, false);
                tickEatConsumable(bot, pack, state, target, dist, serverTick);
                return;
            }
        }
        if (state.policy.useChorusDodge && hpRatio < 0.52f && dist < 4.2
                && HpBlinkPolicy.isTeleportReady(serverTick, state.lastTeleportTick, state.lastTeleportMove, true,
                        HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds())) {
            int chorusSlot = findHotbarItem(bot, Items.CHORUS_FRUIT);
            if (chorusSlot >= 0) {
                startEatConsumable(bot, pack, state, chorusSlot, true);
                tickEatConsumable(bot, pack, state, target, dist, serverTick);
                return;
            }
        }

        // On the way out of a cave, nobody in sight: no tactic interrupts it
        if (state.navSession.way.busy()) {
            stopActiveCombatItems(bot, pack, state);
            moveTowardPoint(bot, pack, state, manager, targetPos, true);
            return;
        }

        if (tickClimbOut(bot, state, manager, target, serverTick) || tickLeaveBadGround(bot, pack, state, manager)
                || tickRefuseBait(bot, pack, state, manager, target, dist, serverTick)) {
            return;
        }
        if (dist > FightStatePolicy.BOW_RANGE) {
            // A sniper: get to him. The usual turns (cover, return fire) only work within bow range
            if (!weaveTo(bot, pack, state, target, dist, targetPos)) {
                moveTowardPoint(bot, pack, state, manager, targetPos, true);
            }
            return;
        }

        // --- Priority A3 (HP.2): 5-Situation Rotating Counter-Tactic Engine (every 6-10s when no hit in >= 4s) ---
        long ticksSinceHit = (state.lastBotHitTick >= 0L) ? Math.max(0L, serverTick - state.lastBotHitTick) : 0L;
        boolean hasLosTarget = bot.hasLineOfSight(target);
        boolean boxedInNow = cageBlock != null;
        boolean narrowSlitNow = !boxedInNow && !hasLosTarget && isTargetBehindNarrowSlit(bot, target);
        HpCombatPolicy.CounterSituation curSit = HpCombatPolicy.classifySituation(
                ticksSinceHit, true, dist, heightDiff, hasLosTarget, narrowSlitNow, boxedInNow
        );
        if (curSit != HpCombatPolicy.CounterSituation.NORMAL) {
            if (curSit != state.activeSituation) {
                state.activeSituation = curSit;
                state.tacticRotationIdx = 0;
                state.tacticTimerTicks = 0;
                state.activeTactic = HpCombatPolicy.pickCounterTactic(curSit, 0);
                state.tacticsTriedMask |= HpCombatPolicy.tacticBit(curSit, 0);
            } else {
                state.tacticTimerTicks++;
                if (state.tacticTimerTicks >= HpCombatPolicy.TACTIC_DEFAULT_TICKS) {
                    state.tacticTimerTicks = 0;
                    state.tacticRotationIdx++;
                    state.activeTactic = HpCombatPolicy.pickCounterTactic(curSit, state.tacticRotationIdx);
                    state.tacticsTriedMask |= HpCombatPolicy.tacticBit(curSit, state.tacticRotationIdx);
                }
            }
            if (tickCounterTactic(bot, pack, state, manager, target, targetVel, dist, heightDiff, cageBlock)) {
                return;
            }
        } else {
            state.activeSituation = HpCombatPolicy.CounterSituation.NORMAL;
            state.activeTactic = null;
            state.tacticTimerTicks = 0;
        }

        // HP.3: Post-blink 0.75s (15 ticks) attack lock — move/strafe freely, do not fire attacks or skills!
        if (state.postBlinkAttackLockTicks > 0) {
            smoothLookAt(bot, pack, state, target.getEyePosition(), state.style.combatTurnSpeedDeg);
            pack.setForward(dist > 6.0 ? 0.8f : 0.0f);
            pack.setStrafing(state.strafeDir * 0.65f);
            pack.setSprinting(false);
            return;
        }

        // --- Priority A4: in the second half of the fight, now and then, his strongest move ---
        if (manager.getSignatures().tickFighter(bot, pack, state, target, dist)) {
            return;
        }

        // --- Priority B: Squad Battle Cleric Support (Splash Potions!) ---
        if (state.style.isCleric) {
            if (tickClericSupport(bot, pack, state, target, dist, manager)) {
                return;
            }
        }

        // --- Priority B2: of a pair only one is at close range at a time ---
        if (manager.waitsForMate(bot, state, serverTick)) {
            tickBackLine(bot, pack, state, target, targetVel, dist);
            return;
        }

        // --- Priority B3: one announced leaping blow (squire, bruiser) ---
        if (tickAnnouncedBlow(bot, pack, state, manager, target, dist)) {
            return;
        }

        // --- Priority C: Active Shield Blocking (yields to ready Trident/Fire-Charge counter-fire!) ---
        if (state.shieldTicks > 0) {
            tickShieldBlock(bot, pack, state, target, dist);
            return;
        }
        boolean hasReadyRangedCounter = dist >= 5.0 && dist <= 19.0 && bot.hasLineOfSight(target)
                && ((state.tridentCooldownTicks == 0 && findHotbarItem(bot, Items.TRIDENT) >= 0)
                || (state.fireChargeCooldownTicks == 0 && findHotbarItem(bot, Items.FIRE_CHARGE) >= 0));
        if ((state.style.usesShield || state.style.prefersBow || state.policy.adaptationLevel >= 2)
                && state.shieldCooldownTicks == 0
                && !hasReadyRangedCounter
                && bot.getOffhandItem().is(Items.SHIELD)
                && !bot.isUsingItem()) {
            boolean targetDrawingBow = target.isUsingItem()
                    && (target.getUseItem().is(Items.BOW) || target.getUseItem().is(Items.CROSSBOW))
                    && dist <= 24.0;
            boolean meleeRecoveryBlock = !state.style.prefersBow && dist <= 4.5     // an archer's shield is for arrows
                    && bot.getAttackStrengthScale(0.5f) < 0.60f
                    && ThreadLocalRandom.current().nextInt(12) == 0;
            if (state.shieldReactionDelayTicks > 0) {
                state.shieldReactionDelayTicks--;
                if (state.shieldReactionDelayTicks == 0) {
                    int dur = Math.max(12, state.pendingShieldDuration);
                    state.pendingShieldDuration = 0;
                    startShieldBlock(bot, pack, state, dur);
                    tickShieldBlock(bot, pack, state, target, dist);
                    return;
                }
            } else if (targetDrawingBow || meleeRecoveryBlock) {
                // Human-like 150-300ms (3..6 ticks) jittered reaction delay before raising shield!
                state.shieldReactionDelayTicks = 3 + ThreadLocalRandom.current().nextInt(4);
                state.pendingShieldDuration = targetDrawingBow ? 24 : 14;
            }
        } else {
            state.shieldReactionDelayTicks = 0;
            state.pendingShieldDuration = 0;
        }

        // --- Priority D0 (v3.6): Active Mace Aerial Smash Descent! ---
        int maceSlot = findHotbarItem(bot, Items.MACE);
        if (state.maceLeapTicks > 0 && maceSlot >= 0) {
            bot.getInventory().setSelectedSlot(maceSlot);
            Vec3 aimPoint = new Vec3(target.getX(), target.getY() + target.getBbHeight() * 0.65, target.getZ());
            smoothLookAt(bot, pack, state, aimPoint, 36.0f);
            pack.setForward(1.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(true);
            Vec3 toT = target.position().subtract(bot.position());
            double hDist = Math.max(0.01, Math.hypot(toT.x, toT.z));
            Vec3 curVel = bot.getDeltaMovement();
            boolean smasher = state.style == CombatStyle.SMASHER;
            double keep = smasher ? 0.96 : 0.78, steer = smasher ? 0.004 : 0.14; // he falls where he aimed: who runs is missed
            if (!bot.onGround() && hDist > 1.2) {
                bot.setDeltaMovement(
                        curVel.x * keep + (toT.x / hDist) * steer,
                        curVel.y,
                        curVel.z * keep + (toT.z / hDist) * steer
                );
            }
            if ((MaceItem.canSmashAttack(bot) || bot.fallDistance > 1.5f)
                    && dist <= (smasher ? SMASH_REACH : 4.6)
                    && bot.hasLineOfSight(target)
                    && bot.getDeltaMovement().y < -0.05) {
                if (state.style == CombatStyle.SMASHER) {
                    bot.fallDistance = Math.min(bot.fallDistance, MIN_SMASH_FALL + 0.3 * Math.max(0, target.getArmorValue() - 15));
                    bot.setSprinting(true); // no critical hit on top of the smash
                }
                bot.attack(target);
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                bot.resetAttackStrengthTicker();
                bot.resetLastActionTime();
                state.maceLeapTicks = 0;
                bot.level().sendParticles(ParticleTypes.GUST_EMITTER_SMALL, target.getX(), target.getY() + 0.5, target.getZ(), 2, 0.3, 0.2, 0.3, 0.05);
                return;
            }
            if (bot.onGround() && state.maceLeapTicks < 22) {
                state.maceLeapTicks = 0;
                if (state.style == CombatStyle.SMASHER) {
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} SMASH_MISSED target={}", state.botName, target.getScoreboardName());
                    state.windedTicks = SMASH_MISS_TICKS;
                }
            } else {
                return;
            }
        }

        if (state.style == CombatStyle.SMASHER && maceSlot >= 0) {
            boolean wanted = state.maceCooldownTicks == 0 && bot.onGround() && !bot.isUsingItem() && dist >= 1.0 && dist <= 9.0
                    && bot.hasLineOfSight(target) && hasOpenHeadroom(bot.level(), bot.blockPosition(), 5);
            BigMovePolicy.Phase phase = wanted ? warnBefore(bot, state, BigMovePolicy.DEFAULT_WARN_TICKS, "smash") : BigMovePolicy.Phase.NO;
            if (phase == BigMovePolicy.Phase.WAIT) {
                bot.getInventory().setSelectedSlot(maceSlot);
                sayBigMove(target, state, " crouches for a leap. Step aside!");
                return;
            }
            if (phase == BigMovePolicy.Phase.GO) {
                Vec3 toT = target.position().subtract(bot.position());
                double speed = Math.min(0.62, dist * 0.065);
                double norm = Math.max(0.01, Math.hypot(toT.x, toT.z));
                bot.getInventory().setSelectedSlot(maceSlot);
                bot.setDeltaMovement((toT.x / norm) * speed, 0.92, (toT.z / norm) * speed);
                bot.level().sendParticles(ParticleTypes.GUST, bot.getX(), bot.getY() + 0.3, bot.getZ(), 5, 0.4, 0.2, 0.4, 0.05);
                state.maceLeapTicks = 34;
                state.maceCooldownTicks = 170;
                return;
            }
        }

        // --- Priority D0b (v3.6): Launch Telegraphed Wind-Charge + Mace Smash Combo! ---
        if (maceSlot >= 0
                && state.style != CombatStyle.SMASHER
                && state.maceCooldownTicks == 0
                && bot.onGround()
                && !bot.isUsingItem()
                && dist >= 2.8 && dist <= 7.8
                && bot.hasLineOfSight(target)) {
            int windSlotM = findHotbarItem(bot, Items.WIND_CHARGE);
            if (windSlotM >= 0 && hasOpenHeadroom(bot.level(), bot.blockPosition(), 5)) {
                ItemStack wStack = bot.getInventory().getItem(windSlotM);
                BigMovePolicy.Phase phase = wStack.isEmpty() || bot.getCooldowns().isOnCooldown(wStack)
                        ? BigMovePolicy.Phase.NO : warnBefore(bot, state, BigMovePolicy.DEFAULT_WARN_TICKS, "mace");
                if (phase == BigMovePolicy.Phase.WAIT) {
                    bot.getInventory().setSelectedSlot(maceSlot);
                    sayBigMove(target, state, " crouches for a Mace leap!");
                    return;
                }
                if (phase == BigMovePolicy.Phase.GO) {
                    bot.level().sendParticles(ParticleTypes.GUST, bot.getX(), bot.getY() + 0.3, bot.getZ(), 5, 0.4, 0.2, 0.4, 0.05);
                    Vec3 toT = target.position().subtract(bot.position());
                    double hNorm = Math.max(0.01, Math.hypot(toT.x, toT.z));
                    state.currentYaw = (float) (Math.toDegrees(Math.atan2(toT.z, toT.x)) - 90.0);
                    state.currentPitch = 86.0f;
                    pack.look(state.currentYaw, state.currentPitch);
                    bot.setYRot(state.currentYaw);
                    bot.setXRot(state.currentPitch);
                    bot.getInventory().setSelectedSlot(windSlotM);
                    bot.gameMode.useItem(bot, bot.level(), bot.getMainHandItem(), InteractionHand.MAIN_HAND);
                    bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                    bot.setDeltaMovement((toT.x / hNorm) * 0.38, 0.92, (toT.z / hNorm) * 0.38);
                    bot.getInventory().setSelectedSlot(maceSlot);
                    state.maceLeapTicks = 28;
                    state.maceCooldownTicks = 170; // 8.5s cooldown
                    return;
                }
            }
        }

        // --- Priority D0c (v3.6): MC 26.4.1 Kinetic Spear Charge! ---
        int spearSlot = findHotbarSpear(bot);
        if (state.spearChargeTicks > 0 && spearSlot >= 0) {
            bot.getInventory().setSelectedSlot(spearSlot);
            Vec3 aimPoint = new Vec3(target.getX(), target.getY() + target.getBbHeight() * 0.68, target.getZ());
            smoothLookAt(bot, pack, state, aimPoint, 28.0f);
            pack.setForward(1.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(true);
            tryObstacleJump(bot, pack, state, state.currentYaw);
            if (isOwnMount(bot) && bot.getVehicle() instanceof LivingEntity mount) {
                steerMountToward(bot, mount, target.position(), true);
            }
            if (!bot.isUsingItem()) {
                bot.gameMode.useItem(bot, bot.level(), bot.getMainHandItem(), InteractionHand.MAIN_HAND);
            }
            if (dist <= 2.2 || state.spearChargeTicks <= 1) {
                if (bot.isUsingItem()) {
                    bot.stopUsingItem();
                }
                state.spearChargeTicks = 0;
            }
            return;
        }
        if (spearSlot >= 0
                && state.spearChargeCooldownTicks == 0
                && !bot.isUsingItem()
                && dist >= 4.8 && dist <= 12.5
                && bot.hasLineOfSight(target)
                && !isHazardAhead(bot, state.currentYaw)) {
            BigMovePolicy.Phase phase = warnBefore(bot, state, BigMovePolicy.DEFAULT_WARN_TICKS, "spear");
            if (phase != BigMovePolicy.Phase.NO) {
                bot.getInventory().setSelectedSlot(spearSlot);
                if (phase == BigMovePolicy.Phase.WAIT) {
                    sayBigMove(target, state, " lowers their Spear to charge!");
                    return;
                }
                Vec3 aimPoint = new Vec3(target.getX(), target.getY() + target.getBbHeight() * 0.68, target.getZ());
                smoothLookAt(bot, pack, state, aimPoint, 30.0f);
                bot.gameMode.useItem(bot, bot.level(), bot.getMainHandItem(), InteractionHand.MAIN_HAND);
                state.spearChargeTicks = 24; // 1.2s full kinetic Spear Charge!
                state.spearChargeCooldownTicks = 115; // 5.75s cooldown
                return;
            }
        }

        // --- Priority D0d: trident, raised for a second before it flies; never at somebody in the water or in a boat ---
        int tridentSlot = findHotbarItem(bot, Items.TRIDENT);
        if (tridentSlot >= 0 && state.tridentCooldownTicks == 0 && !bot.isUsingItem() && dist >= 5.5 && dist <= 20.0
                && bot.hasLineOfSight(target) && !isTravelling(target)) {
            bot.getInventory().setSelectedSlot(tridentSlot);
            smoothLookAt(bot, pack, state, target.getEyePosition(), 32.0f);
            if (warnBefore(bot, state, BigMovePolicy.DEFAULT_WARN_TICKS, "trident") == BigMovePolicy.Phase.WAIT) {
                bot.gameMode.useItem(bot, bot.level(), bot.getMainHandItem(), InteractionHand.MAIN_HAND);
                return;
            }
            selectPrimarySlot(bot, false);
        }

        // --- Priority D0e (v3.6): Finite Fire Charge Blast (pressures shields & flushes campers!) ---
        if (state.fireChargeCooldownTicks == 0
                && !bot.isUsingItem()
                && dist >= 4.0 && dist <= 18.0
                && bot.hasLineOfSight(target)) {
            int fcSlot = findHotbarItem(bot, Items.FIRE_CHARGE);
            BigMovePolicy.Phase phase = fcSlot < 0 ? BigMovePolicy.Phase.NO
                    : warnBefore(bot, state, BigMovePolicy.DEFAULT_WARN_TICKS, "fire_charge");
            if (phase == BigMovePolicy.Phase.WAIT) {
                bot.getInventory().setSelectedSlot(fcSlot);
                sayBigMove(target, state, " kindles a Fire Charge!");
                return;
            }
            if (phase == BigMovePolicy.Phase.GO && tryLaunchFireCharge(bot, pack, state, target, fcSlot)) {
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} FIRE_CHARGE target={}", state.botName, target.getScoreboardName());
                return;
            }
        }

        // --- Priority D: Predictive Ender Pearl Gap-Close / Anti-Pillar (shared HP.3 cooldown) ---
        if (state.policy.useEnderPearl
                && HpBlinkPolicy.isTeleportReady(serverTick, state.lastTeleportTick, state.lastTeleportMove, true,
                        HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds())
                && !bot.isUsingItem()
                && ((dist >= 12.5 && dist <= 32.0) || (heightDiff >= 2.0 && dist <= 22.0))) {
            int pearlSlot = findHotbarItem(bot, Items.ENDER_PEARL);
            if (pearlSlot >= 0 && tryThrowEnderPearl(bot, pack, state, target, dist, heightDiff, pearlSlot, serverTick)) {
                return;
            }
        }

        // --- Priority D2 (v3): Wind Charge Anti-Pillar / Knockback Burst ---
        if (state.policy.useWindCharge
                && state.windChargeCooldownTicks == 0
                && !bot.isUsingItem()
                && ((heightDiff >= 1.6 && dist <= 16.0) || (dist >= 4.0 && dist <= 11.0 && ThreadLocalRandom.current().nextInt(30) == 0))) {
            int windSlot = findHotbarItem(bot, Items.WIND_CHARGE);
            if (windSlot >= 0 && tryUseWindCharge(bot, pack, state, target, heightDiff, windSlot)) {
                return;
            }
        }

        // --- Priority D3 (v3): Temporary Cobweb Snare Trap (auto-cleans after 11s!) ---
        if (state.policy.useCobwebTrap
                && state.cobwebCooldownTicks == 0
                && !bot.isUsingItem()
                && dist >= 2.4 && dist <= 5.2
                && target.onGround()) {
            int webSlot = findHotbarItem(bot, Items.COBWEB);
            if (webSlot >= 0) {
                BlockPos targetFeet = target.blockPosition();
                if (manager.placeTempBlock(bot.level(), targetFeet, Blocks.COBWEB.defaultBlockState(), 220)) {
                    bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                    state.cobwebCooldownTicks = 280; // 14s cooldown
                }
            }
        }

        // --- Priority D4 (v3 / HP.2): Bait & Retreat ONLY within 5.0m and max 1/20s ---
        if (state.policy.baitAndRetreat && state.baitTicks == 0 && hpRatio < 0.66f && hpRatio > 0.42f
                && HpCombatPolicy.canBaitAndRetreat(dist, serverTick, state.lastBaitTick)
                && target.isUsingItem() && ThreadLocalRandom.current().nextInt(25) == 0) {
            state.baitTicks = 28;
            state.lastBaitTick = serverTick;
        }
        if (state.baitTicks > 0 && dist < 8.5) {
            smoothLookAt(bot, pack, state, target.getEyePosition(), state.style.combatTurnSpeedDeg);
            float retreatYaw = wrapDegrees(state.currentYaw + 180.0f);
            pack.setForward(!isHazardAhead(bot, retreatYaw) ? -0.95f : 0.0f);
            pack.setStrafing(state.strafeDir * 0.85f);
            pack.setSprinting(false);
            return;
        }

        // --- An archer kneels to reload after three shots: the moment to close in. Up close it draws the sword instead ---
        if (state.archerReloadTicks > 0 && dist > 4.2) {
            smoothLookAt(bot, pack, state, target.position(), 12.0f);
            crouch(bot, pack, true);
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            if (state.archerReloadTicks % 10 == 0) {
                bot.level().playSound(null, bot.getX(), bot.getY(), bot.getZ(), net.minecraft.sounds.SoundEvents.BUNDLE_INSERT,
                        net.minecraft.sounds.SoundSource.PLAYERS, 1.0f, 0.9f);
                bot.level().sendParticles(ParticleTypes.CRIT, bot.getX(), bot.getY() + 1.1, bot.getZ(), 6, 0.3, 0.3, 0.3, 0.02);
            }
            return;
        }

        // --- Priority D5 (v3.6): Proper Multishot / Quick-Charge Crossbow Loading & Firing ---
        int xbowSlot = findHotbarItem(bot, Items.CROSSBOW);
        if ((state.policy.useCrossbowBurst || state.crossbowChargeTicks > 0)
                && xbowSlot >= 0
                && state.archerReloadTicks == 0
                && hasArrowInInventory(bot)
                && (state.crossbowChargeTicks > 0 || (state.crossbowCooldownTicks == 0 && dist >= 5.5 && dist <= 22.0 && bot.hasLineOfSight(target)))) {
            bot.getInventory().setSelectedSlot(xbowSlot);
            ItemStack xbow = bot.getMainHandItem();
            Vec3 leadAim = target.getEyePosition().add(targetVel.scale(Math.min(8.0, dist * 0.35)));
            smoothLookAt(bot, pack, state, leadAim, state.style.combatTurnSpeedDeg);
            pack.setForward(dist > 14.0 ? 0.65f : (dist < 7.0 ? -0.55f : 0.0f));
            pack.setStrafing(state.strafeDir * 0.75f);
            pack.setSprinting(false);
            if (CrossbowItem.isCharged(xbow)) {
                bot.gameMode.useItem(bot, bot.level(), xbow, InteractionHand.MAIN_HAND);
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                state.crossbowChargeTicks = 0;
                state.crossbowCooldownTicks = 110;
                countArcherShot(bot, state, target);
                return;
            } else {
                if (state.crossbowChargeTicks == 0) {
                    bot.gameMode.useItem(bot, bot.level(), xbow, InteractionHand.MAIN_HAND);
                    state.crossbowChargeTicks = 1;
                } else {
                    state.crossbowChargeTicks++;
                    if (state.crossbowChargeTicks >= 18) {
                        bot.releaseUsingItem();
                        if (state.crossbowChargeTicks >= 24) {
                            bot.stopUsingItem();
                            state.crossbowChargeTicks = 0;
                            state.crossbowCooldownTicks = 80;
                        }
                    }
                }
                return;
            }
        }

        // --- Priority E: Predictive Bow Archery (Archers, Anti-Pillar Counter, or Hybrid Range) ---
        int bowSlot = findHotbarItem(bot, Items.BOW);
        boolean hasArrows = hasArrowInInventory(bot);
        boolean enemyPillaring = state.policy.antiPillarBow && heightDiff >= 1.8 && dist <= 26.0;
        boolean useBowNow = bowSlot >= 0 && hasArrows && state.archerReloadTicks == 0 && (
                enemyPillaring
                        || (state.style.prefersBow && dist >= 3.4)
                        || (!state.style.prefersBow && dist >= 12.0 && dist <= 28.0)
                        || (!state.wayOpen && dist >= 4.0 && serverTick - state.lastBlowTick <= 200L && bot.hasLineOfSight(target)) // fights from behind a fence
        );
        if (useBowNow) {
            tickBowCombat(bot, pack, state, target, targetVel, dist, bowSlot);
            return;
        } else if (state.bowDrawTicks > 0) {
            if (bot.isUsingItem()) {
                bot.stopUsingItem();
            }
            state.bowDrawTicks = 0;
        }

        // --- Priority F: Human Melee PvP (Spear Reach-Jab + Shield-Bait + Hit-Selecting + Squad Frontline Swap) ---
        boolean allyNeedsPeel = manager.findRetreatingSquadmate(bot, state.policy.squadId, 18.0) != null;
        boolean shouldFlank = !allyNeedsPeel && state.policy.flankAggression >= 0.50f && manager.hasAliveSquadmate(bot, state.policy.squadId);
        tickMeleeCombat(bot, pack, state, manager, target, dist, shouldFlank, allyNeedsPeel);
    }

    private static final double MIN_SMASH_FALL = 2.0; // against iron, which survives it easily; a little more against better armour
    private static final int SMASH_MISS_TICKS = 30;
    private static final int BLOW_LEAP_TICKS = 14;
    private static final double BLOW_REACH = 2.9; // a person who turns aside and runs at the leap is 3.3 blocks away when it lands
    private static final double SMASH_REACH = 3.2;
    private static final int AIM_TICKS = 1;

    /** Out of breath, or off balance after a miss: he stands bent over and does nothing. */
    private static void tickWinded(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state) {
        state.windedTicks--;
        stopActiveCombatItems(bot, pack, state);
        crouch(bot, pack, true);
        pack.setForward(0.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(false);
        smoothLookYawPitch(bot, pack, state, state.currentYaw, 55.0f, 12.0f);
        if (state.windedTicks % 6 == 0) {
            bot.level().sendParticles(ParticleTypes.SPLASH, bot.getX(), bot.getY() + 1.7, bot.getZ(), 6, 0.2, 0.1, 0.2, 0.02);
        }
    }

    /** The weapon goes up for a second, then one leap and one hard blow, then he needs a breath. True while it is all he does. */
    private static boolean tickAnnouncedBlow(
            ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager, ServerPlayer target, double dist
    ) {
        boolean squire = state.style == CombatStyle.SQUIRE;
        if (!squire && state.style != CombatStyle.BRUISER) {
            return false;
        }
        selectPrimarySlot(bot, false);
        if (state.blowTicks > 0) {
            state.blowTicks--;
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            boolean lands = state.blowTicks == 0 || (bot.onGround() && state.blowTicks < BLOW_LEAP_TICKS - 3);
            boolean hit = lands && dist <= BLOW_REACH && bot.hasLineOfSight(target) && isInFrontOf(bot, target);
            if (hit) {
                strikeHard(bot, target, squire ? 2.6 : 1.6);
            }
            if (lands) {
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                bot.resetAttackStrengthTicker();
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} {} target={}", state.botName, hit ? "BLOW" : "BLOW_MISSED", target.getScoreboardName());
                state.blowTicks = 0;
                state.windedTicks = squire ? 40 : 14;
                state.blowCooldownTicks = squire ? 0 : 150;
            }
            return true;
        }
        if (state.blowCooldownTicks == 0 && dist <= 5.5 && bot.onGround() && !bot.isUsingItem() && bot.hasLineOfSight(target)) {
            BigMovePolicy.Phase phase = warnBefore(bot, state, BigMovePolicy.DEFAULT_WARN_TICKS, "blow");
            if (phase == BigMovePolicy.Phase.WAIT) {
                sayBigMove(target, state, " raises the weapon high. Step aside!");
                return true;
            }
            if (phase == BigMovePolicy.Phase.GO) {
                Vec3 to = (state.blowAim == null ? target.position() : state.blowAim).subtract(bot.position());
                double norm = Math.max(0.01, Math.hypot(to.x, to.z));
                double speed = Math.min(0.62, Math.max(0.0, norm - 1.2) / 7.0); // comes down a step before that spot
                bot.setDeltaMovement((to.x / norm) * speed, 0.42, (to.z / norm) * speed);
                state.blowTicks = BLOW_LEAP_TICKS;
                return true;
            }
        }
        if (!squire) {
            return false;
        }
        if (dist > 5.0) {
            moveTowardPoint(bot, pack, state, manager, target.position(), true);
        } else {
            circle(bot, pack, state, target, dist, 3.6, 5.0);
        }
        return true;
    }

    private static boolean isInFrontOf(ServerPlayer bot, ServerPlayer target) {
        Vec3 to = target.position().subtract(bot.position()).multiply(1.0, 0.0, 1.0);
        Vec3 look = bot.getLookAngle().multiply(1.0, 0.0, 1.0);
        return to.lengthSqr() < 0.5 || to.normalize().dot(look.normalize()) > 0.0;
    }

    private static void strikeHard(ServerPlayer bot, ServerPlayer target, double times) {
        var damage = bot.getAttribute(net.minecraft.world.entity.ai.attributes.Attributes.ATTACK_DAMAGE);
        if (damage == null) {
            return;
        }
        double base = damage.getBaseValue();
        try {
            damage.setBaseValue(base + damage.getValue() * (times - 1.0));
            bot.attack(target);
        } finally {
            damage.setBaseValue(base);
        }
    }

    private static void circle(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, double dist, double near, double far) {
        smoothLookAt(bot, pack, state, target.getEyePosition(), state.style.combatTurnSpeedDeg);
        if (--state.strafeFlipTicks <= 0) {
            state.strafeDir = -state.strafeDir;
            state.strafeFlipTicks = 30 + ThreadLocalRandom.current().nextInt(30);
        }
        float back = wrapDegrees(state.currentYaw + 180.0f);
        pack.setForward(dist < near ? (isHazardAhead(bot, back) ? 0.0f : -0.8f) : dist > far && !isHazardAhead(bot, state.currentYaw) ? 0.9f : 0.0f);
        pack.setStrafing(state.strafeDir * 0.6f);
        pack.setSprinting(false);
    }

    /** The one of a pair whose turn it is not: arrows if he has a bow, otherwise he circles and waits. */
    private static void tickBackLine(
            ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, Vec3 targetVel, double dist
    ) {
        int bowSlot = findHotbarItem(bot, Items.BOW);
        if (bowSlot >= 0 && hasArrowInInventory(bot)) {
            tickBowCombat(bot, pack, state, target, targetVel, dist, bowSlot);
            return;
        }
        selectPrimarySlot(bot, false);
        circle(bot, pack, state, target, dist, 6.0, 9.0);
    }

    private static boolean tryUseWindCharge(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            ServerPlayer target,
            double heightDiff,
            int windSlot
    ) {
        ItemStack stack = bot.getInventory().getItem(windSlot);
        if (stack.isEmpty() || bot.getCooldowns().isOnCooldown(stack)) {
            return false;
        }
        if (heightDiff >= 2.2 && bot.onGround()) {
            // Wind-Charge vertical boost jump!
            triggerJump(pack, state, 12);
            state.currentPitch = 82.0f;
            pack.look(state.currentYaw, state.currentPitch);
        } else {
            smoothLookAt(bot, pack, state, target.getEyePosition(), 32.0f);
        }
        bot.getInventory().setSelectedSlot(windSlot);
        bot.gameMode.useItem(bot, bot.level(), bot.getMainHandItem(), InteractionHand.MAIN_HAND);
        bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        state.windChargeCooldownTicks = 160; // 8s cooldown
        selectPrimarySlot(bot, state.style.prefersBow);
        return true;
    }

    // =========================================================================
    // Squad Cleric Support (Throws Real Splash Potions at Allies & Enemies!)
    // =========================================================================
    private static boolean tickClericSupport(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            ServerPlayer enemy,
            double enemyDist,
            HumanAiManager manager
    ) {
        // 1. Check if any allied Fake Player in the same squad needs healing!
        if (state.potionCooldownTicks == 0) {
            int healPotSlot = findHotbarSplashPotion(bot, 1, true); // hotbar.1 = ally heal/regen splash potion
            ServerPlayer injuredAlly = manager.findMostInjuredSquadmate(bot, state.policy.squadId, 16.0);
            BigMovePolicy.Phase heals = healPotSlot >= 0 && injuredAlly != null
                    ? warnBefore(bot, state, POTION_WARN_TICKS, "spell_heal") : BigMovePolicy.Phase.NO;
            if (heals == BigMovePolicy.Phase.WAIT) {
                bot.getInventory().setSelectedSlot(healPotSlot);
                enemy.sendSystemMessage(
                        net.minecraft.network.chat.Component.literal("✦ " + state.botName + " readies a healing vial. Strike now!")
                                .withStyle(net.minecraft.ChatFormatting.LIGHT_PURPLE),
                        true
                );
                return true;
            }
            if (heals == BigMovePolicy.Phase.GO) {
                Vec3 allyFeet = injuredAlly.position().add(0, 0.3, 0);
                smoothLookAt(bot, pack, state, allyFeet, 30.0f);
                bot.getInventory().setSelectedSlot(healPotSlot);
                ItemStack pot = bot.getMainHandItem();
                bot.gameMode.useItem(bot, bot.level(), pot, InteractionHand.MAIN_HAND);
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                state.potionCooldownTicks = 110; // 5.5s cooldown
                return true;
            }
            // 2. Otherwise a harmful potion (hotbar.1 or 2) that the enemy does not feel yet, announced and thrown where he stands
            int debuffSlot = findDebuffPotion(bot, enemy);
            BigMovePolicy.Phase phase = debuffSlot >= 0 && enemyDist >= 4.0 && enemyDist <= 11.5 && bot.hasLineOfSight(enemy)
                    ? warnBefore(bot, state, POTION_WARN_TICKS, "spell_potion") : BigMovePolicy.Phase.NO;
            if (phase == BigMovePolicy.Phase.WAIT) {
                bot.getInventory().setSelectedSlot(debuffSlot);
                enemy.sendSystemMessage(
                        net.minecraft.network.chat.Component.literal("✦ " + state.botName + " uncorks a bubbling vial!")
                                .withStyle(net.minecraft.ChatFormatting.LIGHT_PURPLE),
                        true
                );
                return true;
            }
            if (phase == BigMovePolicy.Phase.GO) {
                Vec3 aim = enemy.position().add(0, 0.9 + enemyDist * 0.08, 0);
                smoothLookAt(bot, pack, state, aim, 30.0f);
                bot.getInventory().setSelectedSlot(debuffSlot);
                ItemStack pot = bot.getMainHandItem();
                bot.gameMode.useItem(bot, bot.level(), pot, InteractionHand.MAIN_HAND);
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                state.potionCooldownTicks = 140; // 7s cooldown
                return true;
            }
        }

        // Position at mid-range support distance (8-13 blocks) if squadmates are alive
        if (manager.hasAliveSquadmate(bot, state.policy.squadId) && !manager.isInFront(bot, state)) {
            smoothLookAt(bot, pack, state, enemy.getEyePosition(), 18.0f);
            if (enemyDist < 7.5) {
                pack.setForward(-0.85f);
                pack.setStrafing(state.strafeDir * 0.75f);
                pack.setSprinting(false);
                return true;
            } else if (enemyDist > 14.0) {
                pack.setForward(0.9f);
                pack.setStrafing(state.strafeDir * 0.3f);
                pack.setSprinting(true);
                tryObstacleJump(bot, pack, state, state.currentYaw);
                return true;
            }
        }
        return false;
    }

    private static final int POTION_WARN_TICKS = 18;

    private static int findHotbarSplashPotion(ServerPlayer bot, int slot, boolean helps) {
        ItemStack pref = bot.getInventory().getItem(slot);
        return pref.is(Items.SPLASH_POTION) && firstEffect(pref) != null
                && firstEffect(pref).getEffect().value().isBeneficial() == helps ? slot : -1;
    }

    private static int findDebuffPotion(ServerPlayer bot, ServerPlayer enemy) {
        for (int slot = 1; slot <= 2; slot++) {
            if (findHotbarSplashPotion(bot, slot, false) >= 0
                    && !enemy.hasEffect(firstEffect(bot.getInventory().getItem(slot)).getEffect())) {
                return slot;
            }
        }
        return -1;
    }

    private static net.minecraft.world.effect.MobEffectInstance firstEffect(ItemStack potion) {
        var contents = potion.get(net.minecraft.core.component.DataComponents.POTION_CONTENTS);
        var effects = contents == null ? null : contents.getAllEffects().iterator();
        return effects != null && effects.hasNext() ? effects.next() : null;
    }

    // =========================================================================
    // Predictive Ender Pearl Throw
    // =========================================================================
    private static boolean tryThrowEnderPearl(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            ServerPlayer target,
            double dist,
            double heightDiff,
            int pearlSlot,
            long serverTick
    ) {
        ItemStack stack = bot.getInventory().getItem(pearlSlot);
        if (stack.isEmpty() || bot.getCooldowns().isOnCooldown(stack)) {
            return false;
        }
        // Ballistic elevation so pearl lands right at/above target
        double arcBoost = Math.min(6.5, dist * 0.22 + Math.max(0.0, heightDiff) * 0.85);
        Vec3 aimPoint = new Vec3(target.getX(), target.getY() + 1.2 + arcBoost, target.getZ());
        Vec3 eyes = bot.getEyePosition();
        double dx = aimPoint.x - eyes.x;
        double dy = aimPoint.y - eyes.y;
        double dz = aimPoint.z - eyes.z;
        double horiz = Math.sqrt(dx * dx + dz * dz);
        float yaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        float pitch = Math.clamp((float) (-Math.toDegrees(Math.atan2(dy, Math.max(0.001, horiz)))), -65.0f, 35.0f);

        state.currentYaw = wrapDegrees(yaw);
        state.currentPitch = pitch;
        pack.look(state.currentYaw, state.currentPitch);
        bot.setYHeadRot(state.currentYaw);

        bot.getInventory().setSelectedSlot(pearlSlot);
        bot.gameMode.useItem(bot, bot.level(), bot.getMainHandItem(), InteractionHand.MAIN_HAND);
        bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        state.lastTeleportTick = serverTick;
        state.lastTeleportMove = HpBlinkPolicy.TeleportMove.ENDER_PEARL;
        long cdPearl = HpBlinkPolicy.combatCooldownTicks(HpBlinkPolicy.TeleportMove.ENDER_PEARL, HpBlinkPolicy.getConfiguredPvpCooldownPercent());
        HumanAiManager.LOGGER.info(String.format(
                java.util.Locale.ROOT,
                "[MC1-HUMAN-AI] TELEPORT %s move=ENDER_PEARL combat=true cd_ticks=%d dist=%.1f tick=%d",
                state.botName, cdPearl, dist, serverTick
        ));
        selectPrimarySlot(bot, state.style.prefersBow);
        return true;
    }

    // =========================================================================
    // Consumables (Golden Apple & Chorus Fruit)
    // =========================================================================
    private static void startEatConsumable(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, int slot, boolean chorus) {
        if (bot.isUsingItem()) {
            bot.stopUsingItem();
        }
        bot.getInventory().setSelectedSlot(slot);
        ItemStack stack = bot.getMainHandItem();
        bot.gameMode.useItem(bot, bot.level(), stack, InteractionHand.MAIN_HAND);
        state.isEatingGapple = !chorus;
        state.isEatingChorus = chorus;
        state.eatingTicks = 0;
        state.bowDrawTicks = 0;
        state.shieldTicks = 0;
        pack.setSprinting(false);
    }

    private static void tickEatConsumable(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, LivingEntity target, double dist) {
        tickEatConsumable(bot, pack, state, target, dist, state.tickAge);
    }

    private static void tickEatConsumable(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, LivingEntity target, double dist, long serverTick) {
        state.eatingTicks++;

        Vec3 away = bot.position().subtract(target.position());
        double awayYaw = Math.toDegrees(Math.atan2(away.z, away.x)) - 90.0 + (state.strafeDir * 28.0);
        smoothLookYawPitch(bot, pack, state, (float) awayYaw, 6.0f, 22.0f);

        if (!isHazardAhead(bot, state.currentYaw)) {
            pack.setForward(1.0f);
            pack.setStrafing(state.strafeDir * 0.45f);
            tryObstacleJump(bot, pack, state, state.currentYaw);
            if (dist < 6.0 && bot.onGround() && state.jumpCooldownTicks == 0) {
                triggerJump(pack, state, 10);
            }
        } else {
            pack.setForward(-0.4f);
            pack.setStrafing(state.strafeDir * 0.9f);
        }
        pack.setSprinting(false);

        if (state.eatingTicks >= 36 || (state.eatingTicks >= 8 && !bot.isUsingItem())) {
            if (bot.isUsingItem()) {
                bot.stopUsingItem();
            }
            if (state.isEatingGapple) {
                state.gapplesUsed++;
            } else if (state.isEatingChorus) {
                state.lastTeleportTick = serverTick;
                state.lastTeleportMove = HpBlinkPolicy.TeleportMove.CHORUS_DODGE;
                state.postBlinkAttackLockTicks = HpBlinkPolicy.POST_BLINK_ATTACK_LOCK_TICKS;
                long cdChorus = HpBlinkPolicy.combatCooldownTicks(HpBlinkPolicy.TeleportMove.CHORUS_DODGE, HpBlinkPolicy.getConfiguredPvpCooldownPercent());
                HumanAiManager.LOGGER.info(String.format(
                        java.util.Locale.ROOT,
                        "[MC1-HUMAN-AI] TELEPORT %s move=CHORUS_DODGE combat=true cd_ticks=%d dist=%.1f tick=%d",
                        state.botName, cdChorus, dist, serverTick
                ));
            }
            state.isEatingGapple = false;
            state.isEatingChorus = false;
            state.eatingTicks = 0;
            selectPrimarySlot(bot, state.style.prefersBow);
        }
    }

    private static void startShieldBlock(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, int durationTicks) {
        ItemStack off = bot.getOffhandItem();
        if (!off.is(Items.SHIELD)) {
            return;
        }
        bot.gameMode.useItem(bot, bot.level(), off, InteractionHand.OFF_HAND);
        state.shieldTicks = durationTicks;
        pack.setSprinting(false);
    }

    private static void tickShieldBlock(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, double dist) {
        state.shieldTicks--;
        smoothLookAt(bot, pack, state, target.getEyePosition(), state.style.combatTurnSpeedDeg);
        pack.setSprinting(false);
        pack.setForward(dist < 2.6 ? -0.4f : 0.25f);
        pack.setStrafing(state.strafeDir * 0.65f);

        if (state.shieldTicks <= 0 || !bot.isUsingItem()) {
            if (bot.isUsingItem()) {
                bot.stopUsingItem();
            }
            state.shieldTicks = 0;
            state.shieldCooldownTicks = 42 + ThreadLocalRandom.current().nextInt(28);
        }
    }

    private static final int ARCHER_SHOTS = 3;
    private static final int ARCHER_SHOTS_TRIAL = 6; // the same kneel, half as often: with three nobody ever lost to Duskshot
    private static final int ARCHER_RELOAD_TICKS = 60;

    private static void countArcherShot(ServerPlayer bot, HumanAiState state, ServerPlayer target) {
        int shots = TrialArena.holds(bot.level(), bot.blockPosition()) ? ARCHER_SHOTS_TRIAL : ARCHER_SHOTS;
        if (!state.style.prefersBow || ++state.archerShots < shots) {
            return;
        }
        state.archerShots = 0;
        state.archerReloadTicks = ARCHER_RELOAD_TICKS;
        state.shieldCooldownTicks = 0;      // the quiver is empty, so the shield is what answers a drawn bow
        target.sendSystemMessage(
                net.minecraft.network.chat.Component.literal("✦ " + state.botName + " kneels to reload!")
                        .withStyle(net.minecraft.ChatFormatting.YELLOW),
                true
        );
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} RELOAD target={}", state.botName, target.getScoreboardName());
    }

    private static void tickBowCombat(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            ServerPlayer target,
            Vec3 targetVel,
            double dist,
            int bowSlot
    ) {
        if (bot.getInventory().getSelectedSlot() != bowSlot) {
            bot.getInventory().setSelectedSlot(bowSlot);
        }

        if (--state.strafeFlipTicks <= 0) {
            state.strafeDir = -state.strafeDir;
            state.strafeFlipTicks = Math.max(10, state.policy.strafeFlipTicks - 4)
                    + ThreadLocalRandom.current().nextInt(12);
        }

        double flightTicks = Math.min(28.0, dist / 2.85);
        double gravityDrop = 0.024 * flightTicks * flightTicks;
        double bowJitter = state.style.aimJitterRad * Math.min(2.2, dist * 0.08);
        double jx = Math.sin(state.tickAge * 0.37) * bowJitter;
        double jz = Math.cos(state.tickAge * 0.29) * bowJitter;
        double jy = Math.sin(state.tickAge * 0.43) * (bowJitter * 0.5);
        Vec3 aimPoint = new Vec3(
                target.getX() + targetVel.x * flightTicks * 0.72 + jx,
                target.getY() + target.getBbHeight() * 0.65 + gravityDrop + jy,
                target.getZ() + targetVel.z * flightTicks * 0.72 + jz
        );
        smoothLookAt(bot, pack, state, aimPoint, state.style.combatTurnSpeedDeg);

        boolean drawing = bot.isUsingItem();
        if (dist < 7.5) {
            float retreatYaw = wrapDegrees(state.currentYaw + 180.0f);
            pack.setForward(!isHazardAhead(bot, retreatYaw) ? -0.95f : 0.0f);
            pack.setStrafing(state.strafeDir * 0.85f);
            pack.setSprinting(false);
            if (!drawing && dist < 5.0 && bot.onGround() && state.jumpCooldownTicks == 0) {
                triggerJump(pack, state, 14);
            }
        } else if (dist > 18.0) {
            if (!isHazardAhead(bot, state.currentYaw)) {
                pack.setForward(1.0f);
                pack.setSprinting(!drawing);
                tryObstacleJump(bot, pack, state, state.currentYaw);
            } else {
                pack.setForward(0.0f);
                pack.setSprinting(false);
            }
            pack.setStrafing(state.strafeDir * 0.35f);
        } else {
            pack.setForward(0.0f);
            pack.setStrafing(state.strafeDir * 0.85f);
            pack.setSprinting(false);
        }

        if (!drawing) {
            if (state.bowCooldownTicks == 0 && bot.hasLineOfSight(target)) {
                ItemStack bow = bot.getMainHandItem();
                if (bow.is(Items.BOW)) {
                    bot.gameMode.useItem(bot, bot.level(), bow, InteractionHand.MAIN_HAND);
                    state.bowDrawTicks = 1;
                    state.bowTargetDrawTicks = 18 + ThreadLocalRandom.current().nextInt(5);
                }
            }
        } else {
            state.bowDrawTicks++;
            if (state.bowDrawTicks >= state.bowTargetDrawTicks) {
                if (bot.hasLineOfSight(target)) {
                    bot.releaseUsingItem();
                    state.bowDrawTicks = 0;
                    state.bowCooldownTicks = 6 + ThreadLocalRandom.current().nextInt(6);
                    countArcherShot(bot, state, target);
                } else if (state.bowDrawTicks > 45) {
                    bot.stopUsingItem();
                    state.bowDrawTicks = 0;
                }
            }
        }
    }

    private static void tickMeleeCombat(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            HumanAiManager manager,
            ServerPlayer target,
            double dist,
            boolean shouldFlank,
            boolean allyNeedsPeel
    ) {
        int axeSlot = (state.policy.axeShieldBreak && target.isBlocking() && dist <= 4.6)
                ? findHotbarAxe(bot)
                : -1;
        int spearSlot = findHotbarSpear(bot);
        boolean useSpearJab = (axeSlot < 0 && spearSlot >= 0 && (state.style == CombatStyle.LANCER || (dist >= 3.25 && dist <= 4.45)));

        if (axeSlot >= 0) {
            if (bot.getInventory().getSelectedSlot() != axeSlot) {
                bot.getInventory().setSelectedSlot(axeSlot);
            }
        } else if (useSpearJab) {
            if (bot.getInventory().getSelectedSlot() != spearSlot) {
                bot.getInventory().setSelectedSlot(spearSlot);
            }
        } else {
            selectPrimarySlot(bot, false);
        }

        if (--state.strafeFlipTicks <= 0) {
            state.strafeDir = -state.strafeDir;
            state.strafeFlipTicks = Math.max(10, state.policy.strafeFlipTicks - 5)
                    + ThreadLocalRandom.current().nextInt(12);
        }

        double aimHeightFrac = 0.68 + Math.sin(state.tickAge * 0.31) * 0.10;
        double meleeJit = state.style.aimJitterRad * 0.45;
        Vec3 aimPoint = new Vec3(
                target.getX() + Math.sin(state.tickAge * 0.41) * meleeJit,
                target.getY() + target.getBbHeight() * aimHeightFrac,
                target.getZ() + Math.cos(state.tickAge * 0.37) * meleeJit
        );
        smoothLookAt(bot, pack, state, aimPoint, state.style.combatTurnSpeedDeg);

        // Mounted PvP Steering: if riding own themed warhorse/steed, steer the mount cleanly toward/around target!
        if (bot.isPassenger() && bot.getVehicle() instanceof LivingEntity mount && mount.entityTags().contains("mc1_mount")) {
            steerMountToward(bot, mount, target.position(), dist > 3.2);
            if (dist <= 4.2) {
                state.stuckTicks = 0; // the horse stands where its rider wants to be: that is no reason to get off it
                state.anchorStuckTicks = 0;
            }
        }

        float cdNow = bot.getAttackStrengthScale(0.5f);
        double effectiveReach = useSpearJab ? 4.35 : MELEE_REACH;

        if (state.wTapTicks > 0) {
            pack.setSprinting(false);
            pack.setForward(0.0f);
            pack.setStrafing(state.strafeDir * 0.75f);
        } else if (dist > (useSpearJab ? 4.55 : 4.2)) {
            if (!bot.hasLineOfSight(target) || isHazardAhead(bot, state.currentYaw) || state.stuckTicks >= 12
                    || !isDirectWaySafe(bot, state, target)) {
                moveTowardPoint(bot, pack, state, manager, target.position(), true);
            } else {
                pack.setForward(1.0f);
                float weave = allyNeedsPeel ? 0.15f : (shouldFlank ? 0.78f : (state.policy.adaptationLevel >= 2 ? 0.45f : 0.30f));
                pack.setStrafing(state.strafeDir * weave);
                pack.setSprinting(true);
                tryObstacleJump(bot, pack, state, state.currentYaw);
                if (dist > 6.5 && bot.onGround() && state.jumpCooldownTicks == 0 && ThreadLocalRandom.current().nextInt(12) == 0) {
                    triggerJump(pack, state, 14);
                }
            }
        } else if (dist >= (useSpearJab ? 2.8 : 2.0)) {
            boolean hitSelectBack = !allyNeedsPeel && state.shieldDisabledTargetTicks == 0 && cdNow < 0.80f && dist < 3.45;
            pack.setForward(hitSelectBack ? -0.25f : (useSpearJab && dist < 3.4 ? -0.15f : 0.80f));
            pack.setStrafing(state.strafeDir * 0.95f);
            pack.setSprinting(!hitSelectBack);
            tryObstacleJump(bot, pack, state, state.currentYaw);

            float critChance = (state.shieldDisabledTargetTicks > 0 || allyNeedsPeel)
                    ? Math.min(0.85f, state.policy.critJumpChance + 0.30f)
                    : state.policy.critJumpChance;
            if (bot.onGround()
                    && state.jumpCooldownTicks == 0
                    && cdNow >= 0.72f
                    && dist <= effectiveReach + 0.4
                    && ThreadLocalRandom.current().nextFloat() < critChance) {
                triggerJump(pack, state, 15);
            }
        } else {
            pack.setForward(-0.40f);
            pack.setStrafing(state.strafeDir * 1.0f);
            pack.setSprinting(false);
        }

        boolean meleeCdReady = HpBlinkPolicy.isTeleportReady(
                nowMeleeTick(manager, state), state.lastTeleportTick, state.lastTeleportMove, true,
                HpBlinkPolicy.getConfiguredPvpCooldownPercent(), HpBlinkPolicy.getConfiguredNavCooldownSeconds()
        );
        if (!state.mustDigBeforeBlink && !isOwnMount(bot)
                && HpBlinkPolicy.canCombatStuckBlink(bot.isUsingItem() || state.shieldTicks > 0, state.stuckTicks, dist, meleeCdReady)) {
            HumanPathfinder.UnstuckAbility ability = HumanPathfinder.resolveAbility(bot.getScoreboardName(), state.style);
            HumanPathfinder.UnstuckPlan plan = HumanPathfinder.planUnstuck(
                    bot, target.position(), ability, true, target.position(), state.navPath, meleeCdReady, state.stuckTicks >= 40
            );
            if (plan.move() != HpBlinkPolicy.TeleportMove.NONE && plan.landing() != null) {
                if (HpBlinkPolicy.isCombatBlinkMove(plan.move())) {
                    state.pendingBlinkTicks = HpBlinkPolicy.COMBAT_TELEGRAPH_TICKS;
                    state.pendingBlinkMove = plan.move();
                    state.pendingBlinkLanding = plan.landing();
                    state.pendingBlinkDest = target.position();
                    bot.level().sendParticles(ParticleTypes.PORTAL, bot.getX(), bot.getY() + 1.0, bot.getZ(), 18, 0.35, 0.6, 0.35, 0.08);
                    bot.level().playSound(null, bot.getX(), bot.getY(), bot.getZ(),
                            net.minecraft.sounds.SoundEvents.ENDERMAN_TELEPORT, net.minecraft.sounds.SoundSource.PLAYERS, 0.55f, 1.5f);
                    state.stuckTicks = 0;
                } else {
                    HpBlinkPolicy.TeleportMove applied = HumanPathfinder.applyUnstuckPlan(bot, target.position(), plan, manager, true);
                    if (applied != HpBlinkPolicy.TeleportMove.NONE) {
                        if (applied != HpBlinkPolicy.TeleportMove.PILLAR_CLIMB) {
                            state.lastTeleportTick = nowMeleeTick(manager, state);
                            state.lastTeleportMove = applied;
                            state.postBlinkAttackLockTicks = HpBlinkPolicy.POST_BLINK_ATTACK_LOCK_TICKS;
                        }
                        state.stuckTicks = 0;
                        state.navPath = List.of();
                        state.navIndex = 0;
                    }
                }
            } else if (bot.onGround() && state.jumpCooldownTicks == 0) {
                triggerJump(pack, state, 12);
                state.strafeDir = -state.strafeDir;
                state.stuckTicks = 0;
            }
        }

        if (dist <= effectiveReach && canStrike(bot, target, dist)) {
            float cd = bot.getAttackStrengthScale(0.5f);
            boolean fallingCrit = !bot.onGround() && bot.getDeltaMovement().y < -0.04;
            boolean risingForCrit = !bot.onGround() && bot.getDeltaMovement().y > 0.08 && dist < 3.0;
            float minCd = (axeSlot >= 0) ? 0.75f : 0.92f;
            if (cd >= minCd && (axeSlot >= 0 || fallingCrit || !risingForCrit)) {
                boolean breakingShield = (axeSlot >= 0 && target.isBlocking());
                float missProb = breakingShield ? (state.style.meleeMissChance * 0.5f) : state.style.meleeMissChance;
                boolean whiffed = ThreadLocalRandom.current().nextFloat() < missProb;
                if (!whiffed) {
                    bot.attack(target);
                }
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                bot.resetAttackStrengthTicker();
                bot.resetLastActionTime();
                state.wTapTicks = 2;
                if (!whiffed && breakingShield) {
                    state.shieldDisabledTargetTicks = 75;
                    state.telemetry.shieldBreaks++;
                    state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.COMBO);
                    selectPrimarySlot(bot, false);
                }
            }
        }
    }

    private static void tickCombatBarksAndSnapshot(
            ServerPlayer bot,
            HumanAiState state,
            ServerPlayer target,
            HumanAiManager manager,
            long serverTick,
            double dist,
            double heightDiff,
            float hpRatio,
            boolean boxedNow
    ) {
        if (target == null || manager.isFakeOrManagedPlayer(target)) {
            return;
        }
        // Snapshot telemetry signals + 5-situation cues
        if (boxedNow && !state.prevBoxedInForBark) {
            state.telemetry.trappedCount++;
        }
        state.prevBoxedInForBark = boxedNow;
        if (heightDiff >= 2.0 && dist <= 28.0) {
            state.telemetry.highGroundTicks++;
        }

        if (state.activeSituation == HpCombatPolicy.CounterSituation.KITED
                || state.activeSituation == HpCombatPolicy.CounterSituation.RANGED_OUTPACED) {
            state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.KITED);
        } else if (state.activeSituation == HpCombatPolicy.CounterSituation.HIGH_GROUND) {
            state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.HIGH_GROUND);
        } else if (state.activeSituation == HpCombatPolicy.CounterSituation.NARROW_SLIT) {
            state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.HIDING);
        } else if (state.activeSituation == HpCombatPolicy.CounterSituation.BOXED_IN) {
            state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.TRAPPED);
        }

        // FLEEING / RETURNED
        boolean noHitFromPlayer5s = (serverTick - state.lastHitByRealPlayerTick) >= HtCombatBarkPolicy.FLEE_TRIGGER_TICKS;
        if (dist > HtCombatBarkPolicy.FLEE_MIN_DIST && noHitFromPlayer5s && HtCombatBarkPolicy.hitsExchanged(
                state.combatStartTick, state.lastBotHitTick, state.lastHitByRealPlayerTick)) {
            if (state.fleeingTicks++ == 0) {
                state.fleeStartPos = target.position();
            }
            if (state.fleeingTicks >= HtCombatBarkPolicy.FLEE_TRIGGER_TICKS) {
                state.fleeingTicks = 0; // judge the next 5s window from a fresh position
                if (HtCombatBarkPolicy.isMovingAway(bot.getX(), bot.getZ(),
                        state.fleeStartPos.x, state.fleeStartPos.z, target.getX(), target.getZ())) {
                    if (!state.wasFleeing) {
                        state.wasFleeing = true;
                        state.telemetry.fleeCount++;
                    }
                    state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.FLEEING);
                }
            }
        } else {
            state.fleeingTicks = 0;
            if (state.wasFleeing && dist <= HtCombatBarkPolicy.RETURN_MAX_DIST) {
                state.wasFleeing = false;
                state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.RETURNED);
            }
        }

        // SHIELDED (blocking continuously >= 4s)
        if (target.isBlocking()) {
            state.targetShieldedTicks++;
            if (state.targetShieldedTicks >= HtCombatBarkPolicy.SHIELD_TRIGGER_TICKS) {
                state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.SHIELDED);
            }
        } else {
            state.targetShieldedTicks = 0;
        }

        // PLAYER_HEALS (edge-triggered within 16m)
        boolean healingNow = dist <= HtCombatBarkPolicy.PLAYER_HEAL_MAX_DIST
                && target.isUsingItem()
                && (target.getUseItem().is(Items.GOLDEN_APPLE)
                || target.getUseItem().is(Items.ENCHANTED_GOLDEN_APPLE)
                || target.getUseItem().is(Items.POTION));
        if (healingNow && !state.targetWasHealing) {
            state.telemetry.playerHealCount++;
            state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.PLAYER_HEALS);
        }
        state.targetWasHealing = healingNow;

        // NPC_LOW (<30% HP)
        if (hpRatio < HtCombatBarkPolicy.NPC_LOW_HP_RATIO && bot.isAlive()) {
            state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.NPC_LOW);
        }

        // LONG_FIGHT (every 3 minutes)
        if (state.combatStartTick >= 0L) {
            long fightAge = serverTick - state.combatStartTick;
            long lastLong = (state.lastLongFightBarkTick >= 0L) ? state.lastLongFightBarkTick : state.combatStartTick;
            if (fightAge >= HtCombatBarkPolicy.LONG_FIGHT_INTERVAL_TICKS
                    && (serverTick - lastLong) >= HtCombatBarkPolicy.LONG_FIGHT_INTERVAL_TICKS) {
                state.lastLongFightBarkTick = serverTick;
                state.pendingTickCues.add(HtCombatBarkPolicy.CueCode.LONG_FIGHT);
            }
        }

        manager.maybeEmitCombatSnapshot(bot, state, target);
        manager.flushCombatCues(bot, state, target);
    }

    /** HP.1 for a hostile NPC in water. Returns true when breathing took this tick. {@code target} may be null. */
    private static boolean tickAirSupply(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            HumanAiManager manager,
            ServerPlayer target,
            long serverTick
    ) {
        if (!bot.isInWater() || NpcWaterHelper.hasWaterBreathing(bot)) {
            state.waterTracker.recoveringAir = false;
            state.waterTracker.clearDig(bot);
            return false;
        }
        BlockPos headPos = BlockPos.containing(bot.getX(), bot.getEyeY(), bot.getZ());
        NpcWaterHelper.AirEscapeResult airEsc = NpcWaterHelper.findAirEscape(bot.level(), headPos, manager, 400, 16);
        HpSwimPolicy.AirDecision airDec = HpSwimPolicy.evaluateAir(
                NpcWaterHelper.getAirRatio(bot), true, true, airEsc.upwardBlocked(), false, state.waterTracker.recoveringAir
        );
        state.waterTracker.recoveringAir = airDec.recoveringAir();
        if (!airDec.mustSurface()) {
            state.waterTracker.clearDig(bot);
            return false;
        }
        NpcWaterHelper.setSwimUp(bot, pack, state.waterTracker, true);
        boolean emergency = airDec.action() == HpSwimPolicy.AirAction.EMERGENCY_BLINK;
        Vec3 airSpot = emergency ? NpcWaterHelper.findEmergencyAirSpot(bot.level(), bot.blockPosition(), 16, state.waterTracker) : null;
        if (airSpot != null) {
            double dAir = airSpot.distanceTo(bot.position());
            bot.level().sendParticles(ParticleTypes.BUBBLE_POP, bot.getX(), bot.getY() + 1.0, bot.getZ(), 18, 0.4, 0.5, 0.4, 0.05);
            bot.setPos(airSpot.x, airSpot.y, airSpot.z);
            bot.setDeltaMovement(Vec3.ZERO);
            bot.fallDistance = 0.0f;
            state.waterTracker.clearDig(bot);
            // HP.1.2 / HP.3: bypasses cooldown when suffocating, then applies EMERGENCY_BLINK cooldown afterward!
            state.lastTeleportTick = serverTick;
            state.lastTeleportMove = HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK;
            long cdAir = HpBlinkPolicy.combatCooldownTicks(HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK, HpBlinkPolicy.getConfiguredPvpCooldownPercent());
            HumanAiManager.LOGGER.info(String.format(
                    java.util.Locale.ROOT,
                    "[MC1-HUMAN-AI] TELEPORT %s move=AIR_EMERGENCY_BLINK combat=true cd_ticks=%d dist=%.1f tick=%d",
                    state.botName, cdAir, dAir, serverTick
            ));
            return true;
        }
        stopActiveCombatItems(bot, pack, state);
        // No blink spot is no reason to stop: digBlock is only set when no open water leads to air
        if ((emergency || airDec.action() == HpSwimPolicy.AirAction.DIG_FOR_AIR) && airEsc.digBlock() != null) {
            NpcWaterHelper.tickProgressiveDig(bot, bot.level(), airEsc.digBlock(), state.waterTracker, manager, null);
        } else {
            state.waterTracker.clearDig(bot);
            if (airEsc.foundAir() && airEsc.firstStep() != null && !airEsc.firstStep().equals(headPos)) {
                smoothLookAt(bot, pack, state, Vec3.atCenterOf(airEsc.firstStep()), 30.0f);
                pack.setForward(1.0f);
                pack.setSprinting(false);
            }
        }
        // Still strike back if target is right within melee reach while surfacing!
        if (target != null) {
            strikeIfInReach(bot, state, target, bot.distanceTo(target));
        }
        return true;
    }

    /** Webs, powder snow, lava, a pit, or water while the enemy stands on land: after two seconds it moves the fight elsewhere. */
    private static void noteBadGround(
            ServerPlayer bot, HumanAiState state, ServerPlayer target, Vec3 targetPos, long serverTick
    ) {
        boolean pit = targetPos.y - bot.getY() >= 1.6 && isInPit(bot);
        boolean bad = pit || isInTrapBlock(bot) || bot.isInLava()
                || (bot.isInWater() && !target.isInWater() && !NpcWaterHelper.hasWaterBreathing(bot)
                && serverTick - state.lastBlowTick <= 100L); // swimming across is no trouble as long as nobody makes use of it
        state.badGroundTicks = bad ? state.badGroundTicks + FightStatePolicy.SAMPLE_TICKS : 0;
        if (state.badGroundTicks < 40 || state.leaveGroundTicks > 0) {
            return;
        }
        state.badGroundTicks = 0;
        BlockPos here = bot.blockPosition();
        if (state.badGround.stream().noneMatch(b -> b.distSqr(here) <= 16.0) && state.badGround.size() < 8) {
            state.badGround.add(here.immutable());
        }
        if (!pit) { // out of a pit it climbs or digs as ever
            state.leaveGroundTo = awayFrom(bot, targetPos, 13.0);
            state.leaveGroundTicks = 100;
        }
    }

    /** A dry place about so far from the enemy, on this side of him; straight away from him when there is no better one. */
    private static Vec3 awayFrom(ServerPlayer bot, Vec3 threat, double distance) {
        double dx = bot.getX() - threat.x;
        double dz = bot.getZ() - threat.z;
        double base = Math.atan2(dz, dx);
        for (int i = 0; i < 9; i++) {
            double a = base + (i % 2 == 0 ? 1 : -1) * ((i + 1) / 2) * 0.35;
            Vec3 want = new Vec3(threat.x + Math.cos(a) * distance, bot.getY(), threat.z + Math.sin(a) * distance);
            Vec3 stand = !bot.level().isLoaded(BlockPos.containing(want)) ? null
                    : HumanPathfinder.findSafeStandNear(bot.level(), want, want, 3.5, 0.0, null, true);
            if (stand != null) {
                return stand;
            }
        }
        return new Vec3(threat.x + Math.cos(base) * distance, bot.getY(), threat.z + Math.sin(base) * distance);
    }

    private static boolean tickLeaveBadGround(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager) {
        if (state.leaveGroundTicks <= 0) {
            return false;
        }
        state.leaveGroundTicks--;
        if (isInTrapBlock(bot) || bot.position().distanceTo(state.leaveGroundTo) < 2.5) {
            state.leaveGroundTicks = isInTrapBlock(bot) ? state.leaveGroundTicks : 0;
            return false; // cut free first, or arrived
        }
        moveTowardPoint(bot, pack, state, manager, state.leaveGroundTo, true);
        return true;
    }

    /** Nobody runs in a straight line before a bow: it zigzags across open ground. False where a path is needed. */
    private static boolean weaveTo(
            ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, double dist, Vec3 dest
    ) {
        if (dist < 8.0 || !holdsBow(target) || isOwnMount(bot) || state.stuckTicks > 5 || bot.isInWater() || bot.position().distanceTo(dest) < 5.0) {
            return false;
        }
        if (--state.weaveTicks <= 0) {
            state.weaveTicks = 12 + ThreadLocalRandom.current().nextInt(15);
            state.weaveDir = -state.weaveDir;
        }
        float yaw = (float) (Math.toDegrees(Math.atan2(dest.z - bot.getZ(), dest.x - bot.getX())) - 90.0) + 50.0f * state.weaveDir;
        BlockPos next = NpcNavigator.stepAhead(bot, yaw);
        if (isHazardAhead(bot, yaw) || !bot.level().getBlockState(next.below()).getFluidState().isEmpty()) {
            state.weaveDir = -state.weaveDir;
            return false;
        }
        smoothLookYawPitch(bot, pack, state, yaw, 0.0f, 40.0f);
        pack.setForward(1.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(true);
        tryObstacleJump(bot, pack, state, state.currentYaw);
        state.navPath = List.of();
        state.navIndex = 0;
        return true;
    }

    /** Out of his sight if there is anything to stand behind, out of his bow's reach if he shoots, else out of his arm's reach. */
    private static Vec3 pickWaitSpot(ServerPlayer bot, HumanAiState state, ServerPlayer target, long serverTick) {
        Vec3 cover = findCoverPosition(bot, target.position(), 13);
        if (cover != null && cover.distanceTo(target.position()) >= 6.0 && !isClear(bot, cover.add(0.0, 1.5, 0.0), target.getEyePosition())) {
            return cover;
        }
        return awayFrom(bot, target.position(), holdsBow(target) ? Math.max(64.0, bot.position().distanceTo(target.position()) + 14.0) : 10.0);
    }

    /** It does not take the bait: it waits until he comes out. Nobody hurt for a minute: a draw. */
    private static boolean tickRefuseBait(
            ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager, ServerPlayer target, double dist, long serverTick
    ) {
        if (!state.patience.isRefusing() || state.waitSpot == null) {
            return false;
        }
        if (serverTick - Math.max(state.waitSince, state.lastBlowTick)
                >= (state.foundOut && dist > FightStatePolicy.BOW_RANGE ? FightStatePolicy.FOUND_OUT_TICKS : FightStatePolicy.DRAW_TICKS)) {
            if (state.duelMode) {
                state.endDuel();
            } else {
                walkAway(state, "stalemate_60s", serverTick);
            }
            return true;
        }
        if (state.lastHitByRealPlayerTick > state.waitSince) {
            state.waitSince = serverTick; // found out here as well: further away
            state.foundOut = true;
            state.waitSpot = pickWaitSpot(bot, state, target, serverTick);
        }
        if (bot.position().distanceTo(state.waitSpot) > 1.8) {
            if (!weaveTo(bot, pack, state, target, dist, state.waitSpot)) {
                moveTowardPoint(bot, pack, state, manager, state.waitSpot, true);
            }
            return true;
        }
        pack.setForward(0.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(false);
        smoothLookAt(bot, pack, state, target.getEyePosition(), 12.0f);
        strikeIfInReach(bot, state, target, dist);
        return true;
    }

    /** Out of water or off a plank onto a bank that is too high to climb: plank by plank, the way players do it. The planks vanish. */
    private static boolean tickClimbOut(ServerPlayer bot, HumanAiState state, HumanAiManager manager, ServerPlayer target, long serverTick) {
        BlockPos feet = bot.blockPosition();
        ServerLevel level = bot.level();
        boolean onPlank = bot.onGround() && serverTick - state.lastPillarTick <= 60L && level.getBlockState(feet.below()).is(Blocks.OAK_PLANKS);
        if (state.stuckTicks < 15 || !(bot.isInWater() || onPlank) || serverTick - state.lastPillarTick < 10L) {
            return false;
        }
        BlockPos at = bot.isInWater() && !level.getBlockState(feet.above()).getFluidState().isEmpty() ? feet.above() : feet;
        boolean bank = false;
        for (net.minecraft.core.Direction d : net.minecraft.core.Direction.Plane.HORIZONTAL) {
            bank |= blocksMovement(level, at.relative(d)) && !blocksMovement(level, at.relative(d).above(3));
        }
        if (!bank || blocksMovement(level, at.above()) || blocksMovement(level, at.above(2))
                || !level.getBlockState(at.above()).getFluidState().isEmpty()
                || !manager.placeTempBlock(level, at, Blocks.OAK_PLANKS.defaultBlockState(), 140)) {
            return false;
        }
        state.lastPillarTick = serverTick;
        bot.setPos(at.getX() + 0.5, at.getY() + 1.02, at.getZ() + 0.5);
        bot.setDeltaMovement(Vec3.ZERO);
        state.navPath = List.of();
        state.navIndex = 0;
        state.lastPathTick = -100L;
        return true;
    }

    /** A clear line from the eyes to the enemy's head, chest or legs: what a player can hit through a gap, the NPC can hit too. */
    private static boolean canStrike(ServerPlayer bot, ServerPlayer target, double dist) {
        if (bot.hasLineOfSight(target)) {
            return true;
        }
        return dist <= MELEE_REACH + 1.0
                && (isClear(bot, target.position().add(0.0, 1.0, 0.0)) || isClear(bot, target.position().add(0.0, 0.25, 0.0)));
    }

    private static boolean isClear(ServerPlayer bot, Vec3 to) {
        return isClear(bot, bot.getEyePosition(), to);
    }

    private static boolean isClear(ServerPlayer bot, Vec3 from, Vec3 to) {
        return bot.level().clip(new ClipContext(from, to, ClipContext.Block.COLLIDER, ClipContext.Fluid.NONE, bot)).getType()
                == net.minecraft.world.phys.HitResult.Type.MISS;
    }

    /** An archer in sight, and it knows archers behind fences and moats: worth a look from afar whether there is a way to him. */
    private static boolean knowsArchersNest(HumanAiState state, ServerPlayer target, double dist) {
        return dist <= MAX_AGGRO_RANGE && state.patience.knows(FightStatePolicy.State.NO_PATH) && holdsBow(target);
    }

    /** Is there a way to the enemy on foot? The answer of the search is kept for a second. */
    private static boolean isWayOpen(ServerPlayer bot, HumanAiState state, HumanAiManager manager, ServerPlayer target, double dist) {
        double low = Math.min(bot.getY(), target.getY()) + 0.6; // also while one of them jumps
        boolean nest = knowsArchersNest(state, target, dist);
        if (!nest && isDirectWaySafe(bot, state, target) && bot.hasLineOfSight(target)
                && isClear(bot, new Vec3(bot.getX(), low, bot.getZ()), new Vec3(target.getX(), low, target.getZ()))) { // no fence between them
            state.wayOpen = true;
        } else if ((nest || dist <= FightStatePolicy.BOW_RANGE) && state.tickAge - state.wayTick >= 20) {
            state.wayTick = state.tickAge;
            List<BlockPos> way = manager.getNavigator().findPathLoadedOnly(bot.level(), bot.blockPosition(), target.blockPosition(),
                    nest ? 1500 : 600, NpcWaterHelper.hasWaterBreathing(bot), null, manager.getServerTick());
            BlockPos end = way.isEmpty() ? bot.blockPosition() : way.get(way.size() - 1);
            // The search is content with a cell beside him, also on the other side of his wall
            state.wayOpen = dist > FightStatePolicy.BOW_RANGE && end.distSqr(target.blockPosition()) > 144.0 // too long to be sure
                    || end.distSqr(target.blockPosition()) <= 9.0 && Math.abs(end.getY() - target.getY()) <= 1.5
                    && isClear(bot, Vec3.atBottomCenterOf(end).add(0.0, 1.5, 0.0), target.getEyePosition());
        }
        return state.wayOpen;
    }

    private static boolean isInTrapBlock(ServerPlayer bot) {
        BlockState at = bot.level().getBlockState(bot.blockPosition());
        return at.is(Blocks.COBWEB) || at.is(Blocks.POWDER_SNOW) || bot.level().getBlockState(bot.blockPosition().above()).is(Blocks.COBWEB);
    }

    /** In the saddle there is no crouching: the game takes it for getting off. */
    static void crouch(ServerPlayer bot, EntityPlayerActionPack pack, boolean on) {
        pack.setSneaking(on && !bot.isPassenger());
    }

    private static boolean isOwnMount(ServerPlayer bot) {
        return bot.getVehicle() != null && bot.getVehicle().entityTags().contains("mc1_mount");
    }

    /** Walls two blocks high within three blocks on at least three sides. */
    private static boolean isInPit(ServerPlayer bot) {
        ServerLevel level = bot.level();
        int walls = 0;
        for (net.minecraft.core.Direction d : net.minecraft.core.Direction.Plane.HORIZONTAL) {
            for (int i = 1; i <= 3; i++) {
                BlockPos side = bot.blockPosition().relative(d, i);
                if (blocksMovement(level, side)) {
                    walls += blocksMovement(level, side.above()) ? 1 : 0;
                    break;
                }
            }
        }
        return walls >= 3;
    }

    private static void strikeIfInReach(ServerPlayer bot, HumanAiState state, ServerPlayer target, double dist) {
        if (state.postBlinkAttackLockTicks == 0 && dist <= MELEE_REACH
                && canStrike(bot, target, dist) && bot.getAttackStrengthScale(0.5f) >= 0.90f) {
            bot.attack(target);
            bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
            bot.resetAttackStrengthTicker();
        }
    }

    // =========================================================================
    // Natural Patrol / Wander
    // =========================================================================
    private static void runNaturalWander(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            ServerPlayer glanceTarget
    ) {
        if (state.pauseTicks > 0) {
            state.pauseTicks--;
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);

            if (glanceTarget != null) {
                smoothLookAt(bot, pack, state, glanceTarget.getEyePosition(), 8.0f);
            } else {
                if (--state.idleLookTimer <= 0) {
                    state.idleLookYawOffset = (ThreadLocalRandom.current().nextFloat() - 0.5f) * 110.0f;
                    state.idleLookPitch = (ThreadLocalRandom.current().nextFloat() - 0.5f) * 18.0f;
                    state.idleLookTimer = 25 + ThreadLocalRandom.current().nextInt(35);
                }
                float desiredYaw = wrapDegrees(state.currentYaw + state.idleLookYawOffset * 0.15f);
                smoothLookYawPitch(bot, pack, state, desiredYaw, state.idleLookPitch, 6.0f);
            }
            return;
        }

        if (state.waypoint == null || state.waypointTimeoutTicks <= 0 || state.stuckTicks >= 24) {
            state.waypoint = pickSafeWaypoint(bot, state.homePos);
            state.waypointTimeoutTicks = 180 + ThreadLocalRandom.current().nextInt(140);
            state.stuckTicks = 0;
        }
        state.waypointTimeoutTicks--;

        Vec3 pos = bot.position();
        double dx = state.waypoint.x - pos.x;
        double dz = state.waypoint.z - pos.z;
        double horizDist = Math.sqrt(dx * dx + dz * dz);

        if (horizDist < 1.8) {
            state.waypoint = null;
            state.pauseTicks = 40 + ThreadLocalRandom.current().nextInt(70);
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            return;
        }

        float desiredYaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        if (isHazardAhead(bot, desiredYaw)) {
            state.waypoint = null;
            state.pauseTicks = 15;
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            return;
        }

        smoothLookYawPitch(bot, pack, state, desiredYaw, 0.0f, 11.0f);
        pack.setForward(0.88f);
        pack.setStrafing(0.0f);
        pack.setSprinting(horizDist > 12.0 && state.tickAge % 120 < 45);
        tryObstacleJump(bot, pack, state, state.currentYaw);
    }

    private static Vec3 pickSafeWaypoint(ServerPlayer bot, Vec3 homePos) {
        ServerLevel level = bot.level();
        boolean allowWater = NpcWaterHelper.hasWaterBreathing(bot);
        for (int i = 0; i < 12; i++) {
            double angle = ThreadLocalRandom.current().nextDouble(0, Math.PI * 2.0);
            double radius = 6.0 + ThreadLocalRandom.current().nextDouble(13.0);
            double wx = homePos.x + Math.cos(angle) * radius;
            double wz = homePos.z + Math.sin(angle) * radius;
            BlockPos foot = BlockPos.containing(wx, bot.getY(), wz);
            boolean safe = allowWater
                    ? HumanPathfinder.isWalkableStand(level, foot)
                    : HumanPathfinder.isDryWalkableStand(level, foot);
            if (safe) {
                return new Vec3(wx, bot.getY(), wz);
            }
        }
        return homePos;
    }

    // =========================================================================
    // Terrain & Hazard Awareness
    // =========================================================================
    private static void tryObstacleJump(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, float yawDeg) {
        if (!bot.onGround() || state.jumpCooldownTicks > 0) {
            return;
        }
        ServerLevel level = bot.level();
        double rad = Math.toRadians(yawDeg);
        double fx = -Math.sin(rad);
        double fz = Math.cos(rad);
        BlockPos aheadFeet = BlockPos.containing(bot.getX() + fx * 0.95, bot.getY() + 0.1, bot.getZ() + fz * 0.95);
        BlockPos aheadHead = aheadFeet.above();
        BlockPos aheadTop = aheadHead.above();

        if (blocksMovement(level, aheadFeet)
                && !blocksMovement(level, aheadHead)
                && !blocksMovement(level, aheadTop)) {
            triggerJump(pack, state, 8);
        }
    }

    /** A wall, a danger or a deep drop one step ahead. */
    private static boolean isHazardAhead(ServerPlayer bot, float yawDeg) {
        ServerLevel level = bot.level();
        BlockPos aheadFeet = NpcNavigator.stepAhead(bot, yawDeg);
        return (blocksMovement(level, aheadFeet) && blocksMovement(level, aheadFeet.above()))
                || NpcNavigator.isUnsafeGroundAhead(bot, yawDeg, 4);
    }

    /** Is the ground on the straight line to the opponent safe, with room to weave? Looks again four times a second. */
    private static boolean isDirectWaySafe(ServerPlayer bot, HumanAiState state, LivingEntity foe) {
        if (state.tickAge - state.directWayTick < 5) {
            return state.directWaySafe;
        }
        state.directWayTick = state.tickAge;
        state.directWaySafe = false;
        double dx = foe.getX() - bot.getX();
        double dz = foe.getZ() - bot.getZ();
        double len = Math.max(0.01, Math.hypot(dx, dz));
        double nx = dx / len;
        double nz = dz / len;
        BlockPos feet = bot.blockPosition();
        for (int i = 1; i < Math.min(len, 12.0); i++) {
            for (double side : new double[]{0.0, 0.8, -0.8}) {
                BlockPos cell = BlockPos.containing(
                        bot.getX() + nx * i - nz * side, feet.getY(), bot.getZ() + nz * i + nx * side);
                if (side != 0.0 && blocksMovement(bot.level(), cell)) {
                    continue; // a wall beside the way is no danger
                }
                BlockPos ground = NpcNavigator.groundNear(bot.level(), feet, cell);
                if (ground == null) {
                    return false;
                }
                if (side == 0.0) {
                    feet = ground;
                }
            }
        }
        state.directWaySafe = true;
        return true;
    }

    private static void tryBreakNaturalTrapBlocks(ServerPlayer bot, HumanAiState state, HumanAiManager manager) {
        ServerLevel level = bot.level();
        BlockPos feet = bot.blockPosition();
        for (BlockPos pos : new BlockPos[]{feet.above(), feet}) {
            if (!NpcWaterHelper.isNaturalDiggableBlock(level.getBlockState(pos).getBlock())) {
                continue;
            }
            // D6 (24-block Bell) is enforced by tickProgressiveDig
            if (NpcWaterHelper.tickProgressiveDig(bot, level, pos, state.trapDig, manager, null)) {
                state.telemetry.trapBreakCount++;
                state.stuckTicks = 0;
            }
            return;
        }
        state.trapDig.clearDig(bot);
    }

    private static boolean blocksMovement(ServerLevel level, BlockPos pos) {
        return !level.getBlockState(pos).getCollisionShape(level, pos).isEmpty();
    }

    private static void triggerJump(EntityPlayerActionPack pack, HumanAiState state, int cooldownTicks) {
        if (state.waterTracker.swimUpActive) {
            return;
        }
        pack.start(EntityPlayerActionPack.ActionType.JUMP, EntityPlayerActionPack.Action.once());
        state.jumpCooldownTicks = cooldownTicks;
    }

    // =========================================================================
    // Rotation & Inventory Helpers
    // =========================================================================
    private static void smoothLookAt(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            Vec3 targetPos,
            float maxTurnDeg
    ) {
        Vec3 eyes = bot.getEyePosition();
        double dx = targetPos.x - eyes.x;
        double dy = targetPos.y - eyes.y;
        double dz = targetPos.z - eyes.z;
        double horiz = Math.sqrt(dx * dx + dz * dz);
        float desiredYaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        float desiredPitch = (float) (-Math.toDegrees(Math.atan2(dy, Math.max(0.001, horiz))));
        smoothLookYawPitch(bot, pack, state, desiredYaw, desiredPitch, maxTurnDeg);
    }

    /** Turns to this point within the tick. */
    static void lookAtNow(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, Vec3 at) {
        smoothLookAt(bot, pack, state, at, 360.0f);
        bot.setYRot(state.currentYaw);
        bot.setXRot(state.currentPitch);
    }

    private static void smoothLookYawPitch(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            float desiredYaw,
            float desiredPitch,
            float maxTurnDeg
    ) {
        float dYaw = Math.clamp(wrapDegrees(desiredYaw - state.currentYaw), -maxTurnDeg, maxTurnDeg);
        float dPitch = Math.clamp(desiredPitch - state.currentPitch, -maxTurnDeg * 0.8f, maxTurnDeg * 0.8f);

        state.currentYaw = wrapDegrees(state.currentYaw + dYaw);
        state.currentPitch = Math.clamp(state.currentPitch + dPitch, -85.0f, 85.0f);

        pack.look(state.currentYaw, state.currentPitch);
        bot.setYHeadRot(state.currentYaw);
    }

    private static float wrapDegrees(float deg) {
        float v = deg % 360.0f;
        if (v >= 180.0f) v -= 360.0f;
        if (v < -180.0f) v += 360.0f;
        return v;
    }

    private static void stopActiveCombatItems(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state) {
        if (bot.isUsingItem()) {
            bot.stopUsingItem();
        }
        state.isEatingGapple = false;
        state.isEatingChorus = false;
        state.eatingTicks = 0;
        state.shieldTicks = 0;
        state.bowDrawTicks = 0;
    }

    private static void selectPrimarySlot(ServerPlayer bot, boolean preferBow) {
        if (preferBow) {
            int bowSlot = findHotbarItem(bot, Items.BOW);
            if (bowSlot >= 0) {
                bot.getInventory().setSelectedSlot(bowSlot);
                return;
            }
        }
        if (bot.getInventory().getSelectedSlot() != 0) {
            bot.getInventory().setSelectedSlot(0);
        }
    }

    public static int countHotbarItem(ServerPlayer bot, Item item) {
        int total = 0;
        for (int i = 0; i < 9; i++) {
            ItemStack st = bot.getInventory().getItem(i);
            if (!st.isEmpty() && st.is(item)) {
                total += st.getCount();
            }
        }
        return total;
    }

    private static int findHotbarItem(ServerPlayer bot, Item item) {
        for (int i = 0; i < 9; i++) {
            ItemStack st = bot.getInventory().getItem(i);
            if (!st.isEmpty() && st.is(item)) {
                return i;
            }
        }
        return -1;
    }

    private static void getOffTheHorse(ServerPlayer bot, HumanAiState state, HumanAiManager manager, String why) {
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DISMOUNTED {} at {} why={}", state.botName, bot.blockPosition().toShortString(), why);
        manager.clearMount(bot.level().getServer(), state.botName);
        state.stuckTicks = 0;
        state.anchorStuckTicks = 0;
        state.navPath = List.of();
        state.lastPathTick = -100L;
    }

    private static void steerMountToward(ServerPlayer rider, LivingEntity mount, Vec3 dest, boolean gallop) {
        double dx = dest.x - mount.getX();
        double dz = dest.z - mount.getZ();
        double hDist = Math.hypot(dx, dz);
        if (hDist < 0.8) {
            return;
        }
        float yaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        mount.setYRot(yaw);
        mount.setYHeadRot(yaw);
        double speed = gallop ? 0.34 : 0.16;
        double vy = mount.getDeltaMovement().y;
        if (mount.onGround() && mount.horizontalCollision) {
            vy = 0.56;
        } else if (mount.isInWater()) {
            vy = 0.25;
        }
        mount.setDeltaMovement((dx / hDist) * speed, vy, (dz / hDist) * speed);
    }

    private static boolean tryLaunchFireCharge(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            ServerPlayer target,
            int fcSlot
    ) {
        ItemStack stack = bot.getInventory().getItem(fcSlot);
        if (stack.isEmpty() || !stack.is(Items.FIRE_CHARGE)) {
            return false;
        }
        Vec3 eyes = bot.getEyePosition();
        Vec3 aim = target.position().add(0, target.getBbHeight() * 0.55, 0);
        smoothLookAt(bot, pack, state, aim, 32.0f);
        Vec3 dir = aim.subtract(eyes).normalize();
        ServerLevel level = bot.level();
        // Vanilla lights a fire where a player's fireball lands, whatever mob_griefing says: that burns houses
        SmallFireball fb = new SmallFireball(level, bot, dir) {
            @Override
            protected void onHitBlock(net.minecraft.world.phys.BlockHitResult hit) {
                level.sendParticles(ParticleTypes.FLAME, getX(), getY(), getZ(), 12, 0.2, 0.2, 0.2, 0.05);
            }
        };
        fb.setPos(eyes.x + dir.x * 0.8, eyes.y - 0.1, eyes.z + dir.z * 0.8);
        level.addFreshEntity(fb);
        level.sendParticles(ParticleTypes.FLAME, fb.getX(), fb.getY(), fb.getZ(), 8, 0.2, 0.2, 0.2, 0.04);
        bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        stack.shrink(1); // Finite ammunition!
        state.fireChargeCooldownTicks = 130; // 6.5s cooldown
        return true;
    }

    /** A hard throw that finds him while he runs, and helps nobody but friends. False when he is out of reach. */
    private static boolean throwToFriend(
            ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer friend, int slot, HumanAiManager manager
    ) {
        double dist = bot.distanceTo(friend);
        if (dist > H5CompanionPolicy.THROW_REACH || !bot.hasLineOfSight(friend)) {
            return false;
        }
        if (bot.isUsingItem()) {
            bot.stopUsingItem();
        }
        lookAtNow(bot, pack, state, friend.position().add(0, friend.getBbHeight() * 0.55, 0));
        bot.getInventory().setSelectedSlot(slot);
        ItemStack potion = bot.getMainHandItem();
        bot.level().addFreshEntity(new AllyPotion(bot.level(), bot, potion.copyWithCount(1), friend,
                e -> isFriendOf(e, friend, manager), H5CompanionPolicy.flightTicks(dist)));
        potion.shrink(1);
        bot.level().playSound(null, bot.getX(), bot.getY(), bot.getZ(), net.minecraft.sounds.SoundEvents.SPLASH_POTION_THROW,
                net.minecraft.sounds.SoundSource.PLAYERS, 0.5f, 0.6f);
        bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ALLY_POTION {} -> {} dist={}", state.botName, friend.getScoreboardName(),
                String.format(java.util.Locale.ROOT, "%.1f", dist));
        return true;
    }

    /** The employer, hired fighters, other players while all play together, and the employer's own animals. */
    private static boolean isFriendOf(LivingEntity e, ServerPlayer owner, HumanAiManager manager) {
        if (e == owner) return true;
        if (e instanceof ServerPlayer sp) {
            HumanAiState st = manager.getState(sp.getScoreboardName());
            return st != null ? st.isCompanion : !manager.isFakeOrManagedPlayer(sp) && PlayTogether.on();
        }
        return e instanceof net.minecraft.world.entity.TamableAnimal pet && pet.getOwner() == owner;
    }

    private static boolean tickCompanionClericSupport(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            ServerPlayer owner,
            HumanAiManager manager
    ) {
        // 1. Finite Splash Healing Potion (hotbar.1) when owner drops below 62% HP
        double reach = state.stance == HumanAiState.Stance.COMPANION_GUARD ? H5CompanionPolicy.THROW_REACH : H5CompanionPolicy.RUN_TO_HELP;
        int healSlot = owner.getHealth() < 0.62f * Math.max(1.0f, owner.getMaxHealth()) && state.companionHealCooldownTicks == 0
                && bot.distanceTo(owner) <= reach
                ? findHotbarSplashPotion(bot, 1, true) : -1;
        if (healSlot >= 0) {
            if (!throwToFriend(bot, pack, state, owner, healSlot, manager)) { // too far, or a wall between: she runs to him first
                manager.getNavigator().stepToward(bot, state.navSession, owner.position(), 3.0, true, false,
                        owner.getScoreboardName().toLowerCase(java.util.Locale.ROOT), manager, manager.getServerTick());
                return true;
            }
            state.companionHealCooldownTicks = H5CompanionPolicy.healCooldownTicks(
                    manager.isCompanionV2Enabled() ? state.companionTier.healCooldownTicks() : 240,
                    state.companionLevel); // 12s balanced cooldown (v2 scales by tier: 320/220/140t)
            owner.sendSystemMessage(
                    net.minecraft.network.chat.Component.literal("✦ " + state.botName + " tossed a Healing Draught at you!")
                            .withStyle(net.minecraft.ChatFormatting.GREEN),
                    true
            );
            return true;
        }
        // 2. Finite Splash Buff Potion (hotbar.2: Swiftness/Regeneration) when a fight begins and he has none of it
        if (state.companionBuffCooldownTicks == 0 && resolveCompanionThreat(bot, state, owner, manager) != null) {
            int buffSlot = findHotbarSplashPotion(bot, 2, true);
            if (buffSlot >= 0 && !owner.hasEffect(firstEffect(bot.getInventory().getItem(buffSlot)).getEffect())
                    && throwToFriend(bot, pack, state, owner, buffSlot, manager)) {
                state.companionBuffCooldownTicks = 500; // 25s balanced cooldown
                owner.sendSystemMessage(
                        net.minecraft.network.chat.Component.literal("✦ " + state.botName + " blessed you with a Battle Buff!")
                                .withStyle(net.minecraft.ChatFormatting.AQUA),
                        true
                );
                return true;
            }
        }
        return false;
    }

    private static boolean hasOpenHeadroom(ServerLevel level, BlockPos base, int blocksUp) {
        for (int dy = 2; dy <= blocksUp; dy++) {
            if (blocksMovement(level, base.above(dy))) {
                return false;
            }
        }
        return true;
    }

    private static int findHotbarSpear(ServerPlayer bot) {
        for (int i = 0; i < 9; i++) {
            ItemStack st = bot.getInventory().getItem(i);
            if (!st.isEmpty() && st.is(ItemTags.SPEARS)) {
                return i;
            }
        }
        return -1;
    }

    private static int findHotbarAxe(ServerPlayer bot) {
        for (int i = 0; i < 9; i++) {
            ItemStack st = bot.getInventory().getItem(i);
            if (!st.isEmpty() && st.is(ItemTags.AXES)) {
                return i;
            }
        }
        return -1;
    }

    private static boolean hasArrowInInventory(ServerPlayer bot) {
        for (int i = 0; i < 36; i++) {
            ItemStack st = bot.getInventory().getItem(i);
            if (!st.isEmpty() && (st.is(Items.ARROW) || st.is(Items.TIPPED_ARROW) || st.is(Items.SPECTRAL_ARROW))) {
                return true;
            }
        }
        return false;
    }

    private static boolean hasCombatPlayerWithin64(ServerPlayer bot, HumanAiState state, HumanAiManager manager) {
        double maxSq = HpCombatPolicy.LEAVE_PLAYER_RADIUS * HpCombatPolicy.LEAVE_PLAYER_RADIUS;
        for (ServerPlayer p : bot.level().players()) {
            if (p == bot || !p.isAlive() || p.isRemoved() || p.isCreative() || p.isSpectator()) continue;
            if (state.duelMode) {
                if (p.getUUID().equals(state.targetUuid) && bot.distanceToSqr(p) <= maxSq) return true;
                continue;
            }
            if (state.testTargetUuid != null && p.getUUID().equals(state.testTargetUuid)) {
                if (bot.distanceToSqr(p) <= maxSq) return true;
                continue;
            }
            if (manager.isFakeOrManagedPlayer(p) || manager.isProtectedAfkTarget(p)) continue;
            if (bot.distanceToSqr(p) <= maxSq) {
                return true;
            }
        }
        return false;
    }

    /** Latest damage traded by this NPC or its squad: a cleric nobody hits must not leave a running fight (D23). */
    private static long lastFightDamageTick(HumanAiState state, HumanAiManager manager) {
        long last = state.lastCombatDamageTick;
        String squad = state.policy.squadId;
        if (squad != null && !squad.isBlank() && !squad.equalsIgnoreCase("none")) {
            for (HumanAiState mate : manager.listStates()) {
                if (mate.stance == HumanAiState.Stance.HOSTILE && squad.equals(mate.policy.squadId)) {
                    last = Math.max(last, mate.lastCombatDamageTick);
                }
            }
        }
        return last;
    }

    private static Vec3 findCoverPosition(ServerPlayer bot, Vec3 threatPos, int radius) {
        ServerLevel level = bot.level();
        BlockPos origin = bot.blockPosition();
        Vec3 best = null;
        double bestScore = Double.MAX_VALUE;
        for (int r = 3; r <= radius; r += 2) {
            for (int dx = -r; dx <= r; dx += 2) {
                for (int dz = -r; dz <= r; dz += 2) {
                    if (Math.abs(dx) < r && Math.abs(dz) < r) continue;
                    BlockPos cand = origin.offset(dx, 0, dz);
                    if (!HumanPathfinder.isDryWalkableStand(level, cand)) continue;
                    // Check if a solid block stands between cand eyes and threat eyes (simple cover ray step)
                    Vec3 eye = new Vec3(cand.getX() + 0.5, cand.getY() + 1.5, cand.getZ() + 0.5);
                    Vec3 dir = threatPos.add(0, 1.5, 0).subtract(eye);
                    double len = dir.length();
                    if (len < 3.0) continue;
                    Vec3 step = eye.add(dir.scale(1.5 / len));
                    if (blocksMovement(level, BlockPos.containing(step))) {
                        double score = cand.distSqr(origin);
                        if (score < bestScore) {
                            bestScore = score;
                            best = new Vec3(cand.getX() + 0.5, cand.getY() + 0.05, cand.getZ() + 0.5);
                        }
                    }
                }
            }
            if (best != null) return best;
        }
        return null;
    }

    private static boolean isTargetBehindNarrowSlit(ServerPlayer bot, ServerPlayer target) {
        ServerLevel level = bot.level();
        Vec3 from = bot.getEyePosition();
        Vec3 to = target.getEyePosition();
        Vec3 diff = to.subtract(from);
        double len = diff.length();
        if (len < 2.0 || len > 24.0) return false;
        Vec3 dir = diff.scale(1.0 / len);
        int solidHits = 0;
        int steps = Math.min(20, (int) Math.ceil(len));
        for (int i = 1; i < steps; i++) {
            BlockPos bp = BlockPos.containing(from.add(dir.scale(i)));
            if (blocksMovement(level, bp)) {
                solidHits++;
            }
        }
        return solidHits >= 1 && solidHits <= 4;
    }

    /**
     * The block a boxed-in NPC digs to get at its target, or null when it is not boxed in.
     * Keeps the block it already started, so a circling player cannot reset the progress.
     */
    private static BlockPos findCageBlock(
            ServerPlayer bot, HumanAiState state, HumanAiManager manager, ServerPlayer target
    ) {
        ServerLevel level = bot.level();
        BlockPos feet = bot.blockPosition();
        BlockPos pick = state.cageDig.digTargetPos;
        if (pick == null
                || !HpCombatPolicy.isNextToBody(pick.getX() - feet.getX(), pick.getY() - feet.getY(), pick.getZ() - feet.getZ())
                || !isCageBlock(level, pick, state)) {
            pick = null;
            for (int[] o : HpCombatPolicy.cageDigOffsets(
                    target.getX() - bot.getX(), target.getY() - bot.getY(), target.getZ() - bot.getZ())) {
                BlockPos pos = feet.offset(o[0], o[1], o[2]);
                boolean wayOpen = !blocksMovement(level, pos)
                        && (o[1] == 2 || (o[1] == 1 && !blocksMovement(level, pos.below())));
                if (wayOpen) {
                    break; // it can simply walk (or climb) out this way
                }
                if (isCageBlock(level, pos, state)) {
                    pick = pos;
                    break;
                }
            }
        }
        if (pick != null) {
            int blockedSides = 0;
            for (int[] d : new int[][]{{1, 0}, {-1, 0}, {0, 1}, {0, -1}}) {
                if (blocksMovement(level, feet.offset(d[0], 0, d[1])) || blocksMovement(level, feet.offset(d[0], 1, d[1]))) {
                    blockedSides++;
                }
            }
            // D6: never break blocks inside a Sanctuary Bell zone. The Bell scan is the expensive part, so it comes last.
            if (HpCombatPolicy.isBoxedIn(blockedSides, state.stuckTicks, state.combatPlacedBlocks.contains(pick))
                    && !TrialArena.holds(level, pick) && !manager.isNearSanctuaryBell(level, pick, 24)) {
                return pick;
            }
        }
        state.cageDig.clearDig(bot);
        return null;
    }

    private static boolean isCageBlock(ServerLevel level, BlockPos pos, HumanAiState state) {
        BlockState bs = level.getBlockState(pos);
        if (!blocksMovement(level, pos) || bs.hasBlockEntity()) {
            return false;
        }
        float speed = bs.getDestroySpeed(level, pos);
        return speed >= 0.0f && speed < 50.0f
                && (NpcWaterHelper.isNaturalDiggableBlock(bs.getBlock()) || state.combatPlacedBlocks.contains(pos));
    }

    private static boolean tickCounterTactic(
            ServerPlayer bot,
            EntityPlayerActionPack pack,
            HumanAiState state,
            HumanAiManager manager,
            ServerPlayer target,
            Vec3 targetVel,
            double dist,
            double heightDiff,
            BlockPos cageBlock
    ) {
        HpCombatPolicy.CounterTactic tac = HpCombatPolicy.tacticUnderFire(
                state.activeTactic, manager.getServerTick() - state.lastHitByRealPlayerTick, findHotbarItem(bot, Items.BOW) >= 0);
        if (tac == null) return false;
        switch (tac) {
            case INTERCEPT_CUTOFF -> {
                double lead = Math.min(10.0, dist * 0.55);
                Vec3 intercept = target.position().add(targetVel.x * lead, 0.0, targetVel.z * lead);
                moveTowardPoint(bot, pack, state, manager, intercept, true);
                if (target.isUsingItem() && (target.getUseItem().is(Items.BOW) || target.getUseItem().is(Items.CROSSBOW))) {
                    pack.setStrafing(state.strafeDir * 0.85f);
                }
                return true;
            }
            case SHIELD_AND_CLOSE -> {
                moveTowardPoint(bot, pack, state, manager, target.position(), false);
                if (bot.getOffhandItem().is(Items.SHIELD) && dist > 3.8 && !bot.isUsingItem()
                        && (target.isUsingItem() || dist > 8.0)) {
                    startShieldBlock(bot, pack, state, 18);
                }
                return dist > 3.8;
            }
            case RANGED_RETURN_FIRE -> {
                int bowSlot = findHotbarItem(bot, Items.BOW);
                if (bowSlot >= 0 && hasArrowInInventory(bot)) {
                    tickBowCombat(bot, pack, state, target, targetVel, dist, bowSlot);
                    return true;
                }
                // No bow -> fall through to SEEK_COVER_FLANK
                Vec3 cov = findCoverPosition(bot, target.position(), 10);
                if (cov != null) {
                    moveTowardPoint(bot, pack, state, manager, cov, true);
                    return true;
                }
                return false;
            }
            case SEEK_COVER_FLANK -> {
                if (state.coverTargetPos == null || bot.position().distanceTo(state.coverTargetPos) < 1.8) {
                    state.coverTargetPos = findCoverPosition(bot, target.position(), 12);
                }
                if (state.coverTargetPos != null) {
                    moveTowardPoint(bot, pack, state, manager, state.coverTargetPos, true);
                    return true;
                }
                // Flank laterally
                Vec3 toT = target.position().subtract(bot.position());
                double norm = Math.max(0.01, Math.hypot(toT.x, toT.z));
                Vec3 flank = new Vec3(
                        bot.getX() + (-toT.z / norm) * state.strafeDir * 8.0,
                        bot.getY(),
                        bot.getZ() + (toT.x / norm) * state.strafeDir * 8.0
                );
                moveTowardPoint(bot, pack, state, manager, flank, true);
                return true;
            }
            case ELEVATION_COUNTER -> {
                int bowSlot = findHotbarItem(bot, Items.BOW);
                if (bowSlot >= 0 && hasArrowInInventory(bot)) {
                    tickBowCombat(bot, pack, state, target, targetVel, dist, bowSlot);
                    return true;
                }
                if (heightDiff >= 1.5 && state.policy.useWindCharge && state.windChargeCooldownTicks == 0) {
                    int ws = findHotbarItem(bot, Items.WIND_CHARGE);
                    if (ws >= 0 && tryUseWindCharge(bot, pack, state, target, heightDiff, ws)) {
                        return true;
                    }
                }
                // Pillar climb upward toward high-ground target
                BlockPos feet = bot.blockPosition();
                long now = manager.getServerTick();
                HpCombatPolicy.PillarMove pillar = HpCombatPolicy.pillarMove(
                        heightDiff, !blocksMovement(bot.level(), feet.above(2)), now - state.lastPillarTick);
                if (pillar == HpCombatPolicy.PillarMove.WAIT) {
                    smoothLookAt(bot, pack, state, target.getEyePosition(), state.style.combatTurnSpeedDeg);
                    pack.setForward(0.0f);
                    pack.setStrafing(0.0f);
                    return true;
                }
                if (pillar == HpCombatPolicy.PillarMove.PLACE
                        && manager.placeTempBlock(bot.level(), feet, Blocks.OAK_PLANKS.defaultBlockState(), 140)) {
                    state.lastPillarTick = now;
                    bot.setPos(feet.getX() + 0.5, feet.getY() + 1.05, feet.getZ() + 0.5);
                    bot.setDeltaMovement(0.0, 0.28, 0.0);
                    return true;
                }
                moveTowardPoint(bot, pack, state, manager, target.position(), true);
                return true;
            }
            case REPOSITION_OFF_LINE -> {
                // Move laterally off the narrow slit firing line — never stand idle in front of a slit!
                Vec3 toT = target.position().subtract(bot.position());
                double norm = Math.max(0.01, Math.hypot(toT.x, toT.z));
                Vec3 lateral = new Vec3(
                        bot.getX() + (-toT.z / norm) * state.strafeDir * 6.0,
                        bot.getY(),
                        bot.getZ() + (toT.x / norm) * state.strafeDir * 6.0
                );
                moveTowardPoint(bot, pack, state, manager, lateral, true);
                return true;
            }
            case BREAK_CAGE_BLOCKS -> {
                if (cageBlock != null) {
                    boolean wasCombatPlaced = state.combatPlacedBlocks.contains(cageBlock);
                    smoothLookAt(bot, pack, state, Vec3.atCenterOf(cageBlock), 36.0f);
                    pack.setForward(0.0f);
                    pack.setStrafing(0.0f);
                    selectPrimarySlot(bot, false);
                    strikeIfInReach(bot, state, target, dist);
                    if (state.trapDig.digTargetPos == null // one block at a time
                            && NpcWaterHelper.tickProgressiveDig(bot, bot.level(), cageBlock, state.cageDig, manager, state.combatPlacedBlocks)) {
                        state.telemetry.trapBreakCount++;
                        if (wasCombatPlaced) {
                            state.telemetry.combatBoxBreaks++;
                            state.combatPlacedBlocks.remove(cageBlock);
                        }
                        state.stuckTicks = 0;
                    }
                    return true;
                }
                return false;
            }
        }
        return false;
    }

    /** Whoever shoots at it from beyond its usual sight is found all the same. */
    private static double aggroRange(HumanAiState state, HumanAiManager manager) {
        return manager.getServerTick() - state.lastHitByRealPlayerTick <= FightStatePolicy.SNIPING_TICKS ? 2.0 * MAX_AGGRO_RANGE : MAX_AGGRO_RANGE;
    }

    private static ServerPlayer resolveCombatTarget(ServerPlayer bot, HumanAiState state, HumanAiManager manager) {
        ServerLevel level = bot.level();
        if (state.duelMode) {
            if (state.targetUuid != null) {
                for (ServerPlayer p : level.players()) {
                    boolean valid = p != bot && p.isAlive() && !p.isRemoved() && !p.isCreative() && !p.isSpectator() && p.level() == level;
                    if (p.getUUID().equals(state.targetUuid) && valid && bot.distanceTo(p) <= aggroRange(state, manager)) {
                        state.targetName = p.getScoreboardName();
                        return p;
                    }
                }
            }
            return null;
        }

        // Collect all valid combat targets within MAX_AGGRO_RANGE + update 1s threat decay!
        java.util.Map<java.util.UUID, ServerPlayer> validMap = new java.util.HashMap<>();
        java.util.Set<java.util.UUID> validWithLos = new java.util.HashSet<>();
        for (ServerPlayer p : level.players()) {
            if (isValidCombatTarget(bot, p, manager, state) && bot.distanceTo(p) <= aggroRange(state, manager)) {
                validMap.put(p.getUUID(), p);
                if (bot.hasLineOfSight(p)) {
                    validWithLos.add(p.getUUID());
                }
            }
        }
        state.threatDecayTickCounter++;
        if (state.threatDecayTickCounter >= 20) {
            state.threatDecayTickCounter = 0;
            state.threatTable.tickSecond(validWithLos);
        }

        java.util.UUID chosenId = state.threatTable.selectTarget(state.targetUuid, validMap.keySet());
        if (chosenId != null) {
            ServerPlayer chosen = validMap.get(chosenId);
            if (chosen != null) {
                state.targetUuid = chosen.getUUID();
                state.targetName = chosen.getScoreboardName();
                return chosen;
            }
        }

        ServerPlayer nearest = findNearestRealPlayer(bot, aggroRange(state, manager), manager);
        if (nearest == null && state.testTargetUuid != null) {
            nearest = validMap.get(state.testTargetUuid);
        }
        if (nearest != null) {
            state.targetUuid = nearest.getUUID();
            state.targetName = nearest.getScoreboardName();
        }
        return nearest;
    }

    private static ServerPlayer findNearestRealPlayer(ServerPlayer bot, double maxRange, HumanAiManager manager) {
        List<ServerPlayer> players = bot.level().players();
        ServerPlayer best = null;
        double bestDistSq = maxRange * maxRange;
        for (ServerPlayer p : players) {
            if (!isValidCombatTarget(bot, p, manager)) {
                continue;
            }
            double dSq = bot.distanceToSqr(p);
            if (dSq < bestDistSq) {
                bestDistSq = dSq;
                best = p;
            }
        }
        return best;
    }

    private static long nowMeleeTick(HumanAiManager manager, HumanAiState state) {
        return manager != null ? manager.getServerTick() : state.tickAge;
    }

    private static boolean isValidCombatTarget(ServerPlayer bot, ServerPlayer candidate, HumanAiManager manager) {
        return isValidCombatTarget(bot, candidate, manager, null);
    }

    static boolean isValidCombatTarget(ServerPlayer bot, ServerPlayer candidate, HumanAiManager manager, HumanAiState state) {
        if (candidate == bot || !candidate.isAlive() || candidate.isRemoved()) {
            return false;
        }
        if (candidate.isCreative() || candidate.isSpectator()) {
            return false;
        }
        boolean isTestTarget = (state != null && state.testTargetUuid != null && candidate.getUUID().equals(state.testTargetUuid));
        if (!isTestTarget && manager.isFakeOrManagedPlayer(candidate)) {
            return false;
        }
        if (!isTestTarget && manager.isProtectedAfkTarget(candidate)) {
            return false;
        }
        return candidate.level() == bot.level();
    }
}
