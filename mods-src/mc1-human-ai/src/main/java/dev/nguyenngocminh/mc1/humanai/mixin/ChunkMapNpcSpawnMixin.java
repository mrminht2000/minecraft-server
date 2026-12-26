package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.level.ChunkPos;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Chunks near an NPC are not spawning chunks, and an NPC gets no mob cap of its own (same rule as spectators). */
@Mixin(ChunkMap.class)
public abstract class ChunkMapNpcSpawnMixin {

    @Inject(method = "playerIsCloseEnoughForSpawning", at = @At("HEAD"), cancellable = true)
    private void mc1$npcSpawnsNoMobs(ServerPlayer player, ChunkPos pos, CallbackInfoReturnable<Boolean> cir) {
        if (NpcSpawnNeutrality.isNpc(player)) {
            cir.setReturnValue(false);
        }
    }
}
