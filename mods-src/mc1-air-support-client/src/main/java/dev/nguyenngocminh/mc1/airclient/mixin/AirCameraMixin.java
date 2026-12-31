package dev.nguyenngocminh.mc1.airclient.mixin;
import dev.nguyenngocminh.mc1.airclient.AirSupportClient;
import net.minecraft.client.Camera;
import net.minecraft.client.Minecraft;
import net.minecraft.world.phys.Vec3;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
@Mixin(Camera.class)
public abstract class AirCameraMixin {
    @Shadow public abstract Vec3 position();
    @Shadow protected abstract void setPosition(Vec3 pos);
    @Shadow public abstract net.minecraft.world.entity.Entity entity();
    @Inject(method="alignWithEntity",at=@At("TAIL"))
    private void mc1$smoothFlight(float partialTick,CallbackInfo ci) {
        var mc=Minecraft.getInstance();
        if(AirSupportClient.active() && entity()==mc.player && mc.options.getCameraType().isFirstPerson())
            setPosition(AirSupportClient.smoothCamera(position(),System.nanoTime()));
    }
}
