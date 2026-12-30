package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.registries.Registries;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.util.RandomSource;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.damagesource.DamageTypes;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.phys.Vec3;

/** Fixed vanilla 26.4.1 Power V / Punch II / Flame profile, without a projectile entity.
 * Reference is full draw at nominal launch speed (3), not a simulated ballistic impact.
 * See docs/living-world-npc/air-support.md for native formulas and deliberate limits.
 */
public final class AirSupportBow {
    private AirSupportBow() {}

    public static int damage(RandomSource random) {
        // AbstractArrow: ceil(speed * modifiedBaseDamage), then nextInt(damage / 2 + 2).
        // Vanilla arrow base 2; Power V adds 1 + (5 - 1) * .5 = 3; full draw is critical.
        return 15 + random.nextInt(9);
    }

    public static DamageSource source(ServerLevel level,ServerPlayer player,Vec3 muzzle) {
        // Preserve player attribution and arrow damage tags. Shields/default knockback use
        // the actual muzzle, not the offset seat. No transient entity or inventory mutation.
        return new DamageSource(level.registryAccess().lookupOrThrow(Registries.DAMAGE_TYPE)
                .getOrThrow(DamageTypes.ARROW),player,player) {
            @Override public Vec3 getSourcePosition() { return muzzle; }
            // The fixed bow profile must not inherit a held tool’s armor-breach modifiers.
            @Override public net.minecraft.world.item.ItemStack getWeaponItem() { return null; }
        };
    }

    /** Call only after eligibility and AttackEntityCallback PASS. Native hurtServer owns
     * armor, shields, immunity/cooldown, attribution and Fabric living damage callbacks. */
    public static boolean hit(ServerLevel level,LivingEntity target,DamageSource source,
                              Vec3 direction,RandomSource random) {
        int damage=damage(random);
        int oldFire=target.getRemainingFireTicks(),oldFrozen=target.getTicksFrozen();
        boolean ignite=!target.fireImmune(),accepted=false;
        try {
            // Native flaming arrows ignite BEFORE damage (including lethal-hit loot checks).
            // Native LivingEntity ignition applies BURNING_TIME and never shortens old fire.
            if(ignite) target.igniteForSeconds(5.0f);
            accepted=target.hurtServer(level,source,damage);
        } finally {
            // Stronger than the arrow's conditional deflection rollback: every veto/error
            // must leave no new Flame side effects, including ignition's clearFreeze().
            if(ignite && !accepted) {
                target.setRemainingFireTicks(oldFire);
                target.setTicksFrozen(oldFrozen);
            }
        }
        if(accepted) {
            // AbstractArrow.doKnockback uses push, NOT LivingEntity.knockback (which would
            // halve old velocity/apply resistance twice). Vertical lift only for nonzero XZ.
            double resistance=Math.max(0,1-target.getAttributeValue(Attributes.KNOCKBACK_RESISTANCE));
            Vec3 impulse=direction.multiply(1,0,1).normalize().scale(2*.6*resistance);
            if(impulse.lengthSqr()>0) target.push(impulse.x,.1,impulse.z);
        }
        return accepted;
    }
}
