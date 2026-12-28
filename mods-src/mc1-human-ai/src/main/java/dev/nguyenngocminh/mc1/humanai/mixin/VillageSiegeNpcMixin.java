package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import java.util.List;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.ai.village.VillageSiege;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

/** Zombies besiege a village when a player is in it: an NPC who works or trades there does not count. */
@Mixin(VillageSiege.class)
public abstract class VillageSiegeNpcMixin {

    @Redirect(
            method = "tryToSetupSiege",
            at = @At(value = "INVOKE", target = "Lnet/minecraft/server/level/ServerLevel;players()Ljava/util/List;")
    )
    private List<ServerPlayer> mc1$realPlayers(ServerLevel level) {
        return NpcSpawnNeutrality.realPlayers(level);
    }
}
