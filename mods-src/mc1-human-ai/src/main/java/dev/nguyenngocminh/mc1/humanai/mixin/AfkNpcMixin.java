package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.server.level.ServerPlayer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/**
 * Essential Commands calls everybody AFK who neither moves nor sends packets for a while, and tells the whole server.
 * A merchant at his stall is not away. Without that mod this mixin does nothing.
 */
@Pseudo
@Mixin(targets = "com.fibermc.essentialcommands.playerdata.PlayerData", remap = false)
public abstract class AfkNpcMixin {

    @Shadow
    private ServerPlayer player;

    @Inject(method = "setAfk", at = @At("HEAD"), cancellable = true, require = 0)
    private void mc1$npcIsNeverAway(boolean away, CallbackInfo ci) {
        if (away && NpcSpawnNeutrality.isNpc(player)) {
            ci.cancel();
        }
    }
}
