package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.ChatFormatting;
import net.minecraft.core.BlockPos;
import net.minecraft.network.chat.ClickEvent;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.HoverEvent;
import net.minecraft.network.chat.MutableComponent;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Container;
import net.minecraft.world.InteractionResult;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * The chests of a hired NPC as a list in the chat: every line has a number and a colour, which also glow above the chest,
 * and words to click: find it, use it earlier, take another one instead, let go of it. A new chest is chosen by
 * right-clicking it. Open to every player, for the contracts he may use; each click is checked again.
 */
public final class ChestDesk {

    static final List<String> TYPES = List.of("mira", "tomas", "odette", "dorin", "bram", "sera", "finn", "elara", "garrick");

    /** One chest: `text` says what for, with its turn when several do the same. */
    record Entry(int number, BlockPos pos, List<String> roles, String text) {
        int color() {
            return ChestPanelPolicy.color(roles.get(0));
        }
    }

    /** The chests one player may manage. Bram has some without any contract. */
    private record Crew(String type, WorkerContractManager.WorkerContract contract, String ownerLower, String dimId) {
    }

    /** The next chest this player right-clicks is meant: for `role`, or instead of `old`. */
    private record Pick(String type, String role, BlockPos old, long until) {
    }

    private final Map<UUID, Pick> picks = new ConcurrentHashMap<>();
    private final HumanAiManager manager;
    private long now;

    ChestDesk(HumanAiManager manager) {
        this.manager = manager;
    }

    private WorkerContractManager workers() {
        return manager.getWorkerManager();
    }

    void tick() {
        now++;
    }

    void onDisconnect(ServerPlayer player) {
        picks.remove(player.getUUID());
        workers().glow.forget(player);
    }

    // ------------------------------------------------------------------ whose chests

    private Crew crew(ServerPlayer player, String npc) {
        String key = npc.toLowerCase(Locale.ROOT), me = player.getScoreboardName().toLowerCase(Locale.ROOT);
        WorkerContractManager.WorkerContract found = null;
        for (WorkerContractManager.WorkerContract c : workers().allContracts()) {
            if (c.closing || !TYPES.contains(c.workerType) || PlayTogether.keepsApart(c.ownerLower, me)) continue;
            if (!key.equals(c.workerType) && !key.equals(c.workerId)) continue;
            if (found == null || c.ownerLower.equals(me)) found = c;
        }
        if (found != null) return new Crew(found.workerType, found, found.ownerLower, found.dimId);
        if (ChestPanelPolicy.FIGHTERS.contains(key)) { // one pay chest for all the fighters of a player
            HumanAiState st = manager.getState(key);
            boolean ours = st != null && st.isCompanion && st.ownerName != null && !PlayTogether.keepsApart(st.ownerName, me);
            String payer = ours ? st.ownerName.toLowerCase(Locale.ROOT) : me;
            String dim = workers().fighterPayDim(payer);
            return new Crew(key, null, payer, dim == null ? dimOf(player) : dim);
        }
        return "bram".equals(key) ? new Crew("bram", null, me, dimOf(player)) : null;
    }

    private static String dimOf(ServerPlayer player) {
        return player.level().dimension().identifier().toString();
    }

    private static String nameOf(Crew crew) {
        String id = crew.contract == null ? crew.type : crew.contract.workerId;
        return id.substring(0, 1).toUpperCase(Locale.ROOT) + id.substring(1);
    }

    private Map<BlockPos, List<String>> roles(Crew crew) {
        if (crew.contract != null) return workers().chestRoles(crew.contract);
        if (isFighter(crew)) {
            BlockPos pay = workers().fighterPayPos(crew.ownerLower);
            return pay == null ? Map.of() : Map.of(pay, List.of("pay"));
        }
        Map<BlockPos, List<String>> out = new LinkedHashMap<>();
        for (BlockPos p : manager.getBuilderManager().supplyChestsOf(crew.ownerLower, crew.dimId)) out.put(p, List.of("supply"));
        return out;
    }

    /** The chests of one role in the order they are used. */
    private List<BlockPos> inOrder(Crew crew, String role) {
        return isBramSupply(crew, role) ? manager.getBuilderManager().supplyChestsOf(crew.ownerLower, crew.dimId)
                : crew.contract == null ? List.of() : workers().chestsOf(crew.contract, role);
    }

    private static boolean isFighter(Crew crew) {
        return ChestPanelPolicy.FIGHTERS.contains(crew.type);
    }

    private static boolean isBramSupply(Crew crew, String role) {
        return "bram".equals(crew.type) && "supply".equals(role);
    }

