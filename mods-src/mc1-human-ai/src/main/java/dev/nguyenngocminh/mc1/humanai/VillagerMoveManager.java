package dev.nguyenngocminh.mc1.humanai;

import dev.nguyenngocminh.mc1.humanai.mixin.DisplayBillboardAccessor;
import dev.nguyenngocminh.mc1.humanai.mixin.EntityFlagsAccessor;
import dev.nguyenngocminh.mc1.humanai.mixin.TextDisplayAccessor;
import net.minecraft.ChatFormatting;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.particles.DustParticleOptions;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.network.chat.Component;
import net.minecraft.network.protocol.game.ClientboundAddEntityPacket;
import net.minecraft.network.protocol.game.ClientboundRemoveEntitiesPacket;
import net.minecraft.network.protocol.game.ClientboundSetEntityDataPacket;
import net.minecraft.network.syncher.SynchedEntityData;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.Display;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.npc.villager.Villager;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.shapes.VoxelShape;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

/**
 * Odette brings villagers somewhere else. Their owner points at them and at their places with the Surveyor's Wand; both
 * glow and carry the same number, for his eyes only. The work itself is kept in the contract and goes on after a restart.
 */
public final class VillagerMoveManager {

    /** One villager on the list of a contract. */
    record Move(UUID villager, BlockPos from, BlockPos to, int fee) {
    }

    private static final class Picked {
        final UUID villager;
        final BlockPos from;
        BlockPos to;
        int tagHere = -1, tagThere = -1; // signs in the air that only his client knows

        Picked(UUID villager, BlockPos from) {
            this.villager = villager;
            this.from = from;
        }
    }

    /** What a player has pointed at so far. */
    private static final class Choice {
        final String contractId;
        final Map<UUID, Picked> picked = new LinkedHashMap<>();
        long untilTick;
        BlockPos refused; // no villager can stand there: red for a moment
        long refusedUntil;

        Choice(String contractId, long untilTick) {
            this.contractId = contractId;
            this.untilTick = untilTick;
        }
    }

    /** The move a contract is at. Not saved: after a restart the first one on the list begins anew. */
    private static final class Work {
        final NpcNavigator.NavSession nav = new NpcNavigator.NavSession();
        int ticks, away;
        int moved, failed, refund;
        ChunkPos held;
    }

    private static final int GREEN = 0x40E060, RED = 0xE04040, GOLD = 0xFFC83C;
    private static final int DRAW_EVERY_TICKS = 10;

    private final HumanAiManager manager;
    private final Map<UUID, Choice> choices = new HashMap<>();
    private final Map<UUID, Long> lastClick = new HashMap<>();
    private final Map<String, Work> works = new HashMap<>();
    private long now;

    VillagerMoveManager(HumanAiManager manager) {
        this.manager = manager;
    }

    private WorkerContractManager.WorkerContract contract(String id) {
        WorkerContractManager.WorkerContract c = manager.getWorkerManager().getContract(id);
        return c != null && "odette".equals(c.workerType) ? c : null;
    }

    // ------------------------------------------------------------------ orders of the director

    public String begin(MinecraftServer server, String id, String playerName) {
        ServerPlayer player = manager.findOnlinePlayer(server, playerName);
        WorkerContractManager.WorkerContract c = contract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        if (player == null) return "ERR player_offline";
        if (!dimOf(player).equals(c.dimId)) return "ERR overworld_only";
        if (!c.villagerMoves.isEmpty()) return "ERR move_busy";
        drop(player);
        choices.put(player.getUUID(), new Choice(id, now + VillagerMovePolicy.CHOICE_TICKS));
        return "MOVE_BEGIN id=" + id;
    }

