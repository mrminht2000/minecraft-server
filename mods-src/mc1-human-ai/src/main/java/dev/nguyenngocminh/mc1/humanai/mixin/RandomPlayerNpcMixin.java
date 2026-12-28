package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.NpcSpawnNeutrality;
import java.util.function.Predicate;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.ModifyArg;

/** The game asks for a random player to send a wandering trader or a stray cat to: never an NPC. */
@Mixin(ServerLevel.class)
public abstract class RandomPlayerNpcMixin {

    @ModifyArg(
            method = "getRandomPlayer",
            at = @At(value = "INVOKE",
                    target = "Lnet/minecraft/server/level/ServerLevel;getPlayers(Ljava/util/function/Predicate;)Ljava/util/List;")
    )
    private Predicate<? super ServerPlayer> mc1$realPlayersOnly(Predicate<? super ServerPlayer> alive) {
        return p -> alive.test(p) && !NpcSpawnNeutrality.isNpc(p);
    }
}
