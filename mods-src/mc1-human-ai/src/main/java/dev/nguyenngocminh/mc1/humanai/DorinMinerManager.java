package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.ItemTags;
import net.minecraft.world.Container;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.enchantment.Enchantment;
import net.minecraft.world.item.enchantment.EnchantmentHelper;
import net.minecraft.world.item.enchantment.Enchantments;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.FallingBlock;
import net.minecraft.world.level.block.HorizontalDirectionalBlock;
import net.minecraft.world.level.block.LiquidBlock;
import net.minecraft.world.level.block.SpawnerBlock;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.ChestType;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ThreadLocalRandom;
import java.util.function.Predicate;

/**
 * Live Minecraft integration for H3 Dorin (and extra Brokk) Deep Tunnel Miner.
 *
 * Strictly enforces:
 * - Overworld-only shafts (H0.4), chained segments up to 1,024 blocks each (1x2, 2x3, 3x3).
 * - Fire Resistance while active, 6-face fluid check & cobblestone seal BEFORE breaking any block.
 * - Gravel/sand ceiling support before advancing, bridged caves with cobblestone railings,
 *   walkable cobblestone stairs, torches every 8 blocks (warns & continues if supply chest lacks torches).
 * - Exact item conservation: dug drops go into ItemEscrow -> outputChest; sealing/bridging/stairs/railings
 *   consume real cobblestone from escrow -> supplyChest -> outputChest (stops cleanly on no_cobble / output_full).
 * - Pickaxe: unbreakable non-Fortune iron default, or a better supply-chest pickaxe (real speed, Efficiency and
 *   Unbreaking) returned at <5% durability.
 * - Opt-in ore vein mining (<=32 blocks, <=6 from tunnel, cobble backfill, integer 16/8/1 credit ledger).
 * - Digs and replaces natural blocks only (H3DorinPolicy allowlist); anything else, a protected block or an
 *   unapproved Bell zone stops him BEFORE the first change, or is passed within 8 blocks when the owner is offline.
 * - Pay, output and supply chests stay loaded while he works; a chest that is not loaded is never "unpaid".
 * - SaveGuard applied to every broken/placed block and modified chest chunk.
 */
public final class DorinMinerManager {

    private static final int MAX_FALLING_SCAN_HEIGHT = 12;
    private static final int BELL_SCAN_MARGIN = 16; // farthest block one step (or its detour) can touch
    private static final int CHEST_AWAY_REPORT_TICKS = 100;
    private static final long UNPAID_RETRY_TICKS = 100L;

    private static final class DorinRuntime {
        List<H3DorinPolicy.TunnelStep> cachedSteps = List.of();
        int cachedSegHash = 0;
        String lastStopReason = "";
        final Set<BlockPos> tunnelAirSet = new HashSet<>();
        final Map<String, Integer> oreReportedAtStep = new HashMap<>();
        int digWait = 0;
        final BondPolicy.Pace pace = new BondPolicy.Pace();
        int chestAwayTicks = 0;
        long retryAtTick = 0L;
        int detourUntilStep = 0;
        boolean bellNear = false;
    }

    /** ceiling = sand/gravel to swap for cobblestone, seals = fluids to plug, floors = gaps to bridge. */
    private record StepPlan(
            Set<BlockPos> dig, Set<BlockPos> ceiling, Set<BlockPos> seals, Set<BlockPos> floors,
            String obstacle, BlockPos obstacleAt
    ) {
    }

    private final Map<String, DorinRuntime> runtimes = new ConcurrentHashMap<>();
    private volatile boolean flagEnabled = false;
    private volatile int blocksPerEmerald = H3DorinPolicy.DEFAULT_BLOCKS_PER_EMERALD;
    private HumanAiManager manager;

    public void setManager(HumanAiManager manager) {
        this.manager = manager;
    }

    public String setFlag(boolean enabled) {
        this.flagEnabled = enabled;
        return "DORIN_FLAG=" + enabled;
    }

    public String syncConfig(String spec) {
        if (spec == null || spec.isBlank()) return "ERR empty";
        for (String tok : spec.trim().split("\\s+")) {
            String[] kv = tok.split("=", 2);
            if (kv.length != 2) continue;
            if ("bpe".equals(kv[0].trim())) {
                try {
                    blocksPerEmerald = Math.max(1, Integer.parseInt(kv[1].trim()));
                } catch (NumberFormatException ignored) { }
            }
        }
        return "DORIN_CFG bpe=" + blocksPerEmerald;
    }

