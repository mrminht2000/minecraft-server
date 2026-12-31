package dev.nguyenngocminh.mc1.humanai;

import com.mojang.brigadier.CommandDispatcher;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.Commands;
import net.minecraft.commands.arguments.BooleanArgument;
import net.minecraft.commands.arguments.DoubleArgument;
import net.minecraft.commands.arguments.FloatArgument;
import net.minecraft.commands.arguments.IntegerArgument;
import net.minecraft.commands.arguments.StringArgument;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.permissions.PermissionCheck;
import net.minecraft.server.permissions.Permissions;
import net.minecraft.world.phys.Vec3;

import java.util.Collection;
import java.util.stream.Collectors;

/**
 * Operator / RCON command interface (MC 26.4.1 argument wrappers):
 *   /humanai attach <player> <style> <stance> [homeX homeY homeZ]
 *   /humanai policy <player> <gappleHp> <critChance> <strafeFlip> <axeBreak> <usePearl> <antiPillar> <adaptLvl> [squadId]
 *   /humanai stance <player> <patrol|warning|hostile> [targetPlayer]
 *   /humanai trackbubble <host> <bubbleTag> <durationTicks>
 *   /humanai detach <player>
 *   /humanai status <player>
 *   /humanai list
 */
public final class HumanAiCommands {

    private static int spawnModeReply(CommandSourceStack source, String reply) {
        if (reply.startsWith("ERR")) { source.sendFailure(Component.literal(reply)); return 0; }
        source.sendSuccess(() -> Component.literal(reply), false);
        return 1;
    }

    private HumanAiCommands() {
    }

    private static int reply(CommandSourceStack source, String res) {
        source.sendSuccess(() -> Component.literal(res), false);
        return res.startsWith("ERR") ? 0 : 1;
    }

    /** The clicks in Bram's catalogue. Open to every player: they show things to him who clicks and cost nothing. */
    private static void registerCatalog(CommandDispatcher<CommandSourceStack> dispatcher, HumanAiManager manager) {
        BlueprintCatalog catalog = manager.getBuilderManager().catalog;
        dispatcher.register(Commands.literal("catalog")
                .then(Commands.literal("people").executes(ctx -> catalogClick(ctx.getSource(), catalog::askForPeople)))
                .then(Commands.literal("open")
                        .executes(ctx -> catalogClick(ctx.getSource(), p -> catalog.open(p, "")))
                        .then(Commands.argument("design", StringArgument.word())
                                .executes(ctx -> catalogClick(ctx.getSource(), p -> catalog.open(p, StringArgument.getString(ctx, "design"))))))
                .then(Commands.literal("pictures")
                        .then(Commands.argument("design", StringArgument.word())
                                .executes(ctx -> catalogClick(ctx.getSource(), p -> catalog.showPictures(p, StringArgument.getString(ctx, "design"))))))
                .then(Commands.literal("price")
                        .then(Commands.argument("design", StringArgument.word())
                                .executes(ctx -> catalogClick(ctx.getSource(), p -> catalog.price(p, StringArgument.getString(ctx, "design")))))));
    }

    /** The clicks in the list of an NPC's chests. Open to every player: {@link ChestDesk} looks up whose chests he may touch. */
    private static void registerChests(CommandDispatcher<CommandSourceStack> dispatcher, ChestDesk desk) {
        var chests = Commands.literal("chests")
                .executes(ctx -> catalogClick(ctx.getSource(), desk::overview))
                .then(Commands.literal("cancel").executes(ctx -> catalogClick(ctx.getSource(), desk::cancel)));
        for (String npc : ChestDesk.TYPES) { // names as literals: the game itself completes them
            var menu = Commands.literal(npc)
                    .executes(ctx -> catalogClick(ctx.getSource(), p -> desk.open(p, npc, 1)))
                    .then(Commands.literal("page").then(Commands.argument("page", IntegerArgument.integer(1))
                            .executes(ctx -> catalogClick(ctx.getSource(), p -> desk.open(p, npc, IntegerArgument.getInteger(ctx, "page"))))))
                    .then(Commands.literal("add").then(Commands.argument("role", StringArgument.word())
                            .executes(ctx -> catalogClick(ctx.getSource(), p -> desk.add(p, npc, StringArgument.getString(ctx, "role"))))));
            for (String action : java.util.List.of("find", "up", "change", "remove", "sure")) {
                menu.then(Commands.literal(action).then(Commands.argument("x", IntegerArgument.integer())
                        .then(Commands.argument("y", IntegerArgument.integer())
                                .then(Commands.argument("z", IntegerArgument.integer())
                                        .executes(ctx -> catalogClick(ctx.getSource(), p -> desk.act(p, npc, action, new net.minecraft.core.BlockPos(
                                                IntegerArgument.getInteger(ctx, "x"), IntegerArgument.getInteger(ctx, "y"), IntegerArgument.getInteger(ctx, "z")))))))));
            }
            chests.then(menu);
        }
        dispatcher.register(chests);
    }

    /** The tactics of hired fighters. Open to every player: {@link AllyDesk} checks who gives him orders. */
    private static void registerAllies(CommandDispatcher<CommandSourceStack> dispatcher, AllyDesk desk) {
        var ally = Commands.literal("ally").executes(ctx -> catalogClick(ctx.getSource(), desk::panel));
        for (String npc : ChestPanelPolicy.FIGHTERS) {
            var one = Commands.literal(npc).executes(ctx -> catalogClick(ctx.getSource(), desk::panel));
            for (H5CompanionPolicy.Tactic t : H5CompanionPolicy.Tactic.values()) {
                one.then(Commands.literal(t.name().toLowerCase(java.util.Locale.ROOT)).executes(ctx -> catalogClick(ctx.getSource(), p -> desk.set(p, npc, t))));
            }
            ally.then(one);
        }
        dispatcher.register(ally);
    }

    private static int catalogClick(CommandSourceStack source, java.util.function.Consumer<net.minecraft.server.level.ServerPlayer> click) {
        if (source.getPlayer() == null) return 0;
        click.accept(source.getPlayer());
        return 1;
    }

