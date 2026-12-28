package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import java.util.List;
import java.util.UUID;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.block.entity.trialspawner.PlayerDetector;
import net.minecraft.world.level.block.entity.trialspawner.TrialSpawnerStateData;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

/** A trial spawner grows and pays per player it sees: an NPC neither wakes it nor adds monsters and keys. */
@Mixin(TrialSpawnerStateData.class)
public abstract class TrialSpawnerNpcMixin {

    @Redirect(
            method = "tryDetectPlayers",
            at = @At(value = "INVOKE",
                    target = "Lnet/minecraft/world/level/block/entity/trialspawner/PlayerDetector;detect(Lnet/minecraft/server/level/ServerLevel;Lnet/minecraft/world/level/block/entity/trialspawner/PlayerDetector$EntitySelector;Lnet/minecraft/core/BlockPos;DZ)Ljava/util/List;")
    )
    private List<UUID> mc1$realPlayers(
            PlayerDetector detector, ServerLevel level, PlayerDetector.EntitySelector selector, BlockPos pos, double range, boolean sight
    ) {
        return detector.detect(level, selector, pos, range, sight).stream()
                .filter(id -> !(level.getPlayerByUUID(id) instanceof Player p && NpcSpawnNeutrality.isNpc(p)))
                .toList();
    }
}
