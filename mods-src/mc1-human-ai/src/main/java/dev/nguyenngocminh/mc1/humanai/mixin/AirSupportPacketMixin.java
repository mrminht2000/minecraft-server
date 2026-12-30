package dev.nguyenngocminh.mc1.humanai.mixin;
import dev.nguyenngocminh.mc1.humanai.AirSupport;
import dev.nguyenngocminh.mc1.humanai.AirSupportWire;
import net.minecraft.server.network.ServerGamePacketListenerImpl;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.network.protocol.game.ServerboundMovePlayerPacket;
import net.minecraft.network.protocol.common.ServerboundCustomPayloadPacket;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** Narrow server enforcement, independent of whether the client obeys its input lock. */
@Mixin(ServerGamePacketListenerImpl.class)
public abstract class AirSupportPacketMixin {
    @Shadow public ServerPlayer player;
    @Inject(method="handleMovePlayer",at=@At("HEAD"),cancellable=true)
    private void mc1$aimOnly(ServerboundMovePlayerPacket packet,CallbackInfo ci) {
        if(!AirSupport.INSTANCE.locked(player)) return;
        if(packet.hasRotation()) AirSupport.INSTANCE.look(player,packet.getYRot(player.getYRot()),packet.getXRot(player.getXRot()));
        ci.cancel();
    }
    @Inject(method={"handlePlayerInput","handleMoveVehicle","handlePlayerAction","handleUseItemOn","handleUseItem",
        "handleSetCarriedItem","handleChatCommand","handleSignedChatCommand","handlePunch","handlePlayerCommand",
        "handleAttack","handleInteract","handleSpectatorAction","handleContainerClick","handlePlaceRecipe",
        "handleContainerButtonClick","handleSetCreativeModeSlot","handlePlayerAbilities","handlePickItemFromBlock",
        "handlePickItemFromEntity","handleBundleItemSelectedPacket","handleRenameItem","handleSetBeaconPacket",
        "handleSelectTrade","handleEditBook","handleSignUpdate","handleSetCommandBlock","handleSetCommandMinecart",
        "handleSetStructureBlock","handleSetTestBlock","handleTestInstanceBlockAction","handleSetJigsawBlock",
        "handleJigsawGenerate","handleChangeGameMode","handleChangeDifficulty","handleLockDifficulty","handleSetGameRule",
        "handleTeleportToEntityPacket","handlePaddleBoat","handleContainerSlotStateChanged"},at=@At("HEAD"),cancellable=true)
    private void mc1$noActions(CallbackInfo ci) { if(AirSupport.INSTANCE.locked(player)) ci.cancel(); }
    @Inject(method="handleCustomPayload",at=@At("HEAD"),cancellable=true)
    private void mc1$noCompanionActions(ServerboundCustomPayloadPacket packet,CallbackInfo ci) {
        if(AirSupport.INSTANCE.locked(player) && !(packet.payload() instanceof AirSupportWire.Input) && !(packet.payload() instanceof AirSupportWire.Hello)) ci.cancel();
    }
}
