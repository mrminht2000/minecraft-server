package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.ItemTags;
import net.minecraft.world.Container;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.FallingBlock;
import net.minecraft.world.level.block.LiquidBlock;
import net.minecraft.world.level.block.SpawnerBlock;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.state.BlockState;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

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
 * - Pickaxe: unbreakable non-Fortune iron default, or supply-chest pickaxe returned at <5% durability.
 * - Opt-in ore vein mining (<=32 blocks, <=6 from tunnel, cobble backfill, integer 16/8/1 credit ledger).
 * - Stops BEFORE breaking isPlayerBuiltBlock / protected / chest / spawner / unapproved Bell zone.
 * - SaveGuard applied to every broken/placed block and modified chest chunk.
 */
public final class DorinMinerManager {

    private static final int STEPS_PER_TICK = 1;
    private static final int MAX_FALLING_SCAN_HEIGHT = 12;

    private static final class DorinRuntime {
        List<H3DorinPolicy.TunnelStep> cachedSteps = List.of();
        int cachedSegHash = 0;
        String lastStopReason = "";
        final Set<BlockPos> tunnelAirSet = new HashSet<>();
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

    public String addSegment(String id, String typeRaw, String dirRaw, int length, String profileRaw) {
        WorkerContractManager.WorkerContract c = getDorinContract(id);
        if (c == null) return "ERR not_found_or_not_dorin";
        if (!H3DorinPolicy.isValidSegmentLength(length)) return "ERR bad_length_1_1024";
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

    public void tick(MinecraftServer server, long serverTick) {
        if (server == null || manager == null || !flagEnabled) return;
        WorkerContractManager wm = manager.getWorkerManager();
        for (WorkerContractManager.WorkerContract c : wm.allContracts()) {
            if (!"dorin".equals(c.workerType) || c.paused || !c.hasWork) continue;
            if (!"minecraft:overworld".equals(c.dimId)) continue;
            if (!wm.isActiveTurnForOwner("dorin", c.ownerName)) continue;
            ServerLevel lvl = WorkerContractManager.resolveLevelPublic(server, c.dimId);
            if (lvl == null || c.dorinStartPos == null || c.dorinSegments.isEmpty()) continue;

            ServerPlayer bot = manager.findOnlinePlayer(server, c.workerId);
            if (bot != null) {
                bot.addEffect(new MobEffectInstance(MobEffects.FIRE_RESISTANCE, 200, 0, true, false));
            }

            DorinRuntime rt = runtimes.computeIfAbsent(c.id, k -> new DorinRuntime());
            List<H3DorinPolicy.TunnelStep> steps = getSteps(c, rt);
            if (c.dorinStepIdx >= steps.size()) {
                returnActivePickaxeIfAny(lvl, c);
                flushEscrow(lvl, wm, c);
                c.hasWork = false;
                c.dirty = true;
                wm.markDirty();
                emitStopOnce(c, rt, "done");
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} dorin", c.workerId, c.ownerName);
                continue;
            }

            if (c.escrow.auditTotalCount() >= 512) {
                if (!flushEscrow(lvl, wm, c)) continue;
            }

            if (bot == null) {
                // Keep mining paused while bot is offline; WorkerContractManager wakes bot via WORKER_WAKE
                continue;
            }

            for (int n = 0; n < STEPS_PER_TICK && c.dorinStepIdx < steps.size(); n++) {
                H3DorinPolicy.TunnelStep step = steps.get(c.dorinStepIdx);
                if (!processStep(server, lvl, wm, c, rt, bot, step)) {
                    break;
                }
                c.dorinStepIdx++;
                c.totalUnitsDone++;
                c.dirty = true;
                wm.markDirty();
                // Keep Dorin visually advancing right on the tunnel floor
                bot.setPos(step.floorX() + 0.5, step.floorY(), step.floorZ() + 0.5);
            }
            if (c.dorinStepIdx >= steps.size()) {
                returnActivePickaxeIfAny(lvl, c);
                flushEscrow(lvl, wm, c);
            }
        }
    }

