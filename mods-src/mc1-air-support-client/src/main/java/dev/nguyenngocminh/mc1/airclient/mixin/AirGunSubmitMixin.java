package dev.nguyenngocminh.mc1.airclient.mixin;
import com.mojang.blaze3d.vertex.PoseStack;
import dev.nguyenngocminh.mc1.airclient.*;
import net.minecraft.client.renderer.SubmitNodeCollector;
import net.minecraft.client.renderer.entity.DisplayRenderer;
import net.minecraft.client.renderer.entity.state.DisplayEntityRenderState;
import net.minecraft.client.renderer.state.level.CameraRenderState;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
@Mixin(DisplayRenderer.class)
public abstract class AirGunSubmitMixin {
    @ModifyVariable(method="submit(Lnet/minecraft/client/renderer/entity/state/DisplayEntityRenderState;Lcom/mojang/blaze3d/vertex/PoseStack;Lnet/minecraft/client/renderer/SubmitNodeCollector;Lnet/minecraft/client/renderer/state/level/CameraRenderState;)V",at=@At("HEAD"),argsOnly=true)
    private SubmitNodeCollector mc1$cutaway(SubmitNodeCollector collector,DisplayEntityRenderState state,PoseStack pose,SubmitNodeCollector original,CameraRenderState camera) {
        if(state instanceof AirGunCutaway.State gun && AirSupportClient.cutaway(gun.mc1$gunSession(),camera))
            return AirGunCutaway.wrap(collector,camera);
        return collector;
    }
}
