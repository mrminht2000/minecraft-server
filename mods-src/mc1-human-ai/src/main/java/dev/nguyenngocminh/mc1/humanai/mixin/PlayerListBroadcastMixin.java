package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.WorkerContractManager;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.contents.TranslatableContents;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.players.PlayerList;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

import java.util.Set;
import java.util.function.Function;

/**
 * Hides routine join/leave system chat announcements for registered worker fake players (H0.3).
 */
@Mixin(PlayerList.class)
public abstract class PlayerListBroadcastMixin {

    private static final Set<String> JOIN_LEAVE_KEYS = Set.of(
            "multiplayer.player.joined",
            "multiplayer.player.joined.renamed",
            "multiplayer.player.left"
    );

    @Inject(
            method = "broadcastSystemMessage(Lnet/minecraft/network/chat/Component;Ljava/util/function/Function;Z)V",
            at = @At("HEAD"),
            cancellable = true
    )
    private void mc1$suppressWorkerJoinLeave(
            Component message,
            Function<ServerPlayer, Component> playerMessageFactory,
            boolean bypassHiddenChat,
            CallbackInfo ci
    ) {
        if (message == null || !(message.getContents() instanceof TranslatableContents tc)) {
            return;
        }
        if (!JOIN_LEAVE_KEYS.contains(tc.getKey())) {
            return;
        }
        Object[] args = tc.getArgs();
        if (args.length == 0 || args[0] == null) {
            return;
        }
        String rawName = (args[0] instanceof Component c) ? c.getString() : args[0].toString();
        if (WorkerContractManager.isRegisteredWorkerName(rawName)) {
            ci.cancel();
        }
    }
}
