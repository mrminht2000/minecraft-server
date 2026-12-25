package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.SaveGuard;
import net.minecraft.server.level.ChunkHolder;
import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.ServerLevel;
import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/**
 * Defers eager saving of SaveGuard-marked chunks until the coordinated world save pass
 * (`BEFORE_SAVE` -> `saveAllChunks` -> `ChunkMap.synchronize(true)` -> ledger write -> `AFTER_SAVE`).
 */
@Mixin(ChunkMap.class)
public abstract class ChunkMapSaveGuardMixin {

    @Shadow
    @Final
    private ServerLevel level;

    @Inject(method = "saveChunkIfNeeded", at = @At("HEAD"), cancellable = true)
    private void mc1$deferGuardedChunkSave(ChunkHolder holder, long now, CallbackInfoReturnable<Boolean> cir) {
        if (!SaveGuard.isSavingLevel(this.level) && SaveGuard.isGuarded(this.level, holder.getPos())) {
            cir.setReturnValue(false);
        }
    }
}
