package dev.nguyenngocminh.mc1.humanai.mixin;

import dev.nguyenngocminh.mc1.humanai.OdetteBrokerManager;
import net.minecraft.world.entity.npc.villager.Villager;
import net.minecraft.world.item.trading.MerchantOffer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

/**
 * Suppresses XP orb spawning during Odette broker trades while preserving 100% of vanilla
 * villagerXp gain, leveling, and demand updates (HO-9).
 */
@Mixin(Villager.class)
public abstract class VillagerTradeMixin {

    @Redirect(
            method = "rewardTradeXp(Lnet/minecraft/world/item/trading/MerchantOffer;)V",
            at = @At(
                    value = "INVOKE",
                    target = "Lnet/minecraft/world/item/trading/MerchantOffer;shouldRewardExp()Z"
            )
    )
    private boolean mc1$suppressXpDuringBrokerTrade(MerchantOffer offer) {
        if (OdetteBrokerManager.isBrokerTradeInProgress()) {
            return false;
        }
        return offer.shouldRewardExp();
    }
}