    private List<Entry> entries(Crew crew) {
        Map<BlockPos, List<String>> roles = roles(crew);
        Map<BlockPos, String> labels = "mira".equals(crew.type) ? manager.getMiraManager().labelled(crew.contract.id) : Map.of();
        List<Entry> out = new ArrayList<>();
        roles.forEach((pos, has) -> {
            List<String> texts = new ArrayList<>();
            for (String role : has) {
                List<BlockPos> same = ChestPanelPolicy.isRanked(role) ? inOrder(crew, role) : List.of();
                String text = labels.containsKey(pos) && !ChestPanelPolicy.isRanked(role) && !"drop".equals(role)
                        ? labels.get(pos) : ChestPanelPolicy.name(role, crew.type);
                texts.add(same.size() > 1 ? text + ", " + ChestPanelPolicy.ordinal(same.indexOf(pos) + 1) : text);
            }
            out.add(new Entry(out.size() + 1, pos, has, String.join(" + ", texts)));
        });
        return out;
    }

    List<ChestGlow.Mark> marks(WorkerContractManager.WorkerContract c) {
        return marks(entries(new Crew(c.workerType, c, c.ownerLower, c.dimId)), false);
    }

    private static List<ChestGlow.Mark> marks(List<Entry> entries, boolean beam) {
        return entries.stream().map(e -> new ChestGlow.Mark(e.pos, e.color(), e.number + "  " + e.text, beam)).toList();
    }

    // ------------------------------------------------------------------ for the director

    /**
     * Everything about the chests in one line: "CHESTS look=2 feet=x,y,z c1=pay@x,y,z c2=...". look is the number of the chest in
     * sight, 0 for one he does not use, -1 for none. `what`: "report", "panel", a role or a number to be shown to the player.
     */
    public String forDirector(MinecraftServer server, String playerName, String npc, String what) {
        ServerPlayer player = manager.findOnlinePlayer(server, playerName);
        if (player == null) return "ERR player_offline";
        Crew crew = crew(player, npc);
        if (crew == null) return "ERR not_found";
        List<Entry> all = entries(crew);
        int look = -1;
        BlockPos seen = WorkerContractManager.blockInSight(player);
        if (seen != null) {
            BlockPos chest = MiraStorageManager.chestBehind(player.level(), seen);
            if (WorkerContractManager.isUsableChest(player.level(), chest)) {
                List<BlockPos> halves = WorkerContractManager.chestHalves(player.level(), chest);
                look = !dimOf(player).equals(crew.dimId) ? 0
                        : all.stream().filter(e -> halves.contains(e.pos)).mapToInt(Entry::number).findFirst().orElse(0);
            }
        }
        if ("panel".equals(what)) {
            panel(player, crew, 1);
        } else if (!"report".equals(what)) {
            int number = what.matches("\\d{1,3}") ? Integer.parseInt(what) : -1;
            List<Entry> some = all.stream().filter(e -> e.number == number || e.roles.contains(what)).toList();
            workers().glow.show(player, crew.dimId, marks(some, true), List.of(), ChestPanelPolicy.SHOWN_TICKS);
        }
        StringBuilder sb = new StringBuilder("CHESTS look=" + look + " feet=" + coords(player.blockPosition()));
        for (Entry e : all) sb.append(" c").append(e.number).append('=').append(String.join("+", e.roles)).append('@').append(coords(e.pos));
        return sb.toString();
    }

    private static String coords(BlockPos p) {
        return p.getX() + "," + p.getY() + "," + p.getZ();
    }

    // ------------------------------------------------------------------ the list

    /** All hired NPCs that have chests, each to click. */
    void overview(ServerPlayer player) {
        MutableComponent line = Component.literal("");
        for (String type : TYPES) {
            Crew crew = crew(player, type);
            if (crew == null || isFighter(crew) && !(manager.getState(type) instanceof HumanAiState st && st.isCompanion)) continue;
            line.append(button(nameOf(crew) + " " + entries(crew).size(), "/chests " + type, "Show the chests of " + nameOf(crew), 0x55FFFF)).append(" ");
        }
        player.sendSystemMessage(Component.literal("Chests of your NPCs").withStyle(ChatFormatting.GOLD, ChatFormatting.BOLD));
        player.sendSystemMessage(line);
    }

    void open(ServerPlayer player, String npc, int page) {
        Crew crew = crew(player, npc);
        if (crew == null) tell(player, "Nobody of that name works for you.", ChatFormatting.RED);
        else panel(player, crew, page);
    }

