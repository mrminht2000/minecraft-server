package dev.nguyenngocminh.mc1.humanai;

import carpet.helpers.EntityPlayerActionPack;
import net.minecraft.core.BlockPos;
import net.minecraft.core.component.DataComponents;
import net.minecraft.core.particles.BlockParticleOption;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.damagesource.DamageTypes;
import net.minecraft.world.effect.MobEffect;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntitySpawnReason;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.animal.equine.Horse;
import net.minecraft.world.entity.projectile.arrow.AbstractArrow;
import net.minecraft.world.entity.projectile.arrow.Arrow;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;
import org.joml.Quaternionf;

import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ThreadLocalRandom;

/**
 * The moves of {@link SignaturePolicy} that belong to a weapon, and the newer spells. Like those of {@link SignatureMoves} they
 * never change the world. The damage given here is that of a diamond weapon before armour; a weaker weapon hits less hard.
 */
final class WeaponMoves {

    private static final int BEAST_TICKS = 25 * 20;

    private final SignatureMoves moves;
    private final HumanAiManager manager;
    final MoveFx.Props props = new MoveFx.Props();
    private final Map<UUID, MoveFx.Prop> raised = new HashMap<>();       // what hovers over somebody who gathers his strength
    private final Map<UUID, Integer> wands = new HashMap<>();            // fighter -> ticks he is still seen with wand and book
    private final Map<Entity, Integer> loose = new HashMap<>();          // arrows on their way -> ticks left
    private final Map<Entity, HumanAiState> steeds = new HashMap<>();    // called for one charge

    WeaponMoves(SignatureMoves moves, HumanAiManager manager) {
        this.moves = moves;
        this.manager = manager;
    }

    // ------------------------------------------------------------------ gathering strength

    /** One tick of the wind-up of any strong move. */
    void charge(ServerPlayer bot, HumanAiState state, ServerPlayer target, int left) {
        SignaturePolicy.Move move = state.signature;
        ServerLevel level = bot.level();
        NpcTheme look = NpcTheme.of(state.key);
        int age = bot.tickCount;
        Vec3 feet = bot.position();
        if (age % 2 == 0) {
            MoveFx.points(level, feet, MoveShapes.helix(0.9, 2.4, 1.0, age * 0.35, 2, 7), MoveFx.dust(look.color(), 1.1f));
            MoveFx.implode(level, feet.add(0, 1.1, 0), look.main(), 2.2, 6, 0.12);
        }
        if (move == null) return;
        if (move.kind.startsWith("spell")) showWand(bot, state);
        switch (move) {
            case EXCALIBUR -> {
                double grown = 1.0 - Math.min(1.0, left / (double) move.warnTicks);
                float size = (float) (1.2 + 3.6 * grown);
                Vec3 over = feet.add(0, 2.1 + size * 0.7, 0); // half the diagonal of the picture: the hilt stays above his head
                MoveFx.Prop sword = raised.get(bot.getUUID());
                Quaternionf turn = MoveFx.pointing(new Vec3(0, 1, 0)).rotateLocalY((float) (age * 0.12));
                if (sword == null) raised.put(bot.getUUID(), props.show(level, bot.getMainHandItem(), over, turn, size, 3));
                else sword.move(over, turn, size, 3);
                MoveFx.at(level, ParticleTypes.END_ROD, over, 3, 0.25 + grown * 0.5, 0.01);
                if (left <= SignaturePolicy.LINE_FIXED_TICKS) {
                    if (left == SignaturePolicy.LINE_FIXED_TICKS || state.moveAim == null) {
                        state.moveAim = flat(target.position().subtract(feet));
                        MoveFx.sound(level, feet, SoundEvents.BEACON_POWER_SELECT, 2.0f, 1.6f);
                    }
                    Vec3 side = new Vec3(-state.moveAim.z, 0, state.moveAim.x).scale(SignaturePolicy.LINE_WIDE);
                    for (int s = -1; s <= 1 && left % 2 == 1; s += 2) {
                        Vec3 edge = feet.add(side.scale(s)).add(0, 0.2, 0);
                        MoveFx.line(level, edge, edge.add(state.moveAim.scale(SignaturePolicy.LINE_LONG)), 0.8, MoveFx.dust(look.color(), 1.0f));
                    }
                } else {
                    state.moveAim = null;
                }
            }
            case SWORD_WAVE, AXE_THROW -> MoveFx.at(level, ParticleTypes.ENCHANTED_HIT, hand(bot), 3, 0.2, 0.05);
            case DEADEYE -> {
                Vec3 eye = hand(bot);
                if (left % 2 == 0) MoveFx.line(level, eye, target.getBoundingBox().getCenter(), 0.7, MoveFx.dust(left < 12 ? 0xFF2020 : 0xFFB400, 0.6f));
                if (left % Math.max(4, left / 3) == 0) MoveFx.sound(level, target.position(), SoundEvents.WARDEN_HEARTBEAT, 2.0f, left < 12 ? 1.6f : 1.0f);
                if (left == 12) {
                    MoveFx.ring(level, target.position(), 1.0, ParticleTypes.CRIT);
                    HumanAiController.sayBigMove(target, state, " lets go. SHIELD UP!");
                }
            }
            case SPEAR_DIVE, SPEAR_RAIN, CAVALRY -> MoveFx.at(level, look.spark(), hand(bot), 2, 0.15, 0.02);
            case RAPID, FAN, RUN_GUN -> {
                if (left % 8 == 0) MoveFx.sound(level, feet, left > 12 ? SoundEvents.CROSSBOW_LOADING_START : SoundEvents.CROSSBOW_LOADING_END, 1.5f, 1.2f);
            }
            case BLESS -> {
                for (ServerPlayer mate : mates(bot, state)) MoveFx.ring(level, mate.position(), 0.8, ParticleTypes.HAPPY_VILLAGER);
            }
            default -> {
            }
        }
    }

    /** Wand and open book, for the eyes only: his own things never leave his hands. */
    private void showWand(ServerPlayer bot, HumanAiState state) {
        if (wands.put(bot.getUUID(), 6) != null) return;
        ItemStack wand = new ItemStack(switch (state.key) {
            case "ignis", "malakor" -> Items.BLAZE_ROD;
            case "corvus", "thalassa", "bjorn", "zahir" -> Items.BREEZE_ROD;
            case "valkyr", "malrec", "acolyte" -> Items.END_ROD;
            case "kaelen", "morrigan" -> Items.BONE;
            default -> Items.STICK;
        });
        wand.set(DataComponents.ENCHANTMENT_GLINT_OVERRIDE, true);
        moves.showHands(bot, wand, new ItemStack(Items.ENCHANTED_BOOK));
    }

