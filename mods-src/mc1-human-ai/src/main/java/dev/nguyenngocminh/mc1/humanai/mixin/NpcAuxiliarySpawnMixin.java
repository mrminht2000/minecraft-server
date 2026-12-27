package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnControl;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.entity.Entity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Reject only project-tagged non-player entities; never vanilla mob spawning. */
@Mixin(ServerLevel.class)
public abstract class NpcAuxiliarySpawnMixin {
    @Inject(method = "addFreshEntity", at = @At("HEAD"), cancellable = true)
    private void mc1$gate(Entity entity, CallbackInfoReturnable<Boolean> ci) {
        NpcSpawnControl c = NpcSpawnControl.INSTANCE;
        if (c != null && c.policy.suppressed() && NpcSpawnControl.auxiliary(entity)) ci.setReturnValue(false);
    }
}