    public String setStartPos(String id, BlockPos pos) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        c.dorinStartPos = pos.immutable();
        c.dorinStepIdx = 0;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        runtimes.remove(c.id);
        return String.format(Locale.ROOT, "DORIN_START id=%s pos=%d,%d,%d", c.id, pos.getX(), pos.getY(), pos.getZ());
    }

    public String setOutputChest(MinecraftServer server, String id, BlockPos pos) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null && lvl.isLoaded(pos)) {
            BlockEntity be = lvl.getBlockEntity(pos);
            if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) return "ERR loot_table_chest";
            if (!(be instanceof Container)) return "ERR not_container";
            if (BuilderJobManager.isBuildOwnershipEnabled()) {
                String other = manager.getBuilderManager().findOtherOwnerAt(lvl, pos, c.ownerLower);
                if (other != null) return "ERR claimed_by:" + other;
            }
        }
        c.dorinOutputChest = pos.immutable();
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return String.format(Locale.ROOT, "DORIN_OUTPUT id=%s pos=%d,%d,%d", c.id, pos.getX(), pos.getY(), pos.getZ());
    }

    public String setSupplyChest(MinecraftServer server, String id, BlockPos pos) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        if (lvl != null && lvl.isLoaded(pos)) {
            BlockEntity be = lvl.getBlockEntity(pos);
            if (be instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) return "ERR loot_table_chest";
            if (!(be instanceof Container)) return "ERR not_container";
        }
        c.supplyChestPos = pos.immutable();
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return String.format(Locale.ROOT, "DORIN_SUPPLY id=%s pos=%d,%d,%d", c.id, pos.getX(), pos.getY(), pos.getZ());
    }

    private static final int MAX_SEGMENTS = 16;

    public String addSegment(String id, String typeRaw, String dirRaw, int length, String profileRaw) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        if (!H3DorinPolicy.isValidSegmentLength(length)) return "ERR bad_length_1_1024";
        if (c.dorinStartPos != null && !c.dorinSegments.isEmpty()) {
            List<H3DorinPolicy.TunnelStep> steps = getSteps(c, runtimes.computeIfAbsent(c.id, k -> new DorinRuntime()));
            if (H3DorinPolicy.mayForgetDug(c.dorinSegments.size(), MAX_SEGMENTS, c.dorinStepIdx, steps.size())) {
                H3DorinPolicy.TunnelStep last = steps.get(steps.size() - 1);
                c.dorinStartPos = new BlockPos(last.floorX(), last.floorY(), last.floorZ());
                c.dorinStepIdx = 0;
                c.dorinSegments.clear();
            }
        }
        if (c.dorinSegments.size() >= MAX_SEGMENTS) return "ERR too_many_segments";
        H3DorinPolicy.SegmentType type = H3DorinPolicy.parseSegmentType(typeRaw);
        H3DorinPolicy.Direction2D dir = H3DorinPolicy.parseDirection(dirRaw);
        H3DorinPolicy.Profile prof = H3DorinPolicy.parseProfile(profileRaw);
        c.dorinSegments.add(new H3DorinPolicy.TunnelSegment(type, dir, length, prof));
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        runtimes.remove(c.id);
        return String.format(
                Locale.ROOT, "DORIN_SEG_ADDED id=%s segs=%d type=%s dir=%s len=%d prof=%s",
                c.id, c.dorinSegments.size(), type.name(), dir.name(), length, prof.name()
        );
    }

    public String clearSegments(String id) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        c.dorinSegments.clear();
        c.dorinStepIdx = 0;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        runtimes.remove(c.id);
        return "DORIN_SEGS_CLEARED id=" + c.id;
    }

    public String setMineOres(String id, boolean allow) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        c.dorinMineOres = allow;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "DORIN_MINE_ORES id=" + c.id + " allow=" + allow;
    }

    public String setDiscardCobble(String id, boolean discard) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        c.dorinDiscardCobble = discard;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "DORIN_DISCARD_COBBLE id=" + c.id + " discard=" + discard;
    }

    public String setBellApproved(String id, boolean approved) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        c.dorinBellApproved = approved;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        return "DORIN_BELL_APPROVED id=" + c.id + " approved=" + approved;
    }

    public String startContract(String id) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        if (!flagEnabled) return "ERR flag_off";
        if (!"minecraft:overworld".equals(c.dimId)) return "ERR overworld_only";
        if (c.dorinStartPos == null || c.dorinSegments.isEmpty()) return "ERR missing_plan";
        c.paused = false;
        c.pauseReason = "";
        c.unpaidSinceMs = 0L;
        c.hasWork = true;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        DorinRuntime rt = runtimes.computeIfAbsent(c.id, k -> new DorinRuntime());
        rt.lastStopReason = "";
        rt.retryAtTick = 0L;
        return "DORIN_STARTED id=" + c.id + " steps=" + getSteps(c, rt).size();
    }

    public String statusLine(String id) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        DorinRuntime rt = runtimes.computeIfAbsent(c.id, k -> new DorinRuntime());
        int totalSteps = (c.dorinStartPos == null) ? 0 : getSteps(c, rt).size();
        return String.format(
                Locale.ROOT,
                "DORIN id=%s flag=%s step=%d/%d mined=%d built=%d seals=%d oreC=%d oreM=%d oreR=%d oreWages=%d wages=%d escrow=%d pickRet=%d mineOres=%s discard=%s paused=%s reason=%s",
                c.id, flagEnabled, c.dorinStepIdx, totalSteps,
                c.dorinBlocksMinedTotal, c.dorinBlocksBuiltTotal, c.dorinSealsPlaced,
                c.dorinOresCommonTotal, c.dorinOresMidTotal, c.dorinOresRareTotal, c.dorinOreWagesPaid,
                c.wagesPaid, c.escrow.auditTotalCount(), c.dorinPickaxeReturns,
                c.dorinMineOres, c.dorinDiscardCobble, c.paused, c.pauseReason.isEmpty() ? "none" : c.pauseReason
        );
    }

    /** What he waits for without being stopped, such as chests that are out of reach. */
    public String idleReason(String contractId) {
        DorinRuntime rt = runtimes.get(contractId);
        return rt == null ? "" : rt.lastStopReason;
    }

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null || manager == null) return;
        WorkerContractManager wm = manager.getWorkerManager();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if ("dorin".equals(c.workerType)) wm.runGuarded(c, () -> workOrRest(server, wm, c, serverTick));
        }
    }

    private boolean workOrRest(
            MinecraftServer server, WorkerContractManager wm, WorkerContractManager.WorkerContract c, long serverTick
    ) {
        ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
        boolean working = flagEnabled && !c.paused && c.hasWork && c.caveTicksLeft <= 0 // the tunnel rests during a caving trip
                && lvl != null && "minecraft:overworld".equals(c.dimId)
                && c.dorinStartPos != null && !c.dorinSegments.isEmpty()
                && wm.isActiveTurnForOwner("dorin", c.ownerName);
        if (working) {
            tickContract(server, lvl, wm, c, serverTick);
        } else if (!c.forcedChunkKeys.isEmpty()) {
            wm.releaseContractForcedChunksSafely(server, c);
        }
        return working;
    }

    private void tickContract(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            long serverTick
    ) {
        ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
        DorinRuntime rt = runtimes.computeIfAbsent(c.id, k -> new DorinRuntime());
        List<H3DorinPolicy.TunnelStep> steps = getSteps(c, rt);
        boolean finished = c.dorinStepIdx >= steps.size();
        if (bot == null && !finished) {
            // Asleep: WorkerContractManager wakes him via WORKER_WAKE
            if (!c.forcedChunkKeys.isEmpty()) wm.releaseContractForcedChunksSafely(server, c);
            return;
        }

        boolean chestAway = false;
        for (BlockPos p : chestPositions(c)) {
            if (!isChestLoaded(lvl, p)) chestAway = true;
        }
        if (chestAway || serverTick % 20L == 0L) holdChestChunks(server, lvl, wm, c);
        if (chestAway) {
            // Never "unpaid": nobody can tell what is in a chest that is not loaded
            if (++rt.chestAwayTicks >= CHEST_AWAY_REPORT_TICKS) emitStopOnce(c, rt, "chest_unloaded");
            return;
        }
        rt.chestAwayTicks = 0;

        if (finished) {
            returnActivePickaxeIfAny(lvl, c);
            if (!flushEscrow(lvl, wm, c, rt)) return; // hasWork stays true: the haul is still with him
            c.hasWork = false;
            c.dirty = true;
            wm.markDirty();
            emitStopOnce(c, rt, "done");
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} dorin", c.workerId, c.ownerName);
            return;
        }

        bot.addEffect(new MobEffectInstance(MobEffects.FIRE_RESISTANCE, 200, 0, true, false));
        if (bot.level() != lvl) return;
        if (rt.digWait > 0) {
            rt.digWait--;
            return;
        }
        if (serverTick < rt.retryAtTick) return;
        if (c.escrow.auditTotalCount() >= 512 && !flushEscrow(lvl, wm, c, rt)) return;

        // Woken far from the face: go back to the last dug step so the chunks around it load
        BlockPos stand = c.dorinStepIdx == 0 ? c.dorinStartPos : standPos(steps.get(c.dorinStepIdx - 1));
        if (Math.sqrt(bot.blockPosition().distSqr(stand)) > 8.0) {
            bot.setPos(stand.getX() + 0.5, stand.getY(), stand.getZ() + 0.5);
        }

        H3DorinPolicy.TunnelStep step = steps.get(c.dorinStepIdx);
        if (!processStep(server, lvl, wm, c, rt, bot, steps, step, serverTick)) return;
        rt.lastStopReason = "";
        c.dorinStepIdx++;
        c.totalUnitsDone++;
        c.dirty = true;
        wm.markDirty();
        // Keep Dorin visually advancing right on the tunnel floor
        BlockPos here = standPos(step);
        bot.setPos(here.getX() + 0.5, here.getY(), here.getZ() + 0.5);
    }

    private static BlockPos standPos(H3DorinPolicy.TunnelStep step) {
        return new BlockPos(step.floorX(), step.standY(), step.floorZ());
    }

    private static List<BlockPos> chestPositions(WorkerContractManager.WorkerContract c) {
        return new ArrayList<>(c.allChests());
    }

    /** Keeps his chests loaded while he works. Chunks somebody else already forced are never claimed, so never released. */
    private void holdChestChunks(
            MinecraftServer server, ServerLevel lvl, WorkerContractManager wm, WorkerContractManager.WorkerContract c
    ) {
        Map<Long, BlockPos> want = new HashMap<>();
        for (BlockPos p : chestPositions(c)) {
            for (BlockPos half : chestHalves(lvl, p)) {
                want.put((((long) (half.getX() >> 4)) << 32) ^ ((half.getZ() >> 4) & 0xFFFFFFFFL), half);
            }
        }
        if (!want.keySet().containsAll(c.forcedChunkKeys)) wm.releaseContractForcedChunksSafely(server, c);
        var forced = lvl.getForceLoadedChunks();
        for (Map.Entry<Long, BlockPos> e : want.entrySet()) {
            if (forced.contains(ChunkPos.pack(e.getValue()))) continue;
            lvl.setChunkForced(e.getValue().getX() >> 4, e.getValue().getZ() >> 4, true);
            if (c.forcedChunkKeys.add(e.getKey())) {
                c.dirty = true;
                wm.markDirty();
            }
        }
    }

    private static List<BlockPos> chestHalves(ServerLevel lvl, BlockPos pos) {
        if (lvl.isLoaded(pos)) {
            BlockState bs = lvl.getBlockState(pos);
            if (bs.getBlock() instanceof ChestBlock && bs.getValue(ChestBlock.TYPE) != ChestType.SINGLE) {
                return List.of(pos, pos.relative(ChestBlock.getConnectedDirection(bs)));
            }
        }
        return List.of(pos);
    }

    private static boolean isChestLoaded(ServerLevel lvl, BlockPos pos) {
        for (BlockPos half : chestHalves(lvl, pos)) {
            if (!lvl.isLoaded(half)) return false;
        }
        return true;
    }

    /** Both halves of a double chest; null when it is not loaded, gone, or an unopened loot chest. */
    private static Container openChest(ServerLevel lvl, BlockPos pos) {
        if (pos == null || !isChestLoaded(lvl, pos)) return null;
        for (BlockPos half : chestHalves(lvl, pos)) {
            if (lvl.getBlockEntity(half) instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) return null;
        }
        BlockState bs = lvl.getBlockState(pos);
        if (bs.getBlock() instanceof ChestBlock cb) return ChestBlock.getContainer(cb, bs, lvl, pos, true);
        return lvl.getBlockEntity(pos) instanceof Container cont ? cont : null;
    }

    private static void markChest(ServerLevel lvl, BlockPos pos) {
        for (BlockPos half : chestHalves(lvl, pos)) SaveGuard.markBlock(lvl, half);
    }

    static boolean isFluid(BlockState bs) {
        return bs.getBlock() instanceof LiquidBlock || !bs.getFluidState().isEmpty();
    }

    static String blockId(BlockState bs) {
        return BuiltInRegistries.BLOCK.getKey(bs.getBlock()).toString().toLowerCase(Locale.ROOT);
    }

    static H3DorinPolicy.OverheadCell overheadCell(BlockState bs) {
        if (bs.isAir()) return H3DorinPolicy.OverheadCell.AIR;
        if (isFluid(bs)) return H3DorinPolicy.OverheadCell.FLUID;
        return bs.getBlock() instanceof FallingBlock ? H3DorinPolicy.OverheadCell.FALLING : H3DorinPolicy.OverheadCell.SOLID;
    }

    /**
     * Everything one step digs or replaces, checked for obstacles BEFORE the first block changes.
     * Returns null while a needed chunk is not loaded (never sync-loads).
     */
    private StepPlan planStep(
            ServerLevel lvl, WorkerContractManager.WorkerContract c, DorinRuntime rt, H3DorinPolicy.TunnelStep step
    ) {
        Set<BlockPos> dig = new LinkedHashSet<>();
        for (H3DorinPolicy.Pos p : H3DorinPolicy.excavationBlocks(step)) {
            BlockPos bp = new BlockPos(p.x(), p.y(), p.z());
            if (!lvl.isLoaded(bp)) return null;
            dig.add(bp);
        }
        int topY = step.baseY() + step.clearCells() - 1;
        Set<BlockPos> ceiling = new LinkedHashSet<>();
        Set<BlockPos> seals = new LinkedHashSet<>();
        for (BlockPos bp : dig) {
            for (Direction d : Direction.values()) {
                BlockPos nb = bp.relative(d);
                if (dig.contains(nb) || rt.tunnelAirSet.contains(nb)) continue;
                if (!lvl.isLoaded(nb)) {
                    if (nb.getY() == bp.getY()) return null;
                    continue; // above or below the world
                }
                if (isFluid(lvl.getBlockState(nb))) seals.add(nb);
            }
            if (bp.getY() != topY) continue;
            List<H3DorinPolicy.OverheadCell> up = new ArrayList<>();
            for (int dy = 1; dy <= MAX_FALLING_SCAN_HEIGHT && lvl.isLoaded(bp.above(dy)); dy++) {
                up.add(overheadCell(lvl.getBlockState(bp.above(dy))));
                if (up.get(dy - 1) == H3DorinPolicy.OverheadCell.SOLID) break;
            }
            if (!up.isEmpty() && up.get(0) == H3DorinPolicy.OverheadCell.FALLING) ceiling.add(bp.above());
            int hit = H3DorinPolicy.firstOverheadFluid(up);
            if (hit >= 0) seals.add(bp.above(hit + 1));
        }
        Set<BlockPos> floors = new LinkedHashSet<>();
        for (H3DorinPolicy.Pos fp : H3DorinPolicy.floorBlocks(step)) {
            BlockPos fbp = new BlockPos(fp.x(), fp.y(), fp.z());
            if (lvl.isLoaded(fbp) && !seals.contains(fbp)
                    && lvl.getBlockState(fbp).getCollisionShape(lvl, fbp).isEmpty()) {
                floors.add(fbp);
            }
        }

        // One wide Bell scan per step; the exact per-block check only runs when a Bell is close
        rt.bellNear = !c.dorinBellApproved && manager.isNearSanctuaryBell(
                lvl, new BlockPos(step.floorX(), step.floorY(), step.floorZ()),
                HumanAiManager.NPC_BLOCK_GUARD_RADIUS + BELL_SCAN_MARGIN
        );
        for (Set<BlockPos> group : List.of(dig, ceiling, seals, floors)) {
            for (BlockPos bp : group) {
                String reason = detectObstacle(lvl, c, rt, bp);
                if (reason != null) return new StepPlan(dig, ceiling, seals, floors, reason, bp);
            }
        }
        for (Set<BlockPos> group : List.of(dig, ceiling)) {
            for (BlockPos bp : group) {
                BlockPos loose = findAttachedBlock(lvl, c, bp, dig);
                if (loose != null) return new StepPlan(dig, ceiling, seals, floors, "player_built", loose);
            }
        }
        return new StepPlan(dig, ceiling, seals, floors, null, null);
    }

    private boolean processStep(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            ServerPlayer bot,
            List<H3DorinPolicy.TunnelStep> steps,
            H3DorinPolicy.TunnelStep step,
            long serverTick
    ) {
        StepPlan plan = planStep(lvl, c, rt, step);
        if (plan == null) return false;
        if (plan.obstacle() != null) {
            if (manager.findOnlinePlayer(server, c.ownerName) == null && takeDetour(lvl, wm, c, rt, steps)) return false;
            flushEscrow(lvl, wm, c, rt);
            pauseWithReason(wm, c, rt, "obstacle:" + plan.obstacle(), plan.obstacleAt());
            return false;
        }

        // Seal every fluid that can reach the tunnel, then prop up sand/gravel, BEFORE digging
        for (BlockPos bp : plan.seals()) {
            if (!sealWithCobble(lvl, wm, c, rt, bp)) return false;
        }
        for (BlockPos bp : plan.ceiling()) {
            if (!hasCobble(lvl, c)) return stopForCobble(lvl, wm, c, rt, bp);
            breakAndCollectBlock(lvl, wm, c, rt, bot, bp);
            if (!sealWithCobble(lvl, wm, c, rt, bp)) return false;
        }
        for (BlockPos bp : plan.dig()) {
            if (isFluid(lvl.getBlockState(bp))) {
                // Outside faces are sealed already, so the inside can be drained in one go
                lvl.setBlock(bp, Blocks.AIR.defaultBlockState(), Block.UPDATE_ALL);
                SaveGuard.markBlock(lvl, bp);
            }
        }

        // Dig block by block: a block that takes time ends this call and the step resumes afterwards.
        // Top-down, so sand and gravel inside the cross-section do not fall into cells already dug.
        List<BlockPos> topDown = new ArrayList<>(plan.dig());
        Collections.reverse(topDown);
        for (BlockPos bp : topDown) {
            BlockState cur = lvl.getBlockState(bp);
            if (cur.isAir()) {
                rt.tunnelAirSet.add(bp);
                continue;
            }
            if (step.isStair() && bp.getY() == step.baseY() && cur.is(Blocks.COBBLESTONE_STAIRS) && c.dorinSelfPlaced.contains(bp)) {
                continue; // his own stair from before a no_cobble stop
            }
            // Ore in the way is dug like stone, at the normal rate: a tunnel nobody can walk through helps no one
            if (!ensureBaseMiningCredit(server, lvl, wm, c, rt, serverTick)) return false;
            breakAndCollectBlock(lvl, wm, c, rt, bot, bp);
            c.paidUnitsRemaining--;
            c.dorinBlocksMinedTotal++;
            rt.tunnelAirSet.add(bp);
            if (rt.digWait > 0) return false;
        }

        // Ore touching the tunnel walls: mine the vein when allowed, report what stays exposed
        for (BlockPos bp : plan.dig()) {
            for (Direction d : Direction.values()) {
                BlockPos nb = bp.relative(d);
                if (rt.tunnelAirSet.contains(nb) || !lvl.isLoaded(nb)) continue;
                if (H3DorinPolicy.classifyOreTier(blockId(lvl.getBlockState(nb))) == H3DorinPolicy.OreTier.NONE) continue;
                if (c.dorinMineOres) mineTouchingVein(server, lvl, wm, c, rt, bot, nb, bp);
                reportExposedOre(lvl, c, rt, nb, step.stepIdx() + 1);
            }
        }

        // Floor / bridge over caves / railings / walkable cobblestone stairs
        for (BlockPos bp : plan.floors()) {
            if (lvl.getBlockState(bp).getCollisionShape(lvl, bp).isEmpty() && !sealWithCobble(lvl, wm, c, rt, bp)) return false;
        }
        if (!plan.floors().isEmpty()) {
            for (H3DorinPolicy.Pos rp : H3DorinPolicy.railingBlocks(step)) {
                BlockPos rbp = new BlockPos(rp.x(), rp.y(), rp.z());
                if (!lvl.isLoaded(rbp) || detectObstacle(lvl, c, rt, rbp) != null) continue;
                BlockState rbs = lvl.getBlockState(rbp);
                if ((rbs.isAir() || rbs.getBlock() instanceof LiquidBlock)
                        && !placeCobbleBlock(lvl, wm, c, rt, rbp, Blocks.COBBLESTONE_WALL.defaultBlockState())) {
                    return false;
                }
            }
        }
        if (step.isStair()) {
            // Stairs across EVERY column so 2x3 / 3x3 stairs are walkable with 0 jumps, facing uphill
            Direction facing = (step.stairDeltaY() < 0) ? toMcDir(step.dir()).getOpposite() : toMcDir(step.dir());
            BlockState stairState = Blocks.COBBLESTONE_STAIRS.defaultBlockState().setValue(StairBlock.FACING, facing);
            for (BlockPos bp : plan.dig()) {
                if (bp.getY() == step.baseY() && lvl.getBlockState(bp).isAir()
                        && !placeCobbleBlock(lvl, wm, c, rt, bp, stairState)) {
                    return false;
                }
            }
        }

        // Torches every 8 blocks from supply chest (warn once & keep going if out of torches)
        if (H3DorinPolicy.shouldPlaceTorch(step.stepIdx())) {
            BlockPos torchPos = new BlockPos(step.floorX(), step.floorY(), step.floorZ());
            if (lvl.getBlockState(torchPos).isAir()
                    && lvl.getBlockState(torchPos.below()).isFaceSturdy(lvl, torchPos.below(), Direction.UP)) {
                if (takeOne(lvl, c.chests("supply"), st -> st.is(Items.TORCH))) {
                    putOwnBlock(lvl, wm, c, torchPos, Blocks.TORCH.defaultBlockState());
                } else if (!c.dorinTorchWarned) {
                    c.dorinTorchWarned = true;
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_TORCH_MISSING {} {}", c.workerId, c.ownerName);
                }
            }
        }
        return true;
    }

    /** Why Dorin may not dig, replace or build here; null when it is natural ground, his own work or open air. */
    private String detectObstacle(ServerLevel lvl, WorkerContractManager.WorkerContract c, DorinRuntime rt, BlockPos bp) {
        return detectObstacle(lvl, c, rt.bellNear, H3DorinPolicy::isNaturalBlock, bp);
    }

    /** The same for his caving trips, which know the blocks of the Nether too. */
    String detectObstacle(
            ServerLevel lvl, WorkerContractManager.WorkerContract c, boolean mindBells, Predicate<String> natural, BlockPos bp
    ) {
        BlockState bs = lvl.getBlockState(bp);
        if (!bs.isAir()) {
            if (bs.getBlock() instanceof SpawnerBlock) return "spawner";
            if (BuilderJobManager.isProtectedBlock(bs)) return "protected";
            String id = blockId(bs);
            boolean own = c.dorinSelfPlaced.contains(bp) && H3DorinPolicy.isOwnMaterial(id);
            if (!own && !natural.test(id)) return "player_built";
        }
        if (mindBells && manager.isNearSanctuaryBell(lvl, bp, HumanAiManager.NPC_BLOCK_GUARD_RADIUS)) {
            return "bell_zone";
        }
        if (BuilderJobManager.isBuildOwnershipEnabled()) {
            String other = manager.getBuilderManager().findOtherOwnerAt(lvl, bp, c.ownerLower);
            if (other != null) return "claimed:" + other;
        }
        return null;
    }

    /** A placed block (rail, torch, sign, cane...) that would pop off when bp is dug, or null. */
    static BlockPos findAttachedBlock(
            ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos bp, Set<BlockPos> alsoDug
    ) {
        for (Direction d : Direction.values()) {
            BlockPos nb = bp.relative(d);
            if (alsoDug.contains(nb) || !lvl.isLoaded(nb)) continue;
            BlockState bs = lvl.getBlockState(nb);
            boolean mountedHere = bs.hasProperty(HorizontalDirectionalBlock.FACING)
                    && bs.getValue(HorizontalDirectionalBlock.FACING) == d;
            String id = blockId(bs);
            if (H3DorinPolicy.popsOffWhenDug(id, nb.getY() - bp.getY(), mountedHere)
                    && !(c.dorinSelfPlaced.contains(nb) && H3DorinPolicy.isOwnMaterial(id))) return nb;
        }
        return null;
    }

    /** Owner is offline: go around the obstacle when a clear way exists within 8 blocks. */
    private boolean takeDetour(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            List<H3DorinPolicy.TunnelStep> steps
    ) {
        int idx = c.dorinStepIdx;
        if (idx < rt.detourUntilStep) return false; // no detour inside a detour
        int x = c.dorinStartPos.getX(), y = c.dorinStartPos.getY(), z = c.dorinStartPos.getZ();
        if (idx > 0) {
            H3DorinPolicy.TunnelStep last = steps.get(idx - 1);
            x = last.floorX();
            y = last.floorY();
            z = last.floorZ();
        }
        Map<List<Object>, Boolean> clear = new HashMap<>();
        for (H3DorinPolicy.Detour detour : H3DorinPolicy.detourOptions(c.dorinSegments, idx)) {
            boolean allClear = true;
            for (H3DorinPolicy.TunnelStep s : H3DorinPolicy.generateTunnelSteps(x, y, z, detour.segments())) {
                allClear = clear.computeIfAbsent(List.of(s.floorX(), s.floorZ(), s.dir()), k -> {
                    StepPlan p = planStep(lvl, c, rt, s);
                    return p != null && p.obstacle() == null;
                });
                if (!allClear) break;
            }
            if (!allClear) continue;
            List<H3DorinPolicy.TunnelSegment> plan = H3DorinPolicy.withDetour(c.dorinSegments, idx, detour);
            c.dorinSegments.clear();
            c.dorinSegments.addAll(plan);
            rt.detourUntilStep = idx + detour.steps();
            c.dirty = true;
            wm.markDirty();
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_DETOUR {} {} steps={}", c.workerId, c.ownerName, detour.steps());
            return true;
        }
        return false;
    }

    private void reportExposedOre(
            ServerLevel lvl, WorkerContractManager.WorkerContract c, DorinRuntime rt, BlockPos at, int stepsIn
    ) {
        String id = blockId(lvl.getBlockState(at));
        if (H3DorinPolicy.classifyOreTier(id) == H3DorinPolicy.OreTier.NONE) return; // mined
        String kind = id.replace("deepslate_", "");
        if (!H3DorinPolicy.shouldReportOre(rt.oreReportedAtStep.get(kind), stepsIn)) return;
        rt.oreReportedAtStep.put(kind, stepsIn);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_ORE_EXPOSED {} {} {} step={}", c.workerId, c.ownerName, kind, stepsIn);
    }

    private void mineTouchingVein(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            ServerPlayer bot,
            BlockPos seed,
            BlockPos tunnelOrigin
    ) {
        Deque<BlockPos> queue = new ArrayDeque<>();
        Set<BlockPos> visited = new HashSet<>();
        queue.add(seed);
        visited.add(seed);
        int mined = 0;
        while (!queue.isEmpty() && mined < H3DorinPolicy.MAX_VEIN_BLOCKS) {
            BlockPos cur = queue.poll();
            int dist = Math.abs(cur.getX() - tunnelOrigin.getX())
                    + Math.abs(cur.getY() - tunnelOrigin.getY())
                    + Math.abs(cur.getZ() - tunnelOrigin.getZ());
            if (!H3DorinPolicy.canMineVeinBlock(mined, dist) || !lvl.isLoaded(cur)) continue;
            H3DorinPolicy.OreTier ot = H3DorinPolicy.classifyOreTier(blockId(lvl.getBlockState(cur)));
            if (ot == H3DorinPolicy.OreTier.NONE || detectObstacle(lvl, c, rt, cur) != null
                    || findAttachedBlock(lvl, c, cur, Set.of()) != null) continue;
            // Check 6 faces for fluid before breaking ore vein block
            for (Direction d : Direction.values()) {
                BlockPos nb = cur.relative(d);
                if (!lvl.isLoaded(nb) || !isFluid(lvl.getBlockState(nb))) continue;
                if (detectObstacle(lvl, c, rt, nb) != null || !hasCobble(lvl, c)) return;
                sealWithCobble(lvl, wm, c, rt, nb);
            }
            // The hole is filled again right away, so no cobblestone means the ore stays
            if (!hasCobble(lvl, c) || !chargeAndMineOreBlock(server, lvl, wm, c, rt, bot, cur, ot)) return;
            mined++;
            placeCobbleBlock(lvl, wm, c, rt, cur, Blocks.COBBLESTONE.defaultBlockState());
            for (Direction d : Direction.values()) {
                BlockPos nb = cur.relative(d);
                if (visited.add(nb) && !rt.tunnelAirSet.contains(nb)) {
                    queue.add(nb);
                }
            }
        }
    }

    private boolean chargeAndMineOreBlock(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            ServerPlayer bot,
            BlockPos bp,
            H3DorinPolicy.OreTier oreTier
    ) {
        H3DorinPolicy.OreFeeLedger ledger = new H3DorinPolicy.OreFeeLedger(
                c.dorinCommonCredits, c.dorinMidCredits, c.dorinRareCredits
        );
        int avail = wm.countPayChestEmeralds(server, c.id);
        int charge = ledger.chargeOre(oreTier, avail);
        if (charge < 0) {
            return false; // Leave ore untouched when owner cannot afford ore fee!
        }
        if (charge > 0) {
            if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
                return false;
            }
            c.dorinOreWagesPaid += charge;
        }
        c.dorinCommonCredits = ledger.commonCredits;
        c.dorinMidCredits = ledger.midCredits;
        c.dorinRareCredits = ledger.rareCredits;
        breakAndCollectBlock(lvl, wm, c, rt, bot, bp);
        switch (oreTier) {
            case COMMON -> c.dorinOresCommonTotal++;
            case MID -> c.dorinOresMidTotal++;
            case RARE -> c.dorinOresRareTotal++;
            default -> { }
        }
        c.dorinBlocksMinedTotal++;
        return true;
    }

    private boolean ensureBaseMiningCredit(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            long serverTick
    ) {
        if (c.paidUnitsRemaining > 0) return true;
        if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
            flushEscrow(lvl, wm, c, rt);
            emitStopOnce(c, rt, "unpaid");
            rt.retryAtTick = serverTick + UNPAID_RETRY_TICKS;
            return false;
        }
        wm.raiseFortune(c);
        c.paidUnitsRemaining = wm.unitsPerEmerald(c, "blocks_per_emerald", blocksPerEmerald);
        return true;
    }

    private void breakAndCollectBlock(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            ServerPlayer bot,
            BlockPos bp
    ) {
        BlockState bs = lvl.getBlockState(bp);
        ItemStack pick = resolvePickaxe(lvl, c);
        int bond = wm.bondLevel(c);
        // The better of his own pickaxe and a borrowed one; what drops is up to the borrowed one
        double speed = Math.max(BondPolicy.pickaxeSpeed(bond, blockId(bs)), H3DorinPolicy.digSpeed(
                BuiltInRegistries.ITEM.getKey(pick.getItem()).toString(), enchantLevel(lvl, pick, Enchantments.EFFICIENCY), blockId(bs)
        ));
        rt.digWait += rt.pace.ticks(H3DorinPolicy.digTicks(bs.getDestroySpeed(lvl, bp), speed), bond);
        List<ItemStack> drops = Block.getDrops(bs, lvl, bp, lvl.getBlockEntity(bp), bot, pick);
        lvl.setBlock(bp, Blocks.AIR.defaultBlockState(), Block.UPDATE_ALL);
        SaveGuard.markBlock(lvl, bp);
        for (ItemStack drop : drops) {
            if (!drop.isEmpty()) {
                if (c.dorinDiscardCobble && isCobble(drop)) {
                    // Keep enough cobble in escrow for sealing/bridging before discarding surplus!
                    if (countCobbleInEscrow(c) >= 128) continue;
                }
                c.escrow.add(drop);
            }
        }
        if (!c.dorinActivePick.isEmpty() && c.dorinActivePick.isDamageableItem()
                && H3DorinPolicy.spendsDurability(
                        enchantLevel(lvl, c.dorinActivePick, Enchantments.UNBREAKING), ThreadLocalRandom.current().nextDouble())) {
            c.dorinActivePick.setDamageValue(c.dorinActivePick.getDamageValue() + 1);
            checkAndReturnWornPickaxe(lvl, c);
        }
        c.dirty = true;
        wm.markDirty();
    }

    private static int enchantLevel(ServerLevel lvl, ItemStack stack, ResourceKey<Enchantment> key) {
        return lvl.registryAccess().lookupOrThrow(Registries.ENCHANTMENT).get(key)
                .map(holder -> EnchantmentHelper.getItemEnchantmentLevel(holder, stack))
                .orElse(0);
    }

    private boolean sealWithCobble(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            BlockPos pos
    ) {
        if (!placeCobbleBlock(lvl, wm, c, rt, pos, Blocks.COBBLESTONE.defaultBlockState())) {
            return false;
        }
        c.dorinSealsPlaced++;
        return true;
    }

    /** Callers must have cleared pos with detectObstacle first. */
    private boolean placeCobbleBlock(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            BlockPos pos,
            BlockState state
    ) {
        if (c.escrow.consumeOne(DorinMinerManager::isCobble).isEmpty()
                && !takeOne(lvl, c.chests("supply"), DorinMinerManager::isCobble)
                && !takeOne(lvl, c.chests("output"), DorinMinerManager::isCobble)) {
            return stopForCobble(lvl, wm, c, rt, pos);
        }
        putOwnBlock(lvl, wm, c, pos, state);
        return true;
    }

    private boolean stopForCobble(
            ServerLevel lvl, WorkerContractManager wm, WorkerContractManager.WorkerContract c, DorinRuntime rt, BlockPos pos
    ) {
        flushEscrow(lvl, wm, c, rt);
        pauseWithReason(wm, c, rt, "no_cobble", pos);
        return false;
    }

    static void putOwnBlock(
            ServerLevel lvl, WorkerContractManager wm, WorkerContractManager.WorkerContract c, BlockPos pos, BlockState state
    ) {
        lvl.setBlock(pos, state, Block.UPDATE_ALL);
        SaveGuard.markBlock(lvl, pos);
        c.dorinSelfPlaced.add(pos.immutable());
        c.dorinBlocksBuiltTotal++;
        c.dirty = true;
        wm.markDirty();
    }

    static boolean isCobble(ItemStack st) {
        return st.is(Items.COBBLESTONE) || st.is(Items.COBBLED_DEEPSLATE);
    }

    private static boolean hasCobble(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (countCobbleInEscrow(c) > 0) return true;
        List<BlockPos> chests = c.chests("supply");
        chests.addAll(c.chests("output"));
        for (BlockPos pos : chests) {
            Container cont = openChest(lvl, pos);
            for (int i = 0; cont != null && i < cont.getContainerSize(); i++) {
                if (isCobble(cont.getItem(i))) return true;
            }
        }
        return false;
    }

    static boolean takeOne(ServerLevel lvl, List<BlockPos> chests, Predicate<ItemStack> wanted) {
        return chests.stream().anyMatch(chest -> takeOne(lvl, chest, wanted));
    }

    private static boolean takeOne(ServerLevel lvl, BlockPos chest, Predicate<ItemStack> wanted) {
        Container cont = openChest(lvl, chest);
        if (cont == null) return false;
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack st = cont.getItem(i);
            if (!st.isEmpty() && wanted.test(st)) {
                st.shrink(1);
                if (st.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
                cont.setChanged();
                markChest(lvl, chest);
                return true;
            }
        }
        return false;
    }

    private static int countCobbleInEscrow(WorkerContractManager.WorkerContract c) {
        int total = 0;
        for (ItemStack st : c.escrow.snapshot()) {
            if (isCobble(st)) total += st.getCount();
        }
        return total;
    }

    private ItemStack resolvePickaxe(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (!c.dorinActivePick.isEmpty()) return c.dorinActivePick;
        for (BlockPos chest : c.chests("supply")) {
            Container cont = openChest(lvl, chest);
            for (int i = 0; cont != null && i < cont.getContainerSize(); i++) {
                ItemStack st = cont.getItem(i);
                if (!st.isEmpty() && st.is(ItemTags.PICKAXES)
                        && H3DorinPolicy.isBetterPickaxe(BuiltInRegistries.ITEM.getKey(st.getItem()).toString(), st.isEnchanted())
                        && !H3DorinPolicy.shouldReturnPickaxe(st.getDamageValue(), st.getMaxDamage())) {
                    c.dorinActivePick = st.copy();
                    c.dirty = true;
                    manager.getWorkerManager().markDirty();
                    cont.setItem(i, ItemStack.EMPTY);
                    cont.setChanged();
                    markChest(lvl, chest);
                    return c.dorinActivePick;
                }
            }
        }
        // Default unbreakable non-Fortune iron pickaxe
        return new ItemStack(Items.IRON_PICKAXE);
    }

    private void checkAndReturnWornPickaxe(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (H3DorinPolicy.shouldReturnPickaxe(c.dorinActivePick.getDamageValue(), c.dorinActivePick.getMaxDamage())) {
            returnActivePickaxeIfAny(lvl, c);
            c.dorinPickaxeReturns++;
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_PICKAXE_RETURNED {} {}", c.workerId, c.ownerName);
        }
    }

    private void returnActivePickaxeIfAny(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (c.dorinActivePick.isEmpty()) return;
        ItemStack toReturn = c.dorinActivePick.copy();
        c.dorinActivePick = ItemStack.EMPTY;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        BlockPos dst = c.supplyChestPos != null ? c.supplyChestPos : c.dorinOutputChest;
        Container cont = openChest(lvl, dst);
        if (cont != null) {
            List<ItemStack> rem = WorkerContractManager.depositIntoContainerPublic(cont, List.of(toReturn));
            markChest(lvl, dst);
            if (rem.isEmpty()) return;
            toReturn = rem.get(0);
        }
        c.escrow.add(toReturn);
    }

    /** True once nothing is left in escrow. A chest that is full or gone pauses the job; the items stay in escrow. */
    private boolean flushEscrow(ServerLevel lvl, WorkerContractManager wm, WorkerContractManager.WorkerContract c, DorinRuntime rt) {
        if (c.escrow.isEmpty()) return true;
        String left = WorkerContractManager.putAway(lvl, c.chests("output"), c.escrow);
        if ("wait".equals(left)) return false;
        if ("missing".equals(left)) {
            pauseWithReason(wm, c, rt, "output_missing", c.dorinOutputChest != null ? c.dorinOutputChest : c.dorinStartPos);
            return false;
        }
        c.dirty = true;
        wm.markDirty();
        if ("full".equals(left)) {
            pauseWithReason(wm, c, rt, "output_full", c.dorinOutputChest);
            return false;
        }
        return true;
    }

    private void pauseWithReason(WorkerContractManager wm, WorkerContractManager.WorkerContract c, DorinRuntime rt, String reason, BlockPos at) {
        c.paused = true;
        c.pauseReason = reason;
        c.dirty = true;
        wm.markDirty();
        if (!reason.equals(rt.lastStopReason)) {
            rt.lastStopReason = reason;
            HumanAiManager.LOGGER.info(
                    "[MC1-HUMAN-AI] DORIN_STOP_REASON {} {} {} @{},{},{}",
                    c.workerId, c.ownerName, reason, at.getX(), at.getY(), at.getZ()
            );
        }
    }

    private void emitStopOnce(WorkerContractManager.WorkerContract c, DorinRuntime rt, String reason) {
        if (reason.equals(rt.lastStopReason)) return;
        rt.lastStopReason = reason;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_STOP_REASON {} {} {}", c.workerId, c.ownerName, reason);
    }

    private List<H3DorinPolicy.TunnelStep> getSteps(WorkerContractManager.WorkerContract c, DorinRuntime rt) {
        int h = 31 * (c.dorinStartPos == null ? 0 : c.dorinStartPos.hashCode()) + c.dorinSegments.hashCode();
        if (h != rt.cachedSegHash || rt.cachedSteps.isEmpty()) {
            rt.cachedSegHash = h;
            rt.cachedSteps = (c.dorinStartPos == null)
                    ? List.of()
                    : H3DorinPolicy.generateTunnelSteps(
                            c.dorinStartPos.getX(), c.dorinStartPos.getY(), c.dorinStartPos.getZ(), c.dorinSegments
                    );
        }
        return rt.cachedSteps;
    }

    private WorkerContractManager.WorkerContract getDorinContract(String id) {
        if (manager == null || id == null) return null;
        WorkerContractManager.WorkerContract c = manager.getWorkerManager().getContract(id);
        return (c != null && "dorin".equals(c.workerType)) ? c : null;
    }

    static Direction toMcDir(H3DorinPolicy.Direction2D d) {
        return switch (d) {
            case SOUTH -> Direction.SOUTH;
            case EAST -> Direction.EAST;
            case WEST -> Direction.WEST;
            default -> Direction.NORTH;
        };
    }
}
