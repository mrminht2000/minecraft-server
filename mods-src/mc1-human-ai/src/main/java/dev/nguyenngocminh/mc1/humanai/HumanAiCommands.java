package dev.nguyenngocminh.mc1.humanai;

import com.mojang.brigadier.CommandDispatcher;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.Commands;
import net.minecraft.commands.arguments.DoubleArgument;
import net.minecraft.commands.arguments.IntegerArgument;
import net.minecraft.commands.arguments.StringArgument;
import net.minecraft.network.chat.Component;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.permissions.PermissionCheck;
import net.minecraft.server.permissions.Permissions;
import net.minecraft.world.phys.Vec3;

import java.util.Collection;
import java.util.stream.Collectors;

/**
 * Operator / RCON command interface:
 *   /humanai attach <player> <style> <stance> [homeX homeY homeZ]
 *   /humanai stance <player> <patrol|warning|hostile> [targetPlayer]
 *   /humanai detach <player>
 *   /humanai status <player>
 *   /humanai list
 */
public final class HumanAiCommands {

    private HumanAiCommands() {
    }

    public static void register(CommandDispatcher<CommandSourceStack> dispatcher, HumanAiManager manager) {
        dispatcher.register(
                Commands.literal("humanai")
                        .requires(Commands.hasPermission(new PermissionCheck.Require(Permissions.COMMANDS_GAMEMASTER)))
                        .then(Commands.literal("attach")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("style", StringArgument.word())
                                                .then(Commands.argument("stance", StringArgument.word())
                                                        .executes(ctx -> doAttach(
                                                                ctx.getSource(), manager,
                                                                StringArgument.getString(ctx, "player"),
                                                                StringArgument.getString(ctx, "style"),
                                                                StringArgument.getString(ctx, "stance"),
                                                                null
                                                        ))
                                                        .then(Commands.argument("homeX", DoubleArgument.doubleArg())
                                                                .then(Commands.argument("homeY", DoubleArgument.doubleArg())
                                                                        .then(Commands.argument("homeZ", DoubleArgument.doubleArg())
                                                                                .executes(ctx -> doAttach(
                                                                                        ctx.getSource(), manager,
                                                                                        StringArgument.getString(ctx, "player"),
                                                                                        StringArgument.getString(ctx, "style"),
                                                                                        StringArgument.getString(ctx, "stance"),
                                                                                        new Vec3(
                                                                                                DoubleArgument.getDouble(ctx, "homeX"),
                                                                                                DoubleArgument.getDouble(ctx, "homeY"),
                                                                                                DoubleArgument.getDouble(ctx, "homeZ")
                                                                                        )
                                                                                ))
                                                                        )
                                                                )
                                                        )
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("stance")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("stance", StringArgument.word())
                                                .executes(ctx -> doStance(
                                                        ctx.getSource(), manager,
                                                        StringArgument.getString(ctx, "player"),
                                                        StringArgument.getString(ctx, "stance"),
                                                        null
                                                ))
                                                .then(Commands.argument("target", StringArgument.word())
                                                        .executes(ctx -> doStance(
                                                                ctx.getSource(), manager,
                                                                StringArgument.getString(ctx, "player"),
                                                                StringArgument.getString(ctx, "stance"),
                                                                StringArgument.getString(ctx, "target")
                                                        ))
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("detach")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String name = StringArgument.getString(ctx, "player");
                                            boolean ok = manager.detach(ctx.getSource().getServer(), name);
                                            ctx.getSource().sendSuccess(
                                                    () -> Component.literal(ok ? "Detached humanai from " + name : "No humanai attached to " + name),
                                                    false
                                            );
                                            return ok ? 1 : 0;
                                        })
                                )
                        )
                        .then(Commands.literal("status")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String name = StringArgument.getString(ctx, "player");
                                            HumanAiState st = manager.getState(name);
                                            if (st == null) {
                                                ctx.getSource().sendFailure(Component.literal("No humanai attached to " + name));
                                                return 0;
                                            }
                                            ctx.getSource().sendSuccess(
                                                    () -> Component.literal(
                                                            st.botName + " style=" + st.style.name()
                                                                    + " stance=" + st.stance.name()
                                                                    + " target=" + (st.targetName != null ? st.targetName : "none")
                                                                    + " gapplesUsed=" + st.gapplesUsed + "/" + st.style.maxGapples
                                                    ),
                                                    false
                                            );
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("trackbubble")
                                .then(Commands.argument("host", StringArgument.word())
                                        .then(Commands.argument("bubbleTag", StringArgument.word())
                                                .then(Commands.argument("durationTicks", IntegerArgument.integer(20, 400))
                                                        .executes(ctx -> {
                                                            String host = StringArgument.getString(ctx, "host");
                                                            String bubbleTag = StringArgument.getString(ctx, "bubbleTag");
                                                            int ticks = IntegerArgument.getInteger(ctx, "durationTicks");
                                                            boolean ok = manager.trackBubble(ctx.getSource().getServer(), host, bubbleTag, ticks);
                                                            ctx.getSource().sendSuccess(
                                                                    () -> Component.literal(ok ? "Tracking bubble " + bubbleTag + " on " + host : "Bubble not found: " + bubbleTag),
                                                                    false
                                                            );
                                                            return ok ? 1 : 0;
                                                        })
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("list")
                                .executes(ctx -> {
                                    Collection<HumanAiState> all = manager.listStates();
                                    String summary = all.isEmpty()
                                            ? "none"
                                            : all.stream()
                                            .map(s -> s.botName + "(" + s.style.name() + "/" + s.stance.name() + ")")
                                            .collect(Collectors.joining(", "));
                                    ctx.getSource().sendSuccess(
                                            () -> Component.literal("Active humanai bots (" + all.size() + "): " + summary),
                                            false
                                    );
                                    return all.size();
                                })
                        )
        );
    }

    private static int doAttach(
            CommandSourceStack source,
            HumanAiManager manager,
            String playerName,
            String styleRaw,
            String stanceRaw,
            Vec3 homePos
    ) {
        ServerPlayer bot = manager.findOnlinePlayer(source.getServer(), playerName);
        if (bot == null) {
            source.sendFailure(Component.literal("Player not found online: " + playerName));
            return 0;
        }
        CombatStyle style = CombatStyle.parse(styleRaw);
        HumanAiState.Stance stance = HumanAiState.Stance.parse(stanceRaw);
        HumanAiState st = manager.attach(bot, style, stance, homePos);
        source.sendSuccess(
                () -> Component.literal("Attached humanai to " + st.botName + " [" + style.name() + ", " + stance.name() + "]"),
                false
        );
        return 1;
    }

    private static int doStance(
            CommandSourceStack source,
            HumanAiManager manager,
            String playerName,
            String stanceRaw,
            String targetName
    ) {
        ServerPlayer bot = manager.findOnlinePlayer(source.getServer(), playerName);
        if (bot == null) {
            source.sendFailure(Component.literal("Player not found online: " + playerName));
            return 0;
        }
        ServerPlayer target = (targetName != null && !targetName.isBlank())
                ? manager.findOnlinePlayer(source.getServer(), targetName)
                : null;
        HumanAiState.Stance stance = HumanAiState.Stance.parse(stanceRaw);
        if (!manager.setStance(bot, stance, target)) {
            source.sendFailure(Component.literal("No humanai attached to " + bot.getScoreboardName()));
            return 0;
        }
        source.sendSuccess(
                () -> Component.literal("Set " + bot.getScoreboardName() + " stance=" + stance.name()
                        + (target != null ? " target=" + target.getScoreboardName() : "")),
                false
        );
        return 1;
    }
}
