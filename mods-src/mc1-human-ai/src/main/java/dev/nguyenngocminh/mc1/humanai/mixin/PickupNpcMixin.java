package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Player;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** Loot and experience on the ground are for people: a companion or a bandit walking over them leaves them there. */
@Mixin(Player.class)
public abstract class PickupNpcMixin {

    @Inject(method = "touch", at = @At("HEAD"), cancellable = true)
    private void mc1$leaveItForPlayers(Entity entity, CallbackInfo ci) {
        if (NpcSpawnNeutrality.leavesOnGround((Player) (Object) this, entity)) {
            ci.cancel();
        }
    }
}