    public String quote(MinecraftServer server, String id, String playerName) {
        ServerPlayer player = manager.findOnlinePlayer(server, playerName);
        if (player == null) return "ERR player_offline";
        Choice choice = choices.get(player.getUUID());
        if (choice == null || !choice.contractId.equals(id)) return "MOVE n=0 placed=0 fee=0 untraded=0";
        int placed = 0, untraded = 0;
        for (Picked p : choice.picked.values()) {
            if (p.to != null) placed++;
            if (player.level().getEntity(p.villager) instanceof Villager v && v.getVillagerXp() == 0) untraded++;
        }
        return "MOVE n=" + choice.picked.size() + " placed=" + placed + " fee=" + fee(choice) + " untraded=" + untraded;
    }

    private static int fee(Choice choice) {
        return choice.picked.values().stream().filter(p -> p.to != null).mapToInt(p -> feeOf(p.from, p.to)).sum();
    }

    private static int feeOf(BlockPos from, BlockPos to) {
        return VillagerMovePolicy.fee(Math.sqrt(from.distSqr(to)));
    }

    /** Takes the fee and the choice in one step. Only what was named: a choice changed since has another price or is not complete. */
    public String start(MinecraftServer server, String id, String playerName, int fee, boolean paid) {
        WorkerContractManager wm = manager.getWorkerManager();
        WorkerContractManager.WorkerContract c = contract(id);
        ServerPlayer player = manager.findOnlinePlayer(server, playerName);
        if (c == null) return "ERR not_found_or_not_odette";
        if (player == null) return "ERR player_offline";
        if (PlayTogether.keepsApart(c.ownerLower, player.getScoreboardName())) return "ERR not_found";
        if ("traitor".equals(c.pauseReason)) return "ERR traitor";
        if (!c.villagerMoves.isEmpty()) return "ERR move_busy";
        Choice choice = choices.get(player.getUUID());
        if (choice == null || !choice.contractId.equals(id) || choice.picked.isEmpty()
                || choice.picked.values().stream().anyMatch(p -> p.to == null) || fee(choice) != fee) return "ERR move_changed";
        if (paid) {
            c.wagesPaid += fee;
        } else {
            boolean paused = c.paused; // nothing to sell does not keep the pay chest shut
            c.paused = false;
            String res;
            try {
                res = wm.chargeFlatFee(server, id, fee);
            } finally {
                c.paused = paused;
            }
            if (res.startsWith("ERR")) return res;
        }
        for (Picked p : choice.picked.values()) c.villagerMoves.add(new Move(p.villager, p.from, p.to, feeOf(p.from, p.to)));
        works.put(id, new Work());
        drop(player);
        c.dirty = true;
        wm.markDirty();
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_MOVE_START {} {} n={} fee={}", c.workerId, c.ownerName, c.villagerMoves.size(), fee);
        return "MOVE_STARTED n=" + c.villagerMoves.size();
    }

    /** Forgets the choice. Work that has begun ends too, and what is not done is paid back. */
    public String cancel(MinecraftServer server, String id, String playerName) {
        ServerPlayer player = manager.findOnlinePlayer(server, playerName);
        if (player != null) drop(player);
        WorkerContractManager.WorkerContract c = contract(id);
        if (c == null) return "ERR not_found_or_not_odette";
        int left = c.villagerMoves.size();
        if (left > 0) giveUp(server, c, true);
        return "MOVE_CANCELLED left=" + left;
    }

    /** Everything still on the list is called off and paid back; also when the contract ends. */
    void giveUp(MinecraftServer server, WorkerContractManager.WorkerContract c, boolean tell) {
        if (c.villagerMoves.isEmpty()) return;
        Work w = works.computeIfAbsent(c.id, k -> new Work());
        for (Move m : List.copyOf(c.villagerMoves)) fail(c, w, m, "cancelled");
        finish(server, c, w, tell);
    }

    // ------------------------------------------------------------------ pointing

    private static boolean holdsWand(ServerPlayer player) {
        ItemStack held = player.getMainHandItem();
        return held.is(Items.STICK) && held.getHoverName().getString().toLowerCase(Locale.ROOT).contains("surveyor");
    }

