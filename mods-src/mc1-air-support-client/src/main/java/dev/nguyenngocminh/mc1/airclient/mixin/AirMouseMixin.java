package dev.nguyenngocminh.mc1.airclient.mixin;
import dev.nguyenngocminh.mc1.airclient.AirSupportClient;
import net.minecraft.client.MouseHandler;
import net.minecraft.client.Minecraft;
import net.minecraft.client.input.MouseButtonInfo;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
@Mixin(MouseHandler.class)
public abstract class AirMouseMixin {
    @Inject(method="onButton",at=@At("HEAD"),cancellable=true)
    private void mc1$button(long window,MouseButtonInfo info,int action,CallbackInfo ci) {
        Minecraft mc=Minecraft.getInstance();
        if(window==0 || window!=mc.getWindow().handle()) return;
        if(info.isLeftMouse()) AirSupportClient.button(action==1);
        if(AirSupportClient.active() && mc.gui.screen()==null && mc.mouseHandler.isMouseGrabbed()) ci.cancel();
    }
    @Inject(method="onScroll",at=@At("HEAD"),cancellable=true)
    private void mc1$noScroll(CallbackInfo ci) {
        if(AirSupportClient.active() && Minecraft.getInstance().gui.screen()==null) ci.cancel();
    }
    @Inject(method="releaseMouse",at=@At("HEAD"))
    private void mc1$release(CallbackInfo ci) { AirSupportClient.suspend(); }
}