    // ------------------------------------------------------------------ what he does himself

    /** Starts what the fighter does with his own body; false when the move runs by itself, see run(). */
    boolean begin(ServerPlayer bot, HumanAiState state, SignaturePolicy.Move move, ServerPlayer target) {
        if (move == SignaturePolicy.Move.SPEAR_DIVE) {
            Vec3 to = target.position().add(moves.motion(target).scale(3)).add(0, 0.4, 0).subtract(bot.position());
            state.flightAim = to.lengthSqr() < 0.01 ? new Vec3(1, 0, 0) : to.normalize();
            SignatureMoves.fly(state, SignatureMoves.Flight.SPEAR);
            MoveFx.sound(bot.level(), bot.position(), SoundEvents.SPEAR_USE, 2.0f, 0.7f);
            MoveFx.sound(bot.level(), bot.position(), SoundEvents.TRIDENT_RIPTIDE_3, 1.2f, 1.3f);
            MoveFx.shockwave(bot.level(), bot.position(), ParticleTypes.CLOUD, 20, 0.35);
            return true;
        }
        if (!move.isHeld()) return false;
        state.held = move;
        state.heldTicks = 0;
        state.heldPhase = 0;
        if (move == SignaturePolicy.Move.CAVALRY && !HumanAiController.isOwnMount(bot) && !mount(bot, state)) state.held = null;
        return true;
    }

    /** One tick of a move he is busy with; true while it lasts. */
    boolean tickHeld(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target) {
        if (state.held == null) return false;
        if (target == null || target.level() != bot.level() || state.surrendered) {
            endHeld(bot, state);
            return false;
        }
        int age = state.heldTicks++;
        state.stuckTicks = 0;
        state.anchorStuckTicks = 0;
        boolean goesOn = switch (state.held) {
            case RAPID -> rapid(bot, pack, state, target, age);
            case FAN -> fan(bot, pack, state, target, age);
            case RUN_GUN -> runAndGun(bot, pack, state, target, age);
            case CAVALRY -> cavalry(bot, pack, state, target, age);
            default -> false;
        };
        if (!goesOn) endHeld(bot, state);
        return goesOn;
    }

    static void endHeld(ServerPlayer bot, HumanAiState state) {
        if (state.held == null) return;
        state.held = null;
        if (bot.isUsingItem()) bot.stopUsingItem();
        if (state.steed != null) {
            Entity horse = state.steed;
            state.steed = null;
            if (bot.getVehicle() == horse) bot.stopRiding();
            MoveFx.at(bot.level(), ParticleTypes.CLOUD, horse.position().add(0, 1, 0), 20, 0.5, 0.03);
            horse.discard();
        }
    }

