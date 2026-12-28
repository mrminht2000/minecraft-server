package dev.nguyenngocminh.mc1.humanai.mixin;

import carpet.helpers.EntityPlayerActionPack;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

/** Reads the walk keys Carpet holds down for a fake player. */
@Mixin(value = EntityPlayerActionPack.class, remap = false)
public interface ActionPackMoveAccessor {
    @Accessor("forward")
    float mc1$forward();

    @Accessor("strafing")
    float mc1$strafing();
}