    private void panel(ServerPlayer player, Crew crew, int page) {
        List<Entry> all = entries(crew);
        boolean here = dimOf(player).equals(crew.dimId);
        int pages = Math.max(1, (all.size() + ChestPanelPolicy.LINES_PER_PAGE - 1) / ChestPanelPolicy.LINES_PER_PAGE);
        int at = Math.max(1, Math.min(pages, page)), from = (at - 1) * ChestPanelPolicy.LINES_PER_PAGE;
        player.sendSystemMessage(Component.literal(nameOf(crew) + ": " + all.size() + (all.size() == 1 ? " chest" : " chests")
                + (pages > 1 ? ", page " + at + " of " + pages : "")).withStyle(ChatFormatting.GOLD, ChatFormatting.BOLD));
        for (Entry e : all.subList(from, Math.min(all.size(), from + ChestPanelPolicy.LINES_PER_PAGE))) {
            player.sendSystemMessage(line(player, crew, e, here));
        }
        for (String role : ChestPanelPolicy.needed(crew.type)) {
            if (all.stream().anyMatch(e -> e.roles.contains(role))) continue;
            player.sendSystemMessage(Component.literal(ChestPanelPolicy.name(role, crew.type) + ": none yet ").withStyle(ChatFormatting.RED)
                    .append(button("Choose", "/chests " + crew.type + " add " + role, "Then right-click the chest", ChestPanelPolicy.color(role))));
        }
        MutableComponent foot = Component.literal("Add: ").withStyle(ChatFormatting.GRAY);
        for (String role : ChestPanelPolicy.addable(crew.type)) {
            if (!"pay".equals(role) || all.stream().anyMatch(e -> e.roles.contains("pay"))) {
                foot.append(button(ChestPanelPolicy.name(role, crew.type), "/chests " + crew.type + " add " + role, "Then right-click the chest", ChestPanelPolicy.color(role))).append(" ");
            }
        }
        if (at < pages) foot.append(button("Next page", "/chests " + crew.type + " page " + (at + 1), "More chests", 0xFFFFFF)).append(" ");
        foot.append(button("All NPCs", "/chests", "The chests of the others", 0xAAAAAA));
        player.sendSystemMessage(foot);
        workers().glow.show(player, crew.dimId, marks(all, false), List.of(), ChestPanelPolicy.SHOWN_TICKS);
    }

    private Component line(ServerPlayer player, Crew crew, Entry e, boolean here) {
        ServerLevel level = WorkerContractManager.resolveLevelPublic(player.level().getServer(), crew.dimId);
        boolean gone = WorkerContractManager.isGone(level, e.pos);
        Container cont = gone ? null : WorkerContractManager.openChest(level, e.pos);
        int used = 0;
        for (int i = 0; cont != null && i < cont.getContainerSize(); i++) used += cont.getItem(i).isEmpty() ? 0 : 1;
        String state = gone ? " (gone)" : cont != null && used == cont.getContainerSize() ? " (full)" : "";
        String hint = e.pos.getX() + ", " + e.pos.getY() + ", " + e.pos.getZ() + "\n"
                + (here ? wayTo(player, e.pos) : "in another dimension") + "\n"
                + (gone ? "There is no chest any more" : cont == null ? "Too far away to look into" : used + " of " + cont.getContainerSize() + " slots used");
        MutableComponent out = Component.literal(e.number + " ").withStyle(ChatFormatting.WHITE, ChatFormatting.BOLD);
        out.append(Component.literal("\u25A0 " + e.text).withStyle(s -> s.withBold(false).withColor(e.color())
                .withHoverEvent(new HoverEvent.ShowText(Component.literal(hint)))));
        if (!state.isEmpty()) out.append(Component.literal(state).withStyle(s -> s.withBold(false).withColor(ChatFormatting.RED)));
        String cmd = "/chests " + crew.type + " ", where = " " + e.pos.getX() + " " + e.pos.getY() + " " + e.pos.getZ();
        out.append(" ").append(button("Find", cmd + "find" + where, "A beam of light stands on it for a minute", 0x55FFFF));
        boolean later = e.roles.stream().anyMatch(r -> ChestPanelPolicy.isRanked(r) && inOrder(crew, r).indexOf(e.pos) > 0);
        if (later) out.append(button("Up", cmd + "up" + where, "Use it earlier", 0x55FF55));
        if (e.roles.stream().anyMatch(ChestDesk::isChangeable)) {
            out.append(button("Change", cmd + "change" + where, "Then right-click the chest to use instead", 0xFFFF55));
        }
        return out.append(button("X", cmd + "remove" + where, "Let go of it. The goods stay in it", 0xFF5555));
    }