    public static void register(CommandDispatcher<CommandSourceStack> dispatcher, HumanAiManager manager) {
        registerCatalog(dispatcher, manager);
        registerChests(dispatcher, manager.getChestDesk());
        registerAllies(dispatcher, manager.allyDesk);
        dispatcher.register(
                Commands.literal("humanai")
                        .requires(Commands.hasPermission(new PermissionCheck.Require(Permissions.COMMANDS_GAMEMASTER)))
                        .then(Commands.literal("together")
                                .executes(ctx -> doReply(ctx.getSource(), "TOGETHER " + PlayTogether.on()))
                                .then(Commands.argument("on", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            PlayTogether.set(BooleanArgument.getBool(ctx, "on"));
                                            return doReply(ctx.getSource(), "TOGETHER " + PlayTogether.on());
                                        })))
                        .then(Commands.literal("eventkey")
                                .executes(ctx -> doReply(ctx.getSource(), "EVENTKEY " + PlayerEvents.KEY)))
                        .then(Commands.literal("people")
                                .then(Commands.literal("open").then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> reply(ctx.getSource(), manager.getBuilderManager().catalog.openPeople(
                                                manager.findOnlinePlayer(ctx.getSource().getServer(), StringArgument.getString(ctx, "player")))))))
                                .then(Commands.literal("add").then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("first", BooleanArgument.bool())
                                                .then(Commands.argument("page", StringArgument.greedyString())
                                                        .executes(ctx -> { // name | button | command | text, lines of the text parted by a slash
                                                            String[] part = StringArgument.getString(ctx, "page").split("\\|", 4);
                                                            return reply(ctx.getSource(), part.length < 4 ? "ERR bad_page" : manager.getBuilderManager().catalog.addPerson(
                                                                    manager.findOnlinePlayer(ctx.getSource().getServer(), StringArgument.getString(ctx, "player")),
                                                                    BooleanArgument.getBool(ctx, "first"),
                                                                    new BlueprintCatalog.Person(part[0], part[3].replace('/', '\n'), part[1], part[2])));
                                                        }))))))
                        .then(Commands.literal("spawntoggle")
                                .executes(ctx -> spawnModeReply(ctx.getSource(), manager.spawnControl.change(ctx.getSource().getServer(), "toggle")))
                                .then(Commands.argument("mode", StringArgument.word())
                                        .executes(ctx -> spawnModeReply(ctx.getSource(), manager.spawnControl.change(
                                                ctx.getSource().getServer(), StringArgument.getString(ctx, "mode"))))))
                        .then(Commands.literal("spawnack")
                                .then(Commands.argument("epoch", StringArgument.word())
                                        .executes(ctx -> spawnModeReply(ctx.getSource(), manager.spawnControl.acknowledge(
                                                ctx.getSource().getServer(), Long.parseLong(StringArgument.getString(ctx, "epoch")))))))
                        .then(Commands.literal("spawnnames")
                                .then(Commands.argument("names", StringArgument.word())
                                        .executes(ctx -> spawnModeReply(ctx.getSource(), manager.spawnControl.names(StringArgument.getString(ctx, "names"))))))
                        .then(Commands.literal("npccommand")
                                .then(Commands.argument("epoch", StringArgument.word())
                                        .then(Commands.argument("command", StringArgument.greedyString())
                                                .executes(ctx -> manager.spawnControl.execute(ctx.getSource(),
                                                        Long.parseLong(StringArgument.getString(ctx, "epoch")), StringArgument.getString(ctx, "command"))))))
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
                        .then(Commands.literal("policy")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("gappleHp", FloatArgument.floatArg(0.25f, 0.70f))
                                                .then(Commands.argument("critChance", FloatArgument.floatArg(0.10f, 0.70f))
                                                        .then(Commands.argument("strafeFlip", IntegerArgument.integer(8, 45))
                                                                .then(Commands.argument("axeBreak", BooleanArgument.bool())
                                                                        .then(Commands.argument("usePearl", BooleanArgument.bool())
                                                                                .then(Commands.argument("antiPillar", BooleanArgument.bool())
                                                                                        .then(Commands.argument("adaptLvl", IntegerArgument.integer(0, 10))
                                                                                                .executes(ctx -> doPolicy(
                                                                                                        ctx.getSource(), manager,
                                                                                                        StringArgument.getString(ctx, "player"),
                                                                                                        FloatArgument.getFloat(ctx, "gappleHp"),
                                                                                                        FloatArgument.getFloat(ctx, "critChance"),
                                                                                                        IntegerArgument.getInteger(ctx, "strafeFlip"),
                                                                                                        BooleanArgument.getBool(ctx, "axeBreak"),
                                                                                                        BooleanArgument.getBool(ctx, "usePearl"),
                                                                                                        BooleanArgument.getBool(ctx, "antiPillar"),
                                                                                                        IntegerArgument.getInteger(ctx, "adaptLvl"),
                                                                                                        ""
                                                                                                ))
                                                                                                .then(Commands.argument("squadId", StringArgument.word())
                                                                                                        .executes(ctx -> doPolicy(
                                                                                                                ctx.getSource(), manager,
                                                                                                                StringArgument.getString(ctx, "player"),
                                                                                                                FloatArgument.getFloat(ctx, "gappleHp"),
                                                                                                                FloatArgument.getFloat(ctx, "critChance"),
                                                                                                                IntegerArgument.getInteger(ctx, "strafeFlip"),
                                                                                                                BooleanArgument.getBool(ctx, "axeBreak"),
                                                                                                                BooleanArgument.getBool(ctx, "usePearl"),
                                                                                                                BooleanArgument.getBool(ctx, "antiPillar"),
                                                                                                                IntegerArgument.getInteger(ctx, "adaptLvl"),
                                                                                                                StringArgument.getString(ctx, "squadId")
                                                                                                        ))
                                                                                                )
                                                                                        )
                                                                                )
                                                                        )
                                                                )
                                                        )
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("policyex")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("cobweb", BooleanArgument.bool())
                                                .then(Commands.argument("waterMlg", BooleanArgument.bool())
                                                        .then(Commands.argument("windCharge", BooleanArgument.bool())
                                                                .then(Commands.argument("crossbow", BooleanArgument.bool())
                                                                        .then(Commands.argument("bait", BooleanArgument.bool())
                                                                                .then(Commands.argument("flank", FloatArgument.floatArg(0.0f, 1.0f))
                                                                                        .executes(ctx -> doPolicyEx(
                                                                                                ctx.getSource(), manager,
                                                                                                StringArgument.getString(ctx, "player"),
                                                                                                BooleanArgument.getBool(ctx, "cobweb"),
                                                                                                BooleanArgument.getBool(ctx, "waterMlg"),
                                                                                                BooleanArgument.getBool(ctx, "windCharge"),
                                                                                                BooleanArgument.getBool(ctx, "crossbow"),
                                                                                                BooleanArgument.getBool(ctx, "bait"),
                                                                                                FloatArgument.getFloat(ctx, "flank")
                                                                                        ))
                                                                                )
                                                                        )
                                                                )
                                                        )
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("companion")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .then(Commands.argument("mode", StringArgument.word())
                                                        .executes(ctx -> doCompanion(
                                                                ctx.getSource(), manager,
                                                                StringArgument.getString(ctx, "player"),
                                                                StringArgument.getString(ctx, "owner"),
                                                                StringArgument.getString(ctx, "mode")
                                                        ))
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
                                                                    + " adapt=" + st.policy.adaptationLevel
                                                                    + " axe=" + st.policy.axeShieldBreak
                                                                    + " pearl=" + st.policy.useEnderPearl
                                                                    + " pillar=" + st.policy.antiPillarBow
                                                                    + " squad=" + (st.policy.squadId.isEmpty() ? "none" : st.policy.squadId)
                                                                    + " target=" + (st.targetName != null ? st.targetName : "none")
                                                    ),
                                                    false
                                            );
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("cleanse")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String target = StringArgument.getString(ctx, "player");
                                            String res = manager.cleanseMainhandCurses(ctx.getSource().getServer(), target);
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("CLEANSED") ? 1 : 0;
                                        })
                                )
                        )
                        .then(Commands.literal("snapshot")
                                .executes(ctx -> {
                                    String res = manager.buildSnapshot(ctx.getSource().getServer(), 1);
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })
                                .then(Commands.argument("page", IntegerArgument.integer(1, 50))
                                        .executes(ctx -> {
                                            int page = IntegerArgument.getInteger(ctx, "page");
                                            String res = manager.buildSnapshot(ctx.getSource().getServer(), page);
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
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
                        .then(Commands.literal("merchant")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("villagerTag", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String vTag = StringArgument.getString(ctx, "villagerTag");
                                                    manager.bindMerchant(botName, vTag);
                                                    ctx.getSource().sendSuccess(
                                                            () -> Component.literal("Bound merchant FakePlayer " + botName + " -> " + vTag),
                                                            false
                                                    );
                                                    return 1;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("unmerchant")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String botName = StringArgument.getString(ctx, "player");
                                            manager.unbindMerchant(botName);
                                            ctx.getSource().sendSuccess(
                                                    () -> Component.literal("Unbound merchant FakePlayer " + botName),
                                                    false
                                            );
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("merchantprice")
                                .then(Commands.argument("villagerTag", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .then(Commands.argument("prices", StringArgument.word())
                                                        .executes(ctx -> doReply(ctx.getSource(), MerchantDesk.setQuote(
                                                                StringArgument.getString(ctx, "villagerTag"),
                                                                StringArgument.getString(ctx, "player"),
                                                                StringArgument.getString(ctx, "prices"), -1, 0, "")))
                                                        .then(Commands.argument("dealIndex", IntegerArgument.integer(0, 31))
                                                                .then(Commands.argument("dealPrice", IntegerArgument.integer(1, 64))
                                                                        .then(Commands.argument("dealToken", StringArgument.word())
                                                                                .executes(ctx -> doReply(ctx.getSource(), MerchantDesk.setQuote(
                                                                                        StringArgument.getString(ctx, "villagerTag"),
                                                                                        StringArgument.getString(ctx, "player"),
                                                                                        StringArgument.getString(ctx, "prices"),
                                                                                        IntegerArgument.getInteger(ctx, "dealIndex"),
                                                                                        IntegerArgument.getInteger(ctx, "dealPrice"),
                                                                                        StringArgument.getString(ctx, "dealToken"))))
                                                                        )
                                                                )
                                                        )
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("beds")
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .then(Commands.argument("radius", IntegerArgument.integer(1, 16))
                                                                .executes(ctx -> doReply(ctx.getSource(), MerchantDesk.listBeds(
                                                                        ctx.getSource().getLevel(),
                                                                        new net.minecraft.core.BlockPos(
                                                                                IntegerArgument.getInteger(ctx, "x"),
                                                                                IntegerArgument.getInteger(ctx, "y"),
                                                                                IntegerArgument.getInteger(ctx, "z")),
                                                                        IntegerArgument.getInteger(ctx, "radius"))))
                                                        )
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("merchantwalk")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String target = StringArgument.getString(ctx, "target");
                                                    boolean ok = manager.walkMerchantTo(ctx.getSource().getServer(), botName, target);
                                                    ctx.getSource().sendSuccess(
                                                            () -> Component.literal(ok ? "Merchant " + botName + " walking to " + target : "Could not walk " + botName),
                                                            false
                                                    );
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("walkto")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String target = StringArgument.getString(ctx, "target");
                                                    boolean ok = manager.walkNpcTo(ctx.getSource().getServer(), botName, target);
                                                    ctx.getSource().sendSuccess(
                                                            () -> Component.literal(ok ? "NPC " + botName + " pathfinding to " + target : "Could not pathfind " + botName),
                                                            false
                                                    );
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("wary")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("tricks", StringArgument.word())
                                                .executes(ctx -> {
                                                    boolean ok = manager.makeWary(ctx.getSource().getServer(),
                                                            StringArgument.getString(ctx, "player"), StringArgument.getString(ctx, "tricks"));
                                                    ctx.getSource().sendSuccess(() -> Component.literal(ok ? "WARY_OK" : "ERR unmanaged"), false);
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("arena")
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .then(Commands.argument("radius", IntegerArgument.integer(4, 96))
                                                                .executes(ctx -> doReply(ctx.getSource(), TrialArena.check(
                                                                        ctx.getSource().getLevel(),
                                                                        new net.minecraft.core.BlockPos(IntegerArgument.getInteger(ctx, "x"), IntegerArgument.getInteger(ctx, "y"), IntegerArgument.getInteger(ctx, "z")),
                                                                        Math.min(24, IntegerArgument.getInteger(ctx, "radius")))))
                                                                .then(Commands.argument("seconds", IntegerArgument.integer(0, 3600))
                                                                        .executes(ctx -> doReply(ctx.getSource(), TrialArena.hold(
                                                                                ctx.getSource().getLevel(),
                                                                                new net.minecraft.core.BlockPos(IntegerArgument.getInteger(ctx, "x"), IntegerArgument.getInteger(ctx, "y"), IntegerArgument.getInteger(ctx, "z")),
                                                                                IntegerArgument.getInteger(ctx, "radius"),
                                                                                IntegerArgument.getInteger(ctx, "seconds"))))
                                                                )
                                                        )
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("warn")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("ticks", IntegerArgument.integer(BigMovePolicy.MIN_WARN_TICKS, BigMovePolicy.MAX_WARN_TICKS))
                                                .then(Commands.argument("kind", StringArgument.word())
                                                        .executes(ctx -> {
                                                            String res = manager.warnBigMove(ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "player"),
                                                                    StringArgument.getString(ctx, "kind"),
                                                                    IntegerArgument.getInteger(ctx, "ticks"));
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("WARN_OK") ? 1 : 0;
                                                        })
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("shadowblink")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String target = StringArgument.getString(ctx, "target");
                                                    String res = manager.triggerShadowBlink(ctx.getSource().getServer(), botName, target);
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("SHADOWBLINK") ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("godhover")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String target = StringArgument.getString(ctx, "target");
                                                    boolean ok = manager.bindGodHover(ctx.getSource().getServer(), botName, target);
                                                    ctx.getSource().sendSuccess(
                                                            () -> Component.literal(ok ? "God " + botName + " hovering around " + target : "Could not hover " + botName),
                                                            false
                                                    );
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("godmode")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("mode", StringArgument.word())
                                                .then(Commands.argument("requester", StringArgument.word())
                                                        .executes(ctx -> {
                                                            String botName = StringArgument.getString(ctx, "player");
                                                            String mode = StringArgument.getString(ctx, "mode");
                                                            String req = StringArgument.getString(ctx, "requester");
                                                            String res = manager.setGodMode(ctx.getSource().getServer(), botName, mode, req);
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("GOD_MODE") ? 1 : 0;
                                                        })
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("godtalk")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("speaker", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String speaker = StringArgument.getString(ctx, "speaker");
                                                    boolean ok = manager.notifyGodTalk(ctx.getSource().getServer(), botName, speaker);
                                                    ctx.getSource().sendSuccess(() -> Component.literal(ok ? "GOD_TALK " + speaker : "GOD_TALK_IGNORED"), false);
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("godstatus")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String botName = StringArgument.getString(ctx, "player");
                                            String res = manager.getGodStatus(ctx.getSource().getServer(), botName);
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("ungod")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String botName = StringArgument.getString(ctx, "player");
                                            manager.unbindGodHover(botName);
                                            ctx.getSource().sendSuccess(
                                                    () -> Component.literal("Unbound god hover for " + botName),
                                                    false
                                            );
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("camp")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("type", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String type = StringArgument.getString(ctx, "type");
                                                    boolean ok = manager.buildCamp(ctx.getSource().getServer(), botName, type);
                                                    ctx.getSource().sendSuccess(
                                                            () -> Component.literal(ok ? "Built temp " + type + " camp for " + botName : "Skipped camp (near player build or unsafe ground)"),
                                                            false
                                                    );
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("clearcamp")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String botName = StringArgument.getString(ctx, "player");
                                            manager.clearCamp(botName);
                                            ctx.getSource().sendSuccess(
                                                    () -> Component.literal("Cleared temp camp for " + botName),
                                                    false
                                            );
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("emote")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("type", StringArgument.word())
                                                .then(Commands.argument("target", StringArgument.word())
                                                        .executes(ctx -> {
                                                            String botName = StringArgument.getString(ctx, "player");
                                                            String type = StringArgument.getString(ctx, "type");
                                                            String target = StringArgument.getString(ctx, "target");
                                                            boolean ok = manager.playEmote(ctx.getSource().getServer(), botName, type, target);
                                                            return ok ? 1 : 0;
                                                        })
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("look")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String target = StringArgument.getString(ctx, "target");
                                                    boolean ok = manager.lookAtPlayer(ctx.getSource().getServer(), botName, target);
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("quarry")
                                .then(Commands.argument("bot", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.setQuarry(ctx.getSource().getServer(),
                                                        StringArgument.getString(ctx, "bot"), StringArgument.getString(ctx, "player")))))))
                        .then(Commands.literal("weakness")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("type", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String type = StringArgument.getString(ctx, "type");
                                                    boolean ok = manager.setWeakness(botName, type);
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("duel")
                                .then(Commands.argument("botA", StringArgument.word())
                                        .then(Commands.argument("botB", StringArgument.word())
                                                .executes(ctx -> {
                                                    String a = StringArgument.getString(ctx, "botA");
                                                    String b = StringArgument.getString(ctx, "botB");
                                                    boolean ok = manager.startDuel(ctx.getSource().getServer(), a, b);
                                                    ctx.getSource().sendSuccess(
                                                            () -> Component.literal(ok ? "Started live PvP duel: " + a + " vs " + b : "Could not start duel"),
                                                            false
                                                    );
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("raid")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.setRaidTarget(
                                                        ctx.getSource().getServer(),
                                                        StringArgument.getString(ctx, "player"),
                                                        StringArgument.getString(ctx, "target"))))
                                        )
                                )
                        )
                        .then(Commands.literal("yield")
                                .then(Commands.argument("npc", StringArgument.word())
                                        .then(Commands.argument("percent", IntegerArgument.integer(0, 90))
                                                .executes(ctx -> reply(ctx.getSource(), manager.setYield(
                                                        StringArgument.getString(ctx, "npc"), IntegerArgument.getInteger(ctx, "percent")))))))
                        .then(Commands.literal("peaceful")
                                .then(Commands.argument("npc", StringArgument.word())
                                        .then(Commands.argument("on", BooleanArgument.bool())
                                                .executes(ctx -> reply(ctx.getSource(), manager.setPeaceful(
                                                        StringArgument.getString(ctx, "npc"), BooleanArgument.getBool(ctx, "on")))))))
                        .then(Commands.literal("endfight")
                                .then(Commands.argument("npc", StringArgument.word())
                                        .then(Commands.argument("reason", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.endFight(ctx.getSource().getServer(),
                                                        StringArgument.getString(ctx, "npc"), StringArgument.getString(ctx, "reason")))))))
                        .then(Commands.literal("race")
                                .then(Commands.literal("start")
                                        .then(Commands.argument("npc", StringArgument.word())
                                                .then(Commands.argument("player", StringArgument.word())
                                                        .executes(ctx -> reply(ctx.getSource(), manager.getRaces().start(ctx.getSource().getServer(),
                                                                StringArgument.getString(ctx, "npc"), StringArgument.getString(ctx, "player")))))))
                                .then(Commands.literal("stop")
                                        .executes(ctx -> reply(ctx.getSource(), manager.getRaces().stop("")))
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.getRaces().stop(
                                                        StringArgument.getString(ctx, "player")))))))
                        .then(Commands.literal("wreck")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> reply(ctx.getSource(), manager.getKestrelManager().findWreck(
                                                ctx.getSource().getServer(), StringArgument.getString(ctx, "player"))))))
                        .then(Commands.literal("mercy")
                                .then(Commands.literal("arm")
                                        .then(Commands.argument("npc", StringArgument.word())
                                                .then(Commands.argument("player", StringArgument.word())
                                                        .executes(ctx -> reply(ctx.getSource(), manager.getMercies().arm(
                                                                StringArgument.getString(ctx, "npc"),
                                                                StringArgument.getString(ctx, "player"))))
                                                )
                                        )
                                )
                                .then(Commands.literal("leave")
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.getMercies().end(
                                                        StringArgument.getString(ctx, "player"), true)))
                                        )
                                )
                                .then(Commands.literal("fight")
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.getMercies().end(
                                                        StringArgument.getString(ctx, "player"), false)))
                                        )
                                )
                        )
                        .then(Commands.literal("spar")
                                .then(Commands.literal("check")
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.getSpars().check(
                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "player"))))
                                        )
                                )
                                .then(Commands.literal("start")
                                        .then(Commands.argument("npc", StringArgument.word())
                                                .then(Commands.argument("player", StringArgument.word())
                                                        .executes(ctx -> reply(ctx.getSource(), manager.getSpars().start(
                                                                ctx.getSource().getServer(),
                                                                StringArgument.getString(ctx, "player"),
                                                                StringArgument.getString(ctx, "npc"))))
                                                        .then(Commands.argument("second", StringArgument.word())
                                                                .executes(ctx -> reply(ctx.getSource(), manager.getSpars().start(
                                                                        ctx.getSource().getServer(),
                                                                        StringArgument.getString(ctx, "player"),
                                                                        StringArgument.getString(ctx, "npc"),
                                                                        StringArgument.getString(ctx, "second"))))
                                                        )
                                                )
                                        )
                                )
                                .then(Commands.literal("stop")
                                        .executes(ctx -> reply(ctx.getSource(), manager.getSpars().stop("")))
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.getSpars().stop(
                                                        StringArgument.getString(ctx, "player"))))
                                        )
                                )
                        )
                        .then(Commands.literal("testtarget")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String target = StringArgument.getString(ctx, "target");
                                                    boolean ok = manager.setTestTarget(ctx.getSource().getServer(), botName, target);
                                                    ctx.getSource().sendSuccess(
                                                            () -> Component.literal(ok ? "Test target set: " + botName + " -> " + target : "ERR could_not_set_testtarget"),
                                                            false
                                                    );
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("mount")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("mountTag", StringArgument.word())
                                                .executes(ctx -> {
                                                    String botName = StringArgument.getString(ctx, "player");
                                                    String tag = StringArgument.getString(ctx, "mountTag");
                                                    boolean ok = manager.mountBot(ctx.getSource().getServer(), botName, tag);
                                                    return ok ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("unmount")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String botName = StringArgument.getString(ctx, "player");
                                            manager.clearMount(ctx.getSource().getServer(), botName);
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("biome")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String targetName = StringArgument.getString(ctx, "player");
                                            ServerPlayer target = null;
                                            for (ServerPlayer sp : ctx.getSource().getServer().getPlayerList().getPlayers()) {
                                                if (sp.getScoreboardName().equalsIgnoreCase(targetName)) {
                                                    target = sp;
                                                    break;
                                                }
                                            }
                                            if (target == null) {
                                                ctx.getSource().sendFailure(Component.literal("BIOME unknown"));
                                                return 0;
                                            }
                                            String biomeId = target.level().getBiome(target.blockPosition())
                                                    .unwrapKey()
                                                    .map(k -> k.identifier().toString())
                                                    .orElse("minecraft:plains");
                                            ctx.getSource().sendSuccess(
                                                    () -> Component.literal("BIOME " + biomeId),
                                                    false
                                            );
                                            return 1;
                                        })
                                )
                        )
                        .then(Commands.literal("godtrail")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("tx", FloatArgument.floatArg())
                                                .then(Commands.argument("tz", FloatArgument.floatArg())
                                                        .then(Commands.argument("label", StringArgument.word())
                                                                .executes(ctx -> {
                                                                    String pName = StringArgument.getString(ctx, "player");
                                                                    float tx = FloatArgument.getFloat(ctx, "tx");
                                                                    float tz = FloatArgument.getFloat(ctx, "tz");
                                                                    String label = StringArgument.getString(ctx, "label");
                                                                    boolean ok = manager.startGodTrail(ctx.getSource().getServer(), pName, tx, tz, label);
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(ok ? "TRAIL_STARTED " + pName : "TRAIL_FAILED"), false);
                                                                    return ok ? 1 : 0;
                                                                })
                                                        )
                                                )
                                        )
                                )
                        )
                        .then(Commands.literal("recall")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = manager.recallPlayerToRespawn(ctx.getSource().getServer(), StringArgument.getString(ctx, "player"));
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("RECALLED") ? 1 : 0;
                                        })
                                )
                        )
                        .then(Commands.literal("mend")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("pct", FloatArgument.floatArg(0.05f, 1.0f))
                                                .executes(ctx -> {
                                                    String res = manager.mendHeldItem(
                                                            ctx.getSource().getServer(),
                                                            StringArgument.getString(ctx, "player"),
                                                            FloatArgument.getFloat(ctx, "pct")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("MENDED") ? 1 : 0;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("combatcheck")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("windowSec", IntegerArgument.integer(1, 120))
                                                .executes(ctx -> {
                                                    String res = manager.checkPlayerCombat(
                                                            ctx.getSource().getServer(),
                                                            StringArgument.getString(ctx, "player"),
                                                            IntegerArgument.getInteger(ctx, "windowSec")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return 1;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("secondwind")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                                .executes(ctx -> {
                                                    String pName = StringArgument.getString(ctx, "player");
                                                    boolean en = BooleanArgument.getBool(ctx, "enabled");
                                                    manager.setSecondWind(pName, en);
                                                    ctx.getSource().sendSuccess(() -> Component.literal("SECOND_WIND " + pName + " " + en), false);
                                                    return 1;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("builder")
                                .then(Commands.literal("flag")
                                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                                .executes(ctx -> {
                                                    boolean en = BooleanArgument.getBool(ctx, "enabled");
                                                    manager.getBuilderManager().setBramContractV2Enabled(en);
                                                    ctx.getSource().sendSuccess(() -> Component.literal("BRAM_V2_FLAG=" + en), false);
                                                    return 1;
                                                })
                                        )
                                )
                                .then(Commands.literal("opfree")
                                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                                .executes(ctx -> {
                                                    boolean en = BooleanArgument.getBool(ctx, "enabled");
                                                    manager.getBuilderManager().setOperatorsBuildFree(en);
                                                    return reply(ctx.getSource(), "BRAM_OP_FREE=" + en);
                                                })
                                        )
                                )
                                .then(Commands.literal("marker")
                                        .then(Commands.argument("player", StringArgument.word())
                                                .then(Commands.argument("which", StringArgument.word())
                                                        .executes(ctx -> {
                                                            String res = manager.getBuilderManager().setMarker(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "player"),
                                                                    StringArgument.getString(ctx, "which")
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        })
                                                )
                                        )
                                )
                                .then(Commands.literal("box")
                                        .then(Commands.argument("player", StringArgument.word())
                                                .then(Commands.argument("radiusXZ", IntegerArgument.integer(2, 47))
                                                        .then(Commands.argument("heightUp", IntegerArgument.integer(3, 18))
                                                                .executes(ctx -> {
                                                                    String res = manager.getBuilderManager().setCenteredBox(
                                                                            ctx.getSource().getServer(),
                                                                            StringArgument.getString(ctx, "player"),
                                                                            IntegerArgument.getInteger(ctx, "radiusXZ"),
                                                                            IntegerArgument.getInteger(ctx, "heightUp")
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })
                                                        )
                                                )
                                        )
                                )
                                .then(Commands.literal("list")
                                        .executes(ctx -> {
                                            String res = manager.getBuilderManager().listAllBlueprints();
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        })
                                )
                                .then(Commands.literal("save")
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .then(Commands.argument("name", StringArgument.word())
                                                        .executes(ctx -> {
                                                            String res = manager.getBuilderManager().saveSelectionAsBlueprint(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "owner"),
                                                                    StringArgument.getString(ctx, "name")
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        })
                                                )
                                        )
                                )
                                .then(Commands.literal("delete")
                                        .then(Commands.argument("name", StringArgument.word())
                                                .executes(ctx -> {
                                                    ServerPlayer caller = ctx.getSource().getPlayer();
                                                    String requester = (caller != null) ? caller.getScoreboardName() : null;
                                                    String res = manager.getBuilderManager().deleteSavedBlueprint(
                                                            StringArgument.getString(ctx, "name"), requester
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })
                                                .then(Commands.argument("requester", StringArgument.word())
                                                        .executes(ctx -> {
                                                            String res = manager.getBuilderManager().deleteSavedBlueprint(
                                                                    StringArgument.getString(ctx, "name"),
                                                                    StringArgument.getString(ctx, "requester")
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        })
                                                )
                                        )
                                )
                                .then(Commands.literal("estimate")
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .then(Commands.argument("mode", StringArgument.word())
                                                        .then(Commands.argument("blueprint", StringArgument.word())
                                                                .executes(ctx -> {
                                                                    String res = manager.getBuilderManager().estimateJob(
                                                                            ctx.getSource().getServer(),
                                                                            StringArgument.getString(ctx, "owner"),
                                                                            StringArgument.getString(ctx, "mode"),
                                                                            StringArgument.getString(ctx, "blueprint"),
                                                                            "north"
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })
                                                                .then(Commands.argument("rotation", StringArgument.word())
                                                                        .executes(ctx -> {
                                                                            String res = manager.getBuilderManager().estimateJob(
                                                                                    ctx.getSource().getServer(),
                                                                                    StringArgument.getString(ctx, "owner"),
                                                                                    StringArgument.getString(ctx, "mode"),
                                                                                    StringArgument.getString(ctx, "blueprint"),
                                                                                    StringArgument.getString(ctx, "rotation")
                                                                            );
                                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                            return res.startsWith("ERR") ? 0 : 1;
                                                                        })
                                                                )
                                                        )
                                                )
                                        )
                                )
                                .then(Commands.literal("start")
                                        .then(Commands.argument("bot", StringArgument.word())
                                                .then(Commands.argument("owner", StringArgument.word())
                                                        .then(Commands.argument("mode", StringArgument.word())
                                                                .then(Commands.argument("tier", StringArgument.word())
                                                                        .then(Commands.argument("blueprint", StringArgument.word())
                                                                                .executes(ctx -> {
                                                                                    String res = manager.getBuilderManager().startJob(
                                                                                            ctx.getSource().getServer(),
                                                                                            StringArgument.getString(ctx, "bot"),
                                                                                            StringArgument.getString(ctx, "owner"),
                                                                                            StringArgument.getString(ctx, "mode"),
                                                                                            StringArgument.getString(ctx, "tier"),
                                                                                            StringArgument.getString(ctx, "blueprint"),
                                                                                            "north"
                                                                                    );
                                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                                })
                                                                                .then(Commands.argument("rotation", StringArgument.word())
                                                                                        .executes(ctx -> {
                                                                                            String res = manager.getBuilderManager().startJob(
                                                                                                    ctx.getSource().getServer(),
                                                                                                    StringArgument.getString(ctx, "bot"),
                                                                                                    StringArgument.getString(ctx, "owner"),
                                                                                                    StringArgument.getString(ctx, "mode"),
                                                                                                    StringArgument.getString(ctx, "tier"),
                                                                                                    StringArgument.getString(ctx, "blueprint"),
                                                                                                    StringArgument.getString(ctx, "rotation")
                                                                                            );
                                                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                                            return res.startsWith("ERR") ? 0 : 1;
                                                                                        })
                                                                                        .then(Commands.literal("free")
                                                                                                .then(Commands.argument("price", IntegerArgument.integer(0, 100000))
                                                                                                .executes(ctx -> doReply(ctx.getSource(), manager.getBuilderManager().startFreeJob(
                                                                                                        ctx.getSource().getServer(),
                                                                                                        StringArgument.getString(ctx, "bot"),
                                                                                                        StringArgument.getString(ctx, "owner"),
                                                                                                        StringArgument.getString(ctx, "mode"),
                                                                                                        StringArgument.getString(ctx, "tier"),
                                                                                                        StringArgument.getString(ctx, "blueprint"),
                                                                                                        StringArgument.getString(ctx, "rotation"),
                                                                                                        IntegerArgument.getInteger(ctx, "price")
                                                                                                )))))
                                                                                        .then(Commands.argument("fee", IntegerArgument.integer(1, 100000))
                                                                                                .then(Commands.argument("fromPack", BooleanArgument.bool())
                                                                                                        .executes(ctx -> doReply(ctx.getSource(), manager.getBuilderManager().startPaidJob(
                                                                                                                ctx.getSource().getServer(),
                                                                                                                StringArgument.getString(ctx, "bot"),
                                                                                                                StringArgument.getString(ctx, "owner"),
                                                                                                                StringArgument.getString(ctx, "mode"),
                                                                                                                StringArgument.getString(ctx, "tier"),
                                                                                                                StringArgument.getString(ctx, "blueprint"),
                                                                                                                StringArgument.getString(ctx, "rotation"),
                                                                                                                IntegerArgument.getInteger(ctx, "fee"),
                                                                                                                BooleanArgument.getBool(ctx, "fromPack")
                                                                                                        )))))
                                                                                )
                                                                        )
                                                                )
                                                        )
                                                )
                                        )
                                )
                                .then(Commands.literal("resume")
                                        .then(Commands.argument("bot", StringArgument.word())
                                                .executes(ctx -> {
                                                    String res = manager.getBuilderManager().resumeJob(StringArgument.getString(ctx, "bot"));
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })
                                        )
                                )
                                .then(Commands.literal("cancel")
                                        .then(Commands.argument("bot", StringArgument.word())
                                                .executes(ctx -> {
                                                    int unbuilt = manager.getBuilderManager().cancelPaidJob(ctx.getSource().getServer(), StringArgument.getString(ctx, "bot"));
                                                    ctx.getSource().sendSuccess(() -> Component.literal("CANCELLED unbuilt=" + unbuilt), false);
                                                    return 1 + unbuilt; // the caller refunds this share; 1 alone means nothing
                                                })
                                        )
                                )
                                .then(Commands.literal("pause")
                                        .then(Commands.argument("bot", StringArgument.word())
                                                .executes(ctx -> {
                                                    String res = manager.getBuilderManager().pauseJob(StringArgument.getString(ctx, "bot"));
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })
                                        )
                                )
                                .then(Commands.literal("supply")
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.getBuilderManager().setSupplyChest(
                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "owner"), false)))
                                                .then(Commands.literal("also")
                                                        .executes(ctx -> reply(ctx.getSource(), manager.getBuilderManager().setSupplyChest(
                                                                ctx.getSource().getServer(), StringArgument.getString(ctx, "owner"), true))))
                                        )
                                )
                                .then(Commands.literal("catalog")
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .then(Commands.argument("cedric", IntegerArgument.integer(0, 100))
                                                        .executes(ctx -> doReply(ctx.getSource(), manager.getBuilderManager().catalog.give(
                                                                manager.findOnlinePlayer(ctx.getSource().getServer(), StringArgument.getString(ctx, "owner")),
                                                                IntegerArgument.getInteger(ctx, "cedric"), "")))
                                                        .then(Commands.argument("filter", StringArgument.greedyString())
                                                                .executes(ctx -> doReply(ctx.getSource(), manager.getBuilderManager().catalog.give(
                                                                        manager.findOnlinePlayer(ctx.getSource().getServer(), StringArgument.getString(ctx, "owner")),
                                                                        IntegerArgument.getInteger(ctx, "cedric"), StringArgument.getString(ctx, "filter")))))))
                                )
                                .then(Commands.literal("clearcamps")
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .executes(ctx -> doReply(ctx.getSource(), manager.getBuilderManager().clearCampsNear(
                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "owner"))))
                                        )
                                )
                                .then(Commands.literal("missing")
                                        .then(Commands.argument("bot", StringArgument.word())
                                                .executes(ctx -> {
                                                    String res = manager.getBuilderManager().missingForJob(
                                                            ctx.getSource().getServer(), StringArgument.getString(ctx, "bot")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })
                                        )
                                )
                                .then(Commands.literal("outline")
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .executes(ctx -> {
                                                    String res = manager.getBuilderManager().showOutline(
                                                            ctx.getSource().getServer(), StringArgument.getString(ctx, "owner")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })
                                        )
                                )
                                .then(Commands.literal("status")
                                        .then(Commands.argument("bot", StringArgument.word())
                                                .executes(ctx -> {
                                                    String res = manager.getBuilderManager().getStatus(StringArgument.getString(ctx, "bot"));
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return 1;
                                                })
                                        )
                                )
                                .then(Commands.literal("audit")
                                        .then(Commands.argument("bot", StringArgument.word())
                                                .executes(ctx -> {
                                                    String res = manager.getBuilderManager().auditJob(StringArgument.getString(ctx, "bot"));
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return 1;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("list")
                                .executes(ctx -> {
                                    Collection<HumanAiState> all = manager.listStates();
                                    String summary = all.isEmpty()
                                            ? "none"
                                            : all.stream()
                                            .map(s -> s.botName + "(" + s.style.name() + "/" + s.stance.name() + "/A" + s.policy.adaptationLevel + ")")
                                            .collect(Collectors.joining(", "));
                                    ctx.getSource().sendSuccess(
                                            () -> Component.literal("Active humanai bots (" + all.size() + "): " + summary),
                                            false
                                    );
                                    return all.size();
                                })
                        )
                        .then(Commands.literal("activity")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String name = StringArgument.getString(ctx, "player");
                                            String res = manager.getPlayerActivitySummary(ctx.getSource().getServer(), name);
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        })
                                )
                        )
                        .then(Commands.literal("afk")
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("mode", StringArgument.word())
                                                .executes(ctx -> {
                                                    String name = StringArgument.getString(ctx, "player");
                                                    String mode = StringArgument.getString(ctx, "mode").trim().toLowerCase();
                                                    boolean enable = mode.equals("on") || mode.equals("true") || mode.equals("1");
                                                    String res = manager.toggleManualAfk(ctx.getSource().getServer(), name, enable);
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })
                                        )
                                )
                        )
                        .then(Commands.literal("notechat")
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String name = StringArgument.getString(ctx, "player");
                                            manager.notePlayerChat(ctx.getSource().getServer(), name);
                                            ctx.getSource().sendSuccess(() -> Component.literal("OK"), false);
                                            return 1;
                                        })
                                )
                        )
                        .then(buildWorkerCommand(manager))
                        .then(buildMiraCommand(manager))
                        .then(buildTomasCommand(manager))
                        .then(buildOdetteCommand(manager))
                        .then(buildDorinCommand(manager))
                        .then(buildKestrelCommand(manager))
                        .then(buildCompanionV2Command(manager))
        );
    }

    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildCompanionV2Command(HumanAiManager manager) {
        return Commands.literal("companionv2")
                .then(Commands.literal("tactic")
                        .then(Commands.argument("bot", StringArgument.word())
                                .then(Commands.argument("tactic", StringArgument.word())
                                        .executes(ctx -> reply(ctx.getSource(), manager.setCompanionTactic(
                                                StringArgument.getString(ctx, "bot"), StringArgument.getString(ctx, "tactic")))))))
                .then(Commands.literal("tactics")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> {
                                    var sp = manager.findOnlinePlayer(ctx.getSource().getServer(), StringArgument.getString(ctx, "player"));
                                    if (sp != null) manager.allyDesk.panel(sp);
                                    return reply(ctx.getSource(), sp == null ? "ERR player_offline" : "TACTICS shown");
                                })))
                .then(Commands.literal("funds")
                        .then(Commands.argument("owner", StringArgument.word())
                                .executes(ctx -> reply(ctx.getSource(), manager.getWorkerManager().fighterFunds(
                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "owner"))))))
                .then(Commands.literal("paychest")
                        .then(Commands.argument("owner", StringArgument.word())
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            var sp = manager.findOnlinePlayer(ctx.getSource().getServer(), StringArgument.getString(ctx, "player"));
                                            var seen = sp == null ? null : WorkerContractManager.blockInSight(sp);
                                            var chest = seen == null ? null : MiraStorageManager.chestBehind(sp.level(), seen);
                                            return reply(ctx.getSource(), sp == null ? "ERR player_offline"
                                                    : !WorkerContractManager.isUsableChest(sp.level(), chest) ? "ERR no_chest_in_sight"
                                                    : manager.getWorkerManager().setFighterPay(ctx.getSource().getServer(), StringArgument.getString(ctx, "owner"),
                                                            sp.level().dimension().identifier().toString(), chest));
                                        }))))
                .then(Commands.literal("charge")
                        .then(Commands.argument("owner", StringArgument.word())
                                .then(Commands.argument("fee", IntegerArgument.integer(1, 100_000))
                                        .then(Commands.argument("key", StringArgument.word())
                                                .executes(ctx -> reply(ctx.getSource(), manager.getWorkerManager().chargeFighterPay(
                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "owner"),
                                                        IntegerArgument.getInteger(ctx, "fee"), StringArgument.getString(ctx, "key"))))))))
                .then(Commands.literal("flag")
                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                .executes(ctx -> {
                                    String res = manager.setCompanionV2Flag(BooleanArgument.getBool(ctx, "enabled"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("config")
                        .then(Commands.argument("bot", StringArgument.word())
                                .then(Commands.argument("owner", StringArgument.word())
                                        .then(Commands.argument("role", StringArgument.word())
                                                .then(Commands.argument("tier", StringArgument.word())
                                                        .then(Commands.argument("gearTier", IntegerArgument.integer(1, 10))
                                                                .then(Commands.argument("mode", StringArgument.word())
                                                                        .executes(ctx -> {
                                                                            String res = manager.configureCompanionV2(
                                                                                    ctx.getSource().getServer(),
                                                                                    StringArgument.getString(ctx, "bot"),
                                                                                    StringArgument.getString(ctx, "owner"),
                                                                                    StringArgument.getString(ctx, "role"),
                                                                                    StringArgument.getString(ctx, "tier"),
                                                                                    IntegerArgument.getInteger(ctx, "gearTier"),
                                                                                    StringArgument.getString(ctx, "mode")
                                                                            );
                                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                            return res.startsWith("ERR") ? 0 : 1;
                                                                        }))))))))
                .then(Commands.literal("gear")
                        .then(Commands.argument("bot", StringArgument.word())
                                .then(Commands.argument("tier", StringArgument.word())
                                        .then(Commands.argument("gearTier", IntegerArgument.integer(1, 10))
                                                .executes(ctx -> {
                                                    String res = manager.upgradeCompanionGear(
                                                            ctx.getSource().getServer(),
                                                            StringArgument.getString(ctx, "bot"),
                                                            StringArgument.getString(ctx, "tier"),
                                                            IntegerArgument.getInteger(ctx, "gearTier")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })))))
                .then(Commands.literal("level")
                        .then(Commands.argument("bot", StringArgument.word())
                                .then(Commands.argument("level", IntegerArgument.integer(1, H5CompanionPolicy.MAX_LEVEL))
                                        .executes(ctx -> {
                                            String res = manager.setCompanionLevel(
                                                    StringArgument.getString(ctx, "bot"),
                                                    IntegerArgument.getInteger(ctx, "level")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("status")
                        .then(Commands.argument("bot", StringArgument.word())
                                .executes(ctx -> {
                                    String res = manager.companionV2Status(StringArgument.getString(ctx, "bot"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })));
    }

    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildKestrelCommand(HumanAiManager manager) {
        KestrelScoutManager km = manager.getKestrelManager();
        return Commands.literal("kestrel")
                .then(Commands.literal("flag")
                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                .executes(ctx -> {
                                    String res = km.setFlag(BooleanArgument.getBool(ctx, "enabled"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("setaffinity")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("value", IntegerArgument.integer(0, 500))
                                        .executes(ctx -> {
                                            String res = km.setAffinity(
                                                    StringArgument.getString(ctx, "player"),
                                                    IntegerArgument.getInteger(ctx, "value")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        }))))
                .then(Commands.literal("affinity")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> {
                                    String res = km.affinityLine(StringArgument.getString(ctx, "player"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("dispatchguide")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("tx", IntegerArgument.integer())
                                        .then(Commands.argument("ty", IntegerArgument.integer())
                                                .then(Commands.argument("tz", IntegerArgument.integer())
                                                        .then(Commands.argument("paid", IntegerArgument.integer(0, 100))
                                                                .executes(ctx -> {
                                                                    String res = km.dispatchGuideToCoords(
                                                                            ctx.getSource().getServer(),
                                                                            StringArgument.getString(ctx, "player"),
                                                                            IntegerArgument.getInteger(ctx, "tx"),
                                                                            IntegerArgument.getInteger(ctx, "ty"),
                                                                            IntegerArgument.getInteger(ctx, "tz"),
                                                                            IntegerArgument.getInteger(ctx, "paid")
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })))))))
                .then(Commands.literal("spawnmount")
                        .then(Commands.argument("bot", StringArgument.word())
                                .executes(ctx -> {
                                    String res = km.spawnProtectedMount(
                                            ctx.getSource().getServer(),
                                            StringArgument.getString(ctx, "bot")
                                    );
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("dispatch")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("service", StringArgument.word())
                                        .then(Commands.argument("target", StringArgument.string())
                                                .then(Commands.argument("hasAdv", BooleanArgument.bool())
                                                        .then(Commands.argument("hasElytra", BooleanArgument.bool())
                                                                .then(Commands.argument("paid", IntegerArgument.integer(0, 100))
                                                                        .executes(ctx -> {
                                                                            String res = km.dispatchTrip(
                                                                                    ctx.getSource().getServer(),
                                                                                    StringArgument.getString(ctx, "player"),
                                                                                    StringArgument.getString(ctx, "service"),
                                                                                    StringArgument.getString(ctx, "target"),
                                                                                    BooleanArgument.getBool(ctx, "hasAdv"),
                                                                                    BooleanArgument.getBool(ctx, "hasElytra"),
                                                                                    IntegerArgument.getInteger(ctx, "paid")
                                                                            );
                                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                            return res.startsWith("ERR") ? 0 : 1;
                                                                        }))))))))
                .then(Commands.literal("cancel")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = km.cancelTrip(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("status")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = km.statusLine(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("complete")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = km.forceCompleteTrip(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("list")
                        .executes(ctx -> {
                            String res = km.listTrips();
                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                            return 1;
                        }));
    }

    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildDorinCommand(HumanAiManager manager) {
        DorinMinerManager dm = manager.getDorinManager();
        return Commands.literal("dorin")
                .then(Commands.literal("flag")
                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                .executes(ctx -> {
                                    boolean enabled = BooleanArgument.getBool(ctx, "enabled");
                                    String res = dm.setFlag(enabled);
                                    manager.getWorkerManager().setTypeEnabled(ctx.getSource().getServer(), "dorin", enabled);
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("synccfg")
                        .then(Commands.argument("spec", StringArgument.greedyString())
                                .executes(ctx -> {
                                    String res = dm.syncConfig(StringArgument.getString(ctx, "spec"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("setstart")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .executes(ctx -> {
                                                            String res = dm.setStartPos(
                                                                    StringArgument.getString(ctx, "id"),
                                                                    new net.minecraft.core.BlockPos(
                                                                            IntegerArgument.getInteger(ctx, "x"),
                                                                            IntegerArgument.getInteger(ctx, "y"),
                                                                            IntegerArgument.getInteger(ctx, "z")
                                                                    )
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        }))))))
                .then(Commands.literal("setoutput")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .executes(ctx -> {
                                                            String res = dm.setOutputChest(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "id"),
                                                                    new net.minecraft.core.BlockPos(
                                                                            IntegerArgument.getInteger(ctx, "x"),
                                                                            IntegerArgument.getInteger(ctx, "y"),
                                                                            IntegerArgument.getInteger(ctx, "z")
                                                                    )
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        }))))))
                .then(Commands.literal("setsupply")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .executes(ctx -> {
                                                            String res = dm.setSupplyChest(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "id"),
                                                                    new net.minecraft.core.BlockPos(
                                                                            IntegerArgument.getInteger(ctx, "x"),
                                                                            IntegerArgument.getInteger(ctx, "y"),
                                                                            IntegerArgument.getInteger(ctx, "z")
                                                                    )
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        }))))))
                .then(Commands.literal("addsegment")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("type", StringArgument.word())
                                        .then(Commands.argument("dir", StringArgument.word())
                                                .then(Commands.argument("length", IntegerArgument.integer(1, 1024))
                                                        .then(Commands.argument("profile", StringArgument.word())
                                                                .executes(ctx -> {
                                                                    String res = dm.addSegment(
                                                                            StringArgument.getString(ctx, "id"),
                                                                            StringArgument.getString(ctx, "type"),
                                                                            StringArgument.getString(ctx, "dir"),
                                                                            IntegerArgument.getInteger(ctx, "length"),
                                                                            StringArgument.getString(ctx, "profile")
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })))))))
                .then(Commands.literal("clearsegments")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = dm.clearSegments(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("mineores")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("allow", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            String res = dm.setMineOres(
                                                    StringArgument.getString(ctx, "id"),
                                                    BooleanArgument.getBool(ctx, "allow")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("discardcobble")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("discard", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            String res = dm.setDiscardCobble(
                                                    StringArgument.getString(ctx, "id"),
                                                    BooleanArgument.getBool(ctx, "discard")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("approvebell")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("approved", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            String res = dm.setBellApproved(
                                                    StringArgument.getString(ctx, "id"),
                                                    BooleanArgument.getBool(ctx, "approved")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(buildCaveCommand(manager.getCaveManager()))
                .then(Commands.literal("start")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = dm.startContract(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("status")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = dm.statusLine(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })));
    }

    private static int startCave(com.mojang.brigadier.context.CommandContext<CommandSourceStack> ctx, DorinCaveManager cave, String with) {
        return doReply(ctx.getSource(), cave.start(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"),
                IntegerArgument.getInteger(ctx, "minutes"), IntegerArgument.getInteger(ctx, "fee"), BooleanArgument.getBool(ctx, "paid"), with));
    }

    /** `cave start <id> <minutes> <fee> <paid> [with]`: paid = the director already took the fee from the pack of him who asked. */
    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildCaveCommand(DorinCaveManager cave) {
        return Commands.literal("cave")
                .then(Commands.literal("start")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("minutes", IntegerArgument.integer(1, CavePolicy.MAX_MINUTES))
                                        .then(Commands.argument("fee", IntegerArgument.integer(1, 10_000))
                                                .then(Commands.argument("paid", BooleanArgument.bool())
                                                        .executes(ctx -> startCave(ctx, cave, null))
                                                        .then(Commands.argument("with", StringArgument.word())
                                                                .executes(ctx -> startCave(ctx, cave, StringArgument.getString(ctx, "with")))))))))
                .then(Commands.literal("do")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("order", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = cave.order(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "id"),
                                                    StringArgument.getString(ctx, "order")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("status")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = cave.statusLine(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })));
    }

    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildOdetteCommand(HumanAiManager manager) {
        OdetteBrokerManager om = manager.getOdetteManager();
        return Commands.literal("odette")
                .then(Commands.literal("move")
                        .then(Commands.literal("begin")
                                .then(Commands.argument("id", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> doReply(ctx.getSource(), manager.getVillagerMoves().begin(
                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "id"),
                                                        StringArgument.getString(ctx, "player")))))))
                        .then(Commands.literal("quote")
                                .then(Commands.argument("id", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> doReply(ctx.getSource(), manager.getVillagerMoves().quote(
                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "id"),
                                                        StringArgument.getString(ctx, "player")))))))
                        .then(Commands.literal("cancel")
                                .then(Commands.argument("id", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> doReply(ctx.getSource(), manager.getVillagerMoves().cancel(
                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "id"),
                                                        StringArgument.getString(ctx, "player")))))))
                        .then(Commands.literal("start")
                                .then(Commands.argument("id", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .then(Commands.argument("fee", IntegerArgument.integer(1, 100000))
                                                        .then(Commands.argument("paid", BooleanArgument.bool())
                                                                .executes(ctx -> doReply(ctx.getSource(), manager.getVillagerMoves().start(
                                                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "id"),
                                                                        StringArgument.getString(ctx, "player"), IntegerArgument.getInteger(ctx, "fee"),
                                                                        BooleanArgument.getBool(ctx, "paid"))))))))))
                .then(Commands.literal("flag")
                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                .executes(ctx -> {
                                    boolean enabled = BooleanArgument.getBool(ctx, "enabled");
                                    String res = om.setFlag(enabled);
                                    manager.getWorkerManager().setTypeEnabled(ctx.getSource().getServer(), "odette", enabled);
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("synccfg")
                        .then(Commands.argument("spec", StringArgument.greedyString())
                                .executes(ctx -> {
                                    String res = om.syncConfig(StringArgument.getString(ctx, "spec"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("checkencounter")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.checkEncounter(ctx.getSource().getServer(), StringArgument.getString(ctx, "player"), false);
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })
                                .then(Commands.argument("force", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            String res = om.checkEncounter(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "player"),
                                                    BooleanArgument.getBool(ctx, "force")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        }))))
                .then(Commands.literal("checkencounter_test")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("force", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            String res = om.checkEncounterForOpTest(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "player"),
                                                    BooleanArgument.getBool(ctx, "force")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        }))))
                .then(Commands.literal("testhostilekill")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.testHostileKillNearPlayer(
                                            ctx.getSource().getServer(),
                                            StringArgument.getString(ctx, "player")
                                    );
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("cooldown")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("kind", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = om.setCooldown(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "player"),
                                                    StringArgument.getString(ctx, "kind")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        }))))
                .then(Commands.literal("addstock")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .executes(ctx -> {
                                                            String res = om.addStockChest(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "id"),
                                                                    new net.minecraft.core.BlockPos(
                                                                            IntegerArgument.getInteger(ctx, "x"),
                                                                            IntegerArgument.getInteger(ctx, "y"),
                                                                            IntegerArgument.getInteger(ctx, "z")
                                                                    )
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        }))))))
                .then(Commands.literal("allow")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("item", StringArgument.string())
                                        .then(Commands.argument("reserve", IntegerArgument.integer(0, 100000))
                                                .executes(ctx -> {
                                                    String res = om.allowItem(
                                                            StringArgument.getString(ctx, "id"),
                                                            StringArgument.getString(ctx, "item"),
                                                            IntegerArgument.getInteger(ctx, "reserve")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })))))
                .then(Commands.literal("revoke")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("item", StringArgument.string())
                                        .executes(ctx -> {
                                            String res = om.revokeItem(
                                                    StringArgument.getString(ctx, "id"),
                                                    StringArgument.getString(ctx, "item")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("reported")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.markReported(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("maxprice")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("pct", IntegerArgument.integer(100, 500))
                                        .executes(ctx -> {
                                            String res = om.setMaxPricePct(
                                                    StringArgument.getString(ctx, "id"),
                                                    IntegerArgument.getInteger(ctx, "pct")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("start")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.startContract(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("status")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.statusLine(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("profile")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.profileLine(StringArgument.getString(ctx, "player"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("villagers")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.listVillagerProfessions(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("setquest")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("qid", StringArgument.word())
                                        .then(Commands.argument("type", StringArgument.word())
                                                .then(Commands.argument("target", StringArgument.string())
                                                        .then(Commands.argument("req", IntegerArgument.integer(1, 200))
                                                                .executes(ctx -> {
                                                                    String res = om.setActiveQuest(
                                                                            StringArgument.getString(ctx, "player"),
                                                                            StringArgument.getString(ctx, "qid"),
                                                                            StringArgument.getString(ctx, "type"),
                                                                            StringArgument.getString(ctx, "target"),
                                                                            IntegerArgument.getInteger(ctx, "req")
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return 1;
                                                                })))))))
                .then(Commands.literal("completequest")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("qid", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = om.completeQuest(
                                                    StringArgument.getString(ctx, "player"),
                                                    StringArgument.getString(ctx, "qid")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("queststatus")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> {
                                    String res = om.questStatus(StringArgument.getString(ctx, "player"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("setaffinity")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("points", IntegerArgument.integer(0, 100000))
                                        .executes(ctx -> {
                                            String res = om.setAffinity(
                                                    StringArgument.getString(ctx, "player"),
                                                    IntegerArgument.getInteger(ctx, "points")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        }))));
    }

    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildTomasCommand(HumanAiManager manager) {
        TomasFarmManager tm = manager.getTomasManager();
        return Commands.literal("tomas")
                .then(Commands.literal("flag")
                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                .executes(ctx -> {
                                    String res = manager.getWorkerManager().setTypeEnabled(
                                            ctx.getSource().getServer(), "tomas", BooleanArgument.getBool(ctx, "enabled")
                                    );
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("addfield")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x1", IntegerArgument.integer())
                                        .then(Commands.argument("y1", IntegerArgument.integer())
                                                .then(Commands.argument("z1", IntegerArgument.integer())
                                                        .then(Commands.argument("x2", IntegerArgument.integer())
                                                                .then(Commands.argument("y2", IntegerArgument.integer())
                                                                        .then(Commands.argument("z2", IntegerArgument.integer())
                                                                                .executes(ctx -> {
                                                                                    String res = tm.addField(
                                                                                            ctx.getSource().getServer(),
                                                                                            StringArgument.getString(ctx, "id"),
                                                                                            new net.minecraft.core.BlockPos(
                                                                                                    IntegerArgument.getInteger(ctx, "x1"),
                                                                                                    IntegerArgument.getInteger(ctx, "y1"),
                                                                                                    IntegerArgument.getInteger(ctx, "z1")
                                                                                            ),
                                                                                            new net.minecraft.core.BlockPos(
                                                                                                    IntegerArgument.getInteger(ctx, "x2"),
                                                                                                    IntegerArgument.getInteger(ctx, "y2"),
                                                                                                    IntegerArgument.getInteger(ctx, "z2")
                                                                                            )
                                                                                    );
                                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                                })))))))))
                .then(Commands.literal("clearfields")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = tm.clearFields(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("setproduce")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .executes(ctx -> {
                                                            String res = tm.setProduceChest(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "id"),
                                                                    new net.minecraft.core.BlockPos(
                                                                            IntegerArgument.getInteger(ctx, "x"),
                                                                            IntegerArgument.getInteger(ctx, "y"),
                                                                            IntegerArgument.getInteger(ctx, "z")
                                                                    )
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        }))))))
                .then(Commands.literal("setsupply")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .executes(ctx -> {
                                                            String res = tm.setSupplyChest(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "id"),
                                                                    new net.minecraft.core.BlockPos(
                                                                            IntegerArgument.getInteger(ctx, "x"),
                                                                            IntegerArgument.getInteger(ctx, "y"),
                                                                            IntegerArgument.getInteger(ctx, "z")
                                                                    )
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        }))))))
                .then(noChestOfItsOwn("placechests"))
                .then(Commands.literal("setpen")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x1", IntegerArgument.integer())
                                        .then(Commands.argument("y1", IntegerArgument.integer())
                                                .then(Commands.argument("z1", IntegerArgument.integer())
                                                        .then(Commands.argument("x2", IntegerArgument.integer())
                                                                .then(Commands.argument("y2", IntegerArgument.integer())
                                                                        .then(Commands.argument("z2", IntegerArgument.integer())
                                                                                .executes(ctx -> {
                                                                                    String res = tm.setPen(
                                                                                            ctx.getSource().getServer(),
                                                                                            StringArgument.getString(ctx, "id"),
                                                                                            new net.minecraft.core.BlockPos(
                                                                                                    IntegerArgument.getInteger(ctx, "x1"),
                                                                                                    IntegerArgument.getInteger(ctx, "y1"),
                                                                                                    IntegerArgument.getInteger(ctx, "z1")
                                                                                            ),
                                                                                            new net.minecraft.core.BlockPos(
                                                                                                    IntegerArgument.getInteger(ctx, "x2"),
                                                                                                    IntegerArgument.getInteger(ctx, "y2"),
                                                                                                    IntegerArgument.getInteger(ctx, "z2")
                                                                                            )
                                                                                    );
                                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                                })))))))))
                .then(Commands.literal("feeding")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("allowed", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            String res = tm.setFeeding(
                                                    StringArgument.getString(ctx, "id"),
                                                    BooleanArgument.getBool(ctx, "allowed"),
                                                    H2TomasPolicy.MAX_PEN_SPECIES_CAP
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        })
                                        .then(Commands.argument("cap", IntegerArgument.integer(1, 99))
                                                .executes(ctx -> {
                                                    String res = tm.setFeeding(
                                                            StringArgument.getString(ctx, "id"),
                                                            BooleanArgument.getBool(ctx, "allowed"),
                                                            IntegerArgument.getInteger(ctx, "cap")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })))))
                .then(Commands.literal("bonemeal")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("allowed", BooleanArgument.bool())
                                        .executes(ctx -> {
                                            String res = tm.setBoneMeal(
                                                    StringArgument.getString(ctx, "id"),
                                                    BooleanArgument.getBool(ctx, "allowed")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("start")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = tm.startContract(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("status")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = tm.statusLine(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("forcedcount")
                        .executes(ctx -> {
                            int cnt = tm.countAllForcedChunks();
                            ctx.getSource().sendSuccess(() -> Component.literal("FORCED_CHUNKS=" + cnt), false);
                            return 1;
                        }))
                .then(Commands.literal("releaseall")
                        .executes(ctx -> {
                            int rel = tm.releaseAllForcedChunks(ctx.getSource().getServer());
                            ctx.getSource().sendSuccess(() -> Component.literal("RELEASED_CHUNKS=" + rel), false);
                            return 1;
                        }));
    }

    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildMiraCommand(HumanAiManager manager) {
        MiraStorageManager mm = manager.getMiraManager();
        WorkerContractManager wm = manager.getWorkerManager();
        return Commands.literal("mira")
                .then(Commands.literal("flag")
                        .then(Commands.argument("enabled", BooleanArgument.bool())
                                .executes(ctx -> {
                                    String res = manager.getWorkerManager().setTypeEnabled(
                                            ctx.getSource().getServer(), "mira", BooleanArgument.getBool(ctx, "enabled")
                                    );
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("synccats")
                        .then(Commands.argument("json", StringArgument.greedyString())
                                .executes(ctx -> {
                                    mm.syncCategoriesJson(StringArgument.getString(ctx, "json"));
                                    ctx.getSource().sendSuccess(() -> Component.literal("MIRA_CATS_SYNCED"), false);
                                    return 1;
                                })))
                .then(Commands.literal("start")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = mm.startSorting(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("rescan")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = mm.rescan(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("status")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = mm.statusLine(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("adddrop")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .executes(ctx -> {
                                                            String res = wm.addDropChest(
                                                                    ctx.getSource().getServer(),
                                                                    StringArgument.getString(ctx, "id"),
                                                                    new net.minecraft.core.BlockPos(
                                                                            IntegerArgument.getInteger(ctx, "x"),
                                                                            IntegerArgument.getInteger(ctx, "y"),
                                                                            IntegerArgument.getInteger(ctx, "z")
                                                                    )
                                                            );
                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                            return res.startsWith("ERR") ? 0 : 1;
                                                        }))))))
                .then(noChestOfItsOwn("placedrop"))
                .then(Commands.literal("label")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("player", StringArgument.word())
                                        .then(Commands.argument("text", StringArgument.greedyString())
                                                .executes(ctx -> {
                                                    String res = mm.labelLookedAtChest(
                                                            ctx.getSource().getServer(),
                                                            StringArgument.getString(ctx, "id"),
                                                            StringArgument.getString(ctx, "player"),
                                                            StringArgument.getString(ctx, "text")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })))))
                .then(Commands.literal("unlabel")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = mm.unlabelLookedAtChest(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "id"),
                                                    StringArgument.getString(ctx, "player")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("labelpos")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("x", IntegerArgument.integer())
                                        .then(Commands.argument("y", IntegerArgument.integer())
                                                .then(Commands.argument("z", IntegerArgument.integer())
                                                        .then(Commands.argument("text", StringArgument.greedyString())
                                                                .executes(ctx -> {
                                                                    String res = mm.labelChestAt(
                                                                            ctx.getSource().getServer(),
                                                                            StringArgument.getString(ctx, "id"),
                                                                            new net.minecraft.core.BlockPos(
                                                                                    IntegerArgument.getInteger(ctx, "x"),
                                                                                    IntegerArgument.getInteger(ctx, "y"),
                                                                                    IntegerArgument.getInteger(ctx, "z")
                                                                            ),
                                                                            StringArgument.getString(ctx, "text")
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })))))))
                .then(Commands.literal("propose")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = mm.proposeLayout(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("audit")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = mm.auditWarehouse(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })));
    }

    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> buildWorkerCommand(HumanAiManager manager) {
        WorkerContractManager wm = manager.getWorkerManager();
        return Commands.literal("worker")
                .then(Commands.literal("list")
                        .executes(ctx -> {
                            String res = wm.listLine(ctx.getSource().getServer());
                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                            return 1;
                        }))
                .then(Commands.literal("sel")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> {
                                    String res = manager.getBuilderManager().selectionLine(StringArgument.getString(ctx, "player"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return 1;
                                })))
                .then(Commands.literal("acceptprices")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = wm.acceptPrices(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })))
                .then(Commands.literal("bond")
                        .then(Commands.argument("workerType", StringArgument.word())
                                .then(Commands.argument("owner", StringArgument.word())
                                        .executes(ctx -> doReply(ctx.getSource(), wm.bondLine(
                                                StringArgument.getString(ctx, "workerType"),
                                                StringArgument.getString(ctx, "owner")
                                        ))))))
                .then(Commands.literal("called")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> doReply(ctx.getSource(), wm.calledByOwner(StringArgument.getString(ctx, "id"))))))
                .then(Commands.literal("places")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = wm.placesLine(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "id"),
                                                    StringArgument.getString(ctx, "player")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        }))))
                .then(Commands.literal("chests")
                        .then(Commands.argument("player", StringArgument.word())
                                .then(Commands.argument("npc", StringArgument.word())
                                        .then(Commands.argument("what", StringArgument.word())
                                                .executes(ctx -> doReply(ctx.getSource(), wm.chestsLine(
                                                        ctx.getSource().getServer(),
                                                        StringArgument.getString(ctx, "player"),
                                                        StringArgument.getString(ctx, "npc"),
                                                        StringArgument.getString(ctx, "what"))))))))
                .then(Commands.literal("glow")
                        .then(Commands.argument("player", StringArgument.word())
                                .executes(ctx -> doReply(ctx.getSource(), wm.glow(
                                        ctx.getSource().getServer(), StringArgument.getString(ctx, "player"), null)))
                                .then(Commands.argument("id", StringArgument.word())
                                        .executes(ctx -> doReply(ctx.getSource(), wm.glow(
                                                ctx.getSource().getServer(),
                                                StringArgument.getString(ctx, "player"),
                                                StringArgument.getString(ctx, "id")))))))
                .then(Commands.literal("forget")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("kind", StringArgument.word())
                                        .then(Commands.argument("x", IntegerArgument.integer())
                                                .then(Commands.argument("y", IntegerArgument.integer())
                                                        .then(Commands.argument("z", IntegerArgument.integer())
                                                                .executes(ctx -> {
                                                                    String res = wm.forgetPlace(
                                                                            ctx.getSource().getServer(),
                                                                            StringArgument.getString(ctx, "id"),
                                                                            StringArgument.getString(ctx, "kind"),
                                                                            new net.minecraft.core.BlockPos(
                                                                                    IntegerArgument.getInteger(ctx, "x"),
                                                                                    IntegerArgument.getInteger(ctx, "y"),
                                                                                    IntegerArgument.getInteger(ctx, "z")
                                                                            )
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })))))))
                .then(Commands.literal("usechest")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("role", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> {
                                                    String res = wm.useChestInSight(
                                                            ctx.getSource().getServer(),
                                                            StringArgument.getString(ctx, "id"),
                                                            StringArgument.getString(ctx, "role"),
                                                            StringArgument.getString(ctx, "player")
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })))))
                .then(Commands.literal("placechest")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("role", StringArgument.word())
                                        .then(Commands.argument("player", StringArgument.word())
                                                .executes(ctx -> doReply(ctx.getSource(), wm.placeChest(
                                                        ctx.getSource().getServer(),
                                                        StringArgument.getString(ctx, "id"),
                                                        StringArgument.getString(ctx, "role"),
                                                        StringArgument.getString(ctx, "player")
                                                )))))))
                .then(Commands.literal("takechest")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("player", StringArgument.word())
                                        .executes(ctx -> doReply(ctx.getSource(), wm.takeChest(
                                                ctx.getSource().getServer(),
                                                StringArgument.getString(ctx, "id"),
                                                StringArgument.getString(ctx, "player")
                                        ))))))
                .then(Commands.literal("setchest")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("role", StringArgument.word())
                                        .then(Commands.argument("x", IntegerArgument.integer())
                                                .then(Commands.argument("y", IntegerArgument.integer())
                                                        .then(Commands.argument("z", IntegerArgument.integer())
                                                                .executes(ctx -> {
                                                                    String res = wm.setChest(
                                                                            ctx.getSource().getServer(),
                                                                            StringArgument.getString(ctx, "id"),
                                                                            StringArgument.getString(ctx, "role"),
                                                                            new net.minecraft.core.BlockPos(
                                                                    IntegerArgument.getInteger(ctx, "x"),
                                                                    IntegerArgument.getInteger(ctx, "y"),
                                                                    IntegerArgument.getInteger(ctx, "z")
                                                            )
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })))))))
                .then(Commands.literal("config")
                        .then(Commands.argument("mode", StringArgument.word())
                                .then(Commands.argument("rotateMin", IntegerArgument.integer(1, 500))
                                        .then(Commands.argument("maxPerType", IntegerArgument.integer(1, 16))
                                                .then(Commands.argument("maxOnline", IntegerArgument.integer(1, 32))
                                                        .then(Commands.argument("extraPct", IntegerArgument.integer(0, 1000))
                                                                .then(Commands.argument("extraMaxMspt", DoubleArgument.doubleArg(10.0, 50.0))
                                                                        .executes(ctx -> {
                                                                            wm.applyConfig(
                                                                                    StringArgument.getString(ctx, "mode"),
                                                                                    IntegerArgument.getInteger(ctx, "rotateMin"),
                                                                                    IntegerArgument.getInteger(ctx, "maxPerType"),
                                                                                    IntegerArgument.getInteger(ctx, "maxOnline"),
                                                                                    IntegerArgument.getInteger(ctx, "extraPct"),
                                                                                    DoubleArgument.getDouble(ctx, "extraMaxMspt")
                                                                            );
                                                                            ctx.getSource().sendSuccess(() -> Component.literal(wm.statusLine(ctx.getSource().getServer(), "all")), false);
                                                                            return 1;
                                                                        })
                                                                )
                                                        )
                                                )
                                        )
                                )
                        )
                )
                .then(Commands.literal("syncprices")
                        .then(Commands.argument("json", StringArgument.greedyString())
                                .executes(ctx -> {
                                    wm.syncPricesJson(StringArgument.getString(ctx, "json"));
                                    ctx.getSource().sendSuccess(() -> Component.literal("PRICES_SYNCED"), false);
                                    return 1;
                                })
                        )
                )
                .then(Commands.literal("register")
                        .then(Commands.argument("mcName", StringArgument.word())
                                .executes(ctx -> {
                                    String n = StringArgument.getString(ctx, "mcName");
                                    WorkerContractManager.registerWorkerIdentity(n);
                                    ctx.getSource().sendSuccess(() -> Component.literal("REGISTERED " + n), false);
                                    return 1;
                                })
                                .then(Commands.argument("workerId", StringArgument.word())
                                        .executes(ctx -> {
                                            String n = StringArgument.getString(ctx, "mcName");
                                            WorkerContractManager.registerWorkerBot(n, StringArgument.getString(ctx, "workerId"));
                                            ctx.getSource().sendSuccess(() -> Component.literal("REGISTERED " + n), false);
                                            return 1;
                                        }))
                        )
                )
                .then(Commands.literal("unregister")
                        .then(Commands.argument("mcName", StringArgument.word())
                                .executes(ctx -> {
                                    String n = StringArgument.getString(ctx, "mcName");
                                    WorkerContractManager.unregisterWorkerIdentity(n);
                                    ctx.getSource().sendSuccess(() -> Component.literal("UNREGISTERED " + n), false);
                                    return 1;
                                })
                        )
                )
                .then(Commands.literal("create")
                        .then(Commands.argument("workerType", StringArgument.word())
                                .then(Commands.argument("workerId", StringArgument.word())
                                        .then(Commands.argument("owner", StringArgument.word())
                                                .executes(ctx -> {
                                                    MinecraftServer srv = ctx.getSource().getServer();
                                                    String owner = StringArgument.getString(ctx, "owner");
                                                    ServerPlayer op = manager.findOnlinePlayer(srv, owner);
                                                    boolean traitor = op != null && op.entityTags().contains("mc1_traitor");
                                                    double avgMspt = srv.getAverageTickTimeNanos() / 1_000_000.0;
                                                    String res = wm.createContract(
                                                            StringArgument.getString(ctx, "workerType"),
                                                            StringArgument.getString(ctx, "workerId"),
                                                            owner,
                                                            avgMspt,
                                                            traitor,
                                                            wm.countOnlineWorkers(srv)
                                                    );
                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                    return res.startsWith("ERR") ? 0 : 1;
                                                })
                                        )
                                )
                        )
                )
                .then(Commands.literal("stop")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = wm.stopContract(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })
                        )
                )
                .then(Commands.literal("pause")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = wm.pauseContract(StringArgument.getString(ctx, "id"), "manual");
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })
                                .then(Commands.argument("reason", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = wm.pauseContract(StringArgument.getString(ctx, "id"), StringArgument.getString(ctx, "reason"));
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        })
                                )
                        )
                )
                .then(Commands.literal("resume")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = wm.resumeContract(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })
                        )
                )
                .then(Commands.literal("setzone")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("dim", StringArgument.string())
                                        .then(Commands.argument("x1", IntegerArgument.integer())
                                                .then(Commands.argument("y1", IntegerArgument.integer())
                                                        .then(Commands.argument("z1", IntegerArgument.integer())
                                                                .then(Commands.argument("x2", IntegerArgument.integer())
                                                                        .then(Commands.argument("y2", IntegerArgument.integer())
                                                                                .then(Commands.argument("z2", IntegerArgument.integer())
                                                                                        .executes(ctx -> {
                                                                                            String res = wm.setZone(
                                                                                                    ctx.getSource().getServer(),
                                                                                                    StringArgument.getString(ctx, "id"),
                                                                                                    StringArgument.getString(ctx, "dim"),
                                                                                                    new net.minecraft.core.BlockPos(
                                                                                                            IntegerArgument.getInteger(ctx, "x1"),
                                                                                                            IntegerArgument.getInteger(ctx, "y1"),
                                                                                                            IntegerArgument.getInteger(ctx, "z1")
                                                                                                    ),
                                                                                                    new net.minecraft.core.BlockPos(
                                                                                                            IntegerArgument.getInteger(ctx, "x2"),
                                                                                                            IntegerArgument.getInteger(ctx, "y2"),
                                                                                                            IntegerArgument.getInteger(ctx, "z2")
                                                                                                    )
                                                                                            );
                                                                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                                            return res.startsWith("ERR") ? 0 : 1;
                                                                                        })
                                                                                )
                                                                        )
                                                                )
                                                        )
                                                )
                                        )
                                )
                        )
                )
                .then(Commands.literal("setpaychest")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("dim", StringArgument.string())
                                        .then(Commands.argument("x", IntegerArgument.integer())
                                                .then(Commands.argument("y", IntegerArgument.integer())
                                                        .then(Commands.argument("z", IntegerArgument.integer())
                                                                .executes(ctx -> {
                                                                    String res = wm.setPayChest(
                                                                            ctx.getSource().getServer(),
                                                                            StringArgument.getString(ctx, "id"),
                                                                            StringArgument.getString(ctx, "dim"),
                                                                            new net.minecraft.core.BlockPos(
                                                                                    IntegerArgument.getInteger(ctx, "x"),
                                                                                    IntegerArgument.getInteger(ctx, "y"),
                                                                                    IntegerArgument.getInteger(ctx, "z")
                                                                            )
                                                                    );
                                                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                                                    return res.startsWith("ERR") ? 0 : 1;
                                                                })
                                                        )
                                                )
                                        )
                                )
                        )
                )
                .then(noChestOfItsOwn("placekit"))
                .then(Commands.literal("paytick")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("unitsPerMin", DoubleArgument.doubleArg(0.1, 1000.0))
                                        .executes(ctx -> {
                                            boolean ok = wm.deductOneEmeraldUnit(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "id"),
                                                    DoubleArgument.getDouble(ctx, "unitsPerMin")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(ok ? "PAID_1" : "UNPAID"), false);
                                            return ok ? 1 : 0;
                                        })
                                )
                        )
                )
                .then(Commands.literal("status")
                        .executes(ctx -> {
                            ctx.getSource().sendSuccess(() -> Component.literal(wm.statusLine(ctx.getSource().getServer(), "all")), false);
                            return 1;
                        })
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    String res = wm.statusLine(ctx.getSource().getServer(), StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                    return res.startsWith("ERR") ? 0 : 1;
                                })
                        )
                )
                .then(Commands.literal("queue")
                        .then(Commands.argument("workerType", StringArgument.word())
                                .then(Commands.argument("owner", StringArgument.word())
                                        .executes(ctx -> {
                                            String res = wm.queueStatus(
                                                    StringArgument.getString(ctx, "workerType"),
                                                    StringArgument.getString(ctx, "owner")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return 1;
                                        })
                                )
                        )
                )
                .then(Commands.literal("charge")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("fee", IntegerArgument.integer(1, 100000))
                                        .executes(ctx -> {
                                            String res = wm.chargeFlatFee(
                                                    ctx.getSource().getServer(),
                                                    StringArgument.getString(ctx, "id"),
                                                    IntegerArgument.getInteger(ctx, "fee")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        })
                                )
                        )
                )
                .then(Commands.literal("refund")
                        .then(Commands.argument("id", StringArgument.word())
                                .then(Commands.argument("fee", IntegerArgument.integer(1, 100000))
                                        .executes(ctx -> {
                                            String res = wm.refundFlatFee(
                                                    StringArgument.getString(ctx, "id"),
                                                    IntegerArgument.getInteger(ctx, "fee")
                                            );
                                            ctx.getSource().sendSuccess(() -> Component.literal(res), false);
                                            return res.startsWith("ERR") ? 0 : 1;
                                        })
                                )
                        )
                )
                .then(Commands.literal("escrow")
                        .then(Commands.argument("id", StringArgument.word())
                                .executes(ctx -> {
                                    int cnt = wm.escrowAudit(StringArgument.getString(ctx, "id"));
                                    ctx.getSource().sendSuccess(() -> Component.literal("ESCROW count=" + cnt), false);
                                    return 1;
                                })
                        )
                );
    }

    /** The reply text is the answer; an "ERR ..." also counts as failure for `execute store`. */
    /** An older director still asks for chests of the mod's choosing. "No room" makes it ask the player for one instead. */
    private static com.mojang.brigadier.builder.LiteralArgumentBuilder<CommandSourceStack> noChestOfItsOwn(String name) {
        return Commands.literal(name).then(Commands.argument("args", StringArgument.greedyString())
                .executes(ctx -> doReply(ctx.getSource(), "ERR no_space")));
    }

    private static int doReply(CommandSourceStack source, String reply) {
        source.sendSuccess(() -> Component.literal(reply), false);
        return reply.startsWith("ERR") ? 0 : 1;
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

    private static int doPolicyEx(
            CommandSourceStack source,
            HumanAiManager manager,
            String playerName,
            boolean cobweb,
            boolean waterMlg,
            boolean windCharge,
            boolean crossbow,
            boolean bait,
            float flank
    ) {
        ServerPlayer bot = manager.findOnlinePlayer(source.getServer(), playerName);
        if (bot == null) {
            source.sendFailure(Component.literal("Player not found online: " + playerName));
            return 0;
        }
        boolean ok = manager.applyExtendedPolicy(bot, cobweb, waterMlg, windCharge, crossbow, bait, flank);
        if (!ok) {
            source.sendFailure(Component.literal("No humanai attached to " + playerName));
            return 0;
        }
        source.sendSuccess(() -> Component.literal("Applied v3 extended policy to " + bot.getScoreboardName()), false);
        return 1;
    }

    private static int doCompanion(
            CommandSourceStack source,
            HumanAiManager manager,
            String playerName,
            String ownerName,
            String modeRaw
    ) {
        ServerPlayer bot = manager.findOnlinePlayer(source.getServer(), playerName);
        ServerPlayer owner = manager.findOnlinePlayer(source.getServer(), ownerName);
        if (bot == null || owner == null) {
            source.sendFailure(Component.literal("Companion or owner not online: " + playerName + " / " + ownerName));
            return 0;
        }
        boolean guardMode = modeRaw != null && modeRaw.trim().equalsIgnoreCase("guard");
        boolean ok = manager.setCompanion(bot, owner, guardMode);
        if (!ok) {
            source.sendFailure(Component.literal("No humanai attached to " + playerName));
            return 0;
        }
        source.sendSuccess(
                () -> Component.literal("Companion " + bot.getScoreboardName() + " assigned to " + owner.getScoreboardName() + " (" + (guardMode ? "GUARD" : "FOLLOW") + ")"),
                false
        );
        return 1;
    }

    private static int doPolicy(
            CommandSourceStack source,
            HumanAiManager manager,
            String playerName,
            float gappleHp,
            float critChance,
            int strafeFlip,
            boolean axeBreak,
            boolean pearl,
            boolean antiPillar,
            int adaptLvl,
            String squadId
    ) {
        ServerPlayer bot = manager.findOnlinePlayer(source.getServer(), playerName);
        if (bot == null) {
            source.sendFailure(Component.literal("Player not found online: " + playerName));
            return 0;
        }
        boolean ok = manager.applyPolicy(bot, gappleHp, critChance, strafeFlip, axeBreak, pearl, antiPillar, adaptLvl, squadId);
        if (!ok) {
            source.sendFailure(Component.literal("No humanai attached to " + bot.getScoreboardName()));
            return 0;
        }
        source.sendSuccess(
                () -> Component.literal("Applied tactical policy to " + bot.getScoreboardName() + " (adapt=" + adaptLvl + ")"),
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
