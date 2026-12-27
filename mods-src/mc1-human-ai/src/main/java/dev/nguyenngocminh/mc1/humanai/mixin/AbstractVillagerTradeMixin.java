package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.MerchantDesk;
import dev.nguyenngocminh.mc1.humanai.OdetteBrokerManager;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.npc.villager.AbstractVillager;
import net.minecraft.world.entity.npc.villager.Villager;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.trading.MerchantOffer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/**
 * Tracks real player trades with genuine (non-mod-merchant) Villagers for HO.1 unlock latching
 * and HO.3 "negotiate yourself" daily quests, strictly excluding Odette broker trades (HO-16).
 */
@Mixin(AbstractVillager.class)
public abstract class AbstractVillagerTradeMixin {

    @Shadow
    private Player tradingPlayer;

    @Inject(
            method = "notifyTrade(Lnet/minecraft/world/item/trading/MerchantOffer;)V",
            at = @At("TAIL")
    )
    private void mc1$onNotifyTrade(MerchantOffer offer, CallbackInfo ci) {
        if (OdetteBrokerManager.isBrokerTradeInProgress()) {
            return;
        }
        if ((Object) this instanceof Villager v && this.tradingPlayer instanceof ServerPlayer sp) {
            MerchantDesk.onTrade(v, sp, offer);
        }
        if ((Object) this instanceof Villager v
                && !OdetteBrokerManager.isModMerchantVillager(v)
                && this.tradingPlayer instanceof ServerPlayer sp) {
            OdetteBrokerManager.onRealPlayerVillagerTrade(sp, v);
        }
    }
}
