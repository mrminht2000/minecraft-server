package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.helpers.EntityPlayerActionPack;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.component.SwingAnimation;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;

import java.util.List;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 20 TPS human-like movement, scouting, and PvP combat controller for Carpet Fake Players.
 * Uses Carpet's EntityPlayerActionPack + native ServerPlayer actions so every animation
 * (walking, sprinting, strafing, jump-crits, shield raise, bow draw, golden apple eating)
 * renders identically to a real human player with ZERO client mods required.
 */
public final class HumanAiController {

    private static final double MAX_AGGRO_RANGE = 38.0;
    private static final double WARNING_RANGE = 22.0;
    private static final double PATROL_EYE_CONTACT_RANGE = 14.0;
    private static final double MELEE_REACH = 3.35;

    private HumanAiController() {
    }

    public static void tickBot(ServerPlayer bot, HumanAiState state, HumanAiManager manager) {
        if (!bot.isAlive() || bot.isRemoved() || bot.isSpectator()) {
            return;
        }
        if (!(bot instanceof ServerPlayerInterface spi)) {
            return;
        }

        EntityPlayerActionPack pack = spi.getActionPack();
        state.tickAge++;

        // Maintain healthy food level so sprint & natural movement never stall,
        // without granting overpowered constant saturation regeneration.
        if (state.tickAge % 20 == 0) {
            if (bot.getFoodData().getFoodLevel() < 18) {
                bot.getFoodData().setFoodLevel(18);
            }
            if (bot.getFoodData().getSaturationLevel() < 1.0f) {
                bot.getFoodData().setSaturation(1.5f);
            }
        }

        // Decrement internal timers
        if (state.jumpCooldownTicks > 0) state.jumpCooldownTicks--;
        if (state.shieldCooldownTicks > 0) state.shieldCooldownTicks--;
        if (state.bowCooldownTicks > 0) state.bowCooldownTicks--;
        if (state.wTapTicks > 0) state.wTapTicks--;
        if (state.crouchEmoteTicks > 0) state.crouchEmoteTicks--;

        // Always swim upward when in water
        if (bot.isInWater()) {
            triggerJump(pack, state, 2);
        }

        // Stuck detection
        Vec3 curPos = bot.position();
        if (curPos.distanceToSqr(state.lastPos) < 0.004) {
            state.stuckTicks++;
        } else {
            state.stuckTicks = 0;
        }
        state.lastPos = curPos;

        switch (state.stance) {
            case HOSTILE -> tickHostile(bot, pack, state, manager);
            case WARNING -> tickWarning(bot, pack, state, manager);
            case PATROL -> tickPatrol(bot, pack, state, manager);
        }
    }

    // =========================================================================
    // 1. PATROL STANCE (Natural wandering, scouting pauses, polite eye contact)
    // =========================================================================
    private static void tickPatrol(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager) {
        stopActiveCombatItems(bot, pack, state);
        selectPrimarySlot(bot, state.style.prefersBow);
        pack.setSneaking(false);

        ServerPlayer nearby = findNearestRealPlayer(bot, PATROL_EYE_CONTACT_RANGE, manager);
        if (nearby != null && bot.distanceTo(nearby) <= 5.0f) {
            // Stand still and naturally look at the approaching player
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            smoothLookAt(bot, pack, state, nearby.getEyePosition(), 10.0f);
            return;
        }

        runNaturalWander(bot, pack, state, nearby);
    }

    // =========================================================================
    // 2. WARNING STANCE (Bandit standoff: watches player, paces menacingly)
    // =========================================================================
    private static void tickWarning(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager) {
        stopActiveCombatItems(bot, pack, state);
        selectPrimarySlot(bot, state.style.prefersBow);

        ServerPlayer nearby = findNearestRealPlayer(bot, WARNING_RANGE, manager);
        if (nearby == null) {
            pack.setSneaking(false);
            runNaturalWander(bot, pack, state, null);
            return;
        }

        double dist = bot.distanceTo(nearby);
        smoothLookAt(bot, pack, state, nearby.getEyePosition(), 14.0f);

        // Occasional brief crouch/taunt while eyeing the traveler
        if (state.crouchEmoteTicks > 0) {
            pack.setSneaking(true);
        } else {
            pack.setSneaking(false);
            if (dist <= 11.0 && ThreadLocalRandom.current().nextInt(140) == 0) {
                state.crouchEmoteTicks = 8 + ThreadLocalRandom.current().nextInt(7);
            }
        }

        // Maintain tense standoff distance (~6-8 blocks)
        if (dist > 8.5) {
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
            // Slow intimidating sidestep
            if (--state.strafeFlipTicks <= 0) {
                state.strafeDir = -state.strafeDir;
                state.strafeFlipTicks = 35 + ThreadLocalRandom.current().nextInt(45);
            }
            pack.setForward(0.0f);
            pack.setStrafing(state.tickAge % 80 < 35 ? state.strafeDir * 0.35f : 0.0f);
            pack.setSprinting(false);
        }
    }

