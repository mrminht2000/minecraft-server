package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.HumanAiMod;
import dev.nguyenngocminh.mc1.humanai.WorkerContractManager;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Mob;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.ModifyVariable;

/**
 * Defense-in-depth mob target guard (H0.1 T2 / H0.4): prevents hostile mobs (including Creepers)
 * from ever locking onto a protected immortal worker fake player and blowing up player storage.
 */
@Mixin(Mob.class)
public abstract class MobSetTargetMixin {

    @ModifyVariable(method = "setTarget", at = @At("HEAD"), argsOnly = true)
    private LivingEntity mc1$blockProtectedWorkerTarget(LivingEntity target) {
        if (target != null && WorkerContractManager.isProtectedWorkerEntity(target)) {
            return null;
        }
        return HumanAiMod.MANAGER.minionTarget((Mob) (Object) this, target);
    }
}
