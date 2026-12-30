package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.ChatFormatting;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.component.DataComponents;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.network.chat.ClickEvent;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.HoverEvent;
import net.minecraft.network.chat.MutableComponent;
import net.minecraft.network.protocol.game.ClientboundAddEntityPacket;
import net.minecraft.network.protocol.game.ClientboundMapItemDataPacket;
import net.minecraft.network.protocol.game.ClientboundOpenBookPacket;
import net.minecraft.network.protocol.game.ClientboundRemoveEntitiesPacket;
import net.minecraft.network.protocol.game.ClientboundSetEntityDataPacket;
import net.minecraft.resources.Identifier;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.network.Filterable;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.decoration.ItemFrame;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.component.CustomData;
import net.minecraft.world.item.component.WrittenBookContent;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.saveddata.maps.MapId;
import net.minecraft.world.level.saveddata.maps.MapItemSavedData;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentSkipListMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Bram's catalogue: a signed book that nobody can write in and whose pages are made anew each time it is used, so a book
 * from last week knows the design of today. Designs are read and drawn on a thread of their own.
 * Pictures are four maps in item frames that exist for one player's client only: nothing is left in the world.
 */
public final class BlueprintCatalog {

    /** One design as it is shown. goods: item id without "minecraft:" and count; pictures: one map per corner, or none. */
    public record Design(String slug, int sizeX, int sizeY, int sizeZ, int blocks, int walk, int leftOut, Map<String, Integer> goods,
                         byte[][] pictures) {
    }

    private record Drawn(long stamp, Design design) {
    }

    private record Shown(int[] frames, long untilTick) {
    }

    private static final String MARK = "mc1_catalog", FILTER = "mc1_filter";
    private static final int REFRESH_TICKS = 20 * 20;
    private static final int PICTURE_TICKS = 20 * 60;
    private static final int CLICK_PAUSE_TICKS = 5;
    private static final int PEOPLE_PAUSE_TICKS = 40;
    private static final int PICTURE_MAP_ID = 2_000_000_000; // known to the client that gets it, never saved
    /** In place of a filter: the book lies open at the people for hire. */
    private static final String PEOPLE = "@people";

    private final BuilderJobManager builder;
    private final Map<String, Drawn> designs = new ConcurrentSkipListMap<>();
    private final Map<UUID, Shown> shown = new HashMap<>();
    private final Map<UUID, Long> lastClick = new HashMap<>();
    /** Percent off that Cedric's friends get; the director tells it with the book. */
    private final Map<UUID, Integer> cedricOff = new ConcurrentHashMap<>();
    /** One NPC for hire as the director describes him to one player; buttons: "Chests" or "Tactics" and the command behind it. */
    record Person(String name, String text, String button, String command) {
    }

    private final Map<UUID, List<Person>> people = new HashMap<>();
    private final AtomicBoolean reading = new AtomicBoolean();
    private final ExecutorService worker = Executors.newSingleThreadExecutor(task -> {
        Thread t = new Thread(task, "mc1-blueprint-catalog");
        t.setDaemon(true);
        t.setPriority(Thread.MIN_PRIORITY);
        return t;
    });
    private long tick;
    private int nextMap;

    BlueprintCatalog(BuilderJobManager builder) {
        this.builder = builder;
    }

    // ------------------------------------------------------------------ the designs

    /** Looks for new, changed and removed designs. Does nothing while the last look is still going on. */
    void refresh(MinecraftServer server) {
        if (!reading.compareAndSet(false, true)) return;
        worker.execute(() -> {
            try {
                Map<String, Long> there = builder.blueprintStamps();
                designs.keySet().retainAll(there.keySet());
                for (Map.Entry<String, Long> file : there.entrySet()) {
                    Drawn known = designs.get(file.getKey());
                    if (known != null && known.stamp() == file.getValue()) continue;
                    try {
                        Design design = builder.describe(server.overworld(), file.getKey());
                        if (design != null) designs.put(file.getKey(), new Drawn(file.getValue(), design));
                    } catch (Exception ex) { // the others are still drawn
                        HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Catalogue not complete: {} {}", file.getKey(), ex.toString());
                    }
                }
            } catch (Exception ex) {
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Catalogue not complete: {}", ex.toString());
            } finally {
                reading.set(false);
            }
        });
    }