    // =========================================================================
    // 3. HOSTILE STANCE (Human-like PvP: strafe, jump-crits, shield, gapple, bow)
    // =========================================================================
    private static void tickHostile(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, HumanAiManager manager) {
        pack.setSneaking(false);

        ServerPlayer target = resolveCombatTarget(bot, state, manager);
        if (target == null) {
            // Target escaped or left dimension -> return to warning/patrol near current area
            stopActiveCombatItems(bot, pack, state);
            pack.setForward(0.0f);
            pack.setStrafing(0.0f);
            pack.setSprinting(false);
            state.targetUuid = null;
            state.targetName = null;
            state.stance = HumanAiState.Stance.WARNING;
            return;
        }

        // Estimate target velocity from tick-to-tick position delta (more reliable for real players than getDeltaMovement)
        Vec3 targetPos = target.position();
        Vec3 targetVel = (state.lastTargetPos != null)
                ? targetPos.subtract(state.lastTargetPos)
                : target.getDeltaMovement();
        state.lastTargetPos = targetPos;

        double dist = bot.distanceTo(target);
        float hpRatio = bot.getHealth() / Math.max(1.0f, bot.getMaxHealth());

        // --- Priority A: Retreat & visibly eat Golden Apple when low HP ---
        if (state.isEatingGapple) {
            tickEatGapple(bot, pack, state, target, dist);
            return;
        }
        if (hpRatio < 0.44f && state.gapplesUsed < state.style.maxGapples) {
            int appleSlot = findHotbarItem(bot, Items.GOLDEN_APPLE);
            if (appleSlot >= 0) {
                startEatGapple(bot, pack, state, appleSlot);
                tickEatGapple(bot, pack, state, target, dist);
                return;
            }
        }

        // --- Priority B: Active Shield Blocking ---
        if (state.shieldTicks > 0) {
            tickShieldBlock(bot, pack, state, target, dist);
            return;
        }
        if (state.style.usesShield
                && state.shieldCooldownTicks == 0
                && bot.getOffhandItem().is(Items.SHIELD)
                && !bot.isUsingItem()) {
            boolean targetDrawingBow = target.isUsingItem()
                    && (target.getUseItem().is(Items.BOW) || target.getUseItem().is(Items.CROSSBOW))
                    && dist <= 22.0;
            boolean meleeRecoveryBlock = dist <= 4.5
                    && bot.getAttackStrengthScale(0.5f) < 0.60f
                    && ThreadLocalRandom.current().nextInt(14) == 0;
            if (targetDrawingBow || meleeRecoveryBlock) {
                startShieldBlock(bot, pack, state, targetDrawingBow ? 22 : 14);
                tickShieldBlock(bot, pack, state, target, dist);
                return;
            }
        }

        // --- Priority C: Predictive Bow Archery (for Archers, or hybrid ranged if target kites far) ---
        int bowSlot = findHotbarItem(bot, Items.BOW);
        boolean hasArrows = hasArrowInInventory(bot);
        boolean useBowNow = bowSlot >= 0 && hasArrows && (
                (state.style.prefersBow && dist >= 3.4)
                        || (!state.style.prefersBow && dist >= 11.5 && dist <= 28.0)
        );
        if (useBowNow) {
            tickBowCombat(bot, pack, state, target, targetVel, dist, bowSlot);
            return;
        } else if (state.bowDrawTicks > 0) {
            // Cancel partial draw when switching back to melee
            if (bot.isUsingItem()) {
                bot.stopUsingItem();
            }
            state.bowDrawTicks = 0;
        }

        // --- Priority D: Human Melee PvP (Sprint + Circle-Strafe + Jump-Crits + W-Tap) ---
        tickMeleeCombat(bot, pack, state, target, dist);
    }

