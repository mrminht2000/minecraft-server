package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.WorkerContractManager;
import net.minecraft.core.BlockPos;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.FarmlandBlock;
import net.minecraft.world.level.block.state.BlockState;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/**
 * Prevents registered protected workers (H2 Tomas/Alder, etc.) from ever trampling farmland (0 trampled / 500+ crops).
 */
@Mixin(FarmlandBlock.class)
public abstract class FarmlandTrampleMixin {

    @Inject(method = "fallOn", at = @At("HEAD"), cancellable = true)
    private void mc1$preventWorkerTrample(
            Level level,
            BlockState state,
            BlockPos pos,
            Entity entity,
            double fallDistance,
            CallbackInfo ci
    ) {
        if (entity instanceof LivingEntity le && WorkerContractManager.isProtectedWorkerEntity(le)) {
            ci.cancel();
        }
    }
}