    private static String wayTo(ServerPlayer player, BlockPos pos) {
        BlockPos me = player.blockPosition();
        return ChestPanelPolicy.way(pos.getX() - me.getX(), pos.getY() - me.getY(), pos.getZ() - me.getZ());
    }

    /** What Mira puts where is written on the sign, so another chest needs another label. */
    private static boolean isChangeable(String role) {
        return !WorkerContractManager.FAR.equals(role) && !ChestPanelPolicy.LABEL.equals(role);
    }

    private static MutableComponent button(String text, String command, String hint, int color) {
        return Component.literal("[" + text + "]").withStyle(s -> s.withBold(false).withColor(color)
                .withClickEvent(new ClickEvent.RunCommand(command)).withHoverEvent(new HoverEvent.ShowText(Component.literal(hint))));
    }

    private static void tell(ServerPlayer player, String text, ChatFormatting color) {
        player.sendSystemMessage(Component.literal("\u2726 " + text).withStyle(color));
    }

    // ------------------------------------------------------------------ the clicks

    void act(ServerPlayer player, String npc, String action, BlockPos pos) {
        Crew crew = crew(player, npc);
        Entry e = crew == null ? null : entries(crew).stream().filter(x -> x.pos.equals(pos)).findFirst().orElse(null);
        if (e == null) { // an old list further up in the chat
            tell(player, "That chest is no longer on the list.", ChatFormatting.RED);
            if (crew != null) panel(player, crew, 1);
            return;
        }
        String what = nameOf(crew) + ", " + e.text;
        switch (action) {
            case "find" -> {
                workers().glow.show(player, crew.dimId, marks(List.of(e), true), List.of(), ChestPanelPolicy.SHOWN_TICKS);
                tell(player, what + ": " + coords(e.pos).replace(",", ", ") + ", "
                        + (dimOf(player).equals(crew.dimId) ? wayTo(player, e.pos) : "in another dimension") + ".", ChatFormatting.AQUA);
            }
            case "up" -> {
                for (String role : e.roles) {
                    if (!ChestPanelPolicy.isRanked(role)) continue;
                    List<BlockPos> order = ChestPanelPolicy.movedUp(inOrder(crew, role), pos);
                    if (isBramSupply(crew, role)) manager.getBuilderManager().setSupplyOrder(crew.ownerLower, crew.dimId, order);
                    else if (crew.contract != null) workers().setOrder(crew.contract, role, order);
                }
                panel(player, crew, pageOf(e));
            }
            case "change" -> startPick(player, crew, new Pick(crew.type, "", pos, now + ChestPanelPolicy.PICK_TICKS), what);
            case "remove" -> {
                String lost = ChestPanelPolicy.needed(crew.type).stream()
                        .filter(r -> e.roles.contains(r) && entries(crew).stream().noneMatch(o -> o != e && !o.pos.equals(e.pos) && o.roles.contains(r))).findFirst().orElse(null);
                if (lost == null) {
                    remove(player, crew, e);
                    return;
                }
                player.sendSystemMessage(Component.literal("\u2726 " + nameOf(crew) + " has no other chest for that: " + ChestPanelPolicy.name(lost, crew.type) + ". ")
                        .withStyle(ChatFormatting.YELLOW).append(button("Remove it", "/chests " + crew.type + " sure " + pos.getX() + " " + pos.getY() + " " + pos.getZ(),
                                "The goods stay in it", 0xFF5555)));
            }
            case "sure" -> remove(player, crew, e);
            default -> {
            }
        }
    }

    private static int pageOf(Entry e) {
        return (e.number - 1) / ChestPanelPolicy.LINES_PER_PAGE + 1;
    }

    private void remove(ServerPlayer player, Crew crew, Entry e) {
        String res = isFighter(crew) ? workers().setFighterPay(player.level().getServer(), crew.ownerLower, crew.dimId, null)
                : crew.contract != null ? workers().forgetPlace(player.level().getServer(), crew.contract.id, "chest", e.pos)
                : manager.getBuilderManager().forgetSupply(crew.ownerLower, crew.dimId, List.of(e.pos)) ? "FORGOTTEN" : "ERR not_used";
        if (res.startsWith("ERR")) tell(player, "Go nearer to that chest, then try again.", ChatFormatting.RED);
        else tell(player, nameOf(crew) + " no longer uses that chest. What lies in it stays there.", ChatFormatting.GREEN);
        panel(player, crew, pageOf(e));
    }

