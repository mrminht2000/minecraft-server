package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.PlayerMobCaps;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.MobCategory;
import net.minecraft.world.level.NaturalSpawner;
import net.minecraft.world.level.chunk.ChunkAccess;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** With several real players the per-player caps replace the shared one for hostile mobs. */
@Mixin(NaturalSpawner.SpawnState.class)
public abstract class SpawnStateMobCapMixin {

    @Inject(method = "canSpawnForCategoryGlobal", at = @At("HEAD"), cancellable = true)
    private void mc1$noSharedCap(MobCategory category, CallbackInfoReturnable<Boolean> cir) {
        if (PlayerMobCaps.handles(category)) {
            cir.setReturnValue(true);
        }
    }

    @Inject(method = "afterSpawn", at = @At("HEAD"))
    private void mc1$countNewMob(Mob mob, ChunkAccess chunk, CallbackInfo ci) {
        PlayerMobCaps.add(mob);
    }
}