    private static void startEatGapple(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, int appleSlot) {
        if (bot.isUsingItem()) {
            bot.stopUsingItem();
        }
        bot.getInventory().setSelectedSlot(appleSlot);
        ItemStack stack = bot.getMainHandItem();
        bot.gameMode.useItem(bot, bot.level(), stack, InteractionHand.MAIN_HAND);
        state.isEatingGapple = true;
        state.eatingTicks = 0;
        state.bowDrawTicks = 0;
        state.shieldTicks = 0;
        pack.setSprinting(false);
    }

    private static void tickEatGapple(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, double dist) {
        state.eatingTicks++;

        // Turn ~135 degrees away from enemy and strafe-retreat while crunching the apple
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

        // Vanilla eating finishes at ~32 ticks and clears isUsingItem()
        if (state.eatingTicks >= 36 || (state.eatingTicks >= 8 && !bot.isUsingItem())) {
            if (bot.isUsingItem()) {
                bot.stopUsingItem();
            }
            state.isEatingGapple = false;
            state.eatingTicks = 0;
            state.gapplesUsed++;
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
            state.shieldCooldownTicks = 45 + ThreadLocalRandom.current().nextInt(30);
        }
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

        // Flip strafe direction organically so archer isn't predictable
        if (--state.strafeFlipTicks <= 0) {
            state.strafeDir = -state.strafeDir;
            state.strafeFlipTicks = state.style.minStrafeFlipTicks
                    + ThreadLocalRandom.current().nextInt(state.style.maxStrafeFlipTicks - state.style.minStrafeFlipTicks + 1);
        }

        // Predictive aim: lead moving target + compensate for vanilla arrow gravity (0.05 b/tick^2)
        double flightTicks = Math.min(28.0, dist / 2.85);
        double gravityDrop = 0.024 * flightTicks * flightTicks;
        Vec3 aimPoint = new Vec3(
                target.getX() + targetVel.x * flightTicks * 0.72,
                target.getY() + target.getBbHeight() * 0.65 + gravityDrop,
                target.getZ() + targetVel.z * flightTicks * 0.72
        );
        smoothLookAt(bot, pack, state, aimPoint, state.style.combatTurnSpeedDeg);

        // Kiting footwork while drawing/firing
        boolean drawing = bot.isUsingItem();
        if (dist < 7.5) {
            // Backpedal & strafe to keep optimal range
            float retreatYaw = wrapDegrees(state.currentYaw + 180.0f);
            if (!isHazardAhead(bot, retreatYaw)) {
                pack.setForward(-0.95f);
            } else {
                pack.setForward(0.0f);
            }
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
            // Ideal archer sweet spot (7.5 - 18 blocks): pure lateral strafing!
            pack.setForward(0.0f);
            pack.setStrafing(state.strafeDir * 0.85f);
            pack.setSprinting(false);
        }

        // Draw & release bow
        if (!drawing) {
            if (state.bowCooldownTicks == 0 && bot.hasLineOfSight(target)) {
                ItemStack bow = bot.getMainHandItem();
                if (bow.is(Items.BOW)) {
                    bot.gameMode.useItem(bot, bot.level(), bow, InteractionHand.MAIN_HAND);
                    state.bowDrawTicks = 1;
                    state.bowTargetDrawTicks = 18 + ThreadLocalRandom.current().nextInt(6);
                }
            }
        } else {
            state.bowDrawTicks++;
            if (state.bowDrawTicks >= state.bowTargetDrawTicks) {
                if (bot.hasLineOfSight(target)) {
                    bot.releaseUsingItem();
                    state.bowDrawTicks = 0;
                    state.bowCooldownTicks = 6 + ThreadLocalRandom.current().nextInt(7);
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
            ServerPlayer target,
            double dist
    ) {
        selectPrimarySlot(bot, false);

        // Periodic strafe direction flip
        if (--state.strafeFlipTicks <= 0) {
            state.strafeDir = -state.strafeDir;
            state.strafeFlipTicks = state.style.minStrafeFlipTicks
                    + ThreadLocalRandom.current().nextInt(state.style.maxStrafeFlipTicks - state.style.minStrafeFlipTicks + 1);
        }

        // Aim at target's upper chest/head
        Vec3 aimPoint = new Vec3(target.getX(), target.getY() + target.getBbHeight() * 0.72, target.getZ());
        smoothLookAt(bot, pack, state, aimPoint, state.style.combatTurnSpeedDeg);

        // W-Tap sprint reset right after a melee hit for authentic PvP knockback
        if (state.wTapTicks > 0) {
            pack.setSprinting(false);
            pack.setForward(0.0f);
            pack.setStrafing(state.strafeDir * 0.75f);
        } else if (dist > 4.2) {
            // Aggressive sprint chase with slight organic weave
            if (!isHazardAhead(bot, state.currentYaw)) {
                pack.setForward(1.0f);
                pack.setStrafing(state.strafeDir * 0.30f);
                pack.setSprinting(true);
                tryObstacleJump(bot, pack, state, state.currentYaw);
                // Sprint-jump on flat terrain to close gaps faster like a real PvP player
                if (dist > 6.5 && bot.onGround() && state.jumpCooldownTicks == 0 && ThreadLocalRandom.current().nextInt(12) == 0) {
                    triggerJump(pack, state, 14);
                }
            } else {
                // Sidestep around lava/cliff/wall
                pack.setForward(0.15f);
                pack.setStrafing(state.strafeDir * 1.0f);
                pack.setSprinting(false);
                state.strafeFlipTicks = Math.max(state.strafeFlipTicks, 15);
            }
        } else if (dist >= 2.0) {
            // Classic Minecraft PvP circle-strafe range!
            pack.setForward(0.75f);
            pack.setStrafing(state.strafeDir * 0.95f);
            pack.setSprinting(true);
            tryObstacleJump(bot, pack, state, state.currentYaw);

            // Jump-Crit setup!
            float cd = bot.getAttackStrengthScale(0.5f);
            if (bot.onGround()
                    && state.jumpCooldownTicks == 0
                    && cd >= 0.72f
                    && dist <= 4.0
                    && ThreadLocalRandom.current().nextFloat() < state.style.critJumpChance) {
                triggerJump(pack, state, 16);
            }
        } else {
            // Too close (< 2.0 blocks): backstep slightly while strafing so hitboxes stay clean
            pack.setForward(-0.35f);
            pack.setStrafing(state.strafeDir * 1.0f);
            pack.setSprinting(false);
        }

        // Anti-stuck hop during chase
        if (state.stuckTicks >= 16 && bot.onGround() && state.jumpCooldownTicks == 0) {
            triggerJump(pack, state, 12);
            state.strafeDir = -state.strafeDir;
            state.stuckTicks = 0;
        }

        // Execute melee strike with real cooldown & falling-crit timing
        if (dist <= MELEE_REACH && bot.hasLineOfSight(target)) {
            float cd = bot.getAttackStrengthScale(0.5f);
            boolean fallingCrit = !bot.onGround() && bot.getDeltaMovement().y < -0.04;
            // If we just jumped upward for a crit, wait a few ticks until descending unless cooldown is maxed and we're close to landing
            boolean risingForCrit = !bot.onGround() && bot.getDeltaMovement().y > 0.08 && dist < 3.0;
            if (cd >= 0.92f && (fallingCrit || !risingForCrit)) {
                bot.attack(target);
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                bot.resetAttackStrengthTicker();
                bot.resetLastActionTime();
                state.wTapTicks = 2;
            }
        }
    }

    // =========================================================================
    // Natural Patrol / Wander Sub-Routine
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
                // Organic scouting head glances left/right while pausing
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

        // Pick a fresh waypoint around homePos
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
            state.pauseTicks = 40 + ThreadLocalRandom.current().nextInt(70); // 2.0 - 5.5s natural pause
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
        // Occasional short natural jog if far from waypoint
        pack.setSprinting(horizDist > 12.0 && state.tickAge % 120 < 45);
        tryObstacleJump(bot, pack, state, state.currentYaw);
    }

    private static Vec3 pickSafeWaypoint(ServerPlayer bot, Vec3 homePos) {
        ServerLevel level = bot.level();
        for (int i = 0; i < 8; i++) {
            double angle = ThreadLocalRandom.current().nextDouble(0, Math.PI * 2.0);
            double radius = 6.0 + ThreadLocalRandom.current().nextDouble(13.0);
            double wx = homePos.x + Math.cos(angle) * radius;
            double wz = homePos.z + Math.sin(angle) * radius;
            BlockPos foot = BlockPos.containing(wx, bot.getY(), wz);
            if (!isDangerousBlock(level.getBlockState(foot))
                    && !isDangerousBlock(level.getBlockState(foot.below()))) {
                return new Vec3(wx, bot.getY(), wz);
            }
        }
        return homePos;
    }

    // =========================================================================
    // Terrain & Hazard Awareness (1-block auto-jump, cliff/lava/wall avoidance)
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

    private static boolean isHazardAhead(ServerPlayer bot, float yawDeg) {
        ServerLevel level = bot.level();
        double rad = Math.toRadians(yawDeg);
        double fx = -Math.sin(rad);
        double fz = Math.cos(rad);
        double tx = bot.getX() + fx * 1.25;
        double tz = bot.getZ() + fz * 1.25;
        BlockPos aheadFeet = BlockPos.containing(tx, bot.getY() + 0.1, tz);

        // Dangerous block at feet or directly below
        if (isDangerousBlock(level.getBlockState(aheadFeet))
                || isDangerousBlock(level.getBlockState(aheadFeet.below()))) {
            return true;
        }

        // Solid 2-block wall right in front
        if (blocksMovement(level, aheadFeet) && blocksMovement(level, aheadFeet.above())) {
            return true;
        }

        // Steep cliff drop (> 3 blocks of pure air/lava below)
        boolean foundFloor = false;
        for (int dy = 1; dy <= 4; dy++) {
            BlockPos checkPos = aheadFeet.below(dy);
            BlockState below = level.getBlockState(checkPos);
            if (isDangerousBlock(below)) {
                return true;
            }
            if (blocksMovement(level, checkPos)) {
                foundFloor = true;
                break;
            }
        }
        return !foundFloor;
    }

    private static boolean blocksMovement(ServerLevel level, BlockPos pos) {
        return !level.getBlockState(pos).getCollisionShape(level, pos).isEmpty();
    }

    private static boolean isDangerousBlock(BlockState state) {
        Block b = state.getBlock();
        return b == Blocks.LAVA
                || b == Blocks.FIRE
                || b == Blocks.SOUL_FIRE
                || b == Blocks.MAGMA_BLOCK
                || b == Blocks.CACTUS
                || b == Blocks.CAMPFIRE
                || b == Blocks.SOUL_CAMPFIRE
                || b == Blocks.SWEET_BERRY_BUSH
                || b == Blocks.LAVA_CAULDRON;
    }

    private static void triggerJump(EntityPlayerActionPack pack, HumanAiState state, int cooldownTicks) {
        pack.start(EntityPlayerActionPack.ActionType.JUMP, EntityPlayerActionPack.Action.once());
        state.jumpCooldownTicks = cooldownTicks;
    }

    // =========================================================================
    // Smooth Human Rotation & Inventory Helpers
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

    private static int findHotbarItem(ServerPlayer bot, Item item) {
        for (int i = 0; i < 9; i++) {
            ItemStack st = bot.getInventory().getItem(i);
            if (!st.isEmpty() && st.is(item)) {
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

    // =========================================================================
    // Target Resolution (Always ignores other Fake Players & Creative/Spectator)
    // =========================================================================
    private static ServerPlayer resolveCombatTarget(ServerPlayer bot, HumanAiState state, HumanAiManager manager) {
        ServerLevel level = bot.level();
        if (state.targetUuid != null) {
            for (ServerPlayer p : level.players()) {
                if (p.getUUID().equals(state.targetUuid) && isValidCombatTarget(bot, p, manager)) {
                    if (bot.distanceTo(p) <= MAX_AGGRO_RANGE) {
                        state.targetName = p.getScoreboardName();
                        return p;
                    }
                }
            }
        }
        ServerPlayer nearest = findNearestRealPlayer(bot, MAX_AGGRO_RANGE, manager);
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

    private static boolean isValidCombatTarget(ServerPlayer bot, ServerPlayer candidate, HumanAiManager manager) {
        if (candidate == bot || !candidate.isAlive() || candidate.isRemoved()) {
            return false;
        }
        if (candidate.isCreative() || candidate.isSpectator()) {
            return false;
        }
        if (manager.isFakeOrManagedPlayer(candidate)) {
            return false;
        }
        return candidate.level() == bot.level();
    }
}