    private static void stand(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, float turn) {
        pack.setForward(0.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(false);
        HumanAiController.crouch(bot, pack, true);
        HumanAiController.aim(bot, pack, state, target.getBoundingBox().getCenter(), turn);
    }

    private boolean rapid(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, int age) {
        stand(bot, pack, state, target, 6.0f); // slower than somebody who runs across
        if (age % 3 == 0) {
            shoot(bot, bot.getLookAngle(), 2.7, 1.3, 0.045);
            MoveFx.sound(bot.level(), bot.position(), SoundEvents.CROSSBOW_SHOOT, 1.2f, 1.3f + (age % 9) * 0.03f);
            MoveFx.at(bot.level(), ParticleTypes.SMOKE, hand(bot), 3, 0.05, 0.02);
            MoveFx.at(bot.level(), NpcTheme.of(state.key).spark(), hand(bot), 2, 0.05, 0.05);
        }
        return age < 44;
    }

    private boolean fan(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, int age) {
        stand(bot, pack, state, target, 12.0f);
        if (age % 16 == 4) {
            Vec3 way = bot.getLookAngle();
            for (int i = -4; i <= 4; i++) shoot(bot, way.yRot((float) Math.toRadians(i * 8 + (age / 16 % 2) * 4)), 2.4, 1.7, 0.0);
            MoveFx.sound(bot.level(), bot.position(), SoundEvents.CROSSBOW_SHOOT, 2.0f, 0.7f);
            MoveFx.points(bot.level(), bot.getEyePosition().add(0, -0.3, 0), MoveShapes.crescent(way.x, way.z, 1.6, 80, 0, 14), ParticleTypes.CRIT);
        } else if (age % 16 == 10) {
            MoveFx.sound(bot.level(), bot.position(), SoundEvents.CROSSBOW_LOADING_END, 1.5f, 1.1f);
        }
        return age < 54;
    }

    private boolean runAndGun(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, int age) {
        double dist = bot.distanceTo(target);
        pack.setSneaking(false);
        HumanAiController.circle(bot, pack, state, target, dist, 9.0, 15.0);
        pack.setStrafing(state.strafeDir); // at a run, not at the stroll of a circling swordsman
        if (bot.onGround() && age % 18 == 9) HumanAiController.triggerJump(pack, state, 10);
        MoveFx.at(bot.level(), ParticleTypes.CLOUD, bot.position(), 1, 0.1, 0.01);
        if (age % 13 == 6 && bot.hasLineOfSight(target)) {
            Vec3 aim = target.getBoundingBox().getCenter().add(moves.motion(target).scale(dist / 2.6)).add(0, dist * 0.02, 0);
            Vec3 way = aim.subtract(bot.getEyePosition()).normalize();
            HumanAiController.aim(bot, pack, state, aim, 180.0f);
            for (int i = -1; i <= 1; i++) shoot(bot, way.yRot((float) Math.toRadians(i * 6)), 2.6, 1.6, 0.01);
            MoveFx.sound(bot.level(), bot.position(), SoundEvents.CROSSBOW_SHOOT, 1.4f, 1.1f);
        }
        return age < 110;
    }

    private boolean mount(ServerPlayer bot, HumanAiState state) {
        ServerLevel level = bot.level();
        Horse horse = EntityTypes.HORSE.create(level, EntitySpawnReason.COMMAND);
        if (horse == null) return false;
        horse.setPos(bot.getX(), bot.getY(), bot.getZ());
        horse.setTamed(true);
        horse.setPermanentlyInvulnerable(true);
        horse.setItemSlot(EquipmentSlot.SADDLE, new ItemStack(Items.SADDLE));
        horse.setItemSlot(EquipmentSlot.BODY, new ItemStack(Items.NETHERITE_HORSE_ARMOR));
        horse.addTag(H0NavigatorPolicy.TEMP_MOUNT_TAG);
        horse.addTag("mc1_mount"); // his own: he does not jump off it as off a trap
        level.addFreshEntity(horse);
        if (!bot.startRiding(horse, true, false)) {
            horse.discard();
            return false;
        }
        state.steed = horse;
        steeds.put(horse, state);
        MoveFx.shockwave(level, bot.position(), NpcTheme.of(state.key).main(), 26, 0.3);
        MoveFx.sound(level, bot.position(), SoundEvents.HORSE_ANGRY, 2.0f, 0.8f);
        return true;
    }

    /** Shield up and away to gather speed, then straight at him with the lance down. */
    private boolean cavalry(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, int age) {
        if (!(bot.getVehicle() instanceof LivingEntity horse) || age > 150) return false;
        ServerLevel level = bot.level();
        Vec3 to = flat(target.position().subtract(bot.position()));
        double dist = Math.hypot(target.getX() - bot.getX(), target.getZ() - bot.getZ());
        if (state.heldPhase == 0) {
            HumanAiController.aim(bot, pack, state, target.getEyePosition(), 40.0f);
            if (!bot.isUsingItem() && bot.getOffhandItem().is(Items.SHIELD)) bot.gameMode.useItem(bot, level, bot.getOffhandItem(), InteractionHand.OFF_HAND);
            boolean rides = ride(bot, horse, to.scale(-1), 0.5);
            if (dist >= 15.0 || age > 45 || !rides && age > 8) {
                bot.stopUsingItem();
                moves.select(bot, SignaturePolicy.Weapon.SPEAR);
                state.heldPhase = 1;
                state.moveAim = to;
                MoveFx.sound(level, bot.position(), SoundEvents.RAID_HORN, 6.0f, 1.2f);
                HumanAiController.sayBigMove(target, state, " charges! SHIELD UP!");
            }
            return true;
        }
        state.heldPhase++;
        if (state.heldPhase < 14) { // the horse rears: the moment to raise the shield
            horse.setDeltaMovement(0, horse.getDeltaMovement().y, 0);
            state.moveAim = to;
            face(horse, to);
            MoveFx.line(level, bot.position().add(0, 0.2, 0), target.position().add(0, 0.2, 0), 1.0, MoveFx.dust(0xFF2020, 1.0f));
            return true;
        }
        double[] way = MoveShapes.turn(state.moveAim.x, state.moveAim.z, to.x, to.z, dist > 5 ? 0.05 : 0.0);
        state.moveAim = new Vec3(way[0], 0, way[1]);
        HumanAiController.aim(bot, pack, state, bot.getEyePosition().add(state.moveAim.scale(5)), 60.0f);
        boolean rides = ride(bot, horse, state.moveAim, 0.85);
        Vec3 tip = bot.position().add(state.moveAim.scale(2.2)).add(0, 0.9, 0);
        MoveFx.points(level, tip, MoveShapes.crescent(state.moveAim.x, state.moveAim.z, 1.0, 200, state.heldPhase * 0.6, 8), NpcTheme.of(state.key).main());
        MoveFx.at(level, ParticleTypes.CLOUD, horse.position(), 4, 0.4, 0.05);
        if (state.heldPhase % 4 == 0) MoveFx.sound(level, horse.position(), SoundEvents.HORSE_GALLOP, 2.0f, 1.2f);
        for (ServerPlayer p : moves.foes(bot, state)) {
            if (p.distanceTo(bot) > 2.9 || state.heldPhase >= 1000) continue;
            if (strike(bot, state, p, 14.0f, SignaturePolicy.Move.CAVALRY)) push(p, state.moveAim, 1.1, 0.45);
            MoveFx.sound(level, p.position(), SoundEvents.SPEAR_HIT, 2.0f, 0.7f);
            MoveFx.burst(level, p.position().add(0, 1, 0), ParticleTypes.CRIT, 30, 0.6);
            state.heldPhase = 1000;
        }
        boolean over = !rides || state.heldPhase > 1008 || state.heldPhase < 1000 && state.heldPhase > 60;
        if (over) state.windedTicks = state.heldPhase >= 1000 ? 10 : 30;
        return !over;
    }

    private static void face(LivingEntity horse, Vec3 way) {
        float yaw = (float) (Math.toDegrees(Math.atan2(way.z, way.x)) - 90.0);
        horse.setYRot(yaw);
        horse.setYHeadRot(yaw);
    }

    /** False when a wall or a drop is in the way. */
    private static boolean ride(ServerPlayer bot, LivingEntity horse, Vec3 way, double speed) {
        float yaw = (float) (Math.toDegrees(Math.atan2(way.z, way.x)) - 90.0);
        face(horse, way);
        if (horse.onGround() && NpcNavigator.isUnsafeGroundAhead(bot, yaw, 4)) {
            horse.setDeltaMovement(0, horse.getDeltaMovement().y, 0);
            return false;
        }
        double up = horse.onGround() && horse.horizontalCollision ? 0.55 : horse.getDeltaMovement().y;
        horse.setDeltaMovement(way.x * speed, up, way.z * speed);
        return true;
    }

    /** The dive behind his own spear; true while it goes on. */
    boolean tickSpearDive(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state) {
        ServerLevel level = bot.level();
        Vec3 way = state.flightAim;
        bot.setDeltaMovement(way.x * 1.35, Math.max(-0.6, way.y * 1.35 + (state.flightTicks < 3 ? 0.12 : 0.0)), way.z * 1.35);
        HumanAiController.aim(bot, pack, state, bot.getEyePosition().add(way.scale(6)), 180.0f);
        Vec3 tip = bot.position().add(0, 1, 0).add(way.scale(1.5));
        MoveFx.points(level, tip, MoveShapes.crescent(way.x, way.z, 1.1, 300, state.flightTicks * 0.8, 12), NpcTheme.of(state.key).main());
        MoveFx.line(level, bot.position().add(0, 1, 0), bot.position().add(0, 1, 0).subtract(way.scale(1.4)), 0.3, MoveFx.dust(NpcTheme.of(state.key).color(), 1.4f));
        boolean hit = false;
        for (ServerPlayer p : moves.foes(bot, state)) {
            if (p.getBoundingBox().getCenter().distanceTo(tip) > 1.7 && p.distanceTo(bot) > 1.6) continue;
            hit = true;
            if (strike(bot, state, p, 12.0f, SignaturePolicy.Move.SPEAR_DIVE)) push(p, way, 0.8, 0.35);
            MoveFx.burst(level, p.position().add(0, 1, 0), ParticleTypes.CRIT, 24, 0.5);
            MoveFx.sound(level, p.position(), SoundEvents.SPEAR_HIT, 2.0f, 0.8f);
        }
        if (!hit && state.flightTicks < 11 && !(state.flightTicks > 2 && bot.horizontalCollision)) return true;
        bot.setDeltaMovement(way.x * 0.15, Math.min(0.0, bot.getDeltaMovement().y), way.z * 0.15);
        state.windedTicks = hit ? 10 : 26;
        return false;
    }

    // ------------------------------------------------------------------ what runs by itself

    /** Chooses the places of a move that begins now. */
    void place(SignatureMoves.Effect e, ServerPlayer target) {
        e.target = target;
        if (e.move == SignaturePolicy.Move.EXCALIBUR && e.state.moveAim != null) e.way = e.state.moveAim;
        if (e.move == SignaturePolicy.Move.THUNDER) e.spots.clear();
        if (e.move == SignaturePolicy.Move.TIDE_WAVE || e.move == SignaturePolicy.Move.EXCALIBUR) e.spots.set(0, e.bot.position());
    }

    /** True when the move is over. */
    boolean run(SignatureMoves.Effect e, int age) {
        ServerLevel level = e.level;
        NpcTheme look = NpcTheme.of(e.state.key);
        return switch (e.move) {
            case EXCALIBUR -> excalibur(e, age, level, look);
            case SWORD_WAVE -> swordWave(e, age, level, look);
            case AXE_THROW -> axe(e, age, level, look);
            case THUNDER -> thunder(e, age, level, look);
            case SPEAR_RAIN -> spearRain(e, age, level, look);
            case ARROW_RAIN -> arrowRain(e, age, level, look);
            case DEADEYE -> deadeye(e, level, look);
            case TIDE_WAVE -> tideWave(e, age, level);
            case METEOR -> meteor(e, age, level);
            case BEASTS -> beasts(e, age, level, look);
            case HEX -> hex(e, age, level, look);
            case BLESS -> bless(e, level);
            default -> true;
        };
    }

    private boolean excalibur(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        Vec3 from = e.spots.get(0);
        if (age == 0) {
            e.bot.swing(InteractionHand.MAIN_HAND, net.minecraft.world.item.component.SwingAnimation.DEFAULT, true);
            MoveFx.flash(level, from.add(0, 1.5, 0), look.color());
            MoveFx.sound(level, from, SoundEvents.TRIDENT_THUNDER, 3.0f, 1.3f);
            MoveFx.sound(level, from, SoundEvents.PLAYER_ATTACK_SWEEP, 3.0f, 0.5f);
            e.prop = props.show(level, e.bot.getItemInHand(InteractionHand.MAIN_HAND), from.add(0, 4, 0), MoveFx.pointing(new Vec3(0, 1, 0)), 4.8f, 6);
        }
        if (age <= 4) { // the great blade comes down along the line
            double fallen = Math.PI / 2 * age / 4.0;
            Vec3 blade = e.way.scale(Math.sin(fallen)).add(0, Math.cos(fallen), 0);
            e.prop.move(from.add(0, 1, 0).add(blade.scale(3.2)), MoveFx.pointing(blade), 4.8f, 6);
        }
        double front = (age - 2) * 2.2;
        if (front < 0) return false;
        for (double far = Math.max(0.5, front - 2.2); far <= Math.min(front, SignaturePolicy.LINE_LONG); far += 0.55) {
            Vec3 at = SignatureMoves.ground(level, from.add(e.way.scale(far)));
            for (double up = 0.2; up < 3.6; up += 0.8) MoveFx.at(level, up < 1.5 ? look.main() : ParticleTypes.END_ROD, at.add(0, up, 0), 2, 0.35, 0.03);
            MoveFx.at(level, MoveFx.dust(look.color(), 2.4f), at.add(0, 0.6, 0), 4, 0.7, 0);
            MoveFx.at(level, new BlockParticleOption(ParticleTypes.BLOCK, level.getBlockState(BlockPos.containing(at).below())), at.add(0, 0.2, 0), 6, 0.6, 0.1);
        }
        for (ServerPlayer p : moves.foes(e)) {
            double beside = MoveShapes.besideLine(p.getX() - from.x, p.getZ() - from.z, e.way.x, e.way.z, SignaturePolicy.LINE_LONG);
            double along = (p.getX() - from.x) * e.way.x + (p.getZ() - from.z) * e.way.z;
            if (beside > SignaturePolicy.LINE_WIDE || along > front + 0.5 || Math.abs(p.getY() - from.y) > 4 || !e.struck.add(p.getUUID())) continue;
            if (strike(e.bot, e.state, p, 15.0f, e.move)) push(p, e.way, 0.7, 0.4);
        }
        if (age % 2 == 0) MoveFx.sound(level, from.add(e.way.scale(Math.min(front, 14))), SoundEvents.GENERIC_EXPLODE, 1.2f, 1.5f);
        return front > SignaturePolicy.LINE_LONG;
    }

    /** Two blades of air, one after the other; the second is aimed anew. */
    private boolean swordWave(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        if (age % 12 == 0) {
            if (age >= 24 || !e.target.isAlive()) return true;
            e.bot.swing(InteractionHand.MAIN_HAND, net.minecraft.world.item.component.SwingAnimation.DEFAULT, true);
            MoveFx.sound(level, e.bot.position(), SoundEvents.PLAYER_ATTACK_SWEEP, 2.0f, 0.7f);
            MoveFx.sound(level, e.bot.position(), SoundEvents.TRIDENT_THROW, 1.5f, 1.4f);
            Vec3 eye = e.bot.position().add(0, 1.1, 0);
            e.paths.add(new Vec3[]{eye, e.target.position().add(0, 0.9, 0).subtract(eye).normalize()});
            e.struck.clear();
        }
        for (Iterator<Vec3[]> it = e.paths.iterator(); it.hasNext(); ) {
            Vec3[] path = it.next();
            path[0] = path[0].add(path[1].scale(1.05));
            BlockPos cell = BlockPos.containing(path[0]);
            if (!level.getBlockState(cell).getCollisionShape(level, cell).isEmpty()) {
                MoveFx.burst(level, path[0].subtract(path[1]), ParticleTypes.CRIT, 16, 0.3);
                it.remove();
                continue;
            }
            double tilt = path == e.paths.get(0) ? 0.5 : -0.5;
            MoveFx.points(level, path[0], MoveShapes.crescent(path[1].x, path[1].z, 1.7, 130, tilt, 15), MoveFx.dust(look.color(), 1.6f));
            MoveFx.points(level, path[0], MoveShapes.crescent(path[1].x, path[1].z, 1.4, 90, tilt, 6), look.main());
            MoveFx.at(level, ParticleTypes.SWEEP_ATTACK, path[0], 1, 0.1, 0);
            for (ServerPlayer p : moves.foes(e)) {
                if (p.getBoundingBox().getCenter().distanceTo(path[0]) <= 1.8 && e.struck.add(p.getUUID())) strike(e.bot, e.state, p, 8.0f, e.move);
            }
        }
        return false;
    }

    /** Out, and back to his hand. A shield stops the edge, not the weight: it is out of use for a while. */
    private boolean axe(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        if (age == 0) {
            Vec3 eye = e.bot.getEyePosition().add(0, -0.2, 0);
            e.spots.set(0, eye);
            e.way = e.target.getBoundingBox().getCenter().add(moves.motion(e.target).scale(eye.distanceTo(e.target.position()) / 1.15 * 0.7)).subtract(eye).normalize();
            moves.select(e.bot, SignaturePolicy.Weapon.AXE);
            e.prop = props.show(level, e.bot.getMainHandItem(), eye, MoveFx.tumbling(e.way, 0), 1.6f, 3);
            e.bot.swing(InteractionHand.MAIN_HAND, net.minecraft.world.item.component.SwingAnimation.DEFAULT, true);
            MoveFx.sound(level, eye, SoundEvents.TRIDENT_THROW, 2.0f, 0.6f);
        }
        boolean back = age > 14;
        Vec3 at = e.spots.get(0), home = e.bot.getEyePosition().add(0, -0.2, 0);
        if (back) e.way = home.subtract(at).normalize();
        Vec3 next = at.add(e.way.scale(1.15));
        BlockPos cell = BlockPos.containing(next);
        if (!back && !level.getBlockState(cell).getCollisionShape(level, cell).isEmpty()) {
            MoveFx.sound(level, at, SoundEvents.ANVIL_LAND, 0.6f, 1.6f);
            MoveFx.burst(level, at, ParticleTypes.CRIT, 14, 0.4);
            return true;
        }
        e.spots.set(0, next);
        e.prop.move(next, MoveFx.tumbling(e.way, age * 1.1), 1.6f, 3);
        MoveFx.at(level, look.main(), next, 2, 0.15, 0.01);
        MoveFx.at(level, ParticleTypes.CRIT, next, 3, 0.2, 0.05);
        if (age % 3 == 0) MoveFx.sound(level, next, SoundEvents.PLAYER_ATTACK_WEAK, 1.5f, 0.6f);
        for (ServerPlayer p : moves.foes(e)) {
            if (p.getBoundingBox().getCenter().distanceTo(next) > 1.5 || !e.struck.add(p.getUUID())) continue;
            ItemStack shield = p.getItemBlockingWith();
            if (shield != null) {
                var blocks = shield.get(DataComponents.BLOCKS_ATTACKS);
                if (blocks != null) blocks.disable(level, p, 5.0f, shield);
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} SHIELD_SPLIT target={}", e.state.botName, p.getScoreboardName());
                push(p, e.way, 0.5, 0.2);
            } else if (strike(e.bot, e.state, p, 12.0f, e.move)) {
                push(p, e.way, 0.6, 0.3);
            }
        }
        return back && next.distanceTo(home) < 1.6 || age > 40;
    }

