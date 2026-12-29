package dev.nguyenngocminh.mc1.humanai.mixin;

import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.projectile.Projectile;
import net.minecraft.world.entity.projectile.hurtingprojectile.SmallFireball;
import net.minecraft.world.phys.BlockHitResult;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** The blazes Ignis calls burn whom they hit, but never the ground or a house. */
@Mixin(SmallFireball.class)
public abstract class SmallFireballNpcMixin {

    @Inject(method = "onHitBlock", at = @At("HEAD"), cancellable = true)
    private void mc1$minionLightsNoFire(BlockHitResult hit, CallbackInfo ci) {
        Entity owner = ((Projectile) (Object) this).getOwner();
        if (owner != null && owner.entityTags().contains("mc1_minion")) {
            ci.cancel();
        }
    }
}
