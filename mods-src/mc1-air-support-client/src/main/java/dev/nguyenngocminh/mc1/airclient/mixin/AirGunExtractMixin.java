package dev.nguyenngocminh.mc1.airclient.mixin;
import dev.nguyenngocminh.mc1.airclient.*;
import net.minecraft.client.renderer.entity.DisplayRenderer.ItemDisplayRenderer;
import net.minecraft.client.renderer.entity.state.ItemDisplayEntityRenderState;
import net.minecraft.world.entity.Display;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
@Mixin(ItemDisplayRenderer.class)
public abstract class AirGunExtractMixin {
    @Inject(method="extractRenderState(Lnet/minecraft/world/entity/Display$ItemDisplay;Lnet/minecraft/client/renderer/entity/state/ItemDisplayEntityRenderState;F)V",at=@At("TAIL"))
    private void mc1$markGun(Display.ItemDisplay entity,ItemDisplayEntityRenderState state,float partial,CallbackInfo ci) {
        var item=entity.itemRenderState();
        ((AirGunCutaway.State)state).mc1$gunSession(item==null?"":AirSupportClient.gunSession(item.itemStack()));
    }
}