    /** Follows whoever it was called on: each bolt where he stood a moment ago. */
    private boolean thunder(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        if (age % 12 == 0 && age < 48 && e.target.isAlive() && e.target.level() == level) {
            e.spots.add(SignatureMoves.ground(level, e.target.position()));
            MoveFx.sound(level, e.target.position(), SoundEvents.AMETHYST_BLOCK_CHIME, 2.0f, 0.6f);
        }
        for (int i = 0; i < e.spots.size(); i++) {
            int old = age - i * 12;
            Vec3 s = e.spots.get(i);
            if (old < 14 && old % 2 == 0) {
                MoveFx.ring(level, s, 2.0 * old / 14.0 + 0.2, ParticleTypes.ELECTRIC_SPARK);
                MoveFx.at(level, look.spark(), s.add(0, 5, 0), 4, 0.6, 0.02);
            }
            if (old != 14) continue;
            moves.lightning(level, s);
            MoveFx.shockwave(level, s, ParticleTypes.ELECTRIC_SPARK, 24, 0.6);
            for (ServerPlayer p : moves.foes(e)) {
                if (p.position().distanceTo(s) <= SignaturePolicy.radius(e.move)) moves.hurt(e.bot, p, DamageTypes.LIGHTNING_BOLT, 5.0f, e.move);
            }
        }
        return age > 52;
    }

