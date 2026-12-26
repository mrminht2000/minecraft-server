package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import dev.nguyenngocminh.mc1.humanai.PlayerMobCaps;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.entity.MobCategory;
import net.minecraft.world.level.NaturalSpawner;
import net.minecraft.world.level.StructureManager;
import net.minecraft.world.level.biome.MobSpawnSettings;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.ChunkGenerator;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.ModifyVariable;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/**
 * Measures "no mobs within 24 blocks" and "not too far away" to the nearest real player instead of the nearest NPC.
 * Works on the arguments of both checks because Carpet already redirects the distance call in the caller.
 */
@Mixin(NaturalSpawner.class)
public abstract class NaturalSpawnerNpcMixin {

    @ModifyVariable(method = "isRightDistanceToPlayerAndSpawnPoint", at = @At("HEAD"), argsOnly = true)
    private static double mc1$realPlayerDistance(
            double distanceSqr, ServerLevel level, ChunkAccess chunk, BlockPos.MutableBlockPos pos
    ) {
        return NpcSpawnNeutrality.nearestRealDistanceSqr(level, pos.getX() + 0.5, pos.getY(), pos.getZ() + 0.5);
    }

    @ModifyVariable(method = "isValidSpawnPostitionForType", at = @At("HEAD"), argsOnly = true)
    private static double mc1$realPlayerDistanceForType(
            double distanceSqr, ServerLevel level, MobCategory category, StructureManager structures,
            ChunkGenerator generator, MobSpawnSettings.SpawnerData data, BlockPos.MutableBlockPos pos
    ) {
        return NpcSpawnNeutrality.nearestRealDistanceSqr(level, pos.getX() + 0.5, pos.getY(), pos.getZ() + 0.5);
    }

    /** A chunk can be near two players; the mob must fit under the cap of one who is close enough to the exact spot. */
    @Inject(method = "isValidSpawnPostitionForType", at = @At("HEAD"), cancellable = true)
    private static void mc1$roomAtPosition(
            ServerLevel level, MobCategory category, StructureManager structures, ChunkGenerator generator,
            MobSpawnSettings.SpawnerData data, BlockPos.MutableBlockPos pos, double distanceSqr,
            CallbackInfoReturnable<Boolean> cir
    ) {
        if (PlayerMobCaps.handles(category)
                && !PlayerMobCaps.positionHasRoom(pos.getX() + 0.5, pos.getY(), pos.getZ() + 0.5)) {
            cir.setReturnValue(false);
        }
    }
}
