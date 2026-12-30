package dev.nguyenngocminh.mc1.airclient.mixin;
import dev.nguyenngocminh.mc1.airclient.AirGunCutaway;
import net.minecraft.client.renderer.entity.state.ItemDisplayEntityRenderState;
import org.spongepowered.asm.mixin.*;
@Mixin(ItemDisplayEntityRenderState.class)
public abstract class AirGunStateMixin implements AirGunCutaway.State {
    @Unique private String mc1$token="";
    public String mc1$gunSession(){return mc1$token;}
    public void mc1$gunSession(String token){mc1$token=token;}
}