    private boolean spearRain(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        Vec3 s = e.spots.get(0);
        double r = SignaturePolicy.radius(e.move);
        if (age == 0) {
            moves.select(e.bot, SignaturePolicy.Weapon.SPEAR);
            e.prop = props.show(level, e.bot.getMainHandItem(), e.bot.getEyePosition(), MoveFx.pointing(new Vec3(0, 1, 0)), 1.8f, 3);
            MoveFx.sound(level, e.bot.position(), SoundEvents.TRIDENT_THROW, 2.0f, 0.7f);
            e.bot.swing(InteractionHand.MAIN_HAND, net.minecraft.world.item.component.SwingAnimation.DEFAULT, true);
        }
        if (age < 14) {
            e.prop.move(e.prop.at().add((s.x - e.bot.getX()) / 14, 1.3, (s.z - e.bot.getZ()) / 14), MoveFx.pointing(new Vec3(0, 1, 0)), 1.8f, 3);
            MoveFx.at(level, look.main(), e.prop.at(), 3, 0.1, 0.02);
        }
        if (age % 2 == 0 && age < 22 + SignaturePolicy.SPEARS * 2) MoveFx.ring(level, s, r, MoveFx.dust(look.color(), 1.2f));
        int n = age - 16;
        if (n >= 0 && n % 2 == 0 && n / 2 < SignaturePolicy.SPEARS) {
            double a = ThreadLocalRandom.current().nextDouble(2 * Math.PI), far = Math.sqrt(ThreadLocalRandom.current().nextDouble()) * r;
            Vec3 down = SignatureMoves.ground(level, s.add(Math.cos(a) * far, 0, Math.sin(a) * far));
            if (n % 8 == 0 && e.target.isAlive() && e.target.position().distanceTo(s) < r) down = SignatureMoves.ground(level, e.target.position());
            e.paths.add(new Vec3[]{down.add(0, 11, 0), down});
            e.falling.add(props.show(level, e.bot.getMainHandItem(), down.add(0, 11, 0), MoveFx.pointing(new Vec3(0, -1, 0)), 1.8f, 3));
        }
        for (int i = 0; i < e.falling.size(); i++) {
            Vec3[] path = e.paths.get(i);
            if (path[0] == null) continue;
            path[0] = path[0].add(0, -1.6, 0);
            boolean lands = path[0].y <= path[1].y + 0.9;
            e.falling.get(i).move(lands ? path[1].add(0, 0.8, 0) : path[0], MoveFx.pointing(new Vec3(0.12, -1, 0.05)), 1.8f, lands ? 24 : 3);
            if (!lands) continue;
            path[0] = null;
            MoveFx.at(level, ParticleTypes.CRIT, path[1].add(0, 0.2, 0), 10, 0.3, 0.2);
            MoveFx.at(level, ParticleTypes.CLOUD, path[1].add(0, 0.1, 0), 4, 0.3, 0.03);
            MoveFx.sound(level, path[1], SoundEvents.TRIDENT_HIT_GROUND, 1.0f, 0.8f);
            for (ServerPlayer p : moves.foes(e)) {
                if (Math.hypot(p.getX() - path[1].x, p.getZ() - path[1].z) <= 1.3 && Math.abs(p.getY() - path[1].y) < 2.5) strike(e.bot, e.state, p, 6.5f, e.move);
            }
        }
        return n > SignaturePolicy.SPEARS * 2 + 10;
    }

