package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.component.DataComponents;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.effect.MobEffect;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.projectile.throwableitemprojectile.ThrownSplashPotion;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.alchemy.PotionContents;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

import java.util.function.Predicate;

/**
 * A healer's splash potion: it flies to the friend it is meant for, however he runs, passes everybody else, and what it
 * holds reaches friends only. Clients see an ordinary splash potion.
 */
final class AllyPotion extends ThrownSplashPotion {

    private static final int MAX_TICKS = 40;

    private final LivingEntity goal;
    private final Predicate<LivingEntity> friends;
    private int left;

    AllyPotion(ServerLevel level, LivingEntity thrower, ItemStack potion, LivingEntity goal, Predicate<LivingEntity> friends, int ticks) {
        super(level, thrower, potion);
        this.goal = goal;
        this.friends = friends;
        this.left = ticks;
        steer();
    }

    private void steer() {
        Vec3 way = goal.position().add(0, goal.getBbHeight() * 0.55, 0).subtract(position()).scale(1.0 / Math.max(1, left));
        setDeltaMovement(way.scale(1.0 / 0.99).add(0, getDefaultGravity(), 0)); // what the air and the weight take away
    }

    @Override
    public void tick() {
        if (goal.isAlive() && goal.level() == level()) {
            steer();
            left--;
        }
        super.tick();
        if (tickCount > MAX_TICKS) discard();
    }

    @Override
    protected boolean canHitEntity(Entity entity) {
        return entity == goal && super.canHitEntity(entity);
    }

    @Override
    public void onHitAsPotion(ServerLevel level, ItemStack potion, HitResult hit) {
        PotionContents contents = potion.getOrDefault(DataComponents.POTION_CONTENTS, PotionContents.EMPTY);
        for (LivingEntity e : level.getEntitiesOfClass(LivingEntity.class, getBoundingBox().inflate(4.0, 2.0, 4.0))) {
            if (!e.isAlive() || !e.isAffectedByPotions() || !friends.test(e)) continue;
            double share = e == goal ? 1.0 : 1.0 - Math.sqrt(distanceToSqr(e)) / 4.0;
            if (share <= 0.0) continue;
            for (MobEffectInstance effect : contents.getAllEffects()) {
                MobEffect what = effect.getEffect().value();
                if (what.isInstantaneous()) {
                    what.applyInstantaneousEffect(level, this, getOwner(), e, effect.getAmplifier(), share);
                } else if ((int) (share * effect.getDuration()) > 20) {
                    e.addEffect(new MobEffectInstance(effect.getEffect(), (int) (share * effect.getDuration()), effect.getAmplifier(),
                            effect.isAmbient(), effect.isVisible()), getOwner());
                }
            }
        }
    }
}
