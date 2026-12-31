package dev.nguyenngocminh.mc1.humanai;

import net.fabricmc.fabric.api.entity.event.v1.ServerLivingEntityEvents;
import net.fabricmc.fabric.api.message.v1.ServerMessageEvents;
import net.fabricmc.fabric.api.networking.v1.ServerPlayConnectionEvents;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.ChatType;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.Entity;

import java.util.List;

/**
 * Tells the director who talks, comes, goes and dies, always in the same form. Other mods may put ranks in front of names
 * or write these messages anew: the lines of the game in the log are then no longer readable.
 */
final class PlayerEvents {

    /** New with every start. The director asks for it over RCON, so a line that somebody else got into the log is worth nothing. */
    static final String KEY = PlayerEventLine.newKey();

    private static final List<ResourceKey<ChatType>> COMMANDS = List.of(ChatType.SAY_COMMAND, ChatType.EMOTE_COMMAND, ChatType.MSG_COMMAND_INCOMING,
            ChatType.MSG_COMMAND_OUTGOING, ChatType.TEAM_MSG_COMMAND_INCOMING, ChatType.TEAM_MSG_COMMAND_OUTGOING);

    private PlayerEvents() {
    }

    static void register() {
        // Only what really reaches the chat: not what another mod held back (muted, a channel of its own), not /me, /say or /msg
        // (the game sends the last three through the same door; a chat mod may use a kind of its own, so only these are left out)
        ServerMessageEvents.CHAT_MESSAGE.register((message, sender, params) -> {
            if (COMMANDS.stream().noneMatch(params.chatType()::is)) tell("chat", sender, message.signedContent());
        });
        ServerPlayConnectionEvents.JOIN.register((handler, sender, server) -> tell("join", handler.getPlayer(), ""));
        ServerPlayConnectionEvents.DISCONNECT.register((handler, server) -> tell("leave", handler.getPlayer(), ""));
        ServerLivingEntityEvents.AFTER_DEATH.register((entity, source) -> {
            if (entity instanceof ServerPlayer dead) tell("death", dead, cause(dead, source));
        });
    }

    private static void tell(String kind, ServerPlayer who, String text) {
        boolean npc = NpcSpawnNeutrality.isNpc(who);
        if (npc && !kind.equals("death")) return;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PLAYER {} {}", KEY,
                PlayerEventLine.json(npc ? "npc_death" : kind, who.getGameProfile().name(), text));
    }

    /** "Anna was slain by Zombie": the game's own sentence, with the kind of mob in place of its name and without the weapon's. */
    private static String cause(ServerPlayer dead, DamageSource source) {
        Entity by = source.getEntity() != null ? source.getEntity() : source.getDirectEntity();
        String who = by == null ? "" : by instanceof ServerPlayer p ? p.getGameProfile().name()
                : CatalogPolicy.title(BuiltInRegistries.ENTITY_TYPE.getKey(by.getType()).getPath());
        return Component.translatable("death.attack." + source.type().msgId(), dead.getGameProfile().name(), who).getString();
    }
}
