package dev.nguyenngocminh.mc1.humanai.mixin;

import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.ServerLevel;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

@Mixin(ChunkMap.class)
public interface ChunkMapLevelAccessor {
    @Accessor("level")
    ServerLevel mc1$level();
}
