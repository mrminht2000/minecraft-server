package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.advancements.AdvancementHolder;
import net.minecraft.server.PlayerAdvancements;
import net.minecraft.server.level.ServerPlayer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Advancements belong to people: an NPC earns none, so none is announced in chat either. */
@Mixin(PlayerAdvancements.class)
public abstract class AdvancementNpcMixin {

    @Shadow
    private ServerPlayer player;

    @Inject(method = "award", at = @At("HEAD"), cancellable = true)
    private void mc1$npcEarnsNothing(AdvancementHolder advancement, String criterion, CallbackInfoReturnable<Boolean> cir) {
        if (NpcSpawnNeutrality.isNpc(player)) {
            cir.setReturnValue(false);
        }
    }
}
