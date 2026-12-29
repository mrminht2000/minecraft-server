package dev.nguyenngocminh.mc1.humanai.mixin;

import net.minecraft.network.syncher.EntityDataAccessor;
import net.minecraft.world.entity.Display;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

/** Whether a sign in the air turns with the eye that looks at it. */
@Mixin(Display.class)
public interface DisplayBillboardAccessor {
    @Accessor("DATA_BILLBOARD_RENDER_CONSTRAINTS_ID")
    static EntityDataAccessor<Byte> mc1$billboard() {
        throw new AssertionError();
    }
}