    void add(ServerPlayer player, String npc, String role) {
        Crew crew = crew(player, npc);
        if (crew == null || !(ChestPanelPolicy.addable(crew.type).contains(role) || ChestPanelPolicy.needed(crew.type).contains(role))) {
            tell(player, "There is no such chest.", ChatFormatting.RED);
            return;
        }
        startPick(player, crew, new Pick(crew.type, role, null, now + ChestPanelPolicy.PICK_TICKS),
                nameOf(crew) + ", " + ChestPanelPolicy.name(role, crew.type));
    }

    private void startPick(ServerPlayer player, Crew crew, Pick pick, String what) {
        if (!dimOf(player).equals(crew.dimId) && !isFighter(crew)) {
            tell(player, ChestPanelPolicy.refusal("ERR overworld_only"), ChatFormatting.RED);
            return;
        }
        picks.put(player.getUUID(), pick);
        workers().glow.aim(player);
        player.sendSystemMessage(Component.literal("\u2726 " + what + ": right-click the chest within a minute. ").withStyle(ChatFormatting.YELLOW)
                .append(button("Cancel", "/chests cancel", "Choose no chest", 0xAAAAAA)));
    }

    void cancel(ServerPlayer player) {
        if (picks.remove(player.getUUID()) != null) tell(player, "No chest was chosen.", ChatFormatting.GRAY);
    }

    /** The click that chooses a chest. It opens nothing. */
    InteractionResult onUseBlock(ServerPlayer player, BlockPos clicked) {
        Pick pick = picks.get(player.getUUID());
        if (pick == null) return InteractionResult.PASS;
        if (now > pick.until) {
            picks.remove(player.getUUID());
            return InteractionResult.PASS;
        }
        BlockPos chest = MiraStorageManager.chestBehind(player.level(), clicked);
        if (!WorkerContractManager.isUsableChest(player.level(), chest)) {
            tell(player, ChestPanelPolicy.refusal("ERR not_container"), ChatFormatting.RED);
            return InteractionResult.SUCCESS;
        }
        Crew crew = crew(player, pick.type);
        picks.remove(player.getUUID());
        String res = crew == null ? "ERR not_found" : !dimOf(player).equals(crew.dimId) && !isFighter(crew) ? "ERR overworld_only" : take(player, crew, pick, chest);
        if (res.startsWith("ERR")) {
            tell(player, ChestPanelPolicy.refusal(res), ChatFormatting.RED);
            if (crew != null) picks.put(player.getUUID(), pick); // the next click may fit
            return InteractionResult.SUCCESS;
        }
        tell(player, "Done.", ChatFormatting.GREEN);
        List<BlockPos> halves = WorkerContractManager.chestHalves(player.level(), chest);
        panel(player, crew, entries(crew).stream().filter(e -> halves.contains(e.pos)).findFirst().map(ChestDesk::pageOf).orElse(1));
        return InteractionResult.SUCCESS;
    }

    private String take(ServerPlayer player, Crew crew, Pick pick, BlockPos chest) {
        if (!EditGuard.mayUse(player.level(), chest, player.getScoreboardName())) return "ERR no_permit";
        MinecraftServer server = player.level().getServer();
        if (isFighter(crew)) return workers().setFighterPay(server, crew.ownerLower, dimOf(player), chest);
        BuilderJobManager builder = manager.getBuilderManager();
        List<String> roles = pick.old == null ? List.of(pick.role) : roles(crew).getOrDefault(pick.old, List.of()).stream().filter(ChestDesk::isChangeable).toList();
        if (roles.isEmpty()) return "ERR not_used";
        for (String role : roles) {
            String res;
            if (isBramSupply(crew, role)) {
                res = builder.nameSupplyChest(player, chest, true);
                if (pick.old != null && !res.startsWith("ERR")) {
                    List<BlockPos> halves = WorkerContractManager.chestHalves(player.level(), chest);
                    List<BlockPos> order = builder.supplyChestsOf(crew.ownerLower, crew.dimId);
                    BlockPos fresh = order.stream().filter(halves::contains).findFirst().orElse(chest);
                    builder.setSupplyOrder(crew.ownerLower, crew.dimId, ChestPanelPolicy.replaced(order, pick.old, fresh));
                }
            } else {
                res = pick.old == null ? workers().addChest(server, crew.contract, role, chest) : workers().swapChest(server, crew.contract, role, pick.old, chest);
            }
            if (res.startsWith("ERR")) return res;
        }
        return "OK";
    }
}
