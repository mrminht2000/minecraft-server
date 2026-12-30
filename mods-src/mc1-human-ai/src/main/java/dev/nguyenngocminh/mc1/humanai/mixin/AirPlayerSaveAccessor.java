package dev.nguyenngocminh.mc1.humanai.mixin;
import net.minecraft.server.players.PlayerList;
import net.minecraft.server.level.ServerPlayer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Invoker;
@Mixin(PlayerList.class)
public interface AirPlayerSaveAccessor { @Invoker("save") void mc1$savePlayer(ServerPlayer player); }