    private Choice openChoice(ServerPlayer player) {
        Choice choice = choices.get(player.getUUID());
        return choice != null && holdsWand(player) ? choice : null;
    }

    /** The game tells one click on an entity more than once. */
    private boolean isRepeat(ServerPlayer player) {
        Long last = lastClick.put(player.getUUID(), now);
        return last != null && now - last < 4;
    }

    public InteractionResult onUseEntity(ServerPlayer player, Entity entity) {
        Choice choice = openChoice(player);
        if (choice == null || !(entity instanceof Villager villager)) return InteractionResult.PASS;
        if (isRepeat(player)) return InteractionResult.SUCCESS;
        Picked old = choice.picked.remove(villager.getUUID());
        if (old != null) {
            unmark(player, old);
            retag(player, choice);
            say(player, "Left where he is.", ChatFormatting.YELLOW);
            return InteractionResult.SUCCESS;
        }
        String no = refusal(player, choice, villager);
        if (no != null) {
            say(player, no, ChatFormatting.RED);
            return InteractionResult.SUCCESS;
        }
        choice.untilTick = now + VillagerMovePolicy.CHOICE_TICKS;
        choice.picked.put(villager.getUUID(), new Picked(villager.getUUID(), villager.blockPosition()));
        retag(player, choice);
        state(player, choice);
        return InteractionResult.SUCCESS;
    }

    private String refusal(ServerPlayer player, Choice choice, Villager villager) {
        if (OdetteBrokerManager.isModMerchantVillager(villager)) return "He is not from any village.";
        if (choice.picked.size() >= VillagerMovePolicy.MAX_VILLAGERS) return "Ten at a time is all Odette can look after.";
        WorkerContractManager.WorkerContract mine = contract(choice.contractId);
        BlockPos at = villager.blockPosition();
        for (WorkerContractManager.WorkerContract c : manager.getWorkerManager().allContracts()) {
            if (mine == null || !PlayTogether.keepsApart(c.ownerLower, mine.ownerLower) || !"odette".equals(c.workerType) || !c.dimId.equals(dimOf(player))) continue;
            if (c.zoneMin != null && c.zoneMax != null && new AABB(c.zoneMin).minmax(new AABB(c.zoneMax)).contains(Vec3.atCenterOf(at))) {
                return "That villager trades for " + c.ownerName + ".";
            }
        }
        String other = manager.getBuilderManager().findOtherOwnerAt(player.level(), at, player.getScoreboardName().toLowerCase(Locale.ROOT));
        return other == null ? null : "That villager lives with " + other + ".";
    }

    public InteractionResult onUseBlock(ServerPlayer player, BlockHitResult hit) {
        Choice choice = openChoice(player);
        if (choice == null) return InteractionResult.PASS;
        if (isRepeat(player)) return InteractionResult.SUCCESS;
        choice.untilTick = now + VillagerMovePolicy.CHOICE_TICKS;
        BlockPos cell = cellMeant(player.level(), hit, player.isShiftKeyDown());
        for (Picked p : choice.picked.values()) {
            if (p.to != null && p.to.equals(cell)) { // pointed at once more: taken back
                p.to = null;
                retag(player, choice);
                state(player, choice);
                return InteractionResult.SUCCESS;
            }
        }
        if (choice.picked.isEmpty()) {
            say(player, "First right-click the villagers who shall move.", ChatFormatting.YELLOW);
            return InteractionResult.SUCCESS;
        }
        if (cell == null || !canStand(player.level(), cell)) {
            choice.refused = cell != null ? cell : hit.getBlockPos().relative(hit.getDirection());
            choice.refusedUntil = now + 60;
            say(player, "Nobody can stand there.", ChatFormatting.RED);
            return InteractionResult.SUCCESS;
        }
        Picked next = choice.picked.values().stream().filter(p -> p.to == null).findFirst().orElse(null);
        if (next == null) {
            say(player, "Everyone has a place. Click one of them to take it back, or tell Odette 'ready'.", ChatFormatting.YELLOW);
            return InteractionResult.SUCCESS;
        }
        next.to = cell;
        player.level().playSound(null, cell, SoundEvents.AMETHYST_BLOCK_CHIME, SoundSource.PLAYERS, 0.8f, 1.2f);
        retag(player, choice);
        state(player, choice);
        return InteractionResult.SUCCESS;
    }

