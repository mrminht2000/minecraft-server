package dev.nguyenngocminh.mc1.humanai.mixin;

import net.minecraft.network.syncher.EntityDataAccessor;
import net.minecraft.world.entity.Entity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

/** Where an entity keeps "on fire", "glowing" and the like: one player is told that a villager glows, nobody else. */
@Mixin(Entity.class)
public interface EntityFlagsAccessor {
    @Accessor("DATA_SHARED_FLAGS_ID")
    static EntityDataAccessor<Byte> mc1$flags() {
        throw new AssertionError();
    }
}
