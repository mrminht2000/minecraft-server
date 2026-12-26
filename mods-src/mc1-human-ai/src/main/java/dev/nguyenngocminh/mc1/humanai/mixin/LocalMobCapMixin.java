package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.PlayerMobCaps;
import net.minecraft.server.level.ChunkMap;
import net.minecraft.world.entity.MobCategory;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.LocalMobCapCalculator;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** The game makes one calculator per level and tick, right before it picks what may spawn. */
@Mixin(LocalMobCapCalculator.class)
public abstract class LocalMobCapMixin {

    @Inject(method = "<init>", at = @At("RETURN"))
    private void mc1$recount(ChunkMap chunkMap, CallbackInfo ci) {
        PlayerMobCaps.recount(((ChunkMapLevelAccessor) chunkMap).mc1$level());
    }

    @Inject(method = "canSpawn", at = @At("HEAD"), cancellable = true)
    private void mc1$capPerPlayer(MobCategory category, ChunkPos pos, CallbackInfoReturnable<Boolean> cir) {
        if (PlayerMobCaps.handles(category)) {
            cir.setReturnValue(PlayerMobCaps.chunkHasRoom(pos));
        }
    }
}