    private boolean processStep(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            ServerPlayer bot,
            H3DorinPolicy.TunnelStep step
    ) {
        List<H3DorinPolicy.Pos> excav = H3DorinPolicy.excavationBlocks(step);
        // Ensure all needed chunks loaded (never sync-load)
        for (H3DorinPolicy.Pos p : excav) {
            BlockPos bp = new BlockPos(p.x(), p.y(), p.z());
            if (!lvl.isLoaded(bp)) return false;
            String obstacle = detectObstacle(lvl, c, bp);
            if (obstacle != null) {
                flushEscrow(lvl, wm, c);
                pauseWithReason(wm, c, rt, "obstacle:" + obstacle, bp);
                return false;
            }
        }

        // First: inspect all 6 faces of every block we will excavate & seal any fluid/falling risks!
        Set<BlockPos> excavSet = new HashSet<>();
        for (H3DorinPolicy.Pos p : excav) {
            excavSet.add(new BlockPos(p.x(), p.y(), p.z()));
        }
        // Check ceiling falling blocks (sand/gravel) and seal ceiling with cobblestone before digging underneath
        int maxExcavY = Integer.MIN_VALUE;
        for (BlockPos bp : excavSet) {
            if (bp.getY() > maxExcavY) maxExcavY = bp.getY();
        }
        ItemStack pick = resolvePickaxe(lvl, c);
        for (BlockPos bp : excavSet) {
            if (bp.getY() != maxExcavY) continue;
            BlockPos above = bp.above();
            if (!lvl.isLoaded(above)) continue;
            BlockState abs = lvl.getBlockState(above);
            if (abs.getBlock() instanceof FallingBlock
                    || H3DorinPolicy.isFallingBlockId(BuiltInRegistries.BLOCK.getKey(abs.getBlock()).toString())) {
                // Seal any fluid directly above the falling block FIRST, then collect drop before placing cobble support
                BlockPos aboveTop = above.above();
                if (lvl.isLoaded(aboveTop)) {
                    BlockState topBs = lvl.getBlockState(aboveTop);
                    if (topBs.getBlock() instanceof LiquidBlock || !topBs.getFluidState().isEmpty()) {
                        if (!sealWithCobble(lvl, wm, c, rt, aboveTop)) return false;
                    }
                }
                if (!breakAndCollectBlock(lvl, wm, c, bot, above, abs, pick)) return false;
                if (!sealWithCobble(lvl, wm, c, rt, above)) return false;
            }
            // Check up to MAX_FALLING_SCAN_HEIGHT for fluid pockets directly overhead
            for (int dy = 1; dy <= MAX_FALLING_SCAN_HEIGHT; dy++) {
                BlockPos high = bp.above(dy);
                if (!lvl.isLoaded(high)) break;
                BlockState hbs = lvl.getBlockState(high);
                if (hbs.getBlock() instanceof LiquidBlock || !hbs.getFluidState().isEmpty()) {
                    if (!sealWithCobble(lvl, wm, c, rt, high)) return false;
                    break;
                }
            }
        }

        // Seal fluid blocks on all 6 faces BEFORE excavating!
        for (BlockPos bp : excavSet) {
            for (Direction d : Direction.values()) {
                BlockPos nb = bp.relative(d);
                if (excavSet.contains(nb) || rt.tunnelAirSet.contains(nb) || !lvl.isLoaded(nb)) continue;
                BlockState nbs = lvl.getBlockState(nb);
                if (nbs.getBlock() instanceof LiquidBlock || !nbs.getFluidState().isEmpty()) {
                    if (!sealWithCobble(lvl, wm, c, rt, nb)) return false;
                }
            }
        }

        // Excavate each non-air block in step cross-section
        for (BlockPos bp : excavSet) {
            BlockState cur = lvl.getBlockState(bp);
            if (cur.isAir()) {
                rt.tunnelAirSet.add(bp);
                continue;
            }
            if (cur.getBlock() instanceof LiquidBlock || !cur.getFluidState().isEmpty()) {
                // Exterior 6 faces are already sealed with cobblestone -> clear interior fluid cleanly to air!
                lvl.setBlock(bp, Blocks.AIR.defaultBlockState(), Block.UPDATE_ALL);
                SaveGuard.markBlock(lvl, bp);
                rt.tunnelAirSet.add(bp);
                continue;
            }
            String blockId = BuiltInRegistries.BLOCK.getKey(cur.getBlock()).toString().toLowerCase(Locale.ROOT);
            H3DorinPolicy.OreTier oreTier = H3DorinPolicy.classifyOreTier(blockId);
            if (oreTier != H3DorinPolicy.OreTier.NONE) {
                if (!c.dorinMineOres) {
                    // Opt-out: leave ore untouched inside tunnel wall/box!
                    continue;
                }
                if (!chargeAndMineOreBlock(server, lvl, wm, c, rt, bot, bp, cur, oreTier, pick)) {
                    continue;
                }
                // After excavating an ore inside tunnel air space, do NOT backfill air space itself
                rt.tunnelAirSet.add(bp);
                continue;
            }

            // Deduct base mining fee per `blocksPerEmerald` blocks
            if (!ensureBaseMiningCredit(server, wm, c, rt)) {
                return false;
            }
            if (!breakAndCollectBlock(lvl, wm, c, bot, bp, cur, pick)) {
                return false;
            }
            c.paidUnitsRemaining--;
            c.dorinBlocksMinedTotal++;
            rt.tunnelAirSet.add(bp);
            if (checkAndReturnWornPickaxe(lvl, c)) {
                pick = resolvePickaxe(lvl, c);
            }
        }

        // Opt-in vein mining touching tunnel walls (<=32 blocks, <=6 Manhattan dist from tunnel)
        if (c.dorinMineOres) {
            for (BlockPos bp : excavSet) {
                for (Direction d : Direction.values()) {
                    BlockPos nb = bp.relative(d);
                    if (excavSet.contains(nb) || rt.tunnelAirSet.contains(nb) || !lvl.isLoaded(nb)) continue;
                    BlockState nbs = lvl.getBlockState(nb);
                    String nid = BuiltInRegistries.BLOCK.getKey(nbs.getBlock()).toString().toLowerCase(Locale.ROOT);
                    H3DorinPolicy.OreTier ot = H3DorinPolicy.classifyOreTier(nid);
                    if (ot != H3DorinPolicy.OreTier.NONE) {
                        mineTouchingVein(server, lvl, wm, c, rt, bot, nb, bp, pick);
                    }
                }
            }
        }

        // Floor / bridge over caves / railings / walkable cobblestone stairs
        List<H3DorinPolicy.Pos> floors = H3DorinPolicy.floorBlocks(step);
        boolean bridgedCave = false;
        for (H3DorinPolicy.Pos fp : floors) {
            BlockPos fbp = new BlockPos(fp.x(), fp.y(), fp.z());
            if (!lvl.isLoaded(fbp)) continue;
            BlockState fbs = lvl.getBlockState(fbp);
            if (fbs.isAir() || fbs.getBlock() instanceof LiquidBlock || !fbs.getFluidState().isEmpty()) {
                if (!sealWithCobble(lvl, wm, c, rt, fbp)) return false;
                bridgedCave = true;
            }
        }
        if (bridgedCave) {
            for (H3DorinPolicy.Pos rp : H3DorinPolicy.railingBlocks(step)) {
                BlockPos rbp = new BlockPos(rp.x(), rp.y(), rp.z());
                if (!lvl.isLoaded(rbp)) continue;
                BlockState rbs = lvl.getBlockState(rbp);
                if (rbs.isAir() || rbs.getBlock() instanceof LiquidBlock) {
                    if (!placeCobbleBlock(lvl, wm, c, rt, rbp, Blocks.COBBLESTONE_WALL.defaultBlockState())) {
                        return false;
                    }
                }
            }
        }
        if (step.isStair()) {
            // Place cobblestone stairs across EVERY floor column so 2x3 / 3x3 stairs are walkable with 0 jumps!
            Direction stairFacing = (step.stairDeltaY() < 0)
                    ? toMcDir(step.dir()).getOpposite()
                    : toMcDir(step.dir());
            BlockState stairState = Blocks.COBBLESTONE_STAIRS.defaultBlockState().setValue(StairBlock.FACING, stairFacing);
            int sy = (step.stairDeltaY() < 0) ? step.floorY() : (step.floorY() - 1);
            for (H3DorinPolicy.Pos fp : floors) {
                BlockPos stairPos = new BlockPos(fp.x(), sy, fp.z());
                if (lvl.isLoaded(stairPos) && lvl.getBlockState(stairPos).isAir()) {
                    if (!placeCobbleBlock(lvl, wm, c, rt, stairPos, stairState)) return false;
                }
            }
        }

        // Torches every 8 blocks from supply chest (warn once & keep going if out of torches)
        if (H3DorinPolicy.shouldPlaceTorch(step.stepIdx())) {
            BlockPos torchPos = new BlockPos(step.floorX(), step.floorY(), step.floorZ());
            if (lvl.isLoaded(torchPos) && lvl.getBlockState(torchPos).isAir()
                    && lvl.getBlockState(torchPos.below()).isFaceSturdy(lvl, torchPos.below(), Direction.UP)) {
                if (takeOneFromSupply(lvl, c, Items.TORCH)) {
                    lvl.setBlock(torchPos, Blocks.TORCH.defaultBlockState(), Block.UPDATE_ALL);
                    SaveGuard.markBlock(lvl, torchPos);
                    c.dorinSelfPlaced.add(torchPos.immutable());
                    c.dorinBlocksBuiltTotal++;
                } else if (!c.dorinTorchWarned) {
                    c.dorinTorchWarned = true;
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_TORCH_MISSING {} {}", c.workerId, c.ownerName);
                }
            }
        }
        return true;
    }

