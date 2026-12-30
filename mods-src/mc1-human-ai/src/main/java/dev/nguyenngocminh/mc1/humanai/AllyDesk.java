package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.ChatFormatting;
import net.minecraft.network.chat.ClickEvent;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.HoverEvent;
import net.minecraft.network.chat.MutableComponent;
import net.minecraft.server.level.ServerPlayer;

/** The hired fighters as lines in the chat: how each one meets danger, to be changed with a click. Every click is checked again. */
final class AllyDesk {

    private final HumanAiManager manager;

    AllyDesk(HumanAiManager manager) {
        this.manager = manager;
    }

    /** This fighter, when he takes orders from this player. */
    private HumanAiState ally(ServerPlayer player, String npc) {
        HumanAiState st = manager.getState(npc);
        return st != null && st.isCompanion && st.ownerName != null && !PlayTogether.keepsApart(st.ownerName, player.getScoreboardName()) ? st : null;
    }

    void panel(ServerPlayer player) {
        boolean any = false;
        for (String npc : ChestPanelPolicy.FIGHTERS) {
            HumanAiState st = ally(player, npc);
            if (st == null) continue;
            if (!any) player.sendSystemMessage(Component.literal("Tactics of your fighters").withStyle(ChatFormatting.GOLD, ChatFormatting.BOLD));
            any = true;
            player.sendSystemMessage(line(npc, st));
        }
        if (!any) player.sendSystemMessage(Component.literal("\u2726 No fighter marches with you. Captain Thorne hires them out.").withStyle(ChatFormatting.YELLOW));
    }

    private static Component line(String npc, HumanAiState st) {
        MutableComponent out = Component.literal(st.botName + ": ").withStyle(ChatFormatting.WHITE);
        for (H5CompanionPolicy.Tactic t : H5CompanionPolicy.Tactic.values()) {
            boolean now = st.companionTactic == t;
            out.append(button(now ? "\u25B6 " + t.label : t.label, "/ally " + npc + " " + t.name().toLowerCase(java.util.Locale.ROOT),
                    st.botName + " " + t.meaning, now ? 0x55FF55 : 0xAAAAAA)).append(" ");
        }
        return out.append(button("Pay chest", "/chests " + npc, "The chest " + st.botName + " is paid from", 0xFFAA00));
    }

    private static MutableComponent button(String text, String command, String hint, int color) {
        return Component.literal("[" + text + "]").withStyle(s -> s.withColor(color)
                .withClickEvent(new ClickEvent.RunCommand(command)).withHoverEvent(new HoverEvent.ShowText(Component.literal(hint))));
    }

    void set(ServerPlayer player, String npc, H5CompanionPolicy.Tactic tactic) {
        HumanAiState st = ally(player, npc);
        if (st == null) {
            player.sendSystemMessage(Component.literal("\u2726 That fighter does not march with you.").withStyle(ChatFormatting.RED));
            return;
        }
        manager.setCompanionTactic(st.botName, tactic.name());
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ALLY_TACTIC {} {} {}", player.getScoreboardName(), npc, tactic); // the director remembers it
        player.sendSystemMessage(line(npc, st));
    }
}