    private List<Design> matching(String filter) {
        return designs.values().stream().map(Drawn::design).filter(d -> CatalogPolicy.matches(filter, d.slug())).toList();
    }

    // ------------------------------------------------------------------ the book

    /** Gives the player the catalogue, or turns the one he has to this filter. */
    public String give(ServerPlayer player, int cedricPercent, String filter) {
        if (player == null) return "ERR player_offline";
        cedricOff.put(player.getUUID(), cedricPercent);
        refresh(player.level().getServer());
        String wanted = filter == null ? "" : filter.trim().toLowerCase(Locale.ROOT);
        int fits = PEOPLE.equals(wanted) ? 1 : matching(wanted).size();
        String count = " n=" + designs.size() + " shown=" + fits;
        if (fits == 0 && !wanted.isEmpty()) return "CATALOG none" + count;
        for (int i = 0; i < player.getInventory().getContainerSize(); i++) {
            ItemStack has = player.getInventory().getItem(i);
            if (!isCatalog(has)) continue;
            write(has, player, wanted, null);
            return "CATALOG held" + count;
        }
        ItemStack book = new ItemStack(Items.WRITTEN_BOOK);
        write(book, player, wanted, null);
        if (!player.getInventory().add(book)) player.spawnAtLocation(player.level(), book); // no room: at his feet
        return "CATALOG given" + count;
    }

    static boolean isCatalog(ItemStack stack) {
        CustomData data = stack.is(Items.WRITTEN_BOOK) ? stack.get(DataComponents.CUSTOM_DATA) : null;
        return data != null && data.copyTag().getBooleanOr(MARK, false);
    }

    /** Using the book: its first page, as things are now. Opening it is left to the game. */
    public InteractionResult onUseItem(Player player, Level level, InteractionHand hand) {
        if (!(player instanceof ServerPlayer sp) || !isCatalog(sp.getItemInHand(hand))) return InteractionResult.PASS;
        refresh(sp.level().getServer());
        if (PEOPLE.equals(filterOf(sp.getItemInHand(hand)))) {
            askForPeople(sp); // who is free and what he costs changes: the pages come anew in a moment
            return InteractionResult.PASS;
        }
        write(sp.getItemInHand(hand), sp, filterOf(sp.getItemInHand(hand)), null);
        sp.inventoryMenu.broadcastChanges(); // the client opens what it holds
        return InteractionResult.PASS;
    }

    /** A click in the book: another design, or the list again when slug is empty. */
    public void open(ServerPlayer player, String slug) {
        InteractionHand hand = isCatalog(player.getMainHandItem()) ? InteractionHand.MAIN_HAND : InteractionHand.OFF_HAND;
        ItemStack book = player.getItemInHand(hand);
        if (!isCatalog(book)) {
            tell(player, "Hold Bram's catalogue in your hand for that.");
            return;
        }
        if (tooFast(player)) return;
        write(book, player, PEOPLE.equals(filterOf(book)) ? "" : filterOf(book), known(slug));
        player.inventoryMenu.broadcastChanges();
        player.connection.send(new ClientboundOpenBookPacket(hand));
    }

