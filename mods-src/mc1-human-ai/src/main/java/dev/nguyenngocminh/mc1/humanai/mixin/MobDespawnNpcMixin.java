package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.Level;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

/** Mobs despawn by distance to real players, so an NPC cannot keep them alive and fill the mob cap. */
@Mixin(Mob.class)
public abstract class MobDespawnNpcMixin {

    @Redirect(
            method = "checkDespawn",
            at = @At(
                    value = "INVOKE",
                    target = "Lnet/minecraft/world/level/Level;getNearestPlayer(Lnet/minecraft/world/entity/Entity;D)Lnet/minecraft/world/entity/player/Player;"
            )
    )
    private Player mc1$nearestRealPlayer(Level level, Entity mob, double unlimited) {
        return NpcSpawnNeutrality.nearestRealPlayer(level, mob.getX(), mob.getY(), mob.getZ());
    }
}
