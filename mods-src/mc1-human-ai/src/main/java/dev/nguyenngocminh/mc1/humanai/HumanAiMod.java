package dev.nguyenngocminh.mc1.humanai;

import net.fabricmc.api.DedicatedServerModInitializer;
import net.fabricmc.loader.api.FabricLoader;
import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;
import net.fabricmc.fabric.api.entity.event.v1.ServerLivingEntityEvents;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerLifecycleEvents;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerTickEvents;
import net.fabricmc.fabric.api.event.player.PlayerBlockBreakEvents;
import net.fabricmc.fabric.api.event.player.UseBlockCallback;
import net.fabricmc.fabric.api.event.player.UseEntityCallback;
import net.fabricmc.fabric.api.event.player.UseItemCallback;
import net.fabricmc.fabric.api.networking.v1.ServerPlayConnectionEvents;
import org.slf4j.LoggerFactory;

/**
 * 100% Server-side Fabric entrypoint for MC1 Human AI (Minecraft 26.4.1 / Java 25).
 * Clients do NOT need to install this mod.
 */
public final class HumanAiMod implements DedicatedServerModInitializer {

    static { // before everything else: many classes keep their settings in static fields
        ModConfig.load(FabricLoader.getInstance().getConfigDir().resolve("mc1-human-ai.properties"),
                LoggerFactory.getLogger("mc1-human-ai")::warn);
    }

    public static final HumanAiManager MANAGER = new HumanAiManager();

    @Override
    public void onInitializeServer() {
        SaveGuard.init();
        AirSupport.INSTANCE.register();
        CommandRegistrationCallback.EVENT.register((dispatcher, registryAccess, environment) ->
                HumanAiCommands.register(dispatcher, MANAGER)
        );

        ServerTickEvents.END_SERVER_TICK.register(MANAGER::tick);
        ServerLifecycleEvents.SERVER_STARTING.register(MANAGER.spawnControl::load);
        net.fabricmc.fabric.api.event.lifecycle.v1.ServerEntityEvents.ENTITY_LOAD.register((entity, world) -> {
            MANAGER.spawnControl.entityLoaded(entity);
            MANAGER.onProjectileLoaded(entity);
        });
        ServerPlayConnectionEvents.JOIN.register((handler, sender, server) ->
                MANAGER.spawnControl.joined(handler.getPlayer()));
        ServerLifecycleEvents.SERVER_STARTED.register(MANAGER::onServerStarted);
        ServerLifecycleEvents.BEFORE_SAVE.register(MANAGER::onBeforeWorldSave);
        ServerLifecycleEvents.AFTER_SAVE.register(MANAGER::onAfterWorldSave);
        ServerLifecycleEvents.SERVER_STOPPING.register(MANAGER::onServerStopping);
        ServerLivingEntityEvents.AFTER_DAMAGE.register(MANAGER::onAfterDamage);
        ServerLivingEntityEvents.ALLOW_DAMAGE.register(MANAGER::onAllowDamage);
        ServerLivingEntityEvents.ALLOW_DEATH.register(MANAGER::onAllowDeath);
        ServerLivingEntityEvents.AFTER_DEATH.register(MANAGER::onAfterDeath);
        UseEntityCallback.EVENT.register(MANAGER::onUseEntity);
        UseBlockCallback.EVENT.register(MANAGER::onUseBlock);
        UseItemCallback.EVENT.register((player, level, hand) -> MANAGER.getBuilderManager().catalog.onUseItem(player, level, hand));
        PlayerBlockBreakEvents.AFTER.register(MANAGER::onBlockBroken);
        ServerPlayConnectionEvents.DISCONNECT.register((handler, server) ->
                MANAGER.onPlayerDisconnect(handler.getPlayer())
        );
        PlayerEvents.register();

        String version = FabricLoader.getInstance()
                .getModContainer("mc1-human-ai")
                .map(c -> c.getMetadata().getVersion().getFriendlyString())
                .orElse("unknown");
        HumanAiManager.LOGGER.info("MC1 Human AI {} initialized (PvP 26.4.1 + Celestial God + Master Builder + AFK/Auto-Farm & Sanctuary Bell Guard)", version);
    }
}