    /** The people for hire: prices, friendship and who is free are known to the director only. */
    public void askForPeople(ServerPlayer player) {
        // The director asks the server a dozen things for it: not again within two seconds, however fast somebody clicks
        if (!tooFast(player, PEOPLE_PAUSE_TICKS)) HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] CATALOG_PEOPLE {}", player.getScoreboardName());
    }

    /** The director hands in the people one by one, the first with `fresh`, and then opens the book. */
    public String addPerson(ServerPlayer player, boolean fresh, Person person) {
        if (player == null) return "ERR player_offline";
        List<Person> all = people.computeIfAbsent(player.getUUID(), k -> new ArrayList<>());
        if (fresh) all.clear();
        if (all.size() < 40) all.add(person);
        return "PEOPLE n=" + all.size();
    }

    public String openPeople(ServerPlayer player) {
        if (player == null) return "ERR player_offline";
        for (InteractionHand hand : InteractionHand.values()) {
            ItemStack book = player.getItemInHand(hand);
            if (!isCatalog(book)) continue;
            write(book, player, PEOPLE, null);
            player.inventoryMenu.broadcastChanges();
            player.connection.send(new ClientboundOpenBookPacket(hand));
            return "PEOPLE open";
        }
        for (int i = 0; i < player.getInventory().getContainerSize(); i++) {
            if (isCatalog(player.getInventory().getItem(i))) write(player.getInventory().getItem(i), player, PEOPLE, null);
        }
        return "PEOPLE ready";
    }

    private List<Component> peoplePages(ServerPlayer reader) {
        List<Person> all = people.getOrDefault(reader.getUUID(), List.of());
        MutableComponent first = Component.literal("For hire").withStyle(ChatFormatting.BOLD);
        first.append(plain("\n")).append(link("[Buildings]", "/catalog open", "Bram's designs")).append(plain("\n"));
        for (int i = 0; i < all.size(); i++) {
            int page = i + 2;
            first.append(plain("\n")).append(Component.literal(CatalogPolicy.oneLine(all.get(i).name(), false)).withStyle(s -> s.withBold(false)
                    .withColor(ChatFormatting.DARK_BLUE).withClickEvent(new ClickEvent.ChangePage(page))));
        }
        if (all.isEmpty()) first.append(plain("\nI am asking around.\nOpen me again in a moment."));
        List<Component> out = new ArrayList<>(List.of(first));
        for (Person p : all) {
            MutableComponent page = Component.literal(CatalogPolicy.oneLine(p.name(), true)).withStyle(ChatFormatting.BOLD);
            page.append(plain("\n")).append(Component.literal("[All]").withStyle(s -> s.withBold(false).withColor(ChatFormatting.DARK_BLUE)
                    .withClickEvent(new ClickEvent.ChangePage(1))));
            if (!p.button().isEmpty()) page.append(plain(" ")).append(link("[" + p.button() + "]", p.command(), "Opens in the chat"));
            out.add(page.append(plain("\n" + p.text())));
        }
        return out;
    }

    /** The director quotes it, as if the player had asked Bram to build it here. */
    public void price(ServerPlayer player, String slug) {
        Design design = known(slug);
        if (design == null || tooFast(player)) return;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] CATALOG_PRICE {} {}", player.getScoreboardName(), design.slug());
    }

    private Design known(String slug) {
        Drawn drawn = slug == null || slug.isEmpty() ? null : designs.get(slug);
        return drawn == null ? null : drawn.design();
    }

    private boolean tooFast(ServerPlayer player) {
        return tooFast(player, CLICK_PAUSE_TICKS);
    }

    private boolean tooFast(ServerPlayer player, int pause) {
        Long last = lastClick.put(player.getUUID(), tick);
        return last != null && tick - last < pause;
    }

    private static String filterOf(ItemStack book) {
        CustomData data = book.get(DataComponents.CUSTOM_DATA);
        return data == null ? "" : data.copyTag().getStringOr(FILTER, "");
    }

    private void write(ItemStack book, ServerPlayer reader, String filter, Design design) {
        CompoundTag mark = new CompoundTag();
        mark.putBoolean(MARK, true);
        mark.putString(FILTER, filter);
        book.set(DataComponents.CUSTOM_DATA, CustomData.of(mark));
        List<Filterable<Component>> pages = new ArrayList<>();
        for (Component page : design != null ? designPages(reader, design) : PEOPLE.equals(filter) ? peoplePages(reader) : listPages(filter)) pages.add(Filterable.passThrough(page));
        book.set(DataComponents.WRITTEN_BOOK_CONTENT, new WrittenBookContent(Filterable.passThrough("Bram's Catalogue"), "Bram", 0, pages, true));
    }

    private List<Component> listPages(String filter) {
        List<Component> out = new ArrayList<>();
        List<Design> all = matching(filter);
        for (List<Design> some : CatalogPolicy.pages(all, CatalogPolicy.NAMES_PER_PAGE)) {
            MutableComponent page = Component.literal(out.isEmpty() ? "Bram's Catalogue" : "More designs").withStyle(ChatFormatting.BOLD);
            page.append(plain("\n" + all.size() + (filter.isEmpty() ? " designs" : " for '" + filter + "'") + "\n"));
            if (out.isEmpty()) page.append(link("[NPCs for hire]", "/catalog people", "What they do, what they cost, how well you know them"));
            for (Design d : some) {
                page.append(plain("\n")).append(link(CatalogPolicy.oneLine(CatalogPolicy.title(d.slug()), false), "/catalog open " + d.slug(),
                        CatalogPolicy.title(d.slug()) + ": " + d.sizeX() + " by " + d.sizeZ() + ", " + d.sizeY() + " high"));
            }
            out.add(page);
        }
        if (out.isEmpty()) {
            out.add(Component.literal(reading.get() ? "I am still drawing.\nOpen me again in a moment." : "No design here yet."));
        }
        return out;
    }

    private List<Component> designPages(ServerPlayer reader, Design d) {
        int bond = builder.bondLevel(reader.getScoreboardName());
        int off = cedricOff.getOrDefault(reader.getUUID(), 0) + BondPolicy.priceOff(bond);
        // The buttons come first: a page shows 14 lines, and the numbers of a big design once pushed them off it
        MutableComponent first = Component.literal(CatalogPolicy.oneLine(CatalogPolicy.title(d.slug()), true)).withStyle(ChatFormatting.BOLD);
        first.append(plain("\n"));
        if (d.pictures().length > 0) first.append(link("[Show pictures]", "/catalog pictures " + d.slug(), "From all four corners, for a minute")).append(plain("\n"));
        first.append(link("[Build it here]", "/catalog price " + d.slug(), "Bram names the price first and waits for your yes")).append(plain("\n"));
        first.append(link("[All designs]", "/catalog open", "Back to the list")).append(plain("\n"));
        int[] fees = new int[CatalogPolicy.TIERS.length], seconds = new int[fees.length];
        for (int t = 0; t < fees.length; t++) {
            fees[t] = CatalogPolicy.fee(d.blocks(), t, off);
            seconds[t] = CatalogPolicy.seconds(d.blocks(), d.walk(), BuilderJobManager.ticksForTier(CatalogPolicy.TIERS[t]), BondPolicy.faster(bond));
        }
        first.append(plain(CatalogPolicy.facts(d.sizeX(), d.sizeY(), d.sizeZ(), d.blocks(), fees, seconds)));
        List<Component> out = new ArrayList<>(List.of(first));
        for (List<Map.Entry<String, Integer>> some : CatalogPolicy.pages(CatalogPolicy.byNeed(d.goods()), CatalogPolicy.GOODS_PER_PAGE)) {
            MutableComponent page = Component.literal("Materials").withStyle(ChatFormatting.BOLD);
            page.append(plain(" (" + d.goods().size() + " kinds)\n"));
            for (Map.Entry<String, Integer> e : some) {
                Identifier id = Identifier.tryParse("minecraft:" + e.getKey());
                page.append(plain("\n" + e.getValue() + " "));
                page.append(id == null ? plain(e.getKey()) : new ItemStack(BuiltInRegistries.ITEM.getValue(id)).getHoverName().copy().withStyle(plainStyle(ChatFormatting.BLACK)));
            }
            out.add(page);
        }
        if (d.leftOut() > 0) out.add(Component.literal(d.leftOut() + " chests, barrels and the like are left out. Set them yourself."));
        return out;
    }

    private static java.util.function.UnaryOperator<net.minecraft.network.chat.Style> plainStyle(ChatFormatting color) {
        return s -> s.withBold(false).withColor(color);
    }

    private static MutableComponent plain(String text) {
        return Component.literal(text).withStyle(plainStyle(ChatFormatting.BLACK));
    }

    private static MutableComponent link(String text, String command, String hint) {
        return Component.literal(text).withStyle(s -> s.withBold(false).withColor(ChatFormatting.DARK_BLUE)
                .withClickEvent(new ClickEvent.RunCommand(command)).withHoverEvent(new HoverEvent.ShowText(Component.literal(hint))));
    }

    private static void tell(ServerPlayer player, String text) {
        player.sendSystemMessage(Component.literal("\u2726 " + text).withStyle(ChatFormatting.YELLOW), false);
    }

    // ------------------------------------------------------------------ the pictures

    /** Four frames, two by two, in front of the player. Only his client knows them. */
    public void showPictures(ServerPlayer player, String slug) {
        Design design = known(slug);
        if (design == null || design.pictures().length < 4 || tooFast(player)) return;
        Direction facing = player.getDirection();
        BlockPos corner = null;
        for (int far : new int[]{3, 2, 4}) {
            BlockPos at = player.blockPosition().relative(facing, far).above();
            if (corner == null && cells(at, facing).stream().allMatch(p -> isFree(player.level(), p))) corner = at;
        }
        if (corner == null) {
            tell(player, "No room for the pictures here. Turn to open ground and click again.");
            return;
        }
        hide(player);
        List<BlockPos> cells = cells(corner, facing);
        int[] ids = new int[cells.size()];
        for (int i = 0; i < ids.length; i++) {
            MapId map = new MapId(PICTURE_MAP_ID + nextMap); // never one just shown: some client mods keep the old drawing
            nextMap = (nextMap + 1) % 256;
            player.connection.send(new ClientboundMapItemDataPacket(map, (byte) 0, true, Optional.empty(),
                    Optional.of(new MapItemSavedData.MapPatch(0, 0, BlueprintPainter.SIZE, BlueprintPainter.SIZE, design.pictures()[i]))));
            ItemFrame frame = new ItemFrame(player.level(), cells.get(i), facing.getOpposite());
            ItemStack picture = new ItemStack(Items.FILLED_MAP);
            picture.set(DataComponents.MAP_ID, map);
            frame.setItem(picture, false);
            ids[i] = frame.getId();
            player.connection.send(new ClientboundAddEntityPacket(frame, facing.getOpposite().get3DDataValue(), cells.get(i)));
            var data = frame.getEntityData().getNonDefaultValues();
            if (data != null) player.connection.send(new ClientboundSetEntityDataPacket(frame.getId(), data));
        }
        shown.put(player.getUUID(), new Shown(ids, tick + PICTURE_TICKS));
        player.level().playSound(null, player.blockPosition(), SoundEvents.BOOK_PAGE_TURN, SoundSource.PLAYERS, 0.8f, 1.0f);
        tell(player, CatalogPolicy.title(design.slug()) + " from its four corners, for a minute.");
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] CATALOG_PICTURES {} {}", player.getScoreboardName(), design.slug());
    }

    /** Top left, top right, bottom left, bottom right as the player sees them. */
    private static List<BlockPos> cells(BlockPos corner, Direction facing) {
        BlockPos right = corner.relative(facing.getClockWise());
        return List.of(corner.above(), right.above(), corner, right);
    }

    private static boolean isFree(ServerLevel level, BlockPos pos) {
        return level.isLoaded(pos) && level.getBlockState(pos).getCollisionShape(level, pos).isEmpty();
    }

    private void hide(ServerPlayer player) {
        Shown old = shown.remove(player.getUUID());
        if (old != null) player.connection.send(new ClientboundRemoveEntitiesPacket(old.frames()));
    }

    void tick(MinecraftServer server) {
        tick++;
        if (tick % REFRESH_TICKS == 1) refresh(server);
        if (shown.isEmpty() || tick % 20 != 0) return;
        Set<UUID> over = new HashSet<>();
        shown.forEach((id, s) -> {
            if (tick >= s.untilTick()) over.add(id);
        });
        for (UUID id : over) {
            ServerPlayer player = server.getPlayerList().getPlayer(id);
            if (player != null) hide(player);
            else shown.remove(id);
        }
    }

    void onDisconnect(ServerPlayer player) {
        shown.remove(player.getUUID());
        lastClick.remove(player.getUUID());
        people.remove(player.getUUID());
    }
}
