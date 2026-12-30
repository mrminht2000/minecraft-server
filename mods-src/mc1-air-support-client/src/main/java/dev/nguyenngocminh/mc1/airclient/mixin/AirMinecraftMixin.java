package dev.nguyenngocminh.mc1.airclient.mixin;
import dev.nguyenngocminh.mc1.airclient.AirSupportClient;
import net.minecraft.client.Minecraft;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
@Mixin(Minecraft.class)
public abstract class AirMinecraftMixin {
    @Inject(method="startAttack",at=@At("HEAD"),cancellable=true)
    private void mc1$attack(CallbackInfoReturnable<Boolean> ci) { if(AirSupportClient.active()) ci.setReturnValue(false); }
    @Inject(method={"continueAttack","startUseItem"},at=@At("HEAD"),cancellable=true)
    private void mc1$use(CallbackInfo ci) { if(AirSupportClient.active()) ci.cancel(); }
    @Inject(method="handleKeybinds",at=@At("HEAD"))
    private void mc1$keys(CallbackInfo ci) { AirSupportClient.suppressKeys((Minecraft)(Object)this); }
}