    /**
     * The cell a click means: on a floor the one above it, on the wall of a cage the one behind it, sneaking turns that
     * round. Null when there is none; one that is no good is returned all the same, to be shown in red.
     */
    private static BlockPos cellMeant(ServerLevel level, BlockHitResult hit, boolean sneaking) {
        BlockPos at = hit.getBlockPos();
        Direction face = hit.getDirection();
        if (level.getBlockState(at).getCollisionShape(level, at).isEmpty()) return at.immutable(); // grass, a flower, a torch
        if (VillagerMovePolicy.goesThrough(face.getStepY(), sneaking)) {
            Direction in = face.getOpposite();
            for (int far = 1; far <= (in == Direction.DOWN ? 5 : 3); far++) {
                BlockPos cell = at.relative(in, far);
                if (canStand(level, cell)) return cell;
                if (in == Direction.DOWN) continue;
                for (int dy : new int[]{-1, 1, -2}) {
                    if (canStand(level, cell.above(dy))) return cell.above(dy);
                }
            }
        }
        BlockPos front = at.relative(face);
        for (int down = 0; down <= 3; down++) {
            if (canStand(level, front.below(down))) return front.below(down);
        }
        // A slab, a carpet or a trapdoor carries him inside its own cell
        return canStand(level, at) ? at.immutable() : front;
    }

    /** How high above the floor of the cell his feet are, or -1 when nothing carries him there. */
    private static double feetIn(ServerLevel level, BlockPos cell) {
        VoxelShape own = level.getBlockState(cell).getCollisionShape(level, cell);
        if (!own.isEmpty()) return own.max(Direction.Axis.Y) <= 0.6 ? own.max(Direction.Axis.Y) : -1;
        VoxelShape floor = level.getBlockState(cell.below()).getCollisionShape(level, cell.below());
        if (floor.isEmpty() || floor.max(Direction.Axis.Y) < 0.99) return -1;
        return Math.max(0.0, floor.max(Direction.Axis.Y) - 1.0);
    }

    private static Vec3 standIn(ServerLevel level, BlockPos cell) {
        return new Vec3(cell.getX() + 0.5, cell.getY() + Math.max(0.0, feetIn(level, cell)), cell.getZ() + 0.5);
    }

    private static AABB bodyIn(ServerLevel level, BlockPos cell) {
        Vec3 at = standIn(level, cell);
        return new AABB(at.x - 0.29, at.y + 0.01, at.z - 0.29, at.x + 0.29, at.y + 1.94, at.z + 0.29);
    }

    static boolean canStand(ServerLevel level, BlockPos cell) {
        if (!level.isLoaded(cell) || level.isOutsideBuildHeight(cell) || feetIn(level, cell) < 0) return false;
        for (BlockPos p : new BlockPos[]{cell.below(), cell, cell.above()}) {
            BlockState st = level.getBlockState(p);
            if (HumanPathfinder.isDangerousBlock(st) || (p != cell.below() && !st.getFluidState().isEmpty())) return false;
        }
        AABB body = bodyIn(level, cell);
        for (BlockPos p : BlockPos.betweenClosed(BlockPos.containing(body.getMinPosition()), BlockPos.containing(body.getMaxPosition()))) {
            for (AABB box : level.getBlockState(p).getCollisionShape(level, p).toAabbs()) {
                if (box.move(p).intersects(body)) return false;
            }
        }
        return true;
    }

