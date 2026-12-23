package dev.nguyenngocminh.mc1.humanai;

import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.arguments.DoubleArgumentType;
import com.mojang.brigadier.arguments.StringArgumentType;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.Commands;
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
                                .then(Commands.argument("player", StringArgumentType.word())
                                        .then(Commands.argument("style", StringArgumentType.word())
                                                .then(Commands.argument("stance", StringArgumentType.word())
                                                        .executes(ctx -> doAttach(
                                                                ctx.getSource(), manager,
                                                                StringArgumentType.getString(ctx, "player"),
                                                                StringArgumentType.getString(ctx, "style"),
                                                                StringArgumentType.getString(ctx, "stance"),
                                                                null
                                                        ))
                                                        .then(Commands.argument("homeX", DoubleArgumentType.doubleArg())
                                                                .then(Commands.argument("homeY", DoubleArgumentType.doubleArg())
                                                                        .then(Commands.argument("homeZ", DoubleArgumentType.doubleArg())
                                                                                .executes(ctx -> doAttach(
                                                                                        ctx.getSource(), manager,
                                                                                        StringArgumentType.getString(ctx, "player"),
                                                                                        StringArgumentType.getString(ctx, "style"),
                                                                                        StringArgumentType.getString(ctx, "stance"),
                                                                                        new Vec3(
                                                                                                DoubleArgumentType.getDouble(ctx, "homeX"),
                                                                                                DoubleArgumentType.getDouble(ctx, "homeY"),
                                                                                                DoubleArgumentType.getDouble(ctx, "homeZ")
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
                                .then(Commands.argument("player", StringArgumentType.word())
                                        .then(Commands.argument("stance", StringArgumentType.word())
                                                .executes(ctx -> doStance(
                                                        ctx.getSource(), manager,
                                                        StringArgumentType.getString(ctx, "player"),
                                                        StringArgumentType.getString(ctx, "stance"),
                                                        null
                                                ))
                                                .then(Commands.argument("target", StringArgumentType.word())
                                                        .executes(ctx -> doStance(
                                                                ctx.getSource(), manager,
                                                                StringArgumentType.getString(ctx, "player"),
                                                                StringArgumentType.getString(ctx, "stance"),
                                                                StringArgumentType.getString(ctx, "target")
                                                        ))
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("detach")
                                .then(Commands.argument("player", StringArgumentType.word())
                                        .executes(ctx -> {
                                            String name = StringArgumentType.getString(ctx, "player");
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
                                .then(Commands.argument("player", StringArgumentType.word())
                                        .executes(ctx -> {
                                            String name = StringArgumentType.getString(ctx, "player");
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