    private String detectObstacle(ServerLevel lvl, WorkerContractManager.WorkerContract c, BlockPos bp) {
        if (c.dorinSelfPlaced.contains(bp)) return null;
        BlockState bs = lvl.getBlockState(bp);
        if (bs.isAir() || bs.getBlock() instanceof LiquidBlock) return null;
        if (bs.getBlock() instanceof SpawnerBlock) return "spawner";
        if (BuilderJobManager.isProtectedBlock(bs)) return "protected";
        if (NpcCampManager.isPlayerBuiltBlock(bs.getBlock())) return "player_built";
        if (!c.dorinBellApproved && manager.isNearSanctuaryBell(lvl, bp, HumanAiManager.NPC_BLOCK_GUARD_RADIUS)) {
            return "bell_zone";
        }
        if (BuilderJobManager.isBuildOwnershipEnabled()) {
            String other = manager.getBuilderManager().findOtherOwnerAt(lvl, bp, c.ownerLower);
            if (other != null) return "claimed:" + other;
        }
        return null;
    }

    private void mineTouchingVein(
            MinecraftServer server,
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            ServerPlayer bot,
            BlockPos seed,
            BlockPos tunnelOrigin,
            ItemStack pick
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
            if (detectObstacle(lvl, c, cur) != null) continue;
            BlockState bs = lvl.getBlockState(cur);
            String id = BuiltInRegistries.BLOCK.getKey(bs.getBlock()).toString().toLowerCase(Locale.ROOT);
            H3DorinPolicy.OreTier ot = H3DorinPolicy.classifyOreTier(id);
            if (ot == H3DorinPolicy.OreTier.NONE) continue;
            // Check 6 faces for fluid before breaking ore vein block
            boolean sealedOk = true;
            for (Direction d : Direction.values()) {
                BlockPos nb = cur.relative(d);
                if (!lvl.isLoaded(nb)) continue;
                BlockState nbs = lvl.getBlockState(nb);
                if (nbs.getBlock() instanceof LiquidBlock || !nbs.getFluidState().isEmpty()) {
                    if (!sealWithCobble(lvl, wm, c, rt, nb)) {
                        sealedOk = false;
                        break;
                    }
                }
            }
            if (!sealedOk) break;
            if (!chargeAndMineOreBlock(server, lvl, wm, c, rt, bot, cur, bs, ot, pick)) {
                break;
            }
            mined++;
            // Backfill excavated vein cavity with cobblestone so tunnel walls remain solid
            if (consumeOneCobble(lvl, c)) {
                lvl.setBlock(cur, Blocks.COBBLESTONE.defaultBlockState(), Block.UPDATE_ALL);
                SaveGuard.markBlock(lvl, cur);
                c.dorinSelfPlaced.add(cur.immutable());
                c.dorinBlocksBuiltTotal++;
            }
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
            BlockState bs,
            H3DorinPolicy.OreTier oreTier,
            ItemStack pick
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
        if (!breakAndCollectBlock(lvl, wm, c, bot, bp, bs, pick)) {
            return false;
        }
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
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt
    ) {
        if (c.paidUnitsRemaining > 0) return true;
        if (!wm.deductOneEmeraldUnit(server, c.id, 1.0)) {
            flushEscrow(WorkerContractManager.resolveLevelPublic(server, c.dimId), wm, c);
            emitStopOnce(c, rt, "unpaid");
            return false;
        }
        c.paidUnitsRemaining = Math.max(1, (int) Math.floor(blocksPerEmerald / Math.max(1.0, c.priceMultiplier)));
        return true;
    }

