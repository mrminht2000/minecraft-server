package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.level.block.entity.SculkShriekerBlockEntity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Only a player makes a shrieker shriek: an NPC must not call the Warden to the people around. */
@Mixin(SculkShriekerBlockEntity.class)
public abstract class SculkShriekerNpcMixin {

    @Inject(method = "tryGetPlayer", at = @At("RETURN"), cancellable = true)
    private static void mc1$npcIsNoPlayer(Entity entity, CallbackInfoReturnable<ServerPlayer> cir) {
        if (cir.getReturnValue() != null && NpcSpawnNeutrality.isNpc(cir.getReturnValue())) {
            cir.setReturnValue(null);
        }
    }
}