    /** Wide and long: nobody walks out of it at leisure, but it is thin, and a shield keeps it off. */
    private boolean arrowRain(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        Vec3 s = e.spots.get(0);
        double r = SignaturePolicy.radius(e.move);
        if (age < 9 && age % 3 == 0) {
            Vec3 up = s.subtract(e.bot.position()).multiply(1, 0, 1).scale(0.04).add(0, 1, 0).normalize();
            Entity a = shoot(e.bot, up, 3.0, 0.0, 0.03);
            loose.put(a, 12);
            MoveFx.sound(level, e.bot.position(), SoundEvents.ARROW_SHOOT, 2.0f, 0.7f);
            MoveFx.line(level, e.bot.getEyePosition(), e.bot.getEyePosition().add(up.scale(12)), 0.6, look.main());
        }
        if (age % 4 == 0 && age < 90) MoveFx.ring(level, s, r, MoveFx.dust(look.color(), 1.3f));
        if (age < 24) return false;
        double high = Math.min(11, 2 + SignatureMoves.headroom(level, BlockPos.containing(s)));
        if (age < 90) {
            for (int i = 0; i < 2; i++) {
                double a = ThreadLocalRandom.current().nextDouble(2 * Math.PI), far = Math.sqrt(ThreadLocalRandom.current().nextDouble()) * r;
                moves.drop(e, s.add(Math.cos(a) * far, high, Math.sin(a) * far), 1.7, 1.6);
            }
            if (age % 6 == 0) MoveFx.sound(level, s, SoundEvents.ARROW_HIT, 1.5f, 0.8f);
        }
        return age > 112;
    }