    private static void say(ServerPlayer player, String text, ChatFormatting color) {
        player.sendSystemMessage(Component.literal("\u2726 " + text).withStyle(color), true);
    }

    private static void state(ServerPlayer player, Choice choice) {
        long placed = choice.picked.values().stream().filter(p -> p.to != null).count();
        int n = choice.picked.size();
        say(player, n + (n == 1 ? " villager, " : " villagers, ") + placed + (placed == 1 ? " place" : " places")
                + (placed == n ? ", " + fee(choice) + " Emeralds. Tell Odette 'ready'." : ". Now click where number " + (placed + 1) + " shall stand."),
                ChatFormatting.GOLD);
    }

    // ------------------------------------------------------------------ what only he sees

    /** Same number on a villager and on his place. Signs of an earlier numbering go. */
    private void retag(ServerPlayer player, Choice choice) {
        int n = 0;
        for (Picked p : choice.picked.values()) {
            untag(player, p);
            n++;
            p.tagThere = p.to == null ? -1 : tag(player, standIn(player.level(), p.to).add(0, 2.2, 0), String.valueOf(n), ChatFormatting.GREEN);
        }
    }

    private static int tag(ServerPlayer player, Vec3 at, String text, ChatFormatting color) {
        return tag(player, at, Component.literal(text).withStyle(color, ChatFormatting.BOLD));
    }

    /** Floating words that only this player sees, also through walls. Returns the entity id his client knows them by. */
    static int tag(ServerPlayer player, Vec3 at, Component text) {
        Display.TextDisplay sign = new Display.TextDisplay(EntityTypes.TEXT_DISPLAY, player.level());
        player.connection.send(new ClientboundAddEntityPacket(sign.getId(), sign.getUUID(), at.x, at.y, at.z, 0f, 0f,
                EntityTypes.TEXT_DISPLAY, 0, Vec3.ZERO, 0.0));
        player.connection.send(new ClientboundSetEntityDataPacket(sign.getId(), List.of(
                SynchedEntityData.DataValue.create(TextDisplayAccessor.mc1$text(), text),
                SynchedEntityData.DataValue.create(TextDisplayAccessor.mc1$style(), Display.TextDisplay.FLAG_SEE_THROUGH),
                SynchedEntityData.DataValue.create(DisplayBillboardAccessor.mc1$billboard(), (byte) 3)))); // turns to the eye
        return sign.getId();
    }

    private static void untag(ServerPlayer player, Picked p) {
        for (int id : new int[]{p.tagHere, p.tagThere}) {
            if (id >= 0) player.connection.send(new ClientboundRemoveEntitiesPacket(id));
        }
        p.tagHere = -1;
        p.tagThere = -1;
    }

    private static void glow(ServerPlayer player, Entity villager, boolean on) {
        byte real = villager.getEntityData().get(EntityFlagsAccessor.mc1$flags());
        player.connection.send(new ClientboundSetEntityDataPacket(villager.getId(), List.of(
                SynchedEntityData.DataValue.create(EntityFlagsAccessor.mc1$flags(), on ? (byte) (real | 0x40) : real))));
    }

    private static void unmark(ServerPlayer player, Picked p) {
        untag(player, p);
        Entity villager = player.level().getEntity(p.villager);
        if (villager != null) glow(player, villager, false);
    }

    private void drop(ServerPlayer player) {
        Choice old = choices.remove(player.getUUID());
        if (old != null) old.picked.values().forEach(p -> unmark(player, p));
    }

