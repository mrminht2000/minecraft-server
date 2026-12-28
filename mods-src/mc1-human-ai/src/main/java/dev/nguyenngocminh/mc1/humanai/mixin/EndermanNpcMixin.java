package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.world.entity.monster.Enderman;
import net.minecraft.world.entity.player.Player;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** NPCs look around all day: an Enderman takes offence at the stare of people only. */
@Mixin(Enderman.class)
public abstract class EndermanNpcMixin {

    @Inject(method = "isBeingStaredBy", at = @At("HEAD"), cancellable = true)
    private void mc1$npcStareIsNoOffence(Player player, CallbackInfoReturnable<Boolean> cir) {
        if (NpcSpawnNeutrality.isNpc(player)) cir.setReturnValue(false);
    }
}