    /** It finds him wherever he goes. Only a shield turned to the archer, or a wall, stops it. */
    private boolean deadeye(SignatureMoves.Effect e, ServerLevel level, NpcTheme look) {
        ServerPlayer p = e.target;
        Vec3 from = hand(e.bot), to = p.getBoundingBox().getCenter();
        e.bot.swing(InteractionHand.MAIN_HAND, net.minecraft.world.item.component.SwingAnimation.DEFAULT, true);
        MoveFx.sound(level, from, SoundEvents.ARROW_SHOOT, 3.0f, 0.5f);
        MoveFx.sound(level, from, SoundEvents.WARDEN_SONIC_BOOM, 1.0f, 1.8f);
        MoveFx.line(level, from, to, 0.35, look.main());
        MoveFx.line(level, from, to, 0.5, MoveFx.dust(look.color(), 1.8f));
        if (!p.isAlive() || p.level() != level || !e.bot.hasLineOfSight(p) || !moves.foes(e).contains(p)) return true;
        boolean blocked = p.getItemBlockingWith() != null;
        if (moves.hurt(e.bot, p, DamageTypes.PLAYER_ATTACK, moves.scaled(e.state, 15.0f), e.move)) {
            MobEffectInstance bane = switch (e.state.key) {
                case "kiana" -> new MobEffectInstance(MobEffects.POISON, 100, 0);
                case "valkyr" -> new MobEffectInstance(MobEffects.LEVITATION, 30, 0);
                case "duskshot" -> new MobEffectInstance(MobEffects.WEAKNESS, 120, 0);
                default -> new MobEffectInstance(MobEffects.SLOWNESS, 100, 1);
            };
            p.addEffect(bane, e.bot);
            MoveFx.burst(level, to, look.spark(), 26, 0.4);
        } else if (blocked) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} DEADEYE_BLOCKED target={}", e.state.botName, p.getScoreboardName());
            MoveFx.burst(level, to, ParticleTypes.CRIT, 20, 0.5);
        }
        return true;
    }

    /** A wall of water rolls over the ground and takes along who is in its way. The water is only shown. */
    private boolean tideWave(SignatureMoves.Effect e, int age, ServerLevel level) {
        Vec3 from = e.spots.get(0), front = from.add(e.way.scale(1.5 + age * 0.55)), side = new Vec3(-e.way.z, 0, e.way.x);
        if (age == 0) MoveFx.sound(level, from, SoundEvents.CONDUIT_ACTIVATE, 2.0f, 0.6f);
        if (age % 5 == 0) MoveFx.sound(level, front, SoundEvents.BUCKET_EMPTY, 2.0f, 0.6f);
        BlockState water = Blocks.WATER.defaultBlockState();
        for (double w = -SignaturePolicy.WAVE_WIDE; w <= SignaturePolicy.WAVE_WIDE; w += 0.8) {
            Vec3 at = SignatureMoves.ground(level, front.add(side.scale(w)));
            if (Math.abs(at.y - from.y) > 4) continue;
            moves.ghost(level, BlockPos.containing(at), water, 5);
            moves.ghost(level, BlockPos.containing(at.add(0, 1, 0)), water, 3);
            MoveFx.at(level, ParticleTypes.SPLASH, at.add(0, 2.1, 0), 4, 0.4, 0.2);
            MoveFx.at(level, ParticleTypes.CLOUD, at.add(e.way.scale(0.5)).add(0, 0.4, 0), 1, 0.3, 0.03);
        }
        for (ServerPlayer p : moves.foes(e)) {
            double along = (p.getX() - front.x) * e.way.x + (p.getZ() - front.z) * e.way.z;
            double aside = Math.abs((p.getX() - front.x) * side.x + (p.getZ() - front.z) * side.z);
            if (aside > SignaturePolicy.WAVE_WIDE + 0.3 || along < -1.2 || along > 0.9 || Math.abs(p.getY() - front.y) > 2.6) continue;
            if (e.struck.add(p.getUUID()) && moves.hurt(e.bot, p, DamageTypes.INDIRECT_MAGIC, 3.5f, e.move)) {
                p.addEffect(new MobEffectInstance(MobEffects.SLOWNESS, 50, 1), e.bot);
            }
            p.setDeltaMovement(e.way.x * 0.5, Math.max(0.1, p.getDeltaMovement().y), e.way.z * 0.5);
            p.syncVelocity = true;
        }
        return age > SignaturePolicy.WAVE_TICKS;
    }

    private boolean meteor(SignatureMoves.Effect e, int age, ServerLevel level) {
        double r = SignaturePolicy.radius(e.move);
        boolean over = true;
        for (int i = 0; i < e.spots.size(); i++) {
            int old = age - i * 7, fall = 26;
            if (old > fall) continue;
            over = false;
            if (old < 0) continue;
            Vec3 s = e.spots.get(i), at = s.add(-6.0 * (fall - old) / fall, 16.0 * (fall - old) / fall, 3.0 * (fall - old) / fall);
            if (old == 0) {
                e.falling.add(props.show(level, new ItemStack(Items.MAGMA_BLOCK), at, new Quaternionf(), 3.6f, 3));
                MoveFx.sound(level, s, SoundEvents.FIRECHARGE_USE, 2.5f, 0.5f);
            } else {
                e.falling.get(i).move(at, new Quaternionf().rotateXYZ(age * 0.2f, age * 0.3f, 0), 3.6f, 3);
            }
            MoveFx.at(level, ParticleTypes.FLAME, at, 8, 0.5, 0.05);
            MoveFx.at(level, ParticleTypes.LARGE_SMOKE, at.add(-0.6, 1.4, 0.3), 3, 0.4, 0.02);
            if (old % 2 == 0) MoveFx.ring(level, s, r, ParticleTypes.FLAME);
            if (old != fall) continue;
            MoveFx.at(level, ParticleTypes.EXPLOSION_EMITTER, s.add(0, 0.6, 0), 1, 0, 0);
            MoveFx.shockwave(level, s, ParticleTypes.FLAME, 32, 0.35);
            MoveFx.at(level, ParticleTypes.LAVA, s.add(0, 0.3, 0), 16, 0.8, 0);
            MoveFx.sound(level, s, SoundEvents.GENERIC_EXPLODE, 3.0f, 0.7f);
            for (ServerPlayer p : moves.foes(e)) {
                double share = MoveShapes.falloff(p.position().distanceTo(s), 1.2, r + 0.6);
                if (share > 0 && moves.hurt(e.bot, p, DamageTypes.EXPLOSION, (float) (8.0 * share), e.move)) {
                    p.igniteForSeconds(3.0f);
                    push(p, flat(p.position().subtract(s)), 0.5, 0.45);
                }
            }
        }
        return over;
    }

    /** They serve him as long as he fights, half a minute at most, and leave nothing behind. */
    private boolean beasts(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        if (age == 0) {
            EntityType<? extends Mob> kind = switch (e.state.key) {
                case "malrec" -> EntityTypes.ENDERMITE;
                case "sylas" -> EntityTypes.CAVE_SPIDER;
                case "morrigan" -> EntityTypes.VEX;
                default -> EntityTypes.WOLF;
            };
            for (int i = 0; i < 3; i++) {
                double a = 2 * Math.PI * i / 3;
                Vec3 at = SignatureMoves.ground(level, e.bot.position().add(Math.cos(a) * 2.5, 0, Math.sin(a) * 2.5));
                Mob beast = kind.create(level, EntitySpawnReason.MOB_SUMMONED);
                if (beast == null) continue;
                beast.setPos(at.x, at.y + 0.2, at.z);
                beast.addTag("mc1_minion");
                beast.addTag(SignatureMoves.BEAST);
                beast.addTag("mc1_from_spawner"); // nobody earns anything from it
                e.things.add(beast);
                beast.setTarget(e.target);
                moves.add(level, beast);
                MoveFx.points(level, at, MoveShapes.helix(0.7, 1.6, 1.5, 0, 2, 12), look.main());
                MoveFx.shockwave(level, at, look.spark(), 14, 0.25);
            }
            MoveFx.sound(level, e.bot.position(), SoundEvents.EVOKER_PREPARE_SUMMON, 2.0f, 0.8f);
        }
        if (age % 20 == 0) {
            for (Entity b : e.things) if (b instanceof Mob m && m.isAlive() && e.target.isAlive()) m.setTarget(e.target);
        }
        return age > BEAST_TICKS || age > 5 && e.things.stream().noneMatch(Entity::isAlive);
    }

    private boolean hex(SignatureMoves.Effect e, int age, ServerLevel level, NpcTheme look) {
        int fall = 18;
        if (age == 0) {
            for (int i = 0; i < e.spots.size(); i++) e.falling.add(props.show(level, new ItemStack(Items.SPLASH_POTION), e.bot.getEyePosition(), new Quaternionf(), 0.8f, 3));
            MoveFx.sound(level, e.bot.position(), SoundEvents.SPLASH_POTION_THROW, 2.0f, 0.6f);
            e.way = e.bot.getEyePosition();
        }
        if (age <= fall) {
            double part = age / (double) fall;
            for (int i = 0; i < e.spots.size(); i++) {
                Vec3 at = e.way.lerp(e.spots.get(i), part).add(0, Math.sin(Math.PI * part) * 3.5, 0);
                e.falling.get(i).move(at, new Quaternionf().rotateZ(age * 0.6f), 0.8f, 2);
                MoveFx.at(level, MoveFx.dust(look.color(), 0.9f), at, 2, 0.05, 0);
                if (age % 2 == 0) MoveFx.ring(level, e.spots.get(i), SignaturePolicy.radius(e.move), MoveFx.dust(look.color(), 1.1f));
            }
        }
        if (age != fall) return age > fall;
        List<net.minecraft.core.Holder<MobEffect>> banes = List.of(MobEffects.WEAKNESS, MobEffects.SLOWNESS, MobEffects.POISON, MobEffects.BLINDNESS);
        for (Vec3 s : e.spots) {
            MoveFx.burst(level, s.add(0, 0.4, 0), ParticleTypes.WITCH, 24, 0.3);
            MoveFx.at(level, MoveFx.dust(look.color(), 2.6f), s.add(0, 0.5, 0), 26, 1.0, 0);
            MoveFx.sound(level, s, SoundEvents.SPLASH_POTION_BREAK, 1.5f, 0.8f);
        }
        for (ServerPlayer p : moves.foes(e)) {
            if (SignatureMoves.isIn(e, p, SignaturePolicy.radius(e.move)) && moves.hurt(e.bot, p, DamageTypes.INDIRECT_MAGIC, 2.5f, e.move)) {
                p.addEffect(new MobEffectInstance(banes.get(ThreadLocalRandom.current().nextInt(banes.size())), 100, 0), e.bot);
            }
        }
        return true;
    }

    private boolean bless(SignatureMoves.Effect e, ServerLevel level) {
        List<ServerPlayer> all = new java.util.ArrayList<>(mates(e.bot, e.state));
        float heals = all.isEmpty() ? 5.0f : 9.0f;
        all.add(e.bot);
        for (ServerPlayer mate : all) {
            mate.heal(mate == e.bot ? 5.0f : heals);
            mate.addEffect(new MobEffectInstance(MobEffects.RESISTANCE, 120, 0));
            if (mate != e.bot) mate.addEffect(new MobEffectInstance(MobEffects.STRENGTH, 120, 0));
            MoveFx.points(level, mate.position(), MoveShapes.helix(0.8, 2.6, 1.5, 0, 3, 14), ParticleTypes.END_ROD);
            MoveFx.at(level, ParticleTypes.HEART, mate.position().add(0, 2.2, 0), 5, 0.4, 0);
            if (mate != e.bot) MoveFx.line(level, e.bot.getEyePosition(), mate.position().add(0, 1, 0), 0.4, ParticleTypes.HAPPY_VILLAGER);
        }
        MoveFx.shockwave(level, e.bot.position(), ParticleTypes.END_ROD, 24, 0.3);
        MoveFx.sound(level, e.bot.position(), SoundEvents.BEACON_POWER_SELECT, 2.0f, 1.2f);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} BLESSED {}", e.state.botName, all.size() - 1);
        return true;
    }

    // ------------------------------------------------------------------ help

    void stop() {
        loose.keySet().forEach(Entity::discard);
        loose.clear();
        steeds.keySet().forEach(Entity::discard);
        steeds.clear();
    }

    void tick() {
        props.tick();
        raised.values().removeIf(p -> p.fadedOut());
        wands.entrySet().removeIf(w -> {
            w.setValue(w.getValue() - 1);
            if (w.getValue() > 0) return false;
            for (HumanAiState st : manager.listStates()) {
                ServerPlayer bot = moves.online(st);
                if (bot != null && bot.getUUID().equals(w.getKey())) moves.showHands(bot, bot.getMainHandItem(), bot.getOffhandItem());
            }
            return true;
        });
        steeds.entrySet().removeIf(h -> { // whatever became of its rider
            HumanAiState st = h.getValue();
            if (st.steed == h.getKey() && st.held != null && manager.getState(st.botName) == st && !h.getKey().isRemoved()) return false;
            h.getKey().ejectPassengers();
            h.getKey().discard();
            return true;
        });
        loose.entrySet().removeIf(a -> {
            a.setValue(a.getValue() - 1);
            if (a.getValue() > 0 && !a.getKey().isRemoved()) return false;
            a.getKey().discard();
            return true;
        });
    }

    private List<ServerPlayer> mates(ServerPlayer bot, HumanAiState state) {
        return manager.squadMates(bot, state, 18.0);
    }

    /** An arrow that only meets who is in the fight, and is gone after three seconds. */
    private Entity shoot(ServerPlayer bot, Vec3 way, double speed, double damage, double spread) {
        ThreadLocalRandom r = ThreadLocalRandom.current();
        Vec3 from = bot.getEyePosition().add(0, -0.15, 0).add(way.scale(0.6));
        Arrow arrow = moves.arrow(bot, from, damage);
        arrow.setDeltaMovement(way.add(r.nextGaussian() * spread, r.nextGaussian() * spread, r.nextGaussian() * spread).normalize().scale(speed));
        moves.add(bot.level(), arrow);
        loose.put(arrow, 60);
        return arrow;
    }

    private boolean strike(ServerPlayer bot, HumanAiState state, ServerPlayer p, float amount, SignaturePolicy.Move move) {
        return moves.hurt(bot, p, DamageTypes.PLAYER_ATTACK, moves.scaled(state, amount), move);
    }

    static void push(ServerPlayer p, Vec3 way, double hard, double up) {
        double hold = 1.0 - Math.min(1.0, p.getAttributeValue(net.minecraft.world.entity.ai.attributes.Attributes.KNOCKBACK_RESISTANCE));
        p.push(way.x * hard * hold, up * hold, way.z * hard * hold);
        p.syncVelocity = true;
    }

    private static Vec3 flat(Vec3 v) {
        Vec3 f = v.multiply(1, 0, 1);
        return f.lengthSqr() < 1.0e-4 ? new Vec3(1, 0, 0) : f.normalize();
    }

    private static Vec3 hand(ServerPlayer bot) {
        Vec3 look = bot.getLookAngle();
        return bot.position().add(0, 1.25, 0).add(look.x * 0.6 - look.z * 0.35, 0, look.z * 0.6 + look.x * 0.35);
    }
}