    private boolean breakAndCollectBlock(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            ServerPlayer bot,
            BlockPos bp,
            BlockState bs,
            ItemStack pick
    ) {
        BlockEntity be = lvl.getBlockEntity(bp);
        List<ItemStack> drops = Block.getDrops(bs, lvl, bp, be, bot, pick);
        lvl.setBlock(bp, Blocks.AIR.defaultBlockState(), Block.UPDATE_ALL);
        SaveGuard.markBlock(lvl, bp);
        for (ItemStack drop : drops) {
            if (!drop.isEmpty()) {
                if (c.dorinDiscardCobble && (drop.is(Items.COBBLESTONE) || drop.is(Items.COBBLED_DEEPSLATE))) {
                    // Keep enough cobble in escrow for sealing/bridging before discarding surplus!
                    if (countCobbleInEscrow(c) >= 128) continue;
                }
                c.escrow.add(drop);
            }
        }
        if (pick.isDamageableItem() && !pick.isEmpty()) {
            pick.setDamageValue(pick.getDamageValue() + 1);
        }
        c.dirty = true;
        wm.markDirty();
        return true;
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

    private boolean placeCobbleBlock(
            ServerLevel lvl,
            WorkerContractManager wm,
            WorkerContractManager.WorkerContract c,
            DorinRuntime rt,
            BlockPos pos,
            BlockState state
    ) {
        if (!consumeOneCobble(lvl, c)) {
            flushEscrow(lvl, wm, c);
            pauseWithReason(wm, c, rt, "no_cobble", pos);
            return false;
        }
        lvl.setBlock(pos, state, Block.UPDATE_ALL);
        SaveGuard.markBlock(lvl, pos);
        c.dorinSelfPlaced.add(pos.immutable());
        c.dorinBlocksBuiltTotal++;
        c.dirty = true;
        wm.markDirty();
        return true;
    }

    private boolean consumeOneCobble(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        ItemStack fromEscrow = c.escrow.consumeOne(st -> st.is(Items.COBBLESTONE) || st.is(Items.COBBLED_DEEPSLATE));
        if (!fromEscrow.isEmpty()) return true;
        if (c.supplyChestPos != null && takeCobbleFromChest(lvl, c.supplyChestPos)) return true;
        if (c.dorinOutputChest != null && takeCobbleFromChest(lvl, c.dorinOutputChest)) return true;
        return false;
    }

    private static boolean takeCobbleFromChest(ServerLevel lvl, BlockPos pos) {
        if (!lvl.isLoaded(pos)) return false;
        BlockEntity be = lvl.getBlockEntity(pos);
        if (!(be instanceof Container cont)) return false;
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack st = cont.getItem(i);
            if (!st.isEmpty() && (st.is(Items.COBBLESTONE) || st.is(Items.COBBLED_DEEPSLATE))) {
                st.shrink(1);
                if (st.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
                cont.setChanged();
                SaveGuard.markBlock(lvl, pos);
                return true;
            }
        }
        return false;
    }

    private static int countCobbleInEscrow(WorkerContractManager.WorkerContract c) {
        int total = 0;
        for (ItemStack st : c.escrow.snapshot()) {
            if (st.is(Items.COBBLESTONE) || st.is(Items.COBBLED_DEEPSLATE)) total += st.getCount();
        }
        return total;
    }

    private static boolean takeOneFromSupply(ServerLevel lvl, WorkerContractManager.WorkerContract c, net.minecraft.world.item.Item item) {
        if (c.supplyChestPos == null || !lvl.isLoaded(c.supplyChestPos)) return false;
        BlockEntity be = lvl.getBlockEntity(c.supplyChestPos);
        if (!(be instanceof Container cont)) return false;
        for (int i = 0; i < cont.getContainerSize(); i++) {
            ItemStack st = cont.getItem(i);
            if (!st.isEmpty() && st.is(item)) {
                st.shrink(1);
                if (st.isEmpty()) cont.setItem(i, ItemStack.EMPTY);
                cont.setChanged();
                SaveGuard.markBlock(lvl, c.supplyChestPos);
                return true;
            }
        }
        return false;
    }

    private ItemStack resolvePickaxe(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (!c.dorinActivePick.isEmpty()) return c.dorinActivePick;
        if (c.supplyChestPos != null && lvl.isLoaded(c.supplyChestPos)) {
            BlockEntity be = lvl.getBlockEntity(c.supplyChestPos);
            if (be instanceof Container cont) {
                for (int i = 0; i < cont.getContainerSize(); i++) {
                    ItemStack st = cont.getItem(i);
                    if (!st.isEmpty() && st.is(ItemTags.PICKAXES)
                            && !H3DorinPolicy.shouldReturnPickaxe(st.getDamageValue(), st.getMaxDamage())) {
                        c.dorinActivePick = st.copy();
                        c.dirty = true;
                        manager.getWorkerManager().markDirty();
                        cont.setItem(i, ItemStack.EMPTY);
                        cont.setChanged();
                        SaveGuard.markBlock(lvl, c.supplyChestPos);
                        return c.dorinActivePick;
                    }
                }
            }
        }
        // Default unbreakable non-Fortune iron pickaxe
        return new ItemStack(Items.IRON_PICKAXE);
    }

    private boolean checkAndReturnWornPickaxe(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (c.dorinActivePick.isEmpty()) return false;
        if (H3DorinPolicy.shouldReturnPickaxe(c.dorinActivePick.getDamageValue(), c.dorinActivePick.getMaxDamage())) {
            returnActivePickaxeIfAny(lvl, c);
            c.dorinPickaxeReturns++;
            c.dirty = true;
            manager.getWorkerManager().markDirty();
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_PICKAXE_RETURNED {} {}", c.workerId, c.ownerName);
            return true;
        }
        return false;
    }

    private void returnActivePickaxeIfAny(ServerLevel lvl, WorkerContractManager.WorkerContract c) {
        if (c.dorinActivePick.isEmpty()) return;
        ItemStack toReturn = c.dorinActivePick.copy();
        c.dorinActivePick = ItemStack.EMPTY;
        c.dirty = true;
        manager.getWorkerManager().markDirty();
        BlockPos dst = c.supplyChestPos != null ? c.supplyChestPos : c.dorinOutputChest;
        if (dst != null && lvl.isLoaded(dst)) {
            BlockEntity be = lvl.getBlockEntity(dst);
            if (be instanceof Container cont) {
                List<ItemStack> rem = WorkerContractManager.depositIntoContainerPublic(cont, List.of(toReturn));
                SaveGuard.markBlock(lvl, dst);
                if (rem.isEmpty()) return;
                toReturn = rem.get(0);
            }
        }
        c.escrow.add(toReturn);
    }

    private boolean flushEscrow(ServerLevel lvl, WorkerContractManager wm, WorkerContractManager.WorkerContract c) {
        if (lvl == null || c.escrow.isEmpty()) return true;
        if (c.dorinOutputChest == null || !lvl.isLoaded(c.dorinOutputChest)) return false;
        BlockEntity be = lvl.getBlockEntity(c.dorinOutputChest);
        BlockState bs = lvl.getBlockState(c.dorinOutputChest);
        Container cont = (bs.getBlock() instanceof ChestBlock cb)
                ? ChestBlock.getContainer(cb, bs, lvl, c.dorinOutputChest, true)
                : (be instanceof Container cc ? cc : null);
        if (cont == null) return false;
        List<ItemStack> rem = WorkerContractManager.depositIntoContainerPublic(cont, c.escrow.drainAll());
        SaveGuard.markBlock(lvl, c.dorinOutputChest);
        if (!rem.isEmpty()) {
            for (ItemStack r : rem) c.escrow.add(r);
            c.paused = true;
            c.pauseReason = "output_full";
            c.dirty = true;
            wm.markDirty();
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] DORIN_STOP_REASON {} {} output_full", c.workerId, c.ownerName);
            return false;
        }
        c.dirty = true;
        wm.markDirty();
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

    private static Direction toMcDir(H3DorinPolicy.Direction2D d) {
        return switch (d) {
            case SOUTH -> Direction.SOUTH;
            case EAST -> Direction.EAST;
            case WEST -> Direction.WEST;
            default -> Direction.NORTH;
        };
    }
}