    private void draw(ServerPlayer player, Choice choice) {
        ServerLevel level = player.level();
        int n = 0;
        for (Picked p : choice.picked.values()) {
            n++;
            if (level.getEntity(p.villager) instanceof Villager v) {
                glow(player, v, true);
                if (p.tagHere >= 0) player.connection.send(new ClientboundRemoveEntitiesPacket(p.tagHere)); // he walks about
                p.tagHere = tag(player, v.position().add(0, 2.5, 0), String.valueOf(n), ChatFormatting.GOLD);
            }
            if (p.to != null) box(player, p.to, canStand(level, p.to) ? GREEN : RED);
        }
        if (choice.refused != null && now < choice.refusedUntil) box(player, choice.refused, RED);
    }

    private static void box(ServerPlayer player, BlockPos cell, int color) {
        DustParticleOptions dust = new DustParticleOptions(color, 0.6f);
        for (double[] p : BuildPreviewPolicy.standBox(cell.getX(), cell.getY(), cell.getZ())) {
            player.level().sendParticles(player, dust, true, true, p[0], p[1], p[2], 1, 0, 0, 0, 0);
        }
    }

    void onDisconnect(ServerPlayer player) {
        choices.remove(player.getUUID());
        lastClick.remove(player.getUUID());
    }

    // ------------------------------------------------------------------ the work

    public void tick(MinecraftServer server, long serverTick) {
        now = serverTick;
        if (!choices.isEmpty() && serverTick % DRAW_EVERY_TICKS == 0) {
            for (UUID id : new ArrayList<>(choices.keySet())) {
                ServerPlayer player = server.getPlayerList().getPlayer(id);
                Choice choice = choices.get(id);
                if (player == null) choices.remove(id);
                else if (serverTick > choice.untilTick || contract(choice.contractId) == null || !dimOf(player).equals("minecraft:overworld")) drop(player);
                else draw(player, choice);
            }
        }
        for (WorkerContractManager.WorkerContract c : new ArrayList<>(manager.getWorkerManager().allContracts())) {
            if ("odette".equals(c.workerType) && !c.villagerMoves.isEmpty()) work(server, c, serverTick);
        }
    }

    /** True while she is busy with it: her own trade waits. */
    boolean isMoving(WorkerContractManager.WorkerContract c) {
        return !c.villagerMoves.isEmpty();
    }

