package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.ExperienceOrb;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.Level;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

/** Experience flies to the nearest person, not to an NPC who never takes it. */
@Mixin(ExperienceOrb.class)
public abstract class ExperienceOrbNpcMixin {

    @Redirect(
            method = "followNearbyPlayer",
            at = @At(
                    value = "INVOKE",
                    target = "Lnet/minecraft/world/level/Level;getNearestPlayer(Lnet/minecraft/world/entity/Entity;D)Lnet/minecraft/world/entity/player/Player;"
            )
    )
    private Player mc1$nearestRealPlayer(Level level, Entity orb, double range) {
        Player nearest = NpcSpawnNeutrality.nearestRealPlayer(level, orb.getX(), orb.getY(), orb.getZ());
        return nearest != null && nearest.distanceToSqr(orb) < range * range ? nearest : null;
    }
}
