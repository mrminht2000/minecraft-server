package dev.nguyenngocminh.mc1.airclient.mixin;
import dev.nguyenngocminh.mc1.airclient.AirSupportClient;
import net.minecraft.client.renderer.FirstPersonHandsAndItemsRenderer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
/** Presentation only: never replace or clear actual inventory items. */
@Mixin(FirstPersonHandsAndItemsRenderer.class)
public abstract class AirHandsMixin {
    @Inject(method="submitHandsWithItems",at=@At("HEAD"),cancellable=true)
    private void mc1$mountedGunView(CallbackInfo ci) { if(AirSupportClient.active()) ci.cancel(); }
}