    private void work(MinecraftServer server, WorkerContractManager.WorkerContract c, long serverTick) {
        ServerLevel level = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (level == null) return;
        Work w = works.computeIfAbsent(c.id, k -> new Work());
        Move m = c.villagerMoves.get(0);
        w.ticks++;
        if (!level.isLoaded(m.from())) {
            hold(level, w, m.from());
            if (w.ticks > VillagerMovePolicy.LOAD_TICKS) next(server, c, w, m, "far");
            return;
        }
        if (!(level.getEntity(m.villager()) instanceof Villager villager) || !villager.isAlive()) {
            hold(level, w, m.from()); // his chunk may be here before he is
            if (w.ticks > VillagerMovePolicy.LOAD_TICKS) next(server, c, w, m, "gone");
            return;
        }
        ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
        if (bot == null || bot.level() != level) {
            if (w.away++ % 200 == 0) HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_WAKE {} {} odette", c.workerId, c.ownerName);
            if (w.away < 1200) {
                w.ticks = 0;
                return; // on her way; after a minute the villager goes without her
            }
        } else if (bot.distanceTo(villager) > 3.0 && w.ticks < VillagerMovePolicy.WALK_TICKS) {
            if (w.ticks == 1 && bot.distanceTo(villager) > 48.0) {
                Vec3 near = HumanPathfinder.findSafeStandNear(level, villager.position(), villager.position(), 6.0);
                if (near != null) bot.teleportTo(near.x, near.y, near.z);
            }
            manager.getNavigator().stepToward(bot, w.nav, villager.position(), 2.5, false, false, c.ownerLower, manager, serverTick);
            return;
        }
        if (villager.getTradingPlayer() != null && w.ticks < VillagerMovePolicy.WALK_TICKS * 3) return; // somebody is buying from him
        level.getChunk(m.to()); // one chunk, for one moment
        if (!canStand(level, m.to()) || isTaken(level, m.to(), villager)) {
            next(server, c, w, m, "blocked");
            return;
        }
        Vec3 to = standIn(level, m.to());
        puff(level, villager.position());
        if (villager.isSleeping()) villager.stopSleeping();
        villager.stopRiding();
        villager.getNavigation().stop();
        villager.teleportTo(to.x, to.y, to.z);
        villager.fallDistance = 0.0f;
        SaveGuard.markBlock(level, m.from());
        SaveGuard.markBlock(level, m.to());
        puff(level, to);
        w.moved++;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_MOVED_ONE {} {} ({},{},{}) -> ({},{},{})", c.workerId, c.ownerName,
                m.from().getX(), m.from().getY(), m.from().getZ(), m.to().getX(), m.to().getY(), m.to().getZ());
        next(server, c, w, m, null);
    }

    private static boolean isTaken(ServerLevel level, BlockPos cell, Villager who) {
        return !level.getEntitiesOfClass(LivingEntity.class, bodyIn(level, cell), e -> e != who && e.isAlive() && !e.isSpectator()).isEmpty();
    }

    private static void puff(ServerLevel level, Vec3 at) {
        level.sendParticles(ParticleTypes.HAPPY_VILLAGER, at.x, at.y + 1.0, at.z, 14, 0.4, 0.7, 0.4, 0.02);
        level.playSound(null, BlockPos.containing(at), SoundEvents.VILLAGER_YES, SoundSource.NEUTRAL, 0.7f, 1.0f);
    }

    /** Keeps the chunk of a far villager until he is there. One that somebody else holds is left alone. */
    private static void hold(ServerLevel level, Work w, BlockPos at) {
        ChunkPos chunk = new ChunkPos(at.getX() >> 4, at.getZ() >> 4);
        if (w.held != null || level.getForceLoadedChunks().contains(chunk.pack())) return;
        w.held = chunk;
        level.setChunkForced(at.getX() >> 4, at.getZ() >> 4, true);
    }

    private void next(MinecraftServer server, WorkerContractManager.WorkerContract c, Work w, Move m, String problem) {
        if (problem == null) c.villagerMoves.remove(m);
        else fail(c, w, m, problem);
        ServerLevel level = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (w.held != null && level != null) level.setChunkForced(m.from().getX() >> 4, m.from().getZ() >> 4, false);
        w.held = null;
        w.ticks = 0;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        if (c.villagerMoves.isEmpty()) finish(server, c, w, true);
    }

    private static void fail(WorkerContractManager.WorkerContract c, Work w, Move m, String problem) {
        c.villagerMoves.remove(m);
        w.failed++;
        w.refund += m.fee();
        // Back to where the pay lies; without a pay chest it stays as credit and comes with the end of the contract
        if (c.payChestPos != null) c.escrow.add(new ItemStack(Items.EMERALD, m.fee()));
        else c.creditBalance += m.fee();
        c.wagesPaid = Math.max(0, c.wagesPaid - m.fee());
        c.dirty = true;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_MOVE_FAILED {} {} {} ({},{},{})", c.workerId, c.ownerName, problem,
                m.from().getX(), m.from().getY(), m.from().getZ());
    }

    private void finish(MinecraftServer server, WorkerContractManager.WorkerContract c, Work w, boolean tell) {
        works.remove(c.id);
        ServerLevel level = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (w.refund > 0 && level != null) WorkerContractManager.putAway(level, c.chests("pay"), c.escrow, c.ownerName);
        manager.getWorkerManager().markDirty();
        if (tell) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] ODETTE_MOVE {} {} moved={} failed={} refund={}", c.workerId, c.ownerName, w.moved, w.failed, w.refund);
        }
    }

    private static String dimOf(ServerPlayer player) {
        return player.level().dimension().identifier().toString();
    }
}
