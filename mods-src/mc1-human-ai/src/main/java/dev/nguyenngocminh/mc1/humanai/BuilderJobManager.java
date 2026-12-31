package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.helpers.EntityPlayerActionPack;
import net.minecraft.ChatFormatting;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.Vec3i;
import net.minecraft.core.component.DataComponents;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.nbt.NbtUtils;
import net.minecraft.util.datafix.DataFixTypes;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.Container;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.entity.monster.Creeper;
import net.minecraft.world.entity.monster.Monster;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.component.SwingAnimation;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;
import net.minecraft.tags.BlockTags;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.CommandBlock;
import net.minecraft.world.level.block.FallingBlock;
import net.minecraft.world.level.block.HorizontalDirectionalBlock;
import net.minecraft.world.level.block.JigsawBlock;
import net.minecraft.world.level.block.LightBlock;
import net.minecraft.world.level.block.LiquidBlock;
import net.minecraft.world.level.block.ShulkerBoxBlock;
import net.minecraft.world.level.block.StructureBlock;
import net.minecraft.world.level.block.VegetationBlock;
import net.minecraft.world.level.block.Mirror;
import net.minecraft.world.level.block.Rotation;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.RandomizableContainerBlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BedPart;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.block.state.properties.DoubleBlockHalf;
import net.minecraft.world.level.levelgen.structure.templatesystem.StructureTemplate;
import net.minecraft.world.level.storage.LevelResource;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.Vec3;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Deque;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.stream.Stream;

/**
 * 20 TPS Guild Master Builder Engine (MC 26.4.1 Server-side, 100% Vanilla Client Compatible).
 *
 * Features:
 * - Easy pure-Vanilla region selection via Surveyor's Wand right-click OR chat commands + 3D particle wireframe
 * - 3 Construction Modes: FLATTEN (clear & level plateau), BLUEPRINT (5 built-in Fantasy structures w/ strict material consumption), MOVE (relocate existing builds preserving BlockStates)
 * - 3 Speed Tiers scaling with hire price (Apprentice 24t, Journeyman 12t, Grandmaster 5t per block)
 * - 3D A* Pathfinding, real temporary Scaffolding placement & vertical climbing for high roofs, anti-stuck recovery
 * - Immortal worker (cannot die) that actively fights off attacking Monsters & kites Creepers away from the build!
 */
public final class BuilderJobManager {

    private static final Path RUNTIME_BP_DIR = Path.of("mc1-blueprints");       // /data/mc1-blueprints (persisted & @bram save!)
    private static final Path BUNDLED_BP_DIR = Path.of("/extras/blueprints");   // Git-mounted read-only .nbt blueprints
    private static final List<String> BUILTIN_BLUEPRINTS = List.of("watchtower", "cottage", "storage_barn", "bridge", "wall_segment");

    public static final class Selection {
        public BlockPos pos1;
        public BlockPos pos2;
        public BlockPos dest;
        boolean built; // a job was started with it: the next click of the wand begins a new ground
        BlockPos bridgeStart; // the bank named in the last bridge quote; walking to the other one does not move the job
        long bridgeStartTick;
        public int wireframeTicks;
        public String dimId = "minecraft:overworld";
    }

    private static final int MOVE_SAFE_FLAGS = Block.UPDATE_CLIENTS | Block.UPDATE_KNOWN_SHAPE | Block.UPDATE_SUPPRESS_DROPS;

    private static final class BlockOp {
        final BlockPos pos;
        final BlockState targetState; // Blocks.AIR = break/clear
        final boolean consumeMaterial;
        final Item requiredItem;
        final BlockState expectedPrevState; // Non-null on MOVE dismantle: must still match world state to credit escrow!

        BlockOp(BlockPos pos, BlockState targetState, boolean consumeMaterial, Item requiredItem) {
            this(pos, targetState, consumeMaterial, requiredItem, null);
        }

        BlockOp(BlockPos pos, BlockState targetState, boolean consumeMaterial, Item requiredItem, BlockState expectedPrevState) {
            this.pos = pos;
            this.targetState = targetState;
            this.consumeMaterial = consumeMaterial;
            this.requiredItem = requiredItem;
            this.expectedPrevState = expectedPrevState;
        }
    }

    private static final class ActiveJob {
        final String botName;
        final String ownerName;
        final String mode; // FLATTEN | BLUEPRINT | MOVE | BRIDGE
        final String label;
        final String tier; // apprentice | journeyman | grandmaster
        final int ticksPerOp;
        final BlockPos anchor;
        final String dimId;
        final BlockPos sourceCenter;
        final Deque<BlockOp> queue = new ArrayDeque<>();
        final List<BlockPos> tempScaffolding = new ArrayList<>();
        final Map<BlockState, Integer> escrow = new LinkedHashMap<>();
        final List<BlockPos> placedMovePositions = new ArrayList<>();
        final Set<Long> forcedChunks = new LinkedHashSet<>();
        int totalOps;
        int doneOps;
        int opCooldown;
        int breakPause; // ticks after the block he is breaking
        final BondPolicy.Pace pace = new BondPolicy.Pace();
        int sods; // of totalOps: grass turned into dirt, which nobody pays for
        final List<BlockPos> laid = new ArrayList<>(); // where he did that: grass creeps back while he works beside it
        int fee; // Emeralds paid for it, 0 when the director did not say
        boolean free; // an operator's job: no fee, and what is missing is built all the same
        BlockPos digPos; // the block he has begun to break
        int stuckTicks;
        int stuckNoProgressTicks;
        BlockPos stuckGoalPos;
        BlockPos digStandFor = null, digStand = null; // where he stands to dig a block out of the ground
        Vec3 stuckAnchorPos;
        double bestGoalDistSqr = Double.MAX_VALUE;
        int progressNoticeTicks;
        boolean paused;
        String pauseReason = "";
        String restoredPauseReason = ""; // why the job was paused before the server restarted ("" = it was running)
        boolean builderWasAway; // builder logged out or server restarted: bring him back to the site first
        int reclaimedFill = 0;
        long lastInterruptLogTick = -1000L;
        boolean dirty = true;
        Vec3 lastBotPos;
        BlockPos lastSupplyChestPos;
        List<BlockPos> storeChests = List.of(); // where dug items go, looked up again when full or gone
        BridgePlan bridge; // BRIDGE: queued one column at a time, so the length does not matter
        String bridgeMaterial = "";
        int bridgeNext;
        int fallWatch; // ticks to wait for sand and gravel above the headroom of the current bridge column
        long threatTicks; // for how long a monster has been at him
        BlockOp stalledOn; // the op he is at ...
        long stalledSince; // ... and since when; a rest or a fight does not count
        int waitingForSupport; // ops put back in a row because nothing holds them yet
        int waitingForRoom; // the same because a player stands there
        UUID blocker; // the player who stands in his way, where he stood and looked, and since when
        Vec3 blockerAt = Vec3.ZERO;
        float blockerYaw, blockerPitch;
        long blockerSince;
        int grumbles;
        long grumbledTick = -H6BramPolicy.GRUMBLE_TICKS;
        int leftOut;
        final NpcNavigator.NavSession navSession = new NpcNavigator.NavSession();

        ActiveJob(String botName, String ownerName, String mode, String label, String tier, int ticksPerOp, BlockPos anchor, String dimId, BlockPos sourceCenter) {
            this.botName = botName;
            this.ownerName = ownerName;
            this.mode = mode;
            this.label = label;
            this.tier = tier;
            this.ticksPerOp = ticksPerOp;
            this.anchor = anchor;
            this.dimId = dimId;
            this.sourceCenter = sourceCenter;
        }
    }

    private static final int BELL_CLAIM_RADIUS = 24;
    private static final boolean BUILD_OWNERSHIP_ENABLED = "true".equalsIgnoreCase(System.getenv("MC1_BUILD_OWNERSHIP"));

    public static boolean isBuildOwnershipEnabled() {
        return BUILD_OWNERSHIP_ENABLED && !PlayTogether.on();
    }

    private record BellClaim(String dimId, BlockPos pos, String ownerLower) {}

    private record CachedEstimate(
            String mode, String bp, String rot, String dimId,
            BlockPos anchor, BlockPos pos1, BlockPos pos2, BlockPos dest,
            List<BlockOp> ops, int skippedOres, long createdTick
    ) {}

    private final Map<String, Selection> selections = new ConcurrentHashMap<>();
    /** Keyed by builder name; a parked job is keyed "builder#owner" and is only saved, never worked on. */
    private final Map<String, ActiveJob> activeJobs = new ConcurrentHashMap<>();
    private static final String PARKED_SEP = "#";
    private HumanAiManager managerRef = null;

    public void setManager(HumanAiManager mgr) {
        this.managerRef = mgr;
    }

    public Set<String> getActiveBuilderNames() {
        Set<String> names = new java.util.HashSet<>(activeJobs.keySet());
        names.removeIf(key -> key.contains(PARKED_SEP));
        return names;
    }
    private final Map<String, CachedEstimate> cachedEstimates = new ConcurrentHashMap<>();
    private final Map<String, Outline> outlines = new ConcurrentHashMap<>();
    private final Map<String, Long> wandClickCooldown = new ConcurrentHashMap<>();
    private final Map<String, BellClaim> bellClaims = new ConcurrentHashMap<>();
    private final Map<String, Long> bramIdleTicks = new ConcurrentHashMap<>();
    private final Map<String, String> lastBramOwner = new ConcurrentHashMap<>();
    private volatile boolean bramContractV2Enabled = "true".equalsIgnoreCase(System.getenv("BRAM_CONTRACT_V2"));
    private boolean loadedPersistedJobs = false;

    public void setBramContractV2Enabled(boolean enabled) {
        this.bramContractV2Enabled = enabled;
    }

    /** Levelling and building cost an operator no Emeralds, and missing materials never stop the work. */
    private volatile boolean operatorsBuildFree = !"false".equalsIgnoreCase(System.getenv("MC1_BRAM_OP_FREE"));

    public void setOperatorsBuildFree(boolean enabled) {
        this.operatorsBuildFree = enabled;
    }

    /** Starts a job of an operator. Who is one the director knows (OPS_USERS): the server reads ops.json only when it starts. */
    public String startFreeJob(
            MinecraftServer server, String botName, String ownerName, String mode, String tier, String blueprintName, String rotationName,
            int price
    ) {
        if (!operatorsBuildFree || !H6BramPolicy.canBeFree(mode)) return "ERR op_free_off";
        String res = startJob(server, botName, ownerName, mode, tier, blueprintName, rotationName);
        if (res.startsWith("ERR")) return res;
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        job.free = true;
        job.fee = price; // not paid, but it brings him as close to Bram as if it were, and a cancelled part counts no more
        jobsStateDirty = true;
        if (managerRef != null) managerRef.getWorkerManager().countPaid(contractOf(job.ownerName), price);
        return res;
    }

    public boolean isBramContractV2Enabled() {
        return bramContractV2Enabled;
    }

    public boolean hasActiveJob(String botName) {
        return botName != null && activeJobs.containsKey(botName.toLowerCase(Locale.ROOT));
    }

    /** True when this owner has a job the builder can work on now; a paused one must not wake him. */
    public boolean hasActiveJobForOwner(String ownerLower) {
        if (ownerLower == null || ownerLower.isBlank()) return false;
        for (ActiveJob job : activeJobs.values()) {
            if (!job.paused && ownerLower.equalsIgnoreCase(job.ownerName)) {
                return true;
            }
        }
        return false;
    }
    private boolean jobsStateDirty = false;

    private record SupplyChest(String dimId, BlockPos pos) {}

    /** The chests an owner named for the materials, used in this order up to CHEST_REACH_BLOCKS from the start of the work. */
    private final Map<String, List<SupplyChest>> supplyChests = new ConcurrentHashMap<>();
    private static final int MAX_SUPPLY_CHESTS = 16;
    private boolean bellClaimsDirty = false;
    private long tickCounter = 0L;

    public static int ticksForTier(String tier) {
        if (tier == null) return 12;
        return switch (tier.toLowerCase(Locale.ROOT)) {
            case "grandmaster", "master", "3" -> 5;  // 4 blocks/sec
            case "journeyman", "2" -> 12;            // ~1.67 blocks/sec
            default -> 24;                           // ~0.83 blocks/sec (Apprentice)
        };
    }

    public static boolean isProtectedBlock(BlockState st) {
        if (st.isAir()) return false;
        Block b = st.getBlock();
        if (st.is(BlockTags.SHULKER_BOXES)
                || b instanceof ShulkerBoxBlock
                || b instanceof CommandBlock
                || b instanceof StructureBlock
                || b instanceof JigsawBlock
                || b instanceof LightBlock) {
            return true;
        }
        return b == Blocks.BEDROCK
                || b == Blocks.END_PORTAL
                || b == Blocks.END_PORTAL_FRAME
                || b == Blocks.END_GATEWAY
                || b == Blocks.NETHER_PORTAL
                || b == Blocks.BARRIER
                || b == Blocks.SPAWNER
                || b == Blocks.TRIAL_SPAWNER
                || b == Blocks.VAULT
                || b == Blocks.REINFORCED_DEEPSLATE
                || b == Blocks.BUDDING_AMETHYST
                || b == Blocks.BEACON
                || b == Blocks.CHEST
                || b == Blocks.TRAPPED_CHEST
                || b == Blocks.ENDER_CHEST
                || b == Blocks.BARREL;
    }

    public static boolean isProtectedTarget(ServerLevel level, BlockPos pos) {
        BlockState cur = level.getBlockState(pos);
        if (isProtectedBlock(cur)) return true;
        return level.getBlockEntity(pos) != null;
    }

    public static boolean isOreOrDebris(BlockState state) {
        if (state == null) return false;
        if (state.is(BlockTags.IRON_ORES)
                || state.is(BlockTags.COPPER_ORES)
                || state.is(BlockTags.GOLD_ORES)
                || state.is(Blocks.COAL_ORE)
                || state.is(Blocks.DEEPSLATE_COAL_ORE)
                || state.is(Blocks.REDSTONE_ORE)
                || state.is(Blocks.DEEPSLATE_REDSTONE_ORE)
                || state.is(Blocks.EMERALD_ORE)
                || state.is(Blocks.DEEPSLATE_EMERALD_ORE)
                || state.is(Blocks.LAPIS_ORE)
                || state.is(Blocks.DEEPSLATE_LAPIS_ORE)
                || state.is(Blocks.DIAMOND_ORE)
                || state.is(Blocks.DEEPSLATE_DIAMOND_ORE)
                || state.is(Blocks.NETHER_QUARTZ_ORE)
                || state.is(Blocks.NETHER_GOLD_ORE)
                || state.is(Blocks.ANCIENT_DEBRIS)) {
            return true;
        }
        String path = BuiltInRegistries.BLOCK.getKey(state.getBlock()).getPath();
        return path.endsWith("_ore") || path.equals("ancient_debris");
    }

    private record FlattenPlan(List<BlockOp> ops, int skippedOres, int liquids) {}

    /** leftOut: containers of the file that are not built, because their contents could not be paid for. */
    private record BlueprintPlan(List<BlockOp> ops, int leftOut) {}

    /** True while Bram has a job that is not paused: he is immortal then, so water must not stop him. */
    public boolean isWorking(String botName) {
        ActiveJob job = (botName == null) ? null : activeJobs.get(botName.toLowerCase(Locale.ROOT));
        return job != null && !job.paused;
    }

    String ownerOfJob(String botName) {
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        return job == null ? null : job.ownerName;
    }

    public boolean isManagedBuilder(String botName) {
        return botName != null && activeJobs.containsKey(botName.toLowerCase(Locale.ROOT));
    }

    /**
     * Pure-Vanilla Surveyor's Wand click handler:
     * - Normal Right-Click with "Guild Surveyor's Wand" -> sets Pos1
     * - Sneak + Right-Click -> sets Pos2 & draws shimmering 3D golden wireframe!
     */
    public InteractionResult onUseBlock(Player player, Level level, InteractionHand hand, BlockHitResult hit) {
        if (level.isClientSide() || hand != InteractionHand.MAIN_HAND || !(player instanceof ServerPlayer sp)) {
            return InteractionResult.PASS;
        }
        ItemStack held = sp.getMainHandItem();
        // Optional Bell-based build ownership claim (disabled by default via MC1_BUILD_OWNERSHIP=false)
        if (BUILD_OWNERSHIP_ENABLED && held.isEmpty() && sp.isShiftKeyDown()) {
            BlockPos clickedBell = hit.getBlockPos();
            if (level.getBlockState(clickedBell).is(Blocks.BELL) && level instanceof ServerLevel sl) {
                String pKey = sp.getScoreboardName().toLowerCase(Locale.ROOT);
                String dimId = sl.dimension().identifier().toString();
                String claimKey = bellClaimKey(dimId, clickedBell);
                BellClaim existing = bellClaims.get(claimKey);
                if (existing != null) {
                    if (existing.ownerLower().equals(pKey)) {
                        sp.sendSystemMessage(
                                Component.literal("✦ This Sanctuary Bell is already yours.")
                                        .withStyle(ChatFormatting.AQUA),
                                true
                        );
                    } else {
                        sp.sendSystemMessage(
                                Component.literal("✦ This Sanctuary Bell belongs to " + existing.ownerLower() + ".")
                                        .withStyle(ChatFormatting.RED),
                                true
                        );
                    }
                } else {
                    bellClaims.put(claimKey, new BellClaim(dimId, clickedBell.immutable(), pKey));
                    bellClaimsDirty = true;
                    saveBellClaims(sl.getServer());
                    sl.playSound(null, clickedBell, SoundEvents.AMETHYST_BLOCK_CHIME, SoundSource.PLAYERS, 0.9f, 1.25f);
                    sp.sendSystemMessage(
                            Component.literal("✦ Sanctuary Bell claimed by " + sp.getScoreboardName() + ".")
                                    .withStyle(ChatFormatting.GOLD),
                            true
                    );
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BELL_CLAIM owner={} dim={} pos=({},{},{})",
                            pKey, dimId, clickedBell.getX(), clickedBell.getY(), clickedBell.getZ());
                }
                return InteractionResult.SUCCESS;
            }
        }
        if (!held.is(Items.STICK)) {
            return InteractionResult.PASS;
        }
        String name = held.getHoverName().getString();
        if (!name.toLowerCase(Locale.ROOT).contains("surveyor")) {
            return InteractionResult.PASS;
        }

        String pKey = sp.getScoreboardName().toLowerCase(Locale.ROOT);
        long last = wandClickCooldown.getOrDefault(pKey, -100L);
        if ((tickCounter - last) < 5L) {
            return InteractionResult.SUCCESS;
        }
        wandClickCooldown.put(pKey, tickCounter);

        // On grass, a flower or thin snow the ground below is meant: else the floor of a levelling lies in the air and has to be filled
        BlockPos clicked = hit.getBlockPos();
        for (int i = 0; i < 2 && isGroundCover(level.getBlockState(clicked)); i++) {
            clicked = clicked.below();
        }
        if (clicked.distSqr(sp.blockPosition()) > 64.0 * 64.0) {
            sp.sendSystemMessage(
                    Component.literal("✦ Pick a corner closer to where you stand.")
                            .withStyle(ChatFormatting.RED),
                    true
            );
            return InteractionResult.SUCCESS;
        }
        String curDim = sp.level().dimension().identifier().toString();
        Selection sel = selections.computeIfAbsent(pKey, k -> new Selection());
        if (sel.dimId != null && !sel.dimId.equals(curDim)) {
            sel.pos1 = null;
            sel.pos2 = null;
            sel.dest = null;
        }
        sel.dimId = curDim;
        jobsStateDirty = true;
        boolean second = sp.isShiftKeyDown() || (!sel.built && sel.pos1 != null && sel.pos2 == null && !sel.pos1.equals(clicked));
        sel.built = false;
        if (second) {
            sel.pos2 = clicked.immutable();
            sel.wireframeTicks = 500; // 25s wireframe preview!
            int vol = estimateVolume(sel);
            sp.level().playSound(null, clicked, SoundEvents.AMETHYST_BLOCK_CHIME, SoundSource.PLAYERS, 0.9f, 1.35f);
            sp.sendSystemMessage(
                    Component.literal("✦ Corner 2 set (" + clicked.getX() + "," + clicked.getY() + "," + clicked.getZ()
                            + ") — " + vol + " blocks marked.")
                            .withStyle(ChatFormatting.GOLD),
                    true
            );
        } else {
            sel.pos1 = clicked.immutable();
            sel.pos2 = null;
            sel.bridgeStart = null;
            sel.wireframeTicks = 300;
            sp.level().playSound(null, clicked, SoundEvents.AMETHYST_BLOCK_CHIME, SoundSource.PLAYERS, 0.9f, 1.05f);
            sp.sendSystemMessage(
                    Component.literal("✦ Corner 1 set (" + clicked.getX() + "," + clicked.getY() + "," + clicked.getZ()
                            + "). Mark the opposite corner next.")
                            .withStyle(ChatFormatting.AQUA),
                    true
            );
        }
        if (sp.level() instanceof ServerLevel sl) {
            sl.sendParticles(ParticleTypes.WAX_ON, clicked.getX() + 0.5, clicked.getY() + 1.05, clicked.getZ() + 0.5, 10, 0.3, 0.3, 0.3, 0.02);
        }
        return InteractionResult.SUCCESS;
    }

    private static boolean isGroundCover(BlockState st) {
        return !st.isAir() && st.getFluidState().isEmpty()
                && (st.canBeReplaced() || st.is(net.minecraft.tags.BlockTags.FLOWERS));
    }

    public void onBlockBroken(Level level, BlockPos pos, BlockState state) {
        if (!BUILD_OWNERSHIP_ENABLED || level == null || level.isClientSide() || !(level instanceof ServerLevel sl)) return;
        if (!state.is(Blocks.BELL)) return;
        String key = bellClaimKey(sl.dimension().identifier().toString(), pos);
        BellClaim removed = bellClaims.remove(key);
        if (removed != null) {
            bellClaimsDirty = true;
            saveBellClaims(sl.getServer());
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BELL_UNCLAIM owner={} dim={} pos=({},{},{})",
                    removed.ownerLower(), removed.dimId(), pos.getX(), pos.getY(), pos.getZ());
        }
    }

    private static String bellClaimKey(String dimId, BlockPos pos) {
        return dimId + "|" + pos.getX() + "," + pos.getY() + "," + pos.getZ();
    }

    String findOtherOwnerAt(ServerLevel level, BlockPos pos, String actorLower) {
        if (!isBuildOwnershipEnabled() || bellClaims.isEmpty() || level == null || pos == null) return null;
        String dimId = level.dimension().identifier().toString();
        double maxSq = (double) BELL_CLAIM_RADIUS * BELL_CLAIM_RADIUS;
        for (Iterator<Map.Entry<String, BellClaim>> it = bellClaims.entrySet().iterator(); it.hasNext(); ) {
            BellClaim claim = it.next().getValue();
            if (!claim.dimId().equals(dimId)) continue;
            if (level.isLoaded(claim.pos()) && !level.getBlockState(claim.pos()).is(Blocks.BELL)) {
                it.remove();
                bellClaimsDirty = true;
                continue;
            }
            if (claim.ownerLower().equals(actorLower)) continue;
            if (claim.pos().distSqr(pos) <= maxSq) {
                return claim.ownerLower();
            }
        }
        return null;
    }

    String findOtherOwnerInBox(ServerLevel level, BlockPos a, BlockPos b, String actorLower) {
        if (!isBuildOwnershipEnabled() || bellClaims.isEmpty() || level == null || a == null || b == null) return null;
        String dimId = level.dimension().identifier().toString();
        int minX = Math.min(a.getX(), b.getX()), maxX = Math.max(a.getX(), b.getX());
        int minY = Math.min(a.getY(), b.getY()), maxY = Math.max(a.getY(), b.getY());
        int minZ = Math.min(a.getZ(), b.getZ()), maxZ = Math.max(a.getZ(), b.getZ());
        double maxSq = (double) BELL_CLAIM_RADIUS * BELL_CLAIM_RADIUS;
        for (Iterator<Map.Entry<String, BellClaim>> it = bellClaims.entrySet().iterator(); it.hasNext(); ) {
            BellClaim claim = it.next().getValue();
            if (!claim.dimId().equals(dimId)) continue;
            if (level.isLoaded(claim.pos()) && !level.getBlockState(claim.pos()).is(Blocks.BELL)) {
                it.remove();
                bellClaimsDirty = true;
                continue;
            }
            if (claim.ownerLower().equals(actorLower)) continue;
            BlockPos bp = claim.pos();
            double cx = Math.max(minX, Math.min(bp.getX(), maxX));
            double cy = Math.max(minY, Math.min(bp.getY(), maxY));
            double cz = Math.max(minZ, Math.min(bp.getZ(), maxZ));
            double dx = bp.getX() - cx, dy = bp.getY() - cy, dz = bp.getZ() - cz;
            if (dx * dx + dy * dy + dz * dz <= maxSq) {
                return claim.ownerLower();
            }
        }
        return null;
    }

    private String findOtherOwnerInOps(ServerLevel level, List<BlockOp> ops, String actorLower) {
        if (!isBuildOwnershipEnabled() || bellClaims.isEmpty() || level == null || ops == null || ops.isEmpty()) return null;
        int minX = Integer.MAX_VALUE, minY = Integer.MAX_VALUE, minZ = Integer.MAX_VALUE;
        int maxX = Integer.MIN_VALUE, maxY = Integer.MIN_VALUE, maxZ = Integer.MIN_VALUE;
        for (BlockOp op : ops) {
            BlockPos p = op.pos;
            if (p.getX() < minX) minX = p.getX();
            if (p.getY() < minY) minY = p.getY();
            if (p.getZ() < minZ) minZ = p.getZ();
            if (p.getX() > maxX) maxX = p.getX();
            if (p.getY() > maxY) maxY = p.getY();
            if (p.getZ() > maxZ) maxZ = p.getZ();
        }
        if (findOtherOwnerInBox(level, new BlockPos(minX, minY, minZ), new BlockPos(maxX, maxY, maxZ), actorLower) == null) {
            return null;
        }
        for (BlockOp op : ops) {
            String other = findOtherOwnerAt(level, op.pos, actorLower);
            if (other != null) return other;
        }
        return null;
    }

    private Path getBellClaimsPath(MinecraftServer server) {
        return server.getWorldPath(LevelResource.ROOT).resolve("mc1-bell-claims.nbt");
    }

    private void saveBellClaims(MinecraftServer server) {
        if (server == null) return;
        try {
            Path target = getBellClaimsPath(server);
            Path tmp = target.resolveSibling("mc1-bell-claims.nbt.tmp");
            CompoundTag root = new CompoundTag();
            ListTag list = new ListTag();
            for (BellClaim c : bellClaims.values()) {
                CompoundTag tag = new CompoundTag();
                tag.putString("dim", c.dimId());
                tag.putInt("x", c.pos().getX());
                tag.putInt("y", c.pos().getY());
                tag.putInt("z", c.pos().getZ());
                tag.putString("owner", c.ownerLower());
                list.add(tag);
            }
            root.put("claims", list);
            NbtIo.writeCompressed(root, tmp);
            Files.move(tmp, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            bellClaimsDirty = false;
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed saving bell claims: {}", ex.toString());
        }
    }

    private void loadBellClaims(MinecraftServer server) {
        if (server == null) return;
        Path target = getBellClaimsPath(server);
        if (!Files.isRegularFile(target)) return;
        try {
            CompoundTag root = NbtIo.readCompressed(target, NbtAccounter.create(4L * 1024L * 1024L));
            ListTag list = root.getListOrEmpty("claims");
            for (int i = 0; i < list.size(); i++) {
                CompoundTag t = list.getCompoundOrEmpty(i);
                String dim = t.getStringOr("dim", "");
                String owner = t.getStringOr("owner", "");
                if (dim.isEmpty() || owner.isEmpty()) continue;
                BlockPos pos = new BlockPos(t.getIntOr("x", 0), t.getIntOr("y", 64), t.getIntOr("z", 0));
                bellClaims.put(bellClaimKey(dim, pos), new BellClaim(dim, pos, owner.toLowerCase(Locale.ROOT)));
            }
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading bell claims: {}", ex.toString());
        }
    }

    public String setMarker(MinecraftServer server, String playerName, String which) {
        ServerPlayer sp = findPlayer(server, playerName);
        if (sp == null) return "ERR offline";
        String pKey = sp.getScoreboardName().toLowerCase(Locale.ROOT);
        String curDim = sp.level().dimension().identifier().toString();
        Selection sel = selections.computeIfAbsent(pKey, k -> new Selection());
        if (sel.dimId != null && !sel.dimId.equals(curDim)) {
            sel.pos1 = null;
            sel.pos2 = null;
            sel.dest = null;
        }
        sel.dimId = curDim;
        jobsStateDirty = true;
        BlockPos pos = sp.blockPosition().immutable();
        if (pos.distSqr(sp.blockPosition()) > 64.0 * 64.0) {
            return "ERR too_far";
        }
        String marker = which.toLowerCase(Locale.ROOT);
        if (marker.startsWith("floor") || marker.equals("site")) pos = pos.below(); // "beneath your boots": the ground itself, like a click with the wand
        switch (marker) {
            case "pos1", "floor1", "site" -> { // "build here": the next click of the wand marks a new ground, not its other corner
                sel.built = marker.equals("site");
                sel.pos1 = pos;
                sel.bridgeStart = null;
                sel.wireframeTicks = 400;
                return "POS1 " + pos.getX() + " " + pos.getY() + " " + pos.getZ();
            }
            case "pos2", "floor2" -> {
                sel.pos2 = pos;
                sel.wireframeTicks = 500;
                return "POS2 " + pos.getX() + " " + pos.getY() + " " + pos.getZ() + " VOL " + estimateVolume(sel);
            }
            case "dest" -> {
                sel.dest = pos;
                return "DEST " + pos.getX() + " " + pos.getY() + " " + pos.getZ();
            }
            default -> {
                return "ERR unknown marker";
            }
        }
    }

    public String setCenteredBox(MinecraftServer server, String playerName, int radiusXZ, int heightUp) {
        ServerPlayer sp = findPlayer(server, playerName);
        if (sp == null) return "ERR offline";
        int r = Math.max(2, Math.min((H6BramPolicy.BUILD_MAX_WIDTH - 1) / 2, radiusXZ));
        int h = Math.max(3, Math.min(18, heightUp));
        BlockPos center = sp.blockPosition().below(); // the ground becomes the floor, not a new layer on top of it
        String pKey = sp.getScoreboardName().toLowerCase(Locale.ROOT);
        Selection sel = selections.computeIfAbsent(pKey, k -> new Selection());
        sel.dimId = sp.level().dimension().identifier().toString();
        sel.pos1 = center.offset(-r, 0, -r).immutable();
        sel.pos2 = center.offset(r, h, r).immutable();
        sel.wireframeTicks = 500;
        jobsStateDirty = true;
        return "BOX " + (r * 2 + 1) + "x" + (h + 1) + "x" + (r * 2 + 1) + " VOL " + estimateVolume(sel);
    }

    /** Machine-readable Surveyor's Wand selection of one player (read by `humanai worker sel`). */
    public String selectionLine(String playerName) {
        Selection sel = selections.get(playerName.toLowerCase(Locale.ROOT));
        if (sel == null || sel.dimId == null || sel.pos1 == null) return "SEL none";
        return "SEL dim=" + sel.dimId + " pos1=" + coords(sel.pos1)
                + " pos2=" + (sel.pos2 == null ? "none" : coords(sel.pos2));
    }

    private static String coords(BlockPos p) {
        return p.getX() + "," + p.getY() + "," + p.getZ();
    }

    private static int estimateVolume(Selection sel) {
        if (sel == null || sel.pos1 == null || sel.pos2 == null) return 0;
        int dx = Math.abs(sel.pos2.getX() - sel.pos1.getX()) + 1;
        int dy = Math.abs(sel.pos2.getY() - sel.pos1.getY()) + 1;
        int dz = Math.abs(sel.pos2.getZ() - sel.pos1.getZ()) + 1;
        return dx * dy * dz;
    }

    public static Rotation parseRotation(String raw) {
        if (raw == null || raw.isBlank()) return Rotation.NONE;
        return switch (raw.trim().toLowerCase(Locale.ROOT)) {
            case "east", "90", "cw90", "right" -> Rotation.CLOCKWISE_90;
            case "south", "180" -> Rotation.CLOCKWISE_180;
            case "west", "270", "ccw90", "left" -> Rotation.COUNTERCLOCKWISE_90;
            default -> Rotation.NONE; // north / 0
        };
    }

    private static String sanitizeBlueprintName(String raw) {
        return H6BramPolicy.blueprintSlug(raw);
    }

    public String listAllBlueprints() {
        Set<String> custom = new LinkedHashSet<>();
        for (Path dir : List.of(RUNTIME_BP_DIR, BUNDLED_BP_DIR)) {
            if (!Files.isDirectory(dir)) continue;
            try (Stream<Path> st = Files.list(dir)) {
                st.filter(p -> p.getFileName().toString().toLowerCase(Locale.ROOT).endsWith(".nbt"))
                        .sorted()
                        .forEach(p -> custom.add(sanitizeBlueprintName(p.getFileName().toString())));
            } catch (Exception ignored) {
            }
        }
        custom.remove("");
        return "BLUEPRINTS builtin=" + String.join(",", BUILTIN_BLUEPRINTS)
                + " custom=" + (custom.isEmpty() ? "none" : String.join(",", custom));
    }

    // In-memory size while reading; a full-size blueprint or job needs well under half of it
    private static final long BLUEPRINT_NBT_BYTES = 64L * 1024L * 1024L;
    private static final long JOBS_NBT_BYTES = 256L * 1024L * 1024L;
    private static final int MAX_BLUEPRINTS_PER_PLAYER = 20;
    private static final int MAX_BLUEPRINTS_TOTAL = 200;

    public String saveSelectionAsBlueprint(MinecraftServer server, String ownerName, String rawName) {
        ServerPlayer owner = findPlayer(server, ownerName);
        if (owner == null) return "ERR offline";
        String safe = sanitizeBlueprintName(rawName);
        if (safe.isEmpty() || safe.length() > 32) return "ERR invalid_name";
        if (BUILTIN_BLUEPRINTS.contains(safe)) return "ERR reserved_builtin_name";
        if (findNbtBlueprintFile(safe) != null) return "ERR name_taken";

        Selection sel = selections.get(owner.getScoreboardName().toLowerCase(Locale.ROOT));
        if (sel == null || sel.pos1 == null || sel.pos2 == null) return "ERR no_selection";
        String ownerDim = owner.level().dimension().identifier().toString();
        if (sel.dimId == null || !sel.dimId.equals(ownerDim)) return "ERR wrong_dimension";
        String ownerLower = owner.getScoreboardName().toLowerCase(Locale.ROOT);
        String ownedBy = findOtherOwnerInBox(owner.level(), sel.pos1, sel.pos2, ownerLower);
        if (ownedBy != null) return "ERR owned_by " + ownedBy;

        int minX = Math.min(sel.pos1.getX(), sel.pos2.getX()), maxX = Math.max(sel.pos1.getX(), sel.pos2.getX());
        int minY = Math.min(sel.pos1.getY(), sel.pos2.getY()), maxY = Math.max(sel.pos1.getY(), sel.pos2.getY());
        int minZ = Math.min(sel.pos1.getZ(), sel.pos2.getZ()), maxZ = Math.max(sel.pos1.getZ(), sel.pos2.getZ());
        int dx = maxX - minX + 1, dy = maxY - minY + 1, dz = maxZ - minZ + 1;
        if (H6BramPolicy.isRegionTooLarge(false, dx, dy, dz)) return "ERR too_large";

        try {
            Files.createDirectories(RUNTIME_BP_DIR);
            int totalFiles = 0;
            int playerFiles = 0;
            try (Stream<Path> st = Files.list(RUNTIME_BP_DIR)) {
                for (Path p : st.filter(f -> f.getFileName().toString().toLowerCase(Locale.ROOT).endsWith(".nbt")).toList()) {
                    totalFiles++;
                    String a = readBlueprintAuthor(p);
                    if (ownerLower.equals(a)) playerFiles++;
                }
            }
            if (totalFiles >= MAX_BLUEPRINTS_TOTAL) return "ERR server_blueprint_limit";
            if (playerFiles >= MAX_BLUEPRINTS_PER_PLAYER) return "ERR player_blueprint_limit";

            StructureTemplate tpl = StructureTemplate.createFromWorld(
                    owner.level(),
                    new BlockPos(minX, minY, minZ),
                    new Vec3i(dx, dy, dz),
                    owner.getScoreboardName(),
                    false,
                    List.of(Blocks.AIR, Blocks.CAVE_AIR, Blocks.VOID_AIR)
            );
            CompoundTag tag = tpl.save(new CompoundTag());
            tag.putString("mc1_author", ownerLower);
            int blkCount = tag.getListOrEmpty("blocks").size();
            if (blkCount == 0) return "ERR empty_selection";
            if (H6BramPolicy.isTooManyOps(false, blkCount)) return "ERR too_many_blocks";
            Path out = RUNTIME_BP_DIR.resolve(safe + ".nbt");
            NbtIo.writeCompressed(tag, out);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_SAVE_BP owner={} name={} size={}x{}x{} blocks={}",
                    owner.getScoreboardName(), safe, dx, dy, dz, blkCount);
            return "SAVED " + safe + " size=" + dx + "x" + dy + "x" + dz + " blocks=" + blkCount;
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed saving blueprint {}: {}", safe, ex.toString());
            return "ERR save_failed";
        }
    }

    private static String readBlueprintAuthor(Path nbtPath) {
        try {
            CompoundTag tag = NbtIo.readCompressed(nbtPath, NbtAccounter.create(BLUEPRINT_NBT_BYTES));
            String a = tag.getStringOr("mc1_author", "");
            if (a.isEmpty()) {
                a = tag.getStringOr("author", "");
            }
            return a.toLowerCase(Locale.ROOT);
        } catch (Exception ex) {
            return "";
        }
    }

    public String deleteSavedBlueprint(String rawName) {
        return deleteSavedBlueprint(rawName, null);
    }

    public String deleteSavedBlueprint(String rawName, String requesterName) {
        String safe = sanitizeBlueprintName(rawName);
        if (safe.isEmpty()) return "ERR invalid_name";
        Path target = RUNTIME_BP_DIR.resolve(safe + ".nbt");
        if (!Files.isRegularFile(target)) return "ERR not_found";
        if (requesterName != null && !requesterName.isBlank()) {
            String author = readBlueprintAuthor(target);
            if (PlayTogether.keepsApart(author, requesterName.trim())) {
                return "ERR not_author";
            }
        }
        try {
            boolean removed = Files.deleteIfExists(target);
            return removed ? "DELETED " + safe : "ERR not_found";
        } catch (Exception ex) {
            return "ERR delete_failed";
        }
    }

    private Path findNbtBlueprintFile(String rawName) {
        String safe = sanitizeBlueprintName(rawName);
        if (safe.isEmpty()) return null;
        for (Path dir : List.of(RUNTIME_BP_DIR, BUNDLED_BP_DIR)) {
            Path p = dir.resolve(safe + ".nbt");
            if (Files.isRegularFile(p)) return p;
            if (!Files.isDirectory(dir)) continue;
            try (Stream<Path> st = Files.list(dir)) {
                Path named = st.filter(f -> f.getFileName().toString().toLowerCase(Locale.ROOT).endsWith(".nbt")
                        && safe.equals(sanitizeBlueprintName(f.getFileName().toString()))).sorted().findFirst().orElse(null);
                if (named != null) return named;
            } catch (Exception ex) {
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Cannot list blueprints in {}: {}", dir, ex.toString());
            }
        }
        return null;
    }

    public String estimateJob(MinecraftServer server, String ownerName, String mode, String blueprintName, String rotationName) {
        ServerPlayer owner = findPlayer(server, ownerName);
        if (owner == null) return "ERR offline";
        String res = estimate(owner, mode, blueprintName, rotationName);
        return res.startsWith("ESTIMATE") && operatorsBuildFree && H6BramPolicy.canBeFree(mode) ? res + " op_free=true" : res;
    }

    private String estimate(ServerPlayer owner, String mode, String blueprintName, String rotationName) {
        String ownerDim = owner.level().dimension().identifier().toString();
        String oKey = owner.getScoreboardName().toLowerCase(Locale.ROOT);
        Selection sel = selections.get(oKey);
        String m = mode.toLowerCase(Locale.ROOT);
        if (m.equals("bridge")) {
            BridgeOffer offer = planBridge(owner, sel, blueprintName);
            if (!offer.error().isEmpty()) return "ERR " + offer.error();
            BlockPos s = offer.start();
            sel.bridgeStart = s;
            sel.bridgeStartTick = tickCounter;
            outlines.put(oKey, new Outline(ownerDim, BuildPreviewPolicy.bridge(offer.plan().toArray())));
            Map<String, Integer> need = Map.of(offer.material().block(), offer.blocks(), "torch", offer.torches());
            return "ESTIMATE ops=" + (offer.blocks() + offer.torches()) + " length=" + offer.plan().columns()
                    + " walk=" + offer.plan().columns()
                    + " start=" + s.getX() + "," + s.getY() + "," + s.getZ()
                    + OUTLINE_FIELD + " " + BuildPreviewPolicy.missingField(need, supplies(owner.level(), owner, oKey, s)) + searched(owner.level(), oKey, s)
                    + " mats=" + offer.material().block() + ":" + offer.blocks()
                    + (offer.torches() > 0 ? ",torch:" + offer.torches() : "");
        }
        if (m.equals("blueprint")) {
            if (sel != null && sel.pos1 != null && sel.dimId != null && !sel.dimId.equals(ownerDim)) {
                return "ERR wrong_dimension";
            }
            Rotation rot = parseRotation(rotationName);
            BlockPos bpAnchor = (sel != null && sel.pos1 != null) ? sel.pos1 : owner.blockPosition().offset(2, 0, 2);
            BlueprintPlan plan = loadOrGenerateBlueprintOps(owner.level(), bpAnchor, blueprintName, rot);
            if (plan.ops().isEmpty()) return "ERR unknown_blueprint";
            if (H6BramPolicy.isTooManyOps(false, plan.ops().size())) return "ERR too_many_ops";
            int camps = clearCamps(owner.level(), plan.ops(), oKey);
            List<BlockOp> ops = withoutFinished(owner.level(), plan.ops());
            if (ops.isEmpty()) return "ERR nothing_to_do";
            if (ops.stream().anyMatch(op -> owner.level().isOutsideBuildHeight(op.pos))) return "ERR out_of_world";
            String ownedBy = findOtherOwnerInOps(owner.level(), ops, oKey);
            if (ownedBy != null) return "ERR owned_by " + ownedBy;
            String refused = refusedAt(owner, ops);
            if (refused != null) return refused;
            cachedEstimates.put(oKey, new CachedEstimate(
                    "BLUEPRINT", blueprintName == null ? "" : blueprintName, rotationName == null ? "north" : rotationName,
                    ownerDim, bpAnchor, sel != null ? sel.pos1 : null, sel != null ? sel.pos2 : null, sel != null ? sel.dest : null,
                    ops, 0, tickCounter
            ));
            Map<String, Integer> mats = summarizeMaterials(ops);
            outlines.put(oKey, new Outline(ownerDim, boxAround(plan.ops())));
            return "ESTIMATE ops=" + ops.size() + " walk=" + walkingDistance(ops) + workFields(owner.level(), ops, bondLevel(oKey)) + " start=" + coords(bpAnchor)
                    + OUTLINE_FIELD + " " + missingMaterials(owner.level(), owner, oKey, bpAnchor, ops, new HashMap<>(), false)
                    + (plan.leftOut() > 0 ? " left_out=" + plan.leftOut() : "") + (camps > 0 ? " camps=" + camps : "") + " mats=" + formatMats(mats);
        }
        if (sel == null || sel.pos1 == null || sel.pos2 == null) {
            return "ERR no_selection";
        }
        if (sel.dimId == null || !sel.dimId.equals(ownerDim)) {
            return "ERR wrong_dimension";
        }
        int floorY = Math.min(sel.pos1.getY(), sel.pos2.getY()), topY = Math.max(sel.pos1.getY(), sel.pos2.getY());
        if (m.equals("flatten")) topY = H6BramPolicy.flattenTop(floorY, topY);
        String srcOwnedBy = findOtherOwnerInBox(owner.level(), sel.pos1.atY(floorY), sel.pos2.atY(topY), oKey);
        if (srcOwnedBy != null) return "ERR owned_by " + srcOwnedBy;
        int dx = Math.abs(sel.pos2.getX() - sel.pos1.getX()) + 1;
        int dy = topY - floorY + 1;
        int dz = Math.abs(sel.pos2.getZ() - sel.pos1.getZ()) + 1;
        if (H6BramPolicy.isRegionTooLarge(m.equals("move"), dx, dy, dz)) {
            return "ERR too_large";
        }
        int camps = managerRef == null ? 0 : managerRef.clearCamps(owner.level(), sel.pos1.atY(floorY), sel.pos2.atY(topY), oKey);
        if (m.equals("move") && hasAnyBlockEntityInBox(owner.level(), sel.pos1, sel.pos2)) {
            return "ERR block_entity";
        }
        int skippedOres = 0;
        int liquids = 0;
        List<BlockOp> ops;
        if (m.equals("move")) {
            ops = planMoveOps(owner.level(), sel, sel.dest != null ? sel.dest : owner.blockPosition().offset(2, 0, 2));
            String dstOwnedBy = findOtherOwnerInOps(owner.level(), ops, oKey);
            if (dstOwnedBy != null) return "ERR owned_by " + dstOwnedBy;
        } else {
            FlattenPlan fp = planFlattenOps(owner.level(), sel);
            ops = fp.ops();
            skippedOres = fp.skippedOres();
            liquids = fp.liquids();
        }
        if (ops.isEmpty()) return "ERR nothing_to_do";
        if (H6BramPolicy.isTooManyOps(m.equals("move"), ops.size())) return "ERR too_many_ops";
        String refused = refusedAt(owner, ops);
        if (refused != null) return refused;
        BlockPos estAnchor = m.equals("move")
                ? (sel.dest != null ? sel.dest : owner.blockPosition().offset(2, 0, 2))
                : sel.pos1;
        cachedEstimates.put(oKey, new CachedEstimate(
                m.toUpperCase(Locale.ROOT), blueprintName == null ? "" : blueprintName, rotationName == null ? "north" : rotationName,
                ownerDim, estAnchor, sel.pos1, sel.pos2, sel.dest, ops, skippedOres, tickCounter
        ));
        outlines.put(oKey, new Outline(ownerDim, boxAround(ops)));
        boolean needsFill = ops.stream().anyMatch(op -> op.consumeMaterial);
        long sods = ops.stream().filter(BuilderJobManager::laysSod).count();
        long built = m.equals("flatten") ? ops.stream().filter(op -> op.targetState.isAir()
                && NpcCampManager.isPlayerBuiltBlock(owner.level().getBlockState(op.pos).getBlock())).count() : 0;
        return "ESTIMATE ops=" + ops.size() + " walk=" + walkingDistance(ops) + workFields(owner.level(), ops, bondLevel(oKey)) + " start=" + coords(estAnchor)
                + " size=" + dx + "x" + dy + "x" + dz + (liquids > 0 ? " liquids=" + liquids : "")
                + (built > 0 ? " built=" + built : "") + (sods > 0 ? " sods=" + sods : "") + (camps > 0 ? " camps=" + camps : "") + OUTLINE_FIELD
                + (needsFill ? " " + missingMaterials(owner.level(), owner, oKey, estAnchor, ops, new HashMap<>(), true) : "") + " mats=none"
                + (skippedOres > 0 ? " skipped_ores=" + skippedOres : "");
    }

    /** The first block of the work that the owner may not change himself, as an error, or null. */
    private static String refusedAt(ServerPlayer owner, List<BlockOp> ops) {
        for (BlockOp op : ops) {
            if (!stands(owner.level(), op) && !EditGuard.mayEdit(owner.level(), op.pos, owner.getScoreboardName())) {
                return "ERR no_permit " + op.pos.getX() + " " + op.pos.getY() + " " + op.pos.getZ();
            }
        }
        return null;
    }

    // ------------------------------------------------------------------ preview: missing materials and outline

    private static final String OUTLINE_FIELD = " outline=" + BuildPreviewPolicy.OUTLINE_TICKS / 20;

    /** Glowing edges of the work last asked about; only its owner sees them. */
    private static final class Outline {
        final String dimId;
        final List<double[]> points;
        int ticks = BuildPreviewPolicy.OUTLINE_TICKS;

        Outline(String dimId, List<double[]> points) {
            this.dimId = dimId;
            this.points = points;
        }
    }

    public String showOutline(MinecraftServer server, String ownerName) {
        ServerPlayer owner = findPlayer(server, ownerName);
        Outline outline = owner == null ? null : outlines.get(owner.getScoreboardName().toLowerCase(Locale.ROOT));
        if (outline == null || !outline.dimId.equals(owner.level().dimension().identifier().toString())) return "ERR no_outline";
        outline.ticks = BuildPreviewPolicy.OUTLINE_TICKS;
        return "OUTLINE";
    }

    private void tickOutlines(MinecraftServer server) {
        if (tickCounter % BuildPreviewPolicy.OUTLINE_EVERY_TICKS != 0) return;
        for (Map.Entry<String, Outline> entry : outlines.entrySet()) {
            Outline outline = entry.getValue();
            if (outline.ticks <= 0) continue;
            outline.ticks -= BuildPreviewPolicy.OUTLINE_EVERY_TICKS;
            ServerPlayer owner = findPlayer(server, entry.getKey());
            if (owner == null || !outline.dimId.equals(owner.level().dimension().identifier().toString())) continue;
            for (double[] p : outline.points) {
                owner.level().sendParticles(owner, ParticleTypes.END_ROD, true, true, p[0], p[1], p[2], 1, 0, 0, 0, 0);
            }
        }
    }

    /** Box around the work. A moved building shows at its target only. */
    private static List<double[]> boxAround(List<BlockOp> ops) {
        boolean moves = ops.stream().anyMatch(op -> op.expectedPrevState != null && !op.targetState.isAir());
        int[] min = {Integer.MAX_VALUE, Integer.MAX_VALUE, Integer.MAX_VALUE}, max = {Integer.MIN_VALUE, Integer.MIN_VALUE, Integer.MIN_VALUE};
        for (BlockOp op : ops) {
            if (moves && op.targetState.isAir()) continue;
            int[] at = {op.pos.getX(), op.pos.getY(), op.pos.getZ()};
            for (int k = 0; k < 3; k++) {
                min[k] = Math.min(min[k], at[k]);
                max[k] = Math.max(max[k], at[k]);
            }
        }
        return BuildPreviewPolicy.box(min[0], min[1], min[2], max[0], max[1], max[2]);
    }

    /** Camps and stalls of NPCs are temporary: they go before the ground is measured, and nobody pays for them. */
    private int clearCamps(ServerLevel level, List<BlockOp> ops, String ownerLower) {
        if (managerRef == null || ops.isEmpty()) return 0;
        BlockPos min = ops.get(0).pos, max = min;
        for (BlockOp op : ops) {
            min = BlockPos.min(min, op.pos);
            max = BlockPos.max(max, op.pos);
        }
        return managerRef.clearCamps(level, min, max, ownerLower);
    }

    /** The owner points out a camp or stall near him that shall go. */
    public String clearCampsNear(MinecraftServer server, String ownerName) {
        ServerPlayer owner = findPlayer(server, ownerName);
        if (owner == null || managerRef == null) return "ERR player_offline";
        BlockPos at = owner.blockPosition();
        return "CAMPS " + managerRef.clearCamps(owner.level(), at.offset(-16, -8, -16), at.offset(16, 8, 16), ownerName);
    }

    /** True when Bram has a block to set or break this close, so that no NPC puts up a camp there. */
    boolean worksNear(ServerLevel level, BlockPos at, int blocks) {
        String dimId = level.dimension().identifier().toString();
        return activeJobs.values().stream().anyMatch(job -> job.dimId.equals(dimId)
                && job.queue.stream().anyMatch(op -> op.pos.closerThan(at, blocks)));
    }

    /** What the owner still has to bring for the blocks Bram has not built yet. */
    public String missingForJob(MinecraftServer server, String botName) {
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        ServerLevel level = job == null ? null : resolveLevel(server, job.dimId);
        if (level == null) return "IDLE";
        Map<String, Integer> need = new HashMap<>();
        if (job.bridge != null) {
            int[] rest = bridgeNeeds(level, job.bridge, job.bridgeNext);
            need.put(job.bridgeMaterial, rest[0]);
            need.put("torch", rest[1]);
        }
        return "MISSING" + (job.free ? " free=true " : " ") + missingMaterials(level, findPlayer(server, job.ownerName), job.ownerName.toLowerCase(Locale.ROOT),
                job.anchor, job.queue, need, job.mode.equals("FLATTEN"));
    }

    /** Compares what these ops will really take with what {@link #consumeMaterialFromOwnerOrChest} would find. */
    private String missingMaterials(ServerLevel level, ServerPlayer owner, String ownerLower, BlockPos anchor,
                                    Iterable<BlockOp> ops, Map<String, Integer> need, boolean levelling) {
        int dug = 0;
        for (BlockOp op : ops) {
            BlockState there = level.isLoaded(op.pos) ? level.getBlockState(op.pos) : Blocks.AIR.defaultBlockState();
            if (op.targetState.isAir()) {
                if (there.is(Blocks.DIRT) || there.is(Blocks.GRASS_BLOCK) || there.is(Blocks.STONE) || there.is(Blocks.COBBLESTONE)) dug++;
                continue;
            }
            if (!op.consumeMaterial || op.requiredItem == null || op.requiredItem == Items.AIR || isSameEarth(there, op)) continue;
            if (there.is(op.targetState.getBlock())
                    && (pieces(there) >= pieces(op.targetState) || level.getBlockEntity(op.pos) != null)) continue; // stands or is only turned
            need.merge(BuiltInRegistries.ITEM.getKey(op.requiredItem).getPath(), 1, Integer::sum);
        }
        if (need.isEmpty()) return "missing=none";
        Map<String, Integer> have = supplies(level, owner, ownerLower, anchor);
        // Levelling digs first, stores it, and fills holes with dirt or cobblestone
        if (levelling) have.merge("dirt", dug + have.getOrDefault("cobblestone", 0), Integer::sum);
        return BuildPreviewPolicy.missingField(need, have) + searched(level, ownerLower, anchor);
    }

    /** Where he looked for materials, so that the owner learns when his chest was not among them. */
    private String searched(ServerLevel level, String ownerLower, BlockPos anchor) {
        return " chests=" + stores(level, ownerLower, anchor).size() + " near=" + coords(anchor);
    }

    /** The owner names the chest in sight for the materials, instead of those named before or besides them. */
    public String setSupplyChest(MinecraftServer server, String ownerName, boolean besides) {
        ServerPlayer owner = findPlayer(server, ownerName);
        if (owner == null) return "ERR player_offline";
        BlockPos seen = WorkerContractManager.blockInSight(owner);
        return nameSupplyChest(owner, seen == null ? null : MiraStorageManager.chestBehind(owner.level(), seen), besides); // or the sign on it
    }

    String nameSupplyChest(ServerPlayer owner, BlockPos pos, boolean besides) {
        ServerLevel level = owner.level();
        if (WorkerContractManager.openChest(level, pos) == null) return "ERR no_chest_in_sight";
        String key = owner.getScoreboardName().toLowerCase(Locale.ROOT);
        if (!EditGuard.mayUse(level, pos, owner.getScoreboardName())) return "ERR no_permit";
        String other = findOtherOwnerAt(level, pos, key);
        if (other == null && managerRef != null) other = managerRef.getWorkerManager().otherOwnerOf(level, pos, key);
        if (other != null) return "ERR claimed_by:" + other;
        String dimId = level.dimension().identifier().toString();
        List<SupplyChest> named = supplyChests.computeIfAbsent(key, k -> new java.util.concurrent.CopyOnWriteArrayList<>());
        if (!besides) {
            named.clear();
            if (PlayTogether.on()) supplyChests.values().forEach(List::clear); // one set of chests for all
        }
        List<BlockPos> halves = WorkerContractManager.chestHalves(level, pos);
        named.removeIf(s -> s.dimId().equals(dimId) && (halves.contains(s.pos()) || WorkerContractManager.isGone(level, s.pos())));
        if (named.size() >= MAX_SUPPLY_CHESTS) return "ERR too_many_chests";
        named.add(new SupplyChest(dimId, pos.immutable()));
        jobsStateDirty = true;
        if (managerRef != null) managerRef.getWorkerManager().glow.show(owner, List.of(pos));
        return "SUPPLY pos=" + coords(pos) + " count=" + named.size();
    }

    public List<BlockPos> supplyChestsOf(String ownerLower, String dimId) {
        List<SupplyChest> named = new ArrayList<>(supplyChests.getOrDefault(ownerLower, List.of()));
        if (PlayTogether.on()) supplyChests.values().forEach(named::addAll);
        return named.stream().filter(s -> s.dimId().equals(dimId)).map(SupplyChest::pos).distinct().toList();
    }

    /** The same chests in another order, or with one of them exchanged. */
    void setSupplyOrder(String ownerLower, String dimId, List<BlockPos> order) {
        for (Map.Entry<String, List<SupplyChest>> e : supplyChests.entrySet()) {
            if (!PlayTogether.keepsApart(e.getKey(), ownerLower)) e.getValue().removeIf(s -> s.dimId().equals(dimId));
        }
        List<SupplyChest> own = supplyChests.computeIfAbsent(ownerLower, k -> new java.util.concurrent.CopyOnWriteArrayList<>());
        order.forEach(p -> own.add(new SupplyChest(dimId, p)));
        jobsStateDirty = true;
    }

    boolean forgetSupply(String ownerLower, String dimId, List<BlockPos> halves) {
        boolean gone = false;
        for (Map.Entry<String, List<SupplyChest>> e : supplyChests.entrySet()) {
            if (PlayTogether.keepsApart(e.getKey(), ownerLower)) continue;
            gone |= e.getValue().removeIf(s -> s.dimId().equals(dimId) && halves.contains(s.pos()));
        }
        jobsStateDirty |= gone;
        return gone;
    }

    private static boolean isInReach(BlockPos chest, BlockPos anchor) {
        return chest.distSqr(anchor) <= (double) H0WorkerPolicy.CHEST_REACH_BLOCKS * H0WorkerPolicy.CHEST_REACH_BLOCKS;
    }

    /** The named chests that are there and near enough to this work. */
    private List<BlockPos> namedSupplies(ServerLevel level, BlockPos anchor, String ownerLower) {
        return supplyChestsOf(ownerLower, level.dimension().identifier().toString()).stream()
                .filter(p -> isInReach(p, anchor) && WorkerContractManager.openChest(level, p) != null && EditGuard.mayUse(level, p, ownerLower)).toList();
    }

    /** Every container the builder takes from: the named chest, then all within 12 blocks of the start. */
    private List<Container> stores(ServerLevel level, String ownerLower, BlockPos anchor) {
        Map<BlockPos, Container> stores = new java.util.LinkedHashMap<>();
        for (BlockPos named : namedSupplies(level, anchor, ownerLower)) {
            for (BlockPos half : WorkerContractManager.chestHalves(level, named)) {
                if (level.getBlockEntity(half) instanceof Container cont) stores.put(half.immutable(), cont);
            }
        }
        for (BlockPos p : BlockPos.betweenClosed(anchor.offset(-12, -12, -12), anchor.offset(12, 12, 12))) {
            if (!(level.getBlockEntity(p) instanceof Container cont)) continue;
            if (BUILD_OWNERSHIP_ENABLED && findOtherOwnerAt(level, p, ownerLower) != null) continue;
            if (cont instanceof RandomizableContainerBlockEntity r && r.getLootTable() != null) continue; // looking would roll the loot
            if (!EditGuard.mayUse(level, p, ownerLower)) continue;
            stores.put(p.immutable(), cont);
        }
        return new ArrayList<>(stores.values());
    }

    /** Item counts in the owner's inventory and in every container the builder takes from. */
    private Map<String, Integer> supplies(ServerLevel level, ServerPlayer owner, String ownerLower, BlockPos anchor) {
        List<Container> stores = stores(level, ownerLower, anchor);
        if (owner != null) stores.add(owner.getInventory());
        Map<String, Integer> have = new HashMap<>();
        for (Container store : stores) {
            for (int i = 0; i < store.getContainerSize(); i++) {
                ItemStack st = store.getItem(i);
                if (!st.isEmpty()) have.merge(BuiltInRegistries.ITEM.getKey(st.getItem()).getPath(), st.getCount(), Integer::sum);
            }
        }
        return have;
    }

    private record BridgeOffer(
            String error, BridgePlan plan, BridgePlan.Material material, BlockPos start, int blocks, int torches
    ) {}

    private static Block blockById(String id) {
        Identifier key = Identifier.tryParse("minecraft:" + id);
        return key == null ? Blocks.AIR : BuiltInRegistries.BLOCK.getValue(key);
    }

    /** Bridge between the two marked bank blocks. It starts at the bank nearer to the owner when he asked for the price. */
    private BridgeOffer planBridge(ServerPlayer owner, Selection sel, String materialName) {
        ServerLevel level = owner.level();
        if (sel == null || sel.pos1 == null || sel.pos2 == null) return bridgeError("no_selection");
        if (!level.dimension().identifier().toString().equals(sel.dimId)) return bridgeError("wrong_dimension");
        for (BlockPos bank : List.of(sel.pos1, sel.pos2)) {
            if (!EditGuard.mayEdit(level, bank, owner.getScoreboardName())) return bridgeError("no_permit " + bank.getX() + " " + bank.getY() + " " + bank.getZ());
        }
        boolean quoted = sel.bridgeStart != null && tickCounter - sel.bridgeStartTick <= H6BramPolicy.QUOTE_TICKS
                && (sel.bridgeStart.equals(sel.pos1) || sel.bridgeStart.equals(sel.pos2));
        boolean fromFirst = quoted ? sel.bridgeStart.equals(sel.pos1)
                : owner.blockPosition().distSqr(sel.pos1) <= owner.blockPosition().distSqr(sel.pos2);
        BlockPos a = fromFirst ? sel.pos1 : sel.pos2, b = fromFirst ? sel.pos2 : sel.pos1;
        BridgePlan plan = new BridgePlan(a.getX(), a.getY(), a.getZ(), b.getX(), b.getY(), b.getZ());
        if (!plan.problem().isEmpty()) return bridgeError(plan.problem());
        List<BridgePlan.Material> choice = BridgePlan.materials(materialName == null ? "" : materialName.toLowerCase(Locale.ROOT));
        if (choice.isEmpty()) return bridgeError("unknown_material");
        int[] needs = bridgeNeeds(level, plan, 0);
        return new BridgeOffer("", plan, mostPlentiful(owner, a, choice), a, needs[0], needs[1]);
    }

    /** Blocks and torches for the columns from this one on. */
    private static int[] bridgeNeeds(ServerLevel level, BridgePlan plan, int fromColumn) {
        int blocks = 0, torches = 0;
        for (int i = fromColumn; i < plan.columns(); i++) {
            for (BridgePlan.Cell c : plan.column(i)) {
                if (c.kind() == BridgePlan.Kind.CLEAR) continue;
                BlockPos p = new BlockPos(c.x(), c.y(), c.z());
                if (level.isLoaded(p) && !isPlant(level.getBlockState(p))) continue; // the ground carries it here
                if (c.kind() == BridgePlan.Kind.TORCH) torches++;
                else blocks++;
            }
        }
        return new int[]{blocks, torches};
    }

    private static BridgeOffer bridgeError(String code) {
        return new BridgeOffer(code, null, null, null, 0, 0);
    }

    /** "Any wood": the kind the owner has most of, in the inventory or in chests at the start. */
    private BridgePlan.Material mostPlentiful(ServerPlayer owner, BlockPos start, List<BridgePlan.Material> choice) {
        if (choice.size() == 1) return choice.get(0);
        List<Container> stores = new ArrayList<>();
        stores.add(owner.getInventory());
        for (BlockPos p : findStoreChests(owner.level(), start, owner.getScoreboardName().toLowerCase(Locale.ROOT))) {
            Container chest = WorkerContractManager.openChest(owner.level(), p);
            if (chest != null) stores.add(chest);
        }
        BridgePlan.Material best = choice.get(0);
        int most = 0;
        for (BridgePlan.Material m : choice) {
            Item item = blockById(m.block()).asItem();
            int have = 0;
            for (Container c : stores) have += c.countItem(item);
            if (have > most) {
                most = have;
                best = m;
            }
        }
        return best;
    }

    /** How close Bram and this owner are: his tools and his pace, see BondPolicy. */
    int bondLevel(String owner) {
        if (managerRef == null) return 0;
        WorkerContractManager.WorkerContract c = contractOf(owner); // friends of his employer are served like him
        return managerRef.getWorkerManager().bondLevel("bram", c == null ? owner : c.ownerLower);
    }

    private WorkerContractManager.WorkerContract contractOf(String owner) {
        return managerRef == null ? null : managerRef.getWorkerManager().contractFor("bram", owner);
    }

    /** Starts a job that is paid for. The pay chest has counted its Emeralds already, those from the owner's pack count here. */
    public String startPaidJob(
            MinecraftServer server, String botName, String ownerName, String mode, String tier, String blueprintName, String rotationName,
            int fee, boolean fromPack
    ) {
        String res = startJob(server, botName, ownerName, mode, tier, blueprintName, rotationName);
        if (res.startsWith("ERR")) return res;
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        job.fee = fee;
        jobsStateDirty = true;
        if (fromPack) managerRef.getWorkerManager().countPaid(contractOf(job.ownerName), fee);
        return res;
    }

    /** The owner gives a job up. The director pays back the share that was not built, and that share counts no more. */
    public int cancelPaidJob(MinecraftServer server, String botName) {
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        int unbuilt = cancelJob(server, botName);
        if (job != null) countRefund(job, unbuilt);
        return unbuilt;
    }

    /** Takes back what a share of the fee, in 1/10000, had counted. */
    private void countRefund(ActiveJob job, int share) {
        if (managerRef != null) managerRef.getWorkerManager().countPaid(contractOf(job.ownerName), -(int) ((long) job.fee * share / 10_000L));
    }

    public String startJob(MinecraftServer server, String botName, String ownerName, String mode, String tier, String blueprintName, String rotationName) {
        if (managerRef != null && managerRef.spawnControl.policy.suppressed()) return "ERR NPC_SUPPRESSED_OR_STALE";
        ServerPlayer bot = findPlayer(server, botName);
        ServerPlayer owner = findPlayer(server, ownerName);
        if (bot == null || owner == null) return "ERR offline";
        if (bot.level() != owner.level()) return "ERR dimension_mismatch";

        String bKey = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        // Never cancel an active job automatically! Reject with ERR busy so escrow/progress can't be wiped.
        ActiveJob waiting = activeJobs.get(bKey);
        if (waiting != null && !H6BramPolicy.canParkJob(
                bramContractV2Enabled, waiting.paused, waiting.dirty,
                waiting.ownerName.equalsIgnoreCase(owner.getScoreboardName()),
                findPlayer(server, waiting.ownerName) != null)) {
            return "ERR busy";
        }
        if (waiting != null && activeJobs.containsKey(bKey + PARKED_SEP + waiting.ownerName.toLowerCase(Locale.ROOT))) {
            return "ERR busy"; // his owner already has a parked job, which would be lost
        }

        String oKey = owner.getScoreboardName().toLowerCase(Locale.ROOT);
        if (activeJobs.containsKey(bKey + PARKED_SEP + oKey)) return "ERR busy"; // the old job of this owner comes first
        Selection sel = selections.get(oKey);
        String m = mode.toUpperCase(Locale.ROOT);
        ServerLevel level = owner.level();
        String dimId = level.dimension().identifier().toString();

        CachedEstimate cached = cachedEstimates.remove(oKey);
        boolean cacheHit = cached != null
                && (tickCounter - cached.createdTick()) <= 600L
                && cached.mode().equals(m)
                && cached.dimId().equals(dimId)
                && java.util.Objects.equals(cached.bp(), blueprintName == null ? "" : blueprintName)
                && java.util.Objects.equals(cached.rot(), rotationName == null ? "north" : rotationName)
                && java.util.Objects.equals(cached.pos1(), sel != null ? sel.pos1 : null)
                && java.util.Objects.equals(cached.pos2(), sel != null ? sel.pos2 : null)
                && java.util.Objects.equals(cached.dest(), sel != null ? sel.dest : null);

        List<BlockOp> planned;
        BlockPos anchor;
        BlockPos sourceCenter;
        String label;
        int skippedOres = 0;
        BridgeOffer offer = null;
        if (m.equals("BRIDGE")) {
            offer = planBridge(owner, sel, blueprintName);
            if (!offer.error().isEmpty()) return "ERR " + offer.error();
            anchor = offer.start();
            sourceCenter = anchor;
            planned = List.of();
            label = "Bridge:" + offer.material().block();
        } else if (m.equals("BLUEPRINT")) {
            if (sel != null && sel.pos1 != null && sel.dimId != null && !sel.dimId.equals(dimId)) {
                return "ERR wrong_dimension";
            }
            anchor = cacheHit ? cached.anchor() : ((sel != null && sel.pos1 != null) ? sel.pos1 : owner.blockPosition().offset(3, 0, 3));
            sourceCenter = anchor;
            Rotation rot = parseRotation(rotationName);
            if (cacheHit) {
                planned = new ArrayList<>(cached.ops());
            } else {
                BlueprintPlan plan = loadOrGenerateBlueprintOps(level, anchor, blueprintName, rot);
                if (plan.ops().isEmpty()) return "ERR unknown_blueprint";
                planned = withoutFinished(level, plan.ops());
                if (planned.isEmpty()) return "ERR nothing_to_do";
            }
            if (planned.stream().anyMatch(op -> level.isOutsideBuildHeight(op.pos))) return "ERR out_of_world";
            label = "Blueprint:" + blueprintName + (rot == Rotation.NONE ? "" : "@" + rotationName);
        } else if (m.equals("MOVE")) {
            if (sel == null || sel.pos1 == null || sel.pos2 == null) return "ERR no_selection";
            if (sel.dimId == null || !sel.dimId.equals(dimId)) return "ERR wrong_dimension";
            anchor = cacheHit ? cached.anchor() : ((sel.dest != null) ? sel.dest : owner.blockPosition().offset(2, 0, 2));
            sourceCenter = new BlockPos(
                    (sel.pos1.getX() + sel.pos2.getX()) / 2,
                    Math.min(sel.pos1.getY(), sel.pos2.getY()),
                    (sel.pos1.getZ() + sel.pos2.getZ()) / 2
            );
            if (hasAnyBlockEntityInBox(level, sel.pos1, sel.pos2)) {
                return "ERR block_entity";
            }
            planned = cacheHit ? new ArrayList<>(cached.ops()) : planMoveOps(level, sel, anchor);
            if (planned.isEmpty()) return "ERR nothing_to_do";
            label = "MoveStructure";
        } else {
            if (sel == null || sel.pos1 == null || sel.pos2 == null) return "ERR no_selection";
            if (sel.dimId == null || !sel.dimId.equals(dimId)) return "ERR wrong_dimension";
            anchor = sel.pos1;
            sourceCenter = sel.pos1;
            if (cacheHit) {
                planned = new ArrayList<>(cached.ops());
                skippedOres = cached.skippedOres();
            } else {
                FlattenPlan fp = planFlattenOps(level, sel);
                planned = fp.ops();
                skippedOres = fp.skippedOres();
            }
            if (planned.isEmpty()) return "ERR nothing_to_do";
            label = "FlattenArea";
        }

        if (H6BramPolicy.isTooManyOps(m.equals("MOVE"), planned.size())) {
            return "ERR too_many_ops";
        }
        // Optional Bell ownership check (no-op when MC1_BUILD_OWNERSHIP=false)
        if (BUILD_OWNERSHIP_ENABLED) {
            if (!m.equals("BLUEPRINT") && sel != null && sel.pos1 != null && sel.pos2 != null) {
                String srcOwned = findOtherOwnerInBox(level, sel.pos1, sel.pos2, oKey);
                if (srcOwned != null) return "ERR owned_by " + srcOwned;
            }
            String opsOwned = findOtherOwnerInOps(level, planned, oKey);
            if (opsOwned != null) return "ERR owned_by " + opsOwned;
        }
        // Physical safety guard (always active, independent of MC1_BUILD_OWNERSHIP):
        // never plan to overwrite protected blocks (bedrock, portals, spawners, vaults, beacons, shulkers) or any BlockEntity!
        for (BlockOp op : planned) {
            if (!op.targetState.isAir() && !stands(level, op) && isProtectedTarget(level, op.pos)) {
                return "ERR blocked_target " + op.pos.getX() + " " + op.pos.getY() + " " + op.pos.getZ();
            }
        }
        String refused = refusedAt(owner, planned);
        if (refused != null) return refused;

        ActiveJob job = new ActiveJob(
                bot.getScoreboardName(), owner.getScoreboardName(), m, label,
                tier, ticksForTier(tier), anchor, dimId, sourceCenter
        );
        job.queue.addAll(planned);
        job.totalOps = planned.size();
        job.sods = (int) planned.stream().filter(BuilderJobManager::laysSod).count();
        if (offer != null) {
            job.bridge = offer.plan();
            job.bridgeMaterial = offer.material().block();
            job.totalOps = offer.blocks() + offer.torches();
            acquireMoveForcedChunks(level, job);
        }
        job.lastBotPos = bot.position();
        if ("MOVE".equals(m)) {
            acquireMoveForcedChunks(level, job);
        }
        if (waiting != null) {
            activeJobs.put(bKey + PARKED_SEP + waiting.ownerName.toLowerCase(Locale.ROOT), waiting);
        }
        activeJobs.put(bKey, job);
        if (outlines.get(oKey) instanceof Outline shown) shown.ticks = 0;
        if (sel != null) sel.built = true;
        lastBramOwner.put(bKey, owner.getScoreboardName());
        bramIdleTicks.remove(bKey);
        if ("MOVE".equals(m)) {
            jobsStateDirty = true;
        } else {
            savePersistedJobs(server);
        }

        // Make Guild Builder immortal!
        if (!bot.getAbilities().invulnerable) {
            bot.getAbilities().invulnerable = true;
            bot.onUpdateAbilities();
        }
        bot.setHealth(bot.getMaxHealth());

        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_START {} owner={} mode={} label={} tier={} ops={} skippedOres={}",
                bot.getScoreboardName(), owner.getScoreboardName(), m, label, tier, job.totalOps, skippedOres);
        if (skippedOres > 0) {
            owner.sendSystemMessage(
                    Component.literal("✦ " + job.botName + " left " + skippedOres + " ore vein(s) untouched for you.")
                            .withStyle(ChatFormatting.AQUA),
                    false
            );
        }
        return "STARTED " + label + " ops=" + job.totalOps + " speed=" + job.ticksPerOp + "t"
                + (skippedOres > 0 ? " skipped_ores=" + skippedOres : "");
    }

    public String resumeJob(String botName) {
        if (managerRef != null && managerRef.spawnControl.policy.suppressed()) return "ERR NPC_SUPPRESSED_OR_STALE";
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        if (job == null) return "ERR no_job";
        job.paused = false;
        job.pauseReason = "";
        return "RESUMED " + job.label + " remaining=" + job.queue.size();
    }

    public void cancelForSpawnToggle(MinecraftServer server) {
        if (!loadedPersistedJobs) {
            loadedPersistedJobs = true;
            loadPersistedJobs(server);
            if (BUILD_OWNERSHIP_ENABLED) loadBellClaims(server);
        }
        for (ActiveJob job : activeJobs.values()) {
            ServerPlayer bot = findPlayer(server, job.botName);
            if (bot instanceof carpet.patches.EntityPlayerMPFake) bot.addTag(NpcSpawnControl.OWNED);
        }
        for (String name : new ArrayList<>(activeJobs.keySet())) {
            ActiveJob job = activeJobs.get(name);
            cancelJob(server, name);
            countRefund(job, 10_000); // the director pays the whole fee back
        }
    }

    public String pauseJob(String botName) {
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        if (job == null) return "ERR no_job";
        if (!job.paused) {
            job.paused = true;
            job.pauseReason = "asked";
        } else if ("server_restarted".equals(job.pauseReason)) {
            job.restoredPauseReason = "asked";
        }
        job.dirty = true;
        return "PAUSED " + job.label + " remaining=" + job.queue.size();
    }

    /** @return the share of the job that was not built, in 1/10000; 0 when there was no job. */
    public int cancelJob(MinecraftServer server, String botName) {
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        if (job != null && server != null) {
            ServerPlayer bot = findPlayer(server, job.botName);
            if (bot instanceof carpet.patches.EntityPlayerMPFake && bot.getAbilities().invulnerable) {
                bot.getAbilities().invulnerable = false;
                bot.onUpdateAbilities();
            }
            ServerLevel lvl = resolveLevel(server, job.dimId);
            if (lvl == null && !job.escrow.isEmpty()) throw new IllegalStateException("builder refund dimension unavailable");
            if (lvl != null) {
                refundEscrowToChest(server, lvl, job);
                cleanupScaffolding(lvl, job, null);
                releaseMoveForcedChunks(lvl, job);
            }
            activeJobs.remove(botName.toLowerCase(Locale.ROOT));
            jobsStateDirty = true;
            if ("MOVE".equals(job.mode)) {
                jobsStateDirty = true;
            } else {
                savePersistedJobs(server);
            }
        }
        if (job == null) return 0;
        // The grass comes last and is free: when only that is left, all the paid work is done
        int paid = job.sods > 0 ? job.totalOps - job.sods : 0;
        return paid > 0 ? H6BramPolicy.unbuiltShare(paid - (int) job.queue.stream().filter(op -> !laysSod(op)).count(), paid)
                : H6BramPolicy.unbuiltShare(job.doneOps, job.totalOps);
    }

    public void onAfterWorldSave(MinecraftServer server) {
        onAfterWorldSave(server, false, false);
    }

    static boolean shouldGuardMode(String mode) {
        return "MOVE".equals(mode);
    }

    private static void markSaveGuardBlock(ActiveJob job, ServerLevel level, BlockPos pos) {
        if (job != null && shouldGuardMode(job.mode)) {
            SaveGuard.markBlock(level, pos);
        }
    }

    public void onAfterWorldSave(MinecraftServer server, boolean flush, boolean force) {
        if (server == null) return;
        SaveGuard.SaveOutcome outcome = SaveGuard.flushSavedLevels(server, flush, force);
        boolean ok = persistAfterSave(server, outcome, flush, force);
        if (ok && !outcome.hasSkippedGuardedLevel()) {
            SaveGuard.releaseLevels(server, outcome.savedLevels());
        }
    }

    /** Persists builder state against a shared SaveGuard flush outcome (unified with WorkerContractManager). */
    public boolean persistAfterSave(MinecraftServer server, SaveGuard.SaveOutcome outcome, boolean flush, boolean force) {
        if (server == null) return true;
        long afterSaveStart = System.nanoTime();
        boolean hasSkippedActiveOrGuarded = outcome != null && outcome.hasSkippedGuardedLevel();
        boolean hasActiveMove = false;
        for (ActiveJob j : activeJobs.values()) {
            if (shouldGuardMode(j.mode)) {
                hasActiveMove = true;
            }
            if (!hasSkippedActiveOrGuarded) {
                ServerLevel lvl = resolveLevel(server, j.dimId);
                if (lvl != null && outcome != null && !outcome.savedLevels().contains(lvl.dimension())) {
                    hasSkippedActiveOrGuarded = true;
                }
            }
        }
        boolean dirty = jobsStateDirty;
        if (!dirty) {
            for (ActiveJob j : activeJobs.values()) {
                if (j.dirty) {
                    dirty = true;
                    break;
                }
            }
        }
        boolean ledgerOk = true;
        long ledgerMs = 0L;
        if (dirty && !hasSkippedActiveOrGuarded) {
            long ledgerStart = System.nanoTime();
            ledgerOk = savePersistedJobs(server);
            ledgerMs = (System.nanoTime() - ledgerStart) / 1_000_000L;
            if (ledgerOk) {
                jobsStateDirty = false;
                for (ActiveJob j : activeJobs.values()) {
                    j.dirty = false;
                }
            }
        }
        if (dirty && !hasSkippedActiveOrGuarded && ((outcome != null && outcome.flushedGuarded()) || hasActiveMove)) {
            long totalAfterSaveMs = (System.nanoTime() - afterSaveStart) / 1_000_000L;
            HumanAiManager.LOGGER.info(
                    "[MC1-HUMAN-AI] BUILDER_AUTOSAVE_TIMING flush={} force={} ledgerMs={} totalAfterSaveMs={}",
                    flush, force, ledgerMs, totalAfterSaveMs
            );
        }
        if (BUILD_OWNERSHIP_ENABLED && bellClaimsDirty) {
            saveBellClaims(server);
        }
        return ledgerOk && !hasSkippedActiveOrGuarded;
    }

    public void onServerStopping(MinecraftServer server) {
        if (server == null) return;
        for (ActiveJob job : activeJobs.values()) {
            ServerLevel lvl = resolveLevel(server, job.dimId);
            if (lvl != null) {
                cleanupScaffolding(lvl, job, null);
            }
        }
        savePersistedJobs(server);
        for (ActiveJob job : activeJobs.values()) {
            if (!job.forcedChunks.isEmpty()) {
                ServerLevel lvl = resolveLevel(server, job.dimId);
                if (lvl != null) {
                    releaseMoveForcedChunks(lvl, job);
                }
            }
        }
        if (BUILD_OWNERSHIP_ENABLED && bellClaimsDirty) {
            saveBellClaims(server);
        }
    }

    public String getStatus(String botName) {
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        if (job == null) return "IDLE";
        int pct = (job.totalOps > 0) ? (int) Math.round((job.doneOps * 100.0) / job.totalOps) : 100;
        return "WORKING " + job.label + " " + job.doneOps + "/" + job.totalOps + " (" + pct + "%)"
                + (job.paused ? " PAUSED:" + job.pauseReason : "");
    }

    public String auditJob(String botName) {
        ActiveJob job = activeJobs.get(botName.toLowerCase(Locale.ROOT));
        if (job == null) {
            return "IDLE mode=NONE remaining=0 escrow=0 placed=0";
        }
        int escrowTotal = 0;
        for (int cnt : job.escrow.values()) {
            escrowTotal += cnt;
        }
        return "AUDIT bot=" + job.botName
                + " mode=" + job.mode
                + " remaining=" + job.queue.size()
                + " escrow=" + escrowTotal
                + " placed=" + job.placedMovePositions.size()
                + " done=" + job.doneOps
                + " paused=" + (job.paused ? job.pauseReason.replace(' ', '_') : "false")
                + " owner=" + job.ownerName;
    }

    // =========================================================================
    // 20 TPS Main Tick: Wireframe Preview + Active Builder Execution
    // =========================================================================
    public void tick(MinecraftServer server) {
        if (!loadedPersistedJobs) {
            loadedPersistedJobs = true;
            loadPersistedJobs(server);
            if (BUILD_OWNERSHIP_ENABLED) {
                loadBellClaims(server);
            }
        }
        tickCounter++;
        tickWireframes(server);
        tickOutlines(server);
        catalog.tick(server);
        if (bramContractV2Enabled) {
            for (String candidate : new String[]{"bram", "rurik"}) {
                ServerPlayer onlineB = findPlayer(server, candidate);
                ActiveJob job = activeJobs.get(candidate);
                if (onlineB == null || onlineB.isRemoved() || (job != null && !job.paused)) {
                    bramIdleTicks.remove(candidate);
                    continue;
                }
                // Whoever he works or last worked for; other contract holders keep him only while they stand near him.
                String ownerName = (job != null) ? job.ownerName : lastBramOwner.get(candidate);
                boolean holderNear = false;
                if (managerRef != null && managerRef.getWorkerManager() != null) {
                    for (WorkerContractManager.WorkerContract c : managerRef.getWorkerManager().allContracts()) {
                        if ("bram".equals(c.workerType) && candidate.equalsIgnoreCase(c.workerId)) {
                            if (ownerName == null || ownerName.isBlank()) {
                                ownerName = c.ownerName;
                            }
                            ServerPlayer holder = findPlayer(server, c.ownerName);
                            holderNear |= holder != null && holder.level() == onlineB.level()
                                    && holder.distanceTo(onlineB) <= H6BramPolicy.SITE_RETURN_DISTANCE;
                        }
                    }
                }
                boolean ownerOnline = holderNear
                        || (ownerName != null && !ownerName.isBlank() && findPlayer(server, ownerName) != null);
                if (ownerOnline || ownerName == null || ownerName.isBlank()) {
                    bramIdleTicks.remove(candidate);
                    continue;
                }
                long idle = bramIdleTicks.merge(candidate, 1L, Long::sum);
                if (H6BramPolicy.shouldLogoutIdleBram(true, false, false, idle)) {
                    bramIdleTicks.remove(candidate);
                    WorkerContractManager.unregisterWorkerIdentity(onlineB.getScoreboardName());
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] WORKER_IDLE_LOGOUT {} {} bram", candidate, ownerName);
                    server.getCommands().performPrefixedCommand(
                            server.createCommandSourceStack().withSuppressedOutput(),
                            "player " + onlineB.getScoreboardName() + " kill"
                    );
                }
            }
        }
        if (activeJobs.isEmpty()) return;

        for (String bKey : new ArrayList<>(activeJobs.keySet())) {
            ActiveJob job = activeJobs.get(bKey);
            if (job == null) continue;
            int parkedAt = bKey.indexOf(PARKED_SEP);
            if (parkedAt >= 0) {
                String builderKey = bKey.substring(0, parkedAt);
                if (findPlayer(server, job.ownerName) == null) continue;
                ActiveJob front = activeJobs.get(builderKey);
                String frontParked = front == null ? "" : builderKey + PARKED_SEP + front.ownerName.toLowerCase(Locale.ROOT);
                // A resting job of an owner who left steps aside again for the one whose owner is here
                if (front == null || (!activeJobs.containsKey(frontParked) && H6BramPolicy.canParkJob(
                        bramContractV2Enabled, front.paused, front.dirty, false, findPlayer(server, front.ownerName) != null))) {
                    activeJobs.remove(bKey);
                    activeJobs.put(builderKey, job);
                    if (front != null) activeJobs.put(frontParked, front);
                    jobsStateDirty = true;
                }
                continue;
            }
            if ("server_restarted".equals(job.pauseReason)) { // he remembers his work and goes on with it unasked
                job.pauseReason = job.restoredPauseReason;
                job.paused = !job.pauseReason.isEmpty();
                job.builderWasAway = true;
            }
            ServerPlayer bot = findPlayer(server, job.botName);
            if (bot == null || bot.isRemoved()) {
                job.builderWasAway = true; // the job is paid for: it waits until he is called back or cancelled
                job.stalledOn = null;
                continue;
            }
            if (job.builderWasAway && !job.paused) {
                job.builderWasAway = false;
                returnToSite(server, bot, job);
                continue;
            }
            tickSingleBuilder(server, bot, job);
            if (job.dirty) {
                jobsStateDirty = true;
            }
        }
    }

    /** A builder who comes back online may stand far from the site or in another dimension. */
    private static void returnToSite(MinecraftServer server, ServerPlayer bot, ActiveJob job) {
        ServerLevel level = resolveLevel(server, job.dimId);
        if (level == null) return;
        BlockPos goal = job.bridge != null ? bridgeStand(job)
                : job.queue.isEmpty() ? job.anchor : job.queue.peekFirst().pos;
        Vec3 site = Vec3.atBottomCenterOf(goal);
        if (!H6BramPolicy.isFarFromSite(bot.level() == level, bot.position().distanceTo(site))) return;
        Vec3 safe = HumanPathfinder.findSafeStandNear(level, site, site, 8.0);
        if (safe == null) {
            safe = new Vec3(site.x, site.y + 1.05, site.z);
        }
        server.getCommands().performPrefixedCommand(
                server.createCommandSourceStack().withSuppressedOutput(),
                String.format(Locale.ROOT, "execute in %s run tp %s %.2f %.2f %.2f",
                        job.dimId, bot.getScoreboardName(), safe.x, safe.y, safe.z)
        );
    }

    private void tickWireframes(MinecraftServer server) {
        if (tickCounter % 8 != 0 || selections.isEmpty()) return;
        for (Map.Entry<String, Selection> entry : selections.entrySet()) {
            Selection sel = entry.getValue();
            if (sel.wireframeTicks <= 0 || sel.pos1 == null) continue;
            sel.wireframeTicks -= 8;
            ServerPlayer owner = findPlayer(server, entry.getKey());
            if (owner == null || owner.isRemoved()) continue;
            ServerLevel level = owner.level();
            if (sel.dimId != null && !sel.dimId.equals(level.dimension().identifier().toString())) continue;
            if (sel.pos2 == null) {
                level.sendParticles(ParticleTypes.WAX_ON, sel.pos1.getX() + 0.5, sel.pos1.getY() + 1.0, sel.pos1.getZ() + 0.5, 4, 0.2, 0.2, 0.2, 0.01);
                continue;
            }
            int minX = Math.min(sel.pos1.getX(), sel.pos2.getX());
            int minY = Math.min(sel.pos1.getY(), sel.pos2.getY());
            int minZ = Math.min(sel.pos1.getZ(), sel.pos2.getZ());
            int maxX = Math.max(sel.pos1.getX(), sel.pos2.getX()) + 1;
            int maxY = Math.max(sel.pos1.getY(), sel.pos2.getY()) + 1;
            int maxZ = Math.max(sel.pos1.getZ(), sel.pos2.getZ()) + 1;
            int step = Math.max(1, (Math.max(maxX - minX, maxZ - minZ)) / 10);
            for (int x = minX; x <= maxX; x += step) {
                level.sendParticles(ParticleTypes.END_ROD, x, minY + 0.1, minZ, 1, 0, 0, 0, 0);
                level.sendParticles(ParticleTypes.END_ROD, x, minY + 0.1, maxZ, 1, 0, 0, 0, 0);
                level.sendParticles(ParticleTypes.WAX_ON, x, maxY, minZ, 1, 0, 0, 0, 0);
                level.sendParticles(ParticleTypes.WAX_ON, x, maxY, maxZ, 1, 0, 0, 0, 0);
            }
            for (int z = minZ; z <= maxZ; z += step) {
                level.sendParticles(ParticleTypes.END_ROD, minX, minY + 0.1, z, 1, 0, 0, 0, 0);
                level.sendParticles(ParticleTypes.END_ROD, maxX, minY + 0.1, z, 1, 0, 0, 0, 0);
                level.sendParticles(ParticleTypes.WAX_ON, minX, maxY, z, 1, 0, 0, 0, 0);
                level.sendParticles(ParticleTypes.WAX_ON, maxX, maxY, z, 1, 0, 0, 0, 0);
            }
        }
    }

    private void tickSingleBuilder(MinecraftServer server, ServerPlayer bot, ActiveJob job) {
        // 1. Absolute Immortality (Guild Builder can NEVER die!)
        if (!bot.getAbilities().invulnerable) {
            bot.getAbilities().invulnerable = true;
            bot.onUpdateAbilities();
        }
        if (bot.getHealth() < bot.getMaxHealth()) {
            bot.setHealth(bot.getMaxHealth());
        }
        bot.clearFire();
        bot.fallDistance = 0.0f;

        if (!(bot instanceof ServerPlayerInterface spi)) return;
        EntityPlayerActionPack pack = spi.getActionPack();
        ServerLevel level = bot.level();

        // HP.4: the water guard only takes a paused Bram ashore; while he works it leaves him alone
        if (managerRef != null && managerRef.isWaterGuardActive(job.botName)) {
            return;
        }

        // Dimension safety guard: if Bram entered another dimension via portal, pause immediately!
        if (!level.dimension().identifier().toString().equals(job.dimId)) {
            job.paused = true;
            job.pauseReason = "wrong_dimension";
            logWorkerInterrupted(job, "wrong_dimension");
            pack.stopAll();
            return;
        }

        // 2. Self-Defense against attacking Monsters (kites Creepers away from the build site!)
        Monster threat = findNearbyMonster(bot, 6.0);
        if (threat == null) job.threatTicks = 0;
        else if (H6BramPolicy.fightsNow(job.threatTicks++)) {
            job.stalledOn = null;
            logWorkerInterrupted(job, "mob_attack");
            fightMobThreat(bot, pack, threat);
            swimToward(bot, pack, job, threat.getY());
            return;
        }

        if (job.paused) {
            job.stalledOn = null;
            cleanupScaffolding(level, job, null);
            pack.stopAll();
            return;
        }
        if (!job.tempScaffolding.isEmpty() && tickCounter % 10L == 0L) cleanupScaffolding(level, job, bot.position());
        if (job.blocker != null && server.getPlayerList().getPlayer(job.blocker) instanceof ServerPlayer seen) watch(job, seen);

        if (job.fallWatch > 0 && job.bridgeNext > 0 && (job.queue.isEmpty() || !job.queue.peekFirst().targetState.isAir())) {
            watchHeadroom(level, job);
            return;
        }
        if (job.bridge != null && job.queue.isEmpty() && job.bridgeNext < job.bridge.columns()) {
            int[] mid = job.bridge.middle(job.bridgeNext);
            BlockPos ahead = new BlockPos(mid[0], mid[1], mid[2]);
            if (level.isLoaded(ahead) && bot.blockPosition().distSqr(ahead) < 32.0 * 32.0) {
                queueBridgeColumn(level, job);
            } else {
                moveBuilderToward(bot, pack, job, bridgeStand(job));
            }
            return;
        }
        if (job.queue.isEmpty()) {
            if (job.bridge != null) {
                releaseMoveForcedChunks(level, job);
            }
            if ("MOVE".equals(job.mode)) {
                // Run a single neighbor-update pass now that all support & attached blocks are placed!
                for (BlockPos p : job.placedMovePositions) {
                    level.updateNeighborsAt(p, level.getBlockState(p).getBlock());
                }
                if (!job.escrow.isEmpty()) {
                    refundEscrowToChest(server, level, job);
                }
                releaseMoveForcedChunks(level, job);
            }
            cleanupScaffolding(level, job, null);
            for (BlockPos p : job.laid) {
                if (level.isLoaded(p) && level.getBlockState(p).is(Blocks.GRASS_BLOCK) && EditGuard.mayEdit(level, p, job.ownerName)) level.setBlock(p, Blocks.DIRT.defaultBlockState(), 3);
            }
            pack.stopAll();
            if (bot.getAbilities().invulnerable) {
                bot.getAbilities().invulnerable = false;
                bot.onUpdateAbilities();
            }
            activeJobs.remove(job.botName.toLowerCase(Locale.ROOT));
            if ("MOVE".equals(job.mode)) {
                jobsStateDirty = true;
            } else {
                savePersistedJobs(server);
            }
            ServerPlayer owner = findPlayer(server, job.ownerName);
            if (owner != null) {
                owner.sendSystemMessage(
                        Component.literal("✦ " + job.botName + " finished " + job.label + ".")
                                .withStyle(ChatFormatting.GOLD, ChatFormatting.BOLD),
                        false
                );
                if (job.leftOut > 0) {
                    owner.sendSystemMessage(
                            Component.literal("✦ " + job.leftOut + " piece(s) had nothing to hold them and were left out.")
                                    .withStyle(ChatFormatting.YELLOW),
                            false
                    );
                }
                if ("BLUEPRINT".equals(job.mode) || "MOVE".equals(job.mode)) {
                    owner.sendSystemMessage(
                            Component.literal("Hang a Bell inside to ward off new outlaw spawns.")
                                    .withStyle(ChatFormatting.YELLOW),
                            false
                    );
                }
                level.playSound(null, owner.blockPosition(), SoundEvents.UI_TOAST_CHALLENGE_COMPLETE, SoundSource.PLAYERS, 0.8f, 1.1f);
            }
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_DONE {} owner={} mode={} ops={}",
                    job.botName, job.ownerName, job.mode, job.doneOps);
            return;
        }

        if (job.opCooldown > 0) {
            job.opCooldown--;
        }

        BlockOp next = job.queue.peekFirst();
        if (next == null) return;
        if (next != job.stalledOn) {
            job.stalledOn = next;
            job.stalledSince = tickCounter;
        } else if ((tickCounter - job.stalledSince) % STALL_LOG_TICKS == STALL_LOG_TICKS - 1) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_STALLED {} sec={} done={}/{} next={} there={} at=({},{},{}) bot=({}) stuck={}/{} noSupport={} noRoom={} busy={}",
                    job.botName, (tickCounter - job.stalledSince) / 20, job.doneOps, job.totalOps, next.targetState, level.getBlockState(next.pos),
                    next.pos.getX(), next.pos.getY(), next.pos.getZ(), String.format(Locale.ROOT, "%.1f,%.1f,%.1f", bot.getX(), bot.getY(), bot.getZ()),
                    job.stuckTicks, job.stuckNoProgressTicks, job.waitingForSupport, job.waitingForRoom, job.navSession.way.busy());
        }

        // Skip no-op blocks instantly (already matching state!), and never build a bridge over somebody's block
        BlockState there = level.getBlockState(next.pos);
        if (stands(level, next)
                || ("BLUEPRINT".equals(job.mode) && there.is(next.targetState.getBlock()) && pieces(there) > pieces(next.targetState))
                || (job.bridge != null && !next.targetState.isAir() && !level.getBlockState(next.pos).canBeReplaced())
                || (laysSod(next) && !there.is(Blocks.GRASS_BLOCK))) {
            job.queue.pollFirst();
            job.doneOps++;
            return;
        }

        // Signs, vines and the like come after what they hang on
        if ("BLUEPRINT".equals(job.mode) && !next.targetState.canSurvive(level, next.pos)) {
            job.queue.pollFirst();
            if (++job.waitingForSupport <= job.queue.size()) {
                job.queue.addLast(next);
            } else {
                job.doneOps++;
                job.leftOut++;
            }
            return;
        }

        Vec3 targetCenter = Vec3.atCenterOf(next.pos);
        double hDist = Math.hypot(targetCenter.x - bot.getX(), targetCenter.z - bot.getZ());
        double vDiff = targetCenter.y - (bot.getY() + 1.0);

        // 3. Scaffolding Climbing for high out-of-reach blocks (only inside op horizontal reach to avoid walk-off loops!)
        if (H6BramPolicy.shouldClimbScaffolding(hDist, vDiff) && !job.navSession.way.busy()
                && isOpenUpTo(level, bot.blockPosition(), next.pos.getY() - 3)) {
            if (climbWithScaffolding(bot, level, job, next.pos)) {
                vDiff = targetCenter.y - (bot.getY() + 1.0);
                pack.setForward(0.0f);
                pack.setStrafing(0.0f);
                pack.setSprinting(false);
                if (Math.abs(vDiff) > 4.2) {
                    return;
                }
            }
        }

        // 4. Move within reach using 3D A* Pathfinding + Anti-Stuck Recovery!
        long stalled = tickCounter - job.stalledSince;
        boolean reach = HpSwimPolicy.isBuildOpInReach(hDist, vDiff);
        if (!reach && job.bridge == null && H6BramPolicy.looksForPerch(stalled, hDist) && takePerch(bot, level, job, next.pos)) return;
        // Nothing to stand on anywhere: the block goes in all the same. A paid job never ends in standing still
        if (!reach && H6BramPolicy.reachesOver(stalled)) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_REACHED_OVER {} at ({},{},{})", job.botName, next.pos.getX(), next.pos.getY(), next.pos.getZ());
            reach = true;
        }
        // Closed in by rock on all sides, no cell to dig it from: he breaks his own way in instead of looking for one through the house above
        reach |= next.pos.equals(job.digStandFor) && job.digStand == null && H6BramPolicy.breaksIn(stalled, hDist, vDiff);
        if (!reach) {
            moveBuilderToward(bot, pack, job, job.bridge != null ? bridgeStand(job) : next.pos);
            return;
        }

        // In reach -> stop walking, look at block, execute op when cooldown == 0!
        pack.setForward(0.0f);
        pack.setStrafing(0.0f);
        pack.setSprinting(false);
        lookAt(bot, pack, targetCenter);
        swimToward(bot, pack, job, next.pos.getY());

        if (job.opCooldown > 0) {
            return;
        }

        // 5. Check Bell ownership & physical target safety BEFORE consuming any material blocks!
        if (BUILD_OWNERSHIP_ENABLED) {
            String ownedBy = findOtherOwnerAt(level, next.pos, job.ownerName.toLowerCase(Locale.ROOT));
            if (ownedBy != null) {
                job.paused = true;
                job.pauseReason = "owned_by_" + ownedBy;
                ServerPlayer owner = findPlayer(server, job.ownerName);
                if (owner != null) {
                    owner.sendSystemMessage(
                            Component.literal("✦ " + job.botName + " paused at ("
                                    + next.pos.getX() + "," + next.pos.getY() + "," + next.pos.getZ()
                                    + "): " + ownedBy + "'s Bell protects it.")
                                    .withStyle(ChatFormatting.RED),
                            false
                    );
                }
                return;
            }
        }
        if (!EditGuard.mayEdit(level, next.pos, job.ownerName)) {
            pauseAt(server, job, "no_permit", next.pos, "get leave to build there");
            logWorkerInterrupted(job, "no_permit");
            return;
        }
        if (!next.targetState.isAir() && isProtectedTarget(level, next.pos)) {
            job.paused = true;
            job.pauseReason = "blocked_target@" + next.pos.getX() + "," + next.pos.getY() + "," + next.pos.getZ();
            ServerPlayer owner = findPlayer(server, job.ownerName);
            if (owner != null) {
                owner.sendSystemMessage(
                        Component.literal("✦ " + job.botName + " paused at ("
                                + next.pos.getX() + "," + next.pos.getY() + "," + next.pos.getZ() + "): clear that block first.")
                                .withStyle(ChatFormatting.RED),
                        false
                );
            }
            return;
        }

        if (!next.targetState.isAir() && isPlayerInTheWay(level, bot, job, next)) {
            if (H6BramPolicy.putsOff(job.bridge == null && !"MOVE".equals(job.mode), job.waitingForRoom, job.queue.size())) {
                job.waitingForRoom++;
                job.waitingForSupport = 0; // what hangs on this block comes later too
                job.queue.addLast(job.queue.pollFirst());
            } else {
                job.waitingForRoom = 0;
                job.opCooldown = 10;
            }
            return;
        }

        // Dug items go into a chest. Without room for them nothing is broken, so nothing is lost.
        BlockState dug = level.getBlockState(next.pos);
        boolean digs = next.targetState.isAir() && !isProtectedBlock(dug)
                && (job.bridge != null || (job.mode.equals("FLATTEN") && !isOreOrDebris(dug)));
        if (digs && job.bridge != null && !isBridgeClearable(dug)) {
            pauseAt(server, job, "blocked_target", next.pos, "clear that block first");
            return;
        }
        // Breaking takes as long as it takes a player with the best tool for this block
        int digTicks = 0;
        int bond = bondLevel(job.ownerName);
        boolean sod = laysSod(next);
        if (next.targetState.isAir() || sod) {
            double hardness = dug.getDestroySpeed(level, next.pos);
            Dig dig = bestDig(dug, hardness, Math.max(H6BramPolicy.toolLevel(job.tier), bond), bot.getMainHandItem().getItem());
            digTicks = dig.ticks();
            if (!next.pos.equals(job.digPos)) {
                job.digPos = next.pos;
                if (job.tempScaffolding.contains(next.pos.above())) cleanupScaffolding(level, job, null); // it would fall apart
                if (!bot.getMainHandItem().is(dig.tool().getItem())) bot.setItemSlot(EquipmentSlot.MAINHAND, dig.tool());
                if (digTicks > 1) {
                    // Shortened as a whole: of two ticks to break and five to wait, each alone would lose too much to rounding
                    int swing = digTicks - 1, whole = job.pace.ticks(swing + H6BramPolicy.BREAK_PAUSE_TICKS, bond);
                    job.opCooldown = Math.max(1, whole * swing / (swing + H6BramPolicy.BREAK_PAUSE_TICKS));
                    job.breakPause = whole - job.opCooldown;
                    bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                    return;
                }
            }
        }
        if (digs && !storeItems(level, job, Block.getDrops(dug, level, next.pos, null, null, ItemStack.EMPTY)) && !job.free) {
            pauseAt(server, job, job.storeChests.isEmpty() ? "no_chest" : "chest_full", job.anchor,
                    job.storeChests.isEmpty() ? "place a chest within 12 blocks of here for what gets dug up" : "the chests here are full");
            return;
        }

        // 6. Strict Survival Material Consumption (Owner Inventory OR Nearby Supply Chest within 12m!)
        BlockState placing = next.targetState;
        // The same block turned or joined another way (a fence, a stair) is already paid for
        boolean onlyTurned = "BLUEPRINT".equals(job.mode)
                && ((dug.is(next.targetState.getBlock()) && pieces(dug) == pieces(next.targetState)) || isSameEarth(dug, next));
        if (next.consumeMaterial && !onlyTurned && next.requiredItem != null && next.requiredItem != Items.AIR) {
            ServerPlayer owner = findPlayer(server, job.ownerName);
            boolean paid = false;
            if (job.mode.equals("FLATTEN") && job.reclaimedFill > 0) {
                job.reclaimedFill--;
                paid = true;
            }
            if (!paid) {
                paid = consumeMaterialFromOwnerOrChest(level, owner, job.ownerName.toLowerCase(Locale.ROOT), job, next.requiredItem);
            }
            if (!paid && job.mode.equals("FLATTEN") && next.requiredItem == Items.DIRT
                    && consumeMaterialFromOwnerOrChest(level, owner, job.ownerName.toLowerCase(Locale.ROOT), job, Items.COBBLESTONE)) {
                placing = Blocks.COBBLESTONE.defaultBlockState();
                paid = true;
            }
            paid |= job.free; // what is there was used first
            if (!paid && job.bridge != null && next.requiredItem == Items.TORCH) {
                job.queue.pollFirst(); // lights are optional
                job.doneOps++;
                return;
            }
            if (!paid) {
                String missing = next.requiredItem.getDefaultInstance().getHoverName().getString();
                pauseAt(server, job, missing, job.anchor, "put more " + missing + " in a chest within 12 blocks of here");
                logWorkerInterrupted(job, "missing_materials");
                return;
            }
        }

        // Execute block break or place cleanly!
        BlockState prev = level.getBlockState(next.pos);
        if ("MOVE".equals(job.mode)) {
            if (next.targetState.isAir()) {
                // Dismantle phase: ONLY remove & credit escrow if the block still matches the exact snapshot (and never ores/debris)!
                if (!isProtectedBlock(prev) && !isOreOrDebris(prev) && next.expectedPrevState != null && prev.equals(next.expectedPrevState)) {
                    level.setBlock(next.pos, Blocks.AIR.defaultBlockState(), MOVE_SAFE_FLAGS);
                    markSaveGuardBlock(job, level, next.pos);
                    // Only credit escrow for primary half of doors/beds so 2-block items cannot duplicate on cancel!
                    if (!isSecondaryMultiBlockPart(prev)) {
                        job.escrow.merge(prev, 1, Integer::sum);
                    }
                    job.dirty = true;
                }
            } else {
                // Rebuild phase: secondary half of a door/bed rides on its already-placed primary half without consuming a 2nd escrow unit!
                if (isSecondaryMultiBlockPart(next.targetState)) {
                    BlockPos primaryPos = getPrimaryMultiBlockPos(next.pos, next.targetState);
                    if (primaryPos != null && job.placedMovePositions.contains(primaryPos)) {
                        if (bot.blockPosition().equals(next.pos) || bot.blockPosition().above().equals(next.pos)) {
                            bot.setPos(bot.getX(), next.pos.getY() + 1.05, bot.getZ());
                        }
                        level.setBlock(next.pos, next.targetState, MOVE_SAFE_FLAGS);
                        markSaveGuardBlock(job, level, next.pos);
                        job.placedMovePositions.add(next.pos.immutable());
                        job.dirty = true;
                    }
                } else {
                    BlockState matchedKey = consumeEscrowState(job.escrow, next.targetState);
                    if (matchedKey != null) {
                        if (bot.blockPosition().equals(next.pos) || bot.blockPosition().above().equals(next.pos)) {
                            bot.setPos(bot.getX(), next.pos.getY() + 1.05, bot.getZ());
                        }
                        level.setBlock(next.pos, next.targetState, MOVE_SAFE_FLAGS);
                        markSaveGuardBlock(job, level, next.pos);
                        job.placedMovePositions.add(next.pos.immutable());
                        job.dirty = true;
                        level.sendParticles(ParticleTypes.HAPPY_VILLAGER, next.pos.getX() + 0.5, next.pos.getY() + 0.8, next.pos.getZ() + 0.5, 2, 0.25, 0.25, 0.25, 0.01);
                    }
                }
            }
        } else if (next.targetState.isAir()) {
            if (!isProtectedBlock(prev) && !(job.mode.equals("FLATTEN") && isOreOrDebris(prev))) {
                level.destroyBlock(next.pos, !digs);
                markSaveGuardBlock(job, level, next.pos);
                if (digs) storeFreshDrops(level, job, next.pos);
                job.dirty = true;
            }
        } else {
            // Never bury the builder inside the block being placed
            if (bot.blockPosition().equals(next.pos) || bot.blockPosition().above().equals(next.pos)) {
                bot.setPos(bot.getX(), next.pos.getY() + 1.05, bot.getZ());
            }
            if (sod) {
                level.levelEvent(2001, next.pos, Block.getId(dug)); // the sod breaks, its earth stays
                job.laid.add(next.pos);
            }
            BlockPos under = next.pos.below();
            if ("BLUEPRINT".equals(job.mode) && level.getBlockState(under).is(Blocks.GRASS_BLOCK) && placing.isCollisionShapeFullBlock(level, next.pos)
                    && EditGuard.mayEdit(level, under, job.ownerName)) {
                level.setBlock(under, Blocks.DIRT.defaultBlockState(), 3); // no grass lives under a building
            }
            // Rails join the ones already standing
            level.setBlock(next.pos, job.bridge == null ? placing : Block.updateFromNeighbourShapes(placing, level, next.pos), 3);
            if (job.tempScaffolding.contains(next.pos.above()) && !carriesScaffold(level, next.pos)) {
                cleanupScaffolding(level, job, null); // his scaffold loses its hold: taken down before it falls apart
            }
            markSaveGuardBlock(job, level, next.pos);
            job.dirty = true;
            level.sendParticles(ParticleTypes.HAPPY_VILLAGER, next.pos.getX() + 0.5, next.pos.getY() + 0.8, next.pos.getZ() + 0.5, 2, 0.25, 0.25, 0.25, 0.01);
        }

        bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
        job.queue.pollFirst();
        job.doneOps++;
        job.opCooldown = digTicks == 0 ? job.pace.ticks(job.ticksPerOp, bond) : digTicks == 1 ? 0 : job.breakPause;
        job.digPos = null;
        job.waitingForSupport = 0;
        job.waitingForRoom = 0;
        job.stuckTicks = 0;
        job.stuckNoProgressTicks = 0;
        job.stuckGoalPos = null;
        job.stuckAnchorPos = null;
        job.bestGoalDistSqr = Double.MAX_VALUE;

        // Live Action Bar progress every 20 ops
        job.progressNoticeTicks++;
        if (job.progressNoticeTicks >= 15) {
            job.progressNoticeTicks = 0;
            ServerPlayer owner = findPlayer(server, job.ownerName);
            if (owner != null) {
                owner.sendSystemMessage(
                        Component.literal("✦ " + job.botName + " [" + job.label + "]: " + job.doneOps + "/" + job.totalOps + " blocks")
                                .withStyle(ChatFormatting.YELLOW),
                        true
                );
            }
        }
    }

    /** Grass in the floor of a levelling is turned into plain dirt: broken like any block, and its own earth put back. */
    private static boolean laysSod(BlockOp op) {
        return !op.consumeMaterial && op.requiredItem == Items.DIRT && op.targetState.is(Blocks.DIRT);
    }

    /** Dirt where grass grows, or the other way round, takes no dirt from the owner. */
    private static boolean isSameEarth(BlockState there, BlockOp op) {
        return op.requiredItem == Items.DIRT && (there.is(Blocks.GRASS_BLOCK) || there.is(Blocks.DIRT));
    }

    /** Never builds into a player: he would suffocate. False once he has made room, or was moved. */
    private boolean isPlayerInTheWay(ServerLevel level, ServerPlayer bot, ActiveJob job, BlockOp op) {
        var shape = op.targetState.getCollisionShape(level, op.pos);
        ServerPlayer player = shape.isEmpty() ? null : playerIn(level, bot, shape.bounds().move(op.pos).deflate(0.01));
        return player != null && !dealWithBlocker(level, bot, job, player, false);
    }

    /** A real player in this space. NPCs are no matter: they walk on by themselves. */
    private static ServerPlayer playerIn(ServerLevel level, ServerPlayer bot, AABB room) {
        for (ServerPlayer player : level.players()) {
            if (player != bot && !(player instanceof carpet.patches.EntityPlayerMPFake) && !player.isSpectator() && player.isAlive()
                    && player.getBoundingBox().intersects(room)) return player;
        }
        return null;
    }

    /**
     * A player keeps him from working or from getting on: he grumbles at him now and then. Somebody who neither walked nor
     * looked around since the first grumble is not at his keyboard, so Bram moves him to safe ground close by.
     * True when that was done.
     */
    private boolean dealWithBlocker(ServerLevel level, ServerPlayer bot, ActiveJob job, ServerPlayer player, boolean onTheWay) {
        watch(job, player);
        if (H6BramPolicy.movesAside(job.grumbles, tickCounter - job.blockerSince) && !player.isPassenger() && !player.isSleeping()) {
            BlockPos aside = placeAside(level, job, player.blockPosition());
            if (aside != null) {
                grumble(job, player, H6BramPolicy.asideLine(job.doneOps), "aside");
                bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
                player.teleportTo(aside.getX() + 0.5, aside.getY(), aside.getZ() + 0.5);
                player.fallDistance = 0.0f;
                level.playSound(null, aside, SoundEvents.PLAYER_ATTACK_KNOCKBACK, SoundSource.PLAYERS, 0.7f, 0.9f);
                job.blocker = null;
                return true;
            }
        }
        if (tickCounter - job.grumbledTick >= H6BramPolicy.GRUMBLE_TICKS) {
            grumble(job, player, H6BramPolicy.grumble(job.grumbles++, onTheWay), onTheWay ? "way" : "place");
        }
        return false;
    }

    /** Called every tick for the player last in his way: one step or one look around, and he is there again. */
    private void watch(ActiveJob job, ServerPlayer player) {
        boolean known = player.getUUID().equals(job.blocker);
        if (known && player.position().distanceToSqr(job.blockerAt) < 1.0
                && player.getYRot() == job.blockerYaw && player.getXRot() == job.blockerPitch) return;
        if (!known) job.grumbles = 0;
        job.blocker = player.getUUID();
        job.blockerAt = player.position();
        job.blockerYaw = player.getYRot();
        job.blockerPitch = player.getXRot();
        job.blockerSince = tickCounter;
    }

    private void grumble(ActiveJob job, ServerPlayer player, String line, String why) {
        job.grumbledTick = tickCounter;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_GRUMBLE {} player={} why={}", job.botName, player.getScoreboardName(), why);
        player.sendSystemMessage(Component.literal("✦ " + job.botName + ": " + line).withStyle(ChatFormatting.YELLOW), false);
    }

    /** The nearest dry, solid ground within ten blocks where nothing is built or dug any more; better under the open sky than in a house. */
    private static BlockPos placeAside(ServerLevel level, ActiveJob job, BlockPos from) {
        Set<BlockPos> busy = new java.util.HashSet<>();
        for (BlockOp op : job.queue) {
            if (op.pos.closerThan(from, 16)) busy.add(op.pos);
        }
        BlockPos best = null;
        double bestScore = Double.MAX_VALUE;
        for (BlockPos p : BlockPos.betweenClosed(from.offset(-10, -4, -10), from.offset(10, 4, 10))) {
            double score = p.distSqr(from) + (level.canSeeSky(p) ? 0 : 1000);
            if (score >= bestScore || p.distSqr(from) < 4 || busy.contains(p) || busy.contains(p.above()) || busy.contains(p.below())
                    || !HumanPathfinder.isDryWalkableStand(level, p)) continue;
            best = p.immutable();
            bestScore = score;
        }
        return best;
    }

    private static void pauseAt(MinecraftServer server, ActiveJob job, String reason, BlockPos at, String hint) {
        job.paused = true;
        job.pauseReason = reason + "@" + at.getX() + "," + at.getY() + "," + at.getZ();
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_PAUSED {} reason={}", job.botName, job.pauseReason);
        ServerPlayer owner = findPlayer(server, job.ownerName);
        if (owner == null) return;
        owner.sendSystemMessage(
                Component.literal("✦ " + job.botName + " paused at (" + at.getX() + "," + at.getY() + "," + at.getZ() + "): "
                        + hint + ". Then say '@bram resume'.")
                        .withStyle(ChatFormatting.YELLOW),
                false
        );
    }

    private static BlockPos bridgeStand(ActiveJob job) {
        int[] at = job.queue.isEmpty()
                ? job.bridge.middle(Math.min(job.bridgeNext, job.bridge.columns() - 1))
                : new int[]{job.queue.peekFirst().pos.getX(), 0, job.queue.peekFirst().pos.getZ()};
        int[] s = job.bridge.stand(at[0], at[2]);
        return new BlockPos(s[0], s[1], s[2]);
    }

    /** Next column of a bridge: solid ground stays and carries the walkway, only what is missing is built. */
    private static void queueBridgeColumn(ServerLevel level, ActiveJob job) {
        BridgePlan.Material m = BridgePlan.materials(job.bridgeMaterial.replace("_planks", "")).get(0);
        Item item = blockById(m.block()).asItem();
        for (BridgePlan.Cell c : job.bridge.column(job.bridgeNext++)) {
            BlockPos p = new BlockPos(c.x(), c.y(), c.z());
            BlockState now = level.getBlockState(p);
            if (c.kind() == BridgePlan.Kind.CLEAR) {
                if (now.getBlock() instanceof FallingBlock || level.getBlockState(p.above()).getBlock() instanceof FallingBlock) {
                    job.fallWatch = FALL_WATCH_TICKS;
                }
                if (now.isAir() || now.getBlock() instanceof LiquidBlock) continue;
                job.queue.add(new BlockOp(p, Blocks.AIR.defaultBlockState(), false, Items.AIR));
                job.totalOps++;
                continue;
            }
            if (!isPlant(now)) continue;
            if (!now.canBeReplaced()) {
                job.queue.add(new BlockOp(p, Blocks.AIR.defaultBlockState(), false, Items.AIR));
                job.totalOps++;
            }
            Block block = switch (c.kind()) {
                case SLAB -> blockById(m.slab());
                case RAIL -> blockById(m.rail());
                case TORCH -> Blocks.TORCH;
                default -> blockById(m.block());
            };
            job.queue.add(new BlockOp(p, block.defaultBlockState(), true, c.kind() == BridgePlan.Kind.TORCH ? Items.TORCH : item));
        }
        job.dirty = true;
    }

    private static final int FALL_WATCH_TICKS = 20;
    private static final long STALL_LOG_TICKS = 20L * 30L;

    /** Sand and gravel slide into the headroom after it was dug: dig again until nothing has fallen for a second. */
    private static void watchHeadroom(ServerLevel level, ActiveJob job) {
        job.fallWatch--;
        List<BlockOp> fallen = new ArrayList<>();
        for (BridgePlan.Cell c : job.bridge.column(job.bridgeNext - 1)) {
            BlockPos p = new BlockPos(c.x(), c.y(), c.z());
            if (c.kind() == BridgePlan.Kind.CLEAR && level.getBlockState(p).getBlock() instanceof FallingBlock) {
                fallen.add(new BlockOp(p, Blocks.AIR.defaultBlockState(), false, Items.AIR));
            }
        }
        if (fallen.isEmpty()) return;
        for (int i = fallen.size() - 1; i >= 0; i--) job.queue.addFirst(fallen.get(i)); // from the top down
        job.totalOps += fallen.size();
        job.fallWatch = FALL_WATCH_TICKS;
        job.dirty = true;
    }

    /** Air, water and small plants: they carry no walkway, and nobody misses them. */
    private static boolean isPlant(BlockState st) {
        Block b = st.getBlock();
        return st.canBeReplaced() || st.is(BlockTags.FLOWERS) || st.is(BlockTags.SAPLINGS)
                || b == Blocks.LILY_PAD || b == Blocks.SUGAR_CANE || b == Blocks.CACTUS || b == Blocks.KELP || b == Blocks.KELP_PLANT
                || b == Blocks.BAMBOO || b == Blocks.BAMBOO_SAPLING || b == Blocks.BROWN_MUSHROOM || b == Blocks.RED_MUSHROOM
                || b == Blocks.SWEET_BERRY_BUSH;
    }

    /** Terrain and plants only: anything a player may have built is left to its owner. */
    private static boolean isBridgeClearable(BlockState st) {
        return isPlant(st) || NpcWaterHelper.isNaturalDiggableBlock(st.getBlock());
    }

    /** True when the block an op wants is already there. A furnace or sign counts in any state, so it is never replaced. */
    private static boolean stands(ServerLevel level, BlockOp op) {
        BlockState now = level.getBlockState(op.pos);
        return now.equals(op.targetState)
                || (now.is(op.targetState.getBlock()) && level.getBlockEntity(op.pos) != null);
    }

    /** What is left of a blueprint of which a part already stands. Ops of one block (two slabs, four candles) follow each other. */
    private static List<BlockOp> withoutFinished(ServerLevel level, List<BlockOp> ops) {
        List<BlockOp> out = new ArrayList<>();
        int to;
        for (int from = 0; from < ops.size(); from = to) {
            int todo = from;
            for (to = from; to < ops.size() && ops.get(to).pos.equals(ops.get(from).pos); to++) {
                if (stands(level, ops.get(to))) todo = to + 1;
            }
            out.addAll(ops.subList(todo, to));
        }
        return out;
    }

    /** What Bram digs with, by H6BramPolicy.toolLevel. */
    private static final class Tools {
        private static final Item[][] SETS = {
                {Items.IRON_PICKAXE, Items.IRON_SHOVEL, Items.IRON_AXE, Items.IRON_HOE, Items.SHEARS},
                {Items.IRON_PICKAXE, Items.IRON_SHOVEL, Items.IRON_AXE, Items.IRON_HOE, Items.SHEARS},
                {Items.DIAMOND_PICKAXE, Items.DIAMOND_SHOVEL, Items.DIAMOND_AXE, Items.DIAMOND_HOE, Items.SHEARS},
                {Items.DIAMOND_PICKAXE, Items.DIAMOND_SHOVEL, Items.DIAMOND_AXE, Items.DIAMOND_HOE, Items.SHEARS},
                {Items.NETHERITE_PICKAXE, Items.NETHERITE_SHOVEL, Items.NETHERITE_AXE, Items.NETHERITE_HOE, Items.SHEARS},
        };
    }

    private record Dig(ItemStack tool, int ticks) {}

    /** The tool that breaks this block fastest; the one in his hand when no other is faster. */
    private static Dig bestDig(BlockState st, double hardness, int toolLevel, Item held) {
        Dig best = null;
        for (Item item : Tools.SETS[toolLevel]) {
            ItemStack tool = new ItemStack(item);
            int efficiency = item == Items.SHEARS ? 0 : H6BramPolicy.TOOL_EFFICIENCY[toolLevel];
            int ticks = H6BramPolicy.digTicks(hardness, tool.getDestroySpeed(st), efficiency,
                    !st.requiresCorrectToolForDrops() || tool.isCorrectToolForDrops(st));
            if (best != null && (ticks > best.ticks() || (ticks == best.ticks() && item != held))) continue;
            if (efficiency > 0) tool.set(DataComponents.ENCHANTMENT_GLINT_OVERRIDE, true);
            best = new Dig(tool, ticks);
        }
        return best;
    }

    /** " place=N dig=a/b/c/d/e": blocks to set, and the ticks all the digging takes for this owner at each tool level. */
    private static String workFields(ServerLevel level, List<BlockOp> ops, int bond) {
        int place = 0;
        double[] dig = new double[Tools.SETS.length];
        Map<BlockState, double[]> known = new HashMap<>();
        for (BlockOp op : ops) {
            if (!op.targetState.isAir() && !laysSod(op)) {
                place++;
                continue;
            }
            double[] cost = known.computeIfAbsent(level.getBlockState(op.pos), st -> {
                double[] c = new double[dig.length];
                double hardness = st.getDestroySpeed(level, op.pos);
                for (int i = 0; i < c.length; i++) c[i] = BondPolicy.workTicks(H6BramPolicy.digCost(bestDig(st, hardness, i, Items.AIR).ticks()), bond);
                return c;
            });
            for (int i = 0; i < dig.length; i++) dig[i] += cost[i];
        }
        StringBuilder out = new StringBuilder(" place=").append(place).append(" dig=");
        for (int i = 0; i < dig.length; i++) out.append(i == 0 ? "" : "/").append(Math.round(dig[i]));
        return out.toString();
    }

    /** Order in which the builder does not have to run back and forth across the site; ops of one block stay together. */
    private static void sortForWalking(List<BlockOp> ops, int firstY) {
        sortForWalking(ops, firstY, 1);
    }

    private static void sortForWalking(List<BlockOp> ops, int firstY, int perPass) {
        if (ops.isEmpty()) return;
        int minX = Integer.MAX_VALUE, maxX = Integer.MIN_VALUE;
        for (BlockOp op : ops) {
            minX = Math.min(minX, op.pos.getX());
            maxX = Math.max(maxX, op.pos.getX());
        }
        BuildOrderPolicy order = new BuildOrderPolicy(minX, maxX, firstY, perPass);
        ops.sort((a, b) -> order.compare(a.pos.getX(), a.pos.getY(), a.pos.getZ(), b.pos.getX(), b.pos.getY(), b.pos.getZ()));
    }

    private static int walkingDistance(List<BlockOp> ops) {
        BuildOrderPolicy.Walk walk = new BuildOrderPolicy.Walk();
        for (BlockOp op : ops) walk.to(op.pos.getX(), op.pos.getZ());
        return (int) Math.ceil(walk.length());
    }

    /** Chests and barrels near the start of the job, each double chest once. */
    private List<BlockPos> findStoreChests(ServerLevel level, BlockPos anchor, String ownerLower) {
        List<BlockPos> out = new ArrayList<>();
        Set<BlockPos> halves = new java.util.HashSet<>();
        for (BlockPos named : namedSupplies(level, anchor, ownerLower)) {
            halves.addAll(WorkerContractManager.chestHalves(level, named));
            out.add(named);
        }
        for (BlockPos p : BlockPos.betweenClosed(anchor.offset(-12, -12, -12), anchor.offset(12, 12, 12))) {
            BlockState st = level.getBlockState(p);
            if (!st.is(Blocks.CHEST) && !st.is(Blocks.TRAPPED_CHEST) && !st.is(Blocks.BARREL)) continue;
            BlockPos at = p.immutable();
            if (halves.contains(at) || WorkerContractManager.openChest(level, at) == null) continue;
            if (BUILD_OWNERSHIP_ENABLED && findOtherOwnerAt(level, at, ownerLower) != null) continue;
            if (!EditGuard.mayUse(level, at, ownerLower)) continue;
            halves.addAll(WorkerContractManager.chestHalves(level, at));
            out.add(at);
        }
        return out;
    }

    /** Puts all items away, or none when they do not fit. */
    private boolean storeItems(ServerLevel level, ActiveJob job, List<ItemStack> items) {
        if (items.stream().allMatch(ItemStack::isEmpty)) return true;
        for (int attempt = 0; attempt < 2; attempt++) {
            if (attempt == 1) {
                job.storeChests = findStoreChests(level, job.anchor, job.ownerName.toLowerCase(Locale.ROOT));
            }
            List<Container> chests = new ArrayList<>();
            for (BlockPos p : job.storeChests) {
                Container chest = WorkerContractManager.openChest(level, p);
                if (chest != null && EditGuard.mayUse(level, p, job.ownerName)) chests.add(chest);
            }
            int freeSlots = 0;
            for (Container c : chests) {
                for (int i = 0; i < c.getContainerSize(); i++) {
                    if (c.getItem(i).isEmpty()) freeSlots++;
                }
            }
            // An empty slot per stack always suffices; otherwise all of it has to fit onto stacks already there
            boolean fits = freeSlots >= items.size()
                    || (items.size() == 1 && roomOnStacks(chests, items.get(0)) >= items.get(0).getCount());
            if (!fits) continue;
            for (ItemStack item : items) insert(chests, item.copy());
            return true;
        }
        return false;
    }

    private static int roomOnStacks(List<Container> chests, ItemStack item) {
        int room = 0;
        for (Container c : chests) {
            for (int i = 0; i < c.getContainerSize(); i++) {
                ItemStack st = c.getItem(i);
                if (ItemStack.isSameItemSameComponents(st, item)) room += Math.max(0, st.getMaxStackSize() - st.getCount());
            }
        }
        return room;
    }

    private static void insert(List<Container> chests, ItemStack item) {
        for (boolean ontoStacks : new boolean[]{true, false}) {
            for (Container c : chests) {
                for (int i = 0; i < c.getContainerSize() && !item.isEmpty(); i++) {
                    ItemStack st = c.getItem(i);
                    if (ontoStacks && ItemStack.isSameItemSameComponents(st, item)) {
                        int n = Math.min(item.getCount(), st.getMaxStackSize() - st.getCount());
                        if (n <= 0) continue;
                        st.grow(n);
                        item.shrink(n);
                        c.setChanged();
                    } else if (!ontoStacks && st.isEmpty()) {
                        c.setItem(i, item.split(item.getMaxStackSize()));
                        c.setChanged();
                    }
                }
            }
        }
    }

    /** Plants, torches and the like that fell off together with the block that was just dug. */
    private void storeFreshDrops(ServerLevel level, ActiveJob job, BlockPos pos) {
        for (ItemEntity e : level.getEntitiesOfClass(ItemEntity.class, new AABB(pos).inflate(1.5),
                e -> e.isAlive() && e.getAge() == 0 && e.getOwner() == null)) {
            if (storeItems(level, job, List.of(e.getItem()))) e.discard();
        }
    }

    /** Room for scaffolds and his head: under a floor or the roof of a cave they lead nowhere. */
    private static boolean isOpenUpTo(ServerLevel level, BlockPos feet, int topY) {
        for (BlockPos p = feet.above(); p.getY() <= topY; p = p.above()) {
            BlockState st = level.getBlockState(p);
            if (!st.isAir() && !st.is(Blocks.SCAFFOLDING)) return false;
        }
        return true;
    }

    /** One step up on a scaffold of his own. False when none can stand here, or a player is overhead. */
    private boolean climbWithScaffolding(ServerPlayer bot, ServerLevel level, ActiveJob job, BlockPos target) {
        BlockPos scafBase = bot.blockPosition();
        BlockState baseNow = level.getBlockState(scafBase);
        // On stairs, trapdoors, shelves and leaves a scaffold falls at once and lies there as an item
        if (baseNow.isAir() ? !carriesScaffold(level, scafBase.below()) : !carriesScaffold(level, scafBase)) return false;
        // One step up his body needs the cell above him and the one after that
        ServerPlayer overhead = playerIn(level, bot, new AABB(scafBase).move(0, 1, 0).expandTowards(0, 1, 0).deflate(0.05));
        if (overhead != null && !dealWithBlocker(level, bot, job, overhead, true)) return false;
        BlockPos above = scafBase.above();
        if (!level.getBlockState(above).isAir() || !level.getBlockState(above.above()).isAir()) return false;
        if (!EditGuard.mayEdit(level, above, job.ownerName) || (baseNow.isAir() && !EditGuard.mayEdit(level, scafBase, job.ownerName))) return false;
        if (baseNow.isAir()) putScaffold(level, job, scafBase);
        putScaffold(level, job, above);
        stepOnto(bot, level, new Vec3(scafBase.getX() + 0.5, above.getY() + 0.05, scafBase.getZ() + 0.5));
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_SCAFFOLD {} y={}", job.botName, above.getY());
        return true;
    }

    /** What vanilla asks for: another scaffold, or a block whose whole top is firm. */
    private static boolean carriesScaffold(ServerLevel level, BlockPos pos) {
        BlockState st = level.getBlockState(pos);
        return st.is(Blocks.SCAFFOLDING) || st.isFaceSturdy(level, pos, Direction.UP);
    }

    private void putScaffold(ServerLevel level, ActiveJob job, BlockPos pos) {
        level.setBlock(pos, Blocks.SCAFFOLDING.defaultBlockState(), 3);
        markSaveGuardBlock(job, level, pos);
        job.tempScaffolding.add(pos.immutable());
        job.dirty = true;
    }

    private static void stepOnto(ServerPlayer bot, ServerLevel level, Vec3 at) {
        bot.setPos(at.x, at.y, at.z);
        bot.setDeltaMovement(Vec3.ZERO);
        bot.fallDistance = 0.0f;
        level.playSound(null, BlockPos.containing(at), SoundEvents.AMETHYST_BLOCK_CHIME, SoundSource.BLOCKS, 0.35f, 1.4f);
        level.sendParticles(ParticleTypes.CLOUD, at.x, at.y + 0.45, at.z, 4, 0.2, 0.2, 0.2, 0.01);
    }

    /**
     * Where he stands he does not get at the block: he takes the nearest place from which he does, firm ground or a
     * scaffold set up on firm ground. False when there is none.
     */
    private boolean takePerch(ServerPlayer bot, ServerLevel level, ActiveJob job, BlockPos target) {
        BlockPos best = null;
        int bestColumn = 0;
        double bestScore = Double.MAX_VALUE;
        boolean inGround = !HumanPathfinder.isPassableCell(level, target);
        for (int dx = -3; dx <= 3; dx++) {
            for (int dz = -3; dz <= 3; dz++) {
                for (int dy = 2; dy >= -4; dy--) {
                    BlockPos feet = target.offset(dx, dy, dz);
                    if (feet.equals(target) || feet.above().equals(target) || !level.isLoaded(feet)
                            || !HpSwimPolicy.isBuildOpInReach(Math.hypot(dx, dz), -dy - 0.5)
                            || !isFreeForHim(level, feet) || !isFreeForHim(level, feet.above())) continue;
                    int column = columnUnder(level, feet, target);
                    if (column < 0) continue;
                    Vec3 way = Vec3.atBottomCenterOf(feet).subtract(bot.position());
                    double score = (inGround ? H6BramPolicy.digStandScore(way.x, way.y, way.z) : way.length()) + column;
                    if (score < bestScore && playerIn(level, bot, new AABB(feet).expandTowards(0, 1, 0).deflate(0.05)) == null
                            && java.util.stream.IntStream.rangeClosed(1, column).allMatch(n -> EditGuard.mayEdit(level, feet.below(n), job.ownerName))) {
                        best = feet;
                        bestColumn = column;
                        bestScore = score;
                    }
                }
            }
        }
        if (best == null) return false;
        for (int i = bestColumn; i >= 1; i--) {
            if (!level.getBlockState(best.below(i)).is(Blocks.SCAFFOLDING)) putScaffold(level, job, best.below(i));
        }
        stepOnto(bot, level, new Vec3(best.getX() + 0.5, best.getY() + 0.05, best.getZ() + 0.5));
        job.navSession.resetStuck();
        job.navSession.resetPath();
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_PERCH {} at ({},{},{}) scaffolds={}", job.botName, best.getX(), best.getY(), best.getZ(), bestColumn);
        return true;
    }

    private static boolean isFreeForHim(ServerLevel level, BlockPos pos) {
        BlockState st = level.getBlockState(pos);
        return st.is(Blocks.SCAFFOLDING) || (st.getFluidState().isEmpty() && HumanPathfinder.isPassableCell(level, pos));
    }

    /** Scaffolds it takes to stand here: 0 on a floor, -1 when nothing firm is below within reach of a column. */
    private static int columnUnder(ServerLevel level, BlockPos feet, BlockPos target) {
        if (HumanPathfinder.isSolidSafeFloor(level, feet.below()) && !level.getBlockState(feet.below()).is(Blocks.SCAFFOLDING)) return 0;
        for (int n = 1; n <= MAX_PERCH_COLUMN; n++) {
            BlockPos p = feet.below(n);
            if (carriesScaffold(level, p) && !level.getBlockState(p).is(Blocks.SCAFFOLDING)) return n - 1;
            if (p.equals(target) || (!level.getBlockState(p).isAir() && !level.getBlockState(p).is(Blocks.SCAFFOLDING))) return -1;
        }
        return -1;
    }

    private static final int MAX_PERCH_COLUMN = 24;

    private void logWorkerInterrupted(ActiveJob job, String reason) {
        if ((tickCounter - job.lastInterruptLogTick) < 200L) {
            return;
        }
        job.lastInterruptLogTick = tickCounter;
        String cleanReason = (reason == null || reason.isBlank()) ? "paused" : reason.trim().replace(' ', '_');
        HumanAiManager.LOGGER.info(
                "[MC1-HUMAN-AI] WORKER_INTERRUPTED {} owner={} reason={}",
                job.botName, job.ownerName, cleanReason
        );
    }

    /** Takes down every scaffold of the job, or with a position only those he has left. */
    private void cleanupScaffolding(ServerLevel level, ActiveJob job, Vec3 at) {
        if (job.tempScaffolding.isEmpty()) return;
        List<BlockPos> gone = new ArrayList<>(job.tempScaffolding);
        if (at != null) gone.removeIf(p -> !H6BramPolicy.leftScaffold(p.getX() + 0.5 - at.x, p.getZ() + 0.5 - at.z));
        gone.sort(Comparator.comparingInt((BlockPos p) -> p.getY()).reversed());
        for (BlockPos p : gone) {
            if (level.getBlockState(p).is(Blocks.SCAFFOLDING)) {
                level.setBlock(p, Blocks.AIR.defaultBlockState(), MOVE_SAFE_FLAGS);
                markSaveGuardBlock(job, level, p);
                job.dirty = true;
            }
        }
        job.tempScaffolding.removeAll(gone);
    }

    private void moveBuilderToward(ServerPlayer bot, EntityPlayerActionPack pack, ActiveJob job, BlockPos goal) {
        ServerLevel level = bot.level();
        Vec3 cur = bot.position();
        Vec3 goalCenter = Vec3.atCenterOf(goal);
        if (!goal.equals(job.stuckGoalPos) || job.stuckAnchorPos == null) {
            job.stuckGoalPos = goal;
            job.stuckAnchorPos = cur;
            job.stuckTicks = 0;
            job.stuckNoProgressTicks = 0;
            job.bestGoalDistSqr = cur.distanceToSqr(goalCenter);
        } else {
            double hMovedSqr = (cur.x - job.stuckAnchorPos.x) * (cur.x - job.stuckAnchorPos.x)
                    + (cur.z - job.stuckAnchorPos.z) * (cur.z - job.stuckAnchorPos.z);
            if (hMovedSqr >= 0.36) {
                job.stuckAnchorPos = cur;
                job.stuckTicks = 0;
            } else {
                job.stuckTicks++;
            }
            double goalDistSqr = cur.distanceToSqr(goalCenter);
            if (goalDistSqr < job.bestGoalDistSqr - 0.5) {
                job.bestGoalDistSqr = goalDistSqr;
                job.stuckNoProgressTicks = 0;
            } else {
                job.stuckNoProgressTicks++;
            }
        }
        job.lastBotPos = cur;
        if (job.stuckTicks >= 15) {
            ServerPlayer blocker = playerIn(level, bot, bot.getBoundingBox().inflate(0.4, 0.0, 0.4).expandTowards(0, 0.5, 0));
            if (blocker != null) dealWithBlocker(level, bot, job, blocker, true);
        }

        boolean[] walkableBelow = new boolean[H6BramPolicy.BUILD_MAX_HEIGHT + 1];
        for (int d = 0; d < walkableBelow.length; d++) {
            BlockPos below = goal.below(d);
            walkableBelow[d] = level.isLoaded(below) && HumanPathfinder.isWalkableStand(level, below);
            // The first one counts, but not one under the ground: a cave below the site is no place to work from
            if (walkableBelow[d] || (d > 0 && !HumanPathfinder.isPassableCell(level, below)
                    && !NpcNavigator.isClimbableBlock(level.getBlockState(below)))) break;
        }
        int approachY = H6BramPolicy.computeApproachGroundY(goal.getY(), walkableBelow);
        Vec3 approachTarget = new Vec3(goal.getX() + 0.5, approachY, goal.getZ() + 0.5);
        double stopDist = job.bridge != null ? 0.8 : 3.6;
        // Nothing to stand on below the block: it is part of the ground. The navigator would take the first floor above it,
        // and that may be the building over the room he is digging
        if (job.bridge == null && approachY == goal.getY() && level.isLoaded(goal) && !HumanPathfinder.isPassableCell(level, goal)) {
            if (!goal.equals(job.digStandFor) || tickCounter % 20L == 0L) {
                job.digStandFor = goal;
                job.digStand = digStand(level, cur, goal);
            }
            if (job.digStand != null) {
                approachY = job.digStand.getY();
                approachTarget = Vec3.atBottomCenterOf(job.digStand);
                stopDist = 0.8;
            }
        }
        job.navSession.way.climber = () -> climbWithScaffolding(bot, level, job, goal);
        managerRef.getNavigator().stepToward(
                bot,
                job.navSession,
                approachTarget,
                stopDist,
                cur.distanceTo(goalCenter) > 5.0,
                false,
                job.ownerName.toLowerCase(Locale.ROOT),
                managerRef,
                managerRef.getServerTick()
        );
        swimToward(bot, pack, job, nextStepY(job.navSession.navPath, job.navSession.navIndex, approachY));
        if (H6BramPolicy.shouldTriggerBuilderBlink(job.stuckTicks, job.stuckNoProgressTicks, managerRef.isNavBlinkReady(job.botName))
                && !job.navSession.way.undecided(managerRef.getServerTick())) {
            job.stuckTicks = 0;
            job.stuckNoProgressTicks = 0;
            Vec3 safe = pickBlinkSpot(level, goal, cur);
            if (safe == null) {
                return; // no spot in range brings him nearer: the navigator gets him to the site
            }
            bot.setPos(safe.x, safe.y, safe.z);
            managerRef.recordTeleport(job.botName, HpBlinkPolicy.TeleportMove.EMERGENCY_BLINK);
            HumanAiManager.LOGGER.info(String.format(
                    Locale.ROOT,
                    "[MC1-HUMAN-AI] TELEPORT %s move=BUILDER_NAV_BLINK combat=false cd_ticks=%d dist=%.1f tick=%d",
                    bot.getScoreboardName(),
                    HpBlinkPolicy.navCooldownTicks(HpBlinkPolicy.getConfiguredNavCooldownSeconds()),
                    safe.distanceTo(cur),
                    managerRef.getServerTick()
            ));
            bot.setDeltaMovement(Vec3.ZERO);
            bot.fallDistance = 0.0f;
            job.stuckAnchorPos = bot.position();
            job.bestGoalDistSqr = bot.position().distanceToSqr(goalCenter);
            job.navSession.resetStuck();
            job.navSession.resetPath();
        }
    }

    /** The nearest cell on firm ground from which he gets at a block in the ground; null when there is none. */
    private static BlockPos digStand(ServerLevel level, Vec3 from, BlockPos target) {
        BlockPos best = null;
        double bestScore = Double.MAX_VALUE;
        for (BlockPos feet : BlockPos.betweenClosed(target.offset(-4, -4, -4), target.offset(4, 3, 4))) {
            double score = H6BramPolicy.digStandScore(feet.getX() + 0.5 - from.x, feet.getY() - from.y, feet.getZ() + 0.5 - from.z);
            if (score >= bestScore || !HpSwimPolicy.isBuildOpInReach(
                    Math.hypot(feet.getX() - target.getX(), feet.getZ() - target.getZ()) + 0.5, target.getY() - feet.getY() - 0.5)
                    || !level.isLoaded(feet) || !NpcNavigator.isWalkableLoaded(level, feet)) continue;
            best = feet.immutable();
            bestScore = score;
        }
        return best;
    }

    private static double nextStepY(List<BlockPos> path, int index, double goalY) {
        return (index < path.size()) ? path.get(index).getY() : goalY;
    }

    /** Rises or sinks to the height of the next step, so blocks on a lake bed stay within reach. */
    private static void swimToward(ServerPlayer bot, EntityPlayerActionPack pack, ActiveJob job, double stepY) {
        NpcWaterHelper.setSwimUp(bot, pack, job.navSession.waterTracker,
                bot.isInLava() || HpSwimPolicy.shouldSwimUpTo(bot.getY(), stepY));
    }

    /**
     * Dry ground near the block if it can be reached from there. Otherwise a flooded stand right beside the block:
     * a dry spot out of reach would send Bram back into the water again and again. Null: nothing in range is nearer.
     */
    private static Vec3 pickBlinkSpot(ServerLevel level, BlockPos goal, Vec3 cur) {
        Vec3 goalVec = Vec3.atBottomCenterOf(goal);
        double range = HpBlinkPolicy.NAV_BLINK_MAX_RANGE;
        Vec3 dry = HumanPathfinder.findSafeStandNear(level, goalVec, cur, range, 0.0, null, true);
        if (dry != null && HpSwimPolicy.isBuildOpInReach(
                Math.hypot(goalVec.x - dry.x, goalVec.z - dry.z), goal.getY() + 0.5 - (dry.y + 1.0))) {
            return dry;
        }
        if (cur.distanceToSqr(goalVec) <= range * range) {
            Vec3 beside = HumanPathfinder.findSafeStandNear(level, goalVec, goalVec, 3.0);
            return (beside != null) ? beside : dry;
        }
        return dry != null && dry.distanceToSqr(goalVec) < cur.distanceToSqr(goalVec) - 1.0 ? dry : null;
    }

    private void fightMobThreat(ServerPlayer bot, EntityPlayerActionPack pack, Monster mob) {
        double dist = bot.distanceTo(mob);
        lookAt(bot, pack, mob.getEyePosition());
        boolean isCreeper = mob instanceof Creeper;
        pack.setForward(isCreeper && dist < 3.5 ? -0.9f : (dist > 2.6 ? 1.0f : 0.2f));
        pack.setStrafing(0.0f);
        pack.setSprinting(dist > 4.0);
        if (dist <= 3.6 && bot.getAttackStrengthScale(0.5f) >= 0.85f) {
            bot.attack(mob);
            bot.swing(InteractionHand.MAIN_HAND, SwingAnimation.DEFAULT, true);
            bot.resetAttackStrengthTicker();
            if (isCreeper) {
                Vec3 away = mob.position().subtract(bot.position()).normalize();
                mob.push(away.x * 0.9, 0.28, away.z * 0.9);
            }
        }
    }

    private static Monster findNearbyMonster(ServerPlayer bot, double range) {
        List<Monster> mobs = bot.level().getEntitiesOfClass(
                Monster.class,
                bot.getBoundingBox().inflate(range),
                m -> m.isAlive() && !m.isRemoved() && isValidBuilderThreat(bot, m)
        );
        Monster best = null;
        double bestDist = Double.MAX_VALUE;
        for (Monster m : mobs) {
            double d = bot.distanceTo(m);
            if (m instanceof Creeper) d *= 0.6; // Prioritize pushing Creepers away from builds!
            if (d < bestDist) {
                bestDist = d;
                best = m;
            }
        }
        return best;
    }

    private static boolean isValidBuilderThreat(ServerPlayer bot, Monster m) {
        if (!bot.hasLineOfSight(m)) return false;
        return m.getTarget() == bot || bot.distanceTo(m) < 3.0;
    }

    private static void lookAt(ServerPlayer bot, EntityPlayerActionPack pack, Vec3 pt) {
        double dx = pt.x - bot.getX();
        double dy = pt.y - bot.getEyeY();
        double dz = pt.z - bot.getZ();
        double h = Math.max(0.001, Math.hypot(dx, dz));
        float yaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        float pitch = (float) (-Math.toDegrees(Math.atan2(dy, h)));
        pack.look(yaw, pitch);
        bot.setYRot(yaw);
        bot.setXRot(pitch);
    }

    private boolean consumeMaterialFromOwnerOrChest(ServerLevel level, ServerPlayer owner, String ownerLower, ActiveJob job, Item item) {
        if (owner != null) {
            for (int i = 0; i < owner.getInventory().getContainerSize(); i++) {
                ItemStack st = owner.getInventory().getItem(i);
                if (!st.isEmpty() && st.is(item)) {
                    st.shrink(1);
                    return true;
                }
            }
        }
        for (BlockPos named : namedSupplies(level, job.anchor, ownerLower)) {
            for (BlockPos half : WorkerContractManager.chestHalves(level, named)) {
                if (level.getBlockEntity(half) instanceof Container cont) {
                    for (int i = 0; i < cont.getContainerSize(); i++) {
                        ItemStack st = cont.getItem(i);
                        if (!st.isEmpty() && st.is(item)) {
                            st.shrink(1);
                            cont.setChanged();
                            return true;
                        }
                    }
                }
            }
        }
        // Fast path: check last known supply chest first before scanning 12-block radius!
        if (job.lastSupplyChestPos != null && job.lastSupplyChestPos.distSqr(job.anchor) <= 225.0) {
            if ((!BUILD_OWNERSHIP_ENABLED || findOtherOwnerAt(level, job.lastSupplyChestPos, ownerLower) == null)
                    && EditGuard.mayUse(level, job.lastSupplyChestPos, ownerLower)) {
                BlockEntity cachedBe = level.getBlockEntity(job.lastSupplyChestPos);
                if (cachedBe instanceof Container cont) {
                    for (int i = 0; i < cont.getContainerSize(); i++) {
                        ItemStack st = cont.getItem(i);
                        if (!st.isEmpty() && st.is(item)) {
                            st.shrink(1);
                            cont.setChanged();
                            return true;
                        }
                    }
                } else {
                    job.lastSupplyChestPos = null;
                }
            }
        }
        // Scan nearby Supply Chests / Barrels within 12 blocks of the build anchor!
        BlockPos minP = job.anchor.offset(-12, -12, -12);
        BlockPos maxP = job.anchor.offset(12, 12, 12);
        for (BlockPos p : BlockPos.betweenClosed(minP, maxP)) {
            if (BUILD_OWNERSHIP_ENABLED && findOtherOwnerAt(level, p, ownerLower) != null) {
                continue;
            }
            BlockEntity be = level.getBlockEntity(p);
            if (be instanceof Container cont && EditGuard.mayUse(level, p, ownerLower)) {
                for (int i = 0; i < cont.getContainerSize(); i++) {
                    ItemStack st = cont.getItem(i);
                    if (!st.isEmpty() && st.is(item)) {
                        st.shrink(1);
                        cont.setChanged();
                        job.lastSupplyChestPos = p.immutable();
                        return true;
                    }
                }
            }
        }
        return false;
    }

    private static boolean hasAnyBlockEntityInBox(ServerLevel level, BlockPos a, BlockPos b) {
        int minX = Math.min(a.getX(), b.getX()), maxX = Math.max(a.getX(), b.getX());
        int minY = Math.min(a.getY(), b.getY()), maxY = Math.max(a.getY(), b.getY());
        int minZ = Math.min(a.getZ(), b.getZ()), maxZ = Math.max(a.getZ(), b.getZ());
        for (int y = minY; y <= maxY; y++) {
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    if (level.getBlockEntity(new BlockPos(x, y, z)) != null) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    private static ServerLevel resolveLevel(MinecraftServer server, String dimId) {
        if (server == null) return null;
        if (dimId != null && !dimId.isBlank()) {
            try {
                Identifier id = Identifier.tryParse(dimId);
                if (id != null) {
                    ServerLevel sl = server.getLevel(ResourceKey.create(Registries.DIMENSION, id));
                    if (sl != null) return sl;
                }
            } catch (Exception ignored) {
            }
        }
        return server.overworld();
    }

    static BlockState consumeEscrowState(Map<BlockState, Integer> escrow, BlockState wantState) {
        Integer exact = escrow.get(wantState);
        if (exact != null && exact > 0) {
            if (exact == 1) escrow.remove(wantState);
            else escrow.put(wantState, exact - 1);
            return wantState;
        }
        return null;
    }

    private void acquireMoveForcedChunks(ServerLevel level, ActiveJob job) {
        if (level == null || job == null) return;
        Set<Long> needed = new LinkedHashSet<>();
        if (job.sourceCenter != null) needed.add(ChunkPos.pack(job.sourceCenter));
        if (job.anchor != null) needed.add(ChunkPos.pack(job.anchor));
        for (BlockPos named : supplyChestsOf(job.ownerName.toLowerCase(Locale.ROOT), job.dimId)) {
            if (job.anchor != null && isInReach(named, job.anchor)) needed.add(ChunkPos.pack(named));
        }
        if (job.bridge != null) { // only the chests at the start; the builder keeps the rest loaded himself
            for (int cx = -12; cx <= 12; cx += 12) {
                for (int cz = -12; cz <= 12; cz += 12) needed.add(ChunkPos.pack(job.anchor.offset(cx, 0, cz)));
            }
        } else {
            for (BlockOp op : job.queue) {
                needed.add(ChunkPos.pack(op.pos));
            }
        }
        var alreadyForced = level.getForceLoadedChunks();
        int newlyForced = 0;
        for (long cp : needed) {
            if (job.forcedChunks.contains(cp)) {
                if (!alreadyForced.contains(cp)) {
                    level.setChunkForced(ChunkPos.getX(cp), ChunkPos.getZ(cp), true);
                    newlyForced++;
                }
                continue;
            }
            if (alreadyForced.contains(cp)) {
                continue; // Pre-existing admin/server force-load — never claim ownership
            }
            level.setChunkForced(ChunkPos.getX(cp), ChunkPos.getZ(cp), true);
            job.forcedChunks.add(cp);
            newlyForced++;
        }
        if (newlyForced > 0) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] MOVE_FORCELOAD_ACQUIRE bot={} chunks={}", job.botName, newlyForced);
        }
    }

    private void releaseMoveForcedChunks(ServerLevel level, ActiveJob job) {
        if (level == null || job == null || job.forcedChunks.isEmpty()) return;
        int released = job.forcedChunks.size();
        for (long cp : job.forcedChunks) {
            level.setChunkForced(ChunkPos.getX(cp), ChunkPos.getZ(cp), false);
        }
        job.forcedChunks.clear();
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] MOVE_FORCELOAD_RELEASE bot={} chunks={}", job.botName, released);
    }

    private void refundEscrowToChest(MinecraftServer server, ServerLevel level, ActiveJob job) {
        if (job.escrow.isEmpty()) return;
        ServerPlayer owner = findPlayer(server, job.ownerName);
        BlockPos basePos = (owner != null && owner.level() == level && EditGuard.mayEdit(level, owner.blockPosition().offset(1, 0, 0), job.ownerName))
                ? owner.blockPosition().offset(1, 0, 0) : job.sourceCenter;

        // Refund exact vanilla drops as if broken by an unenchanted Iron Pickaxe (respects double slabs, candles, snow layers, stone->cobblestone).
        ItemStack ironPick = new ItemStack(Items.IRON_PICKAXE);
        List<ItemStack> aggregated = new ArrayList<>();
        for (Map.Entry<BlockState, Integer> e : job.escrow.entrySet()) {
            BlockState st = e.getKey();
            int count = e.getValue();
            if (st == null || st.isAir() || count <= 0) continue;
            BlockState dropState = st;
            if (dropState.hasProperty(BlockStateProperties.BED_PART)
                    && dropState.getValue(BlockStateProperties.BED_PART) != BedPart.HEAD) {
                dropState = dropState.setValue(BlockStateProperties.BED_PART, BedPart.HEAD);
            }
            for (int i = 0; i < count; i++) {
                List<ItemStack> drops = Block.getDrops(dropState, level, basePos, null, null, ironPick);
                for (ItemStack d : drops) {
                    if (d.isEmpty()) continue;
                    boolean merged = false;
                    for (ItemStack existing : aggregated) {
                        if (ItemStack.isSameItemSameComponents(existing, d)) {
                            existing.grow(d.getCount());
                            merged = true;
                            break;
                        }
                    }
                    if (!merged) {
                        aggregated.add(d.copy());
                    }
                }
            }
        }
        List<ItemStack> stacks = new ArrayList<>();
        for (ItemStack total : aggregated) {
            int rem = total.getCount();
            int maxStack = Math.max(1, total.getMaxStackSize());
            while (rem > 0) {
                int take = Math.min(rem, maxStack);
                ItemStack piece = total.copy();
                piece.setCount(take);
                stacks.add(piece);
                rem -= take;
            }
        }
        if (stacks.isEmpty()) { job.escrow.clear(); return; }
        // Preflight every refund chest; never overwrite blocks or truncate at sixteen chests.
        List<BlockPos> refundChests = new ArrayList<>();
        int chestCount = (stacks.size() + 26) / 27;
        for (int i = 0; i < chestCount; i++) {
            BlockPos pos = findFreeChestSpot(level, basePos.offset(i * 4, 0, 0), job.ownerName);
            if (pos == null) throw new IllegalStateException("no empty space for builder refund chests");
            refundChests.add(pos);
        }
        List<Container> containers = new ArrayList<>();
        BlockPos firstChestPos = refundChests.getFirst();
        for (BlockPos cPos : refundChests) {
            level.setBlock(cPos, Blocks.CHEST.defaultBlockState(), 3);
            markSaveGuardBlock(job, level, cPos);
            if (!(level.getBlockEntity(cPos) instanceof Container cont) || cont.getContainerSize() < 27) {
                throw new IllegalStateException("builder refund container unavailable");
            }
            containers.add(cont);
        }
        int idx = 0;
        for (Container cont : containers) {
            for (int slot = 0; slot < cont.getContainerSize() && idx < stacks.size(); slot++) {
                cont.setItem(slot, stacks.get(idx++));
            }
            cont.setChanged();
        }
        job.escrow.clear();
        if (firstChestPos != null) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] BUILDER_ESCROW_REFUND {} owner={} stacks={} chest=({},{},{})",
                    job.botName, job.ownerName, stacks.size(), firstChestPos.getX(), firstChestPos.getY(), firstChestPos.getZ());
            if (owner != null) {
                owner.sendSystemMessage(
                        Component.literal("✦ " + job.botName + " stored dismantled blocks in a chest at ("
                                + firstChestPos.getX() + "," + firstChestPos.getY() + "," + firstChestPos.getZ() + ").")
                                .withStyle(ChatFormatting.GOLD),
                        false
                );
            }
        }
    }

    private static BlockPos findFreeChestSpot(ServerLevel level, BlockPos near, String ownerName) {
        for (int dy = 0; dy <= 3; dy++) {
            for (int dx = 0; dx <= 3; dx++) {
                for (int dz = 0; dz <= 3; dz++) {
                    BlockPos p = near.offset(dx, dy, dz);
                    if (!level.isOutsideBuildHeight(p) && level.getWorldBorder().isWithinBounds(p)
                            && level.getBlockState(p).isAir() && level.getBlockEntity(p) == null && EditGuard.mayEdit(level, p, ownerName)) {
                        return p;
                    }
                }
            }
        }
        return null;
    }

    private Path getJobsPersistencePath(MinecraftServer server) {
        return server.getWorldPath(LevelResource.ROOT).resolve("mc1-builder-jobs.nbt");
    }

    enum RebuildReconcileAction {
        KEEP,
        SKIP_ALREADY_PLACED,
        SKIP_MATCHED_ORIGINAL,
        SKIP_LEGACY_NO_EXPECTED_PREV,
        SKIP_CONSUME_ESCROW
    }

    static RebuildReconcileAction classifyMoveRebuildOp(
            boolean liveMatchesTarget,
            boolean hasPendingDismantleAtPos,
            boolean alreadyMarkedPlaced,
            boolean hasExpectedPrev,
            boolean expectedPrevMatchesTarget
    ) {
        if (!liveMatchesTarget || hasPendingDismantleAtPos) {
            return RebuildReconcileAction.KEEP;
        }
        if (alreadyMarkedPlaced) {
            return RebuildReconcileAction.SKIP_ALREADY_PLACED;
        }
        if (!hasExpectedPrev) {
            return RebuildReconcileAction.SKIP_LEGACY_NO_EXPECTED_PREV;
        }
        if (expectedPrevMatchesTarget) {
            return RebuildReconcileAction.SKIP_MATCHED_ORIGINAL;
        }
        return RebuildReconcileAction.SKIP_CONSUME_ESCROW;
    }

    /** Thousands of blocks of a few kinds: every kind once, then four numbers per block. */
    private static void saveCompactQueue(CompoundTag jTag, Deque<BlockOp> queue) {
        Map<List<Object>, Integer> kinds = new LinkedHashMap<>();
        ListTag kindTag = new ListTag();
        int[] cells = new int[queue.size() * 4];
        int at = 0;
        for (BlockOp op : queue) {
            List<Object> kind = List.of(op.targetState, op.requiredItem, op.consumeMaterial);
            Integer idx = kinds.get(kind);
            if (idx == null) {
                idx = kinds.size();
                kinds.put(kind, idx);
                CompoundTag k = new CompoundTag();
                k.put("target", NbtUtils.writeBlockState(op.targetState));
                k.putString("item", BuiltInRegistries.ITEM.getKey(op.requiredItem).toString());
                k.putBoolean("consume", op.consumeMaterial);
                kindTag.add(k);
            }
            cells[at++] = op.pos.getX();
            cells[at++] = op.pos.getY();
            cells[at++] = op.pos.getZ();
            cells[at++] = idx;
        }
        jTag.put("queueKinds", kindTag);
        jTag.putIntArray("queueCells", cells);
    }

    private static void loadCompactQueue(
            CompoundTag jTag, Deque<BlockOp> queue, net.minecraft.core.HolderGetter<Block> blockLookup
    ) {
        ListTag kindTag = jTag.getListOrEmpty("queueKinds");
        int[] cells = jTag.getIntArray("queueCells").orElse(new int[0]);
        List<BlockOp> kinds = new ArrayList<>();
        for (int k = 0; k < kindTag.size(); k++) {
            CompoundTag t = kindTag.getCompoundOrEmpty(k);
            Identifier itemId = Identifier.tryParse(t.getStringOr("item", "minecraft:air"));
            kinds.add(new BlockOp(BlockPos.ZERO, NbtUtils.readBlockState(blockLookup, t.getCompoundOrEmpty("target")),
                    t.getBooleanOr("consume", false), itemId != null ? BuiltInRegistries.ITEM.getValue(itemId) : Items.AIR));
        }
        for (int c = 0; c + 3 < cells.length; c += 4) {
            BlockOp kind = kinds.get(cells[c + 3]);
            queue.add(new BlockOp(new BlockPos(cells[c], cells[c + 1], cells[c + 2]), kind.targetState, kind.consumeMaterial, kind.requiredItem));
        }
    }

    private static void putCell(CompoundTag tag, String key, BlockPos p) {
        if (p != null) tag.putIntArray(key, new int[]{p.getX(), p.getY(), p.getZ()});
    }

    private static BlockPos getCell(CompoundTag tag, String key) {
        int[] at = tag.getIntArray(key).orElse(new int[0]);
        return at.length == 3 ? new BlockPos(at[0], at[1], at[2]) : null;
    }

    private boolean savePersistedJobs(MinecraftServer server) {
        if (server == null) return false;
        try {
            Path target = getJobsPersistencePath(server);
            Path tmp = target.resolveSibling("mc1-builder-jobs.nbt.tmp");
            CompoundTag root = new CompoundTag();
            ListTag jobsList = new ListTag();
            for (ActiveJob job : activeJobs.values()) {
                CompoundTag jTag = new CompoundTag();
                jTag.putString("bot", job.botName);
                jTag.putString("owner", job.ownerName);
                jTag.putString("mode", job.mode);
                jTag.putString("label", job.label);
                jTag.putString("tier", job.tier);
                jTag.putInt("ticksPerOp", job.ticksPerOp);
                jTag.putInt("fee", job.fee);
                jTag.putInt("sods", job.sods);
                jTag.putBoolean("free", job.free);
                jTag.putInt("ax", job.anchor.getX());
                jTag.putInt("ay", job.anchor.getY());
                jTag.putInt("az", job.anchor.getZ());
                jTag.putInt("sx", job.sourceCenter.getX());
                jTag.putInt("sy", job.sourceCenter.getY());
                jTag.putInt("sz", job.sourceCenter.getZ());
                jTag.putString("dim", job.dimId);
                jTag.putInt("totalOps", job.totalOps);
                jTag.putInt("doneOps", job.doneOps);
                jTag.putInt("reclaimedFill", job.reclaimedFill);
                String reason = "server_restarted".equals(job.pauseReason) ? job.restoredPauseReason : job.pauseReason;
                jTag.putString("pauseReason", job.paused ? reason : "");
                jTag.putBoolean("parked", activeJobs.get(job.botName.toLowerCase(Locale.ROOT)) != job);

                if (job.bridge != null) {
                    jTag.putIntArray("bridge", job.bridge.toArray());
                    jTag.putString("bridgeMaterial", job.bridgeMaterial);
                    jTag.putInt("bridgeNext", job.bridgeNext);
                }
                boolean compact = !"MOVE".equals(job.mode);
                if (compact) saveCompactQueue(jTag, job.queue);
                ListTag qTag = new ListTag();
                for (BlockOp op : compact ? List.<BlockOp>of() : job.queue) {
                    CompoundTag oTag = new CompoundTag();
                    oTag.putInt("x", op.pos.getX());
                    oTag.putInt("y", op.pos.getY());
                    oTag.putInt("z", op.pos.getZ());
                    oTag.put("target", NbtUtils.writeBlockState(op.targetState));
                    oTag.putBoolean("consume", op.consumeMaterial);
                    oTag.putString("item", BuiltInRegistries.ITEM.getKey(op.requiredItem).toString());
                    if (op.expectedPrevState != null) {
                        oTag.put("expectedPrev", NbtUtils.writeBlockState(op.expectedPrevState));
                    }
                    qTag.add(oTag);
                }
                jTag.put("queue", qTag);

                ListTag escTag = new ListTag();
                for (Map.Entry<BlockState, Integer> e : job.escrow.entrySet()) {
                    CompoundTag eTag = new CompoundTag();
                    eTag.put("state", NbtUtils.writeBlockState(e.getKey()));
                    eTag.putString("block", BuiltInRegistries.BLOCK.getKey(e.getKey().getBlock()).toString());
                    eTag.putInt("count", e.getValue());
                    escTag.add(eTag);
                }
                jTag.put("escrow", escTag);

                if (!job.forcedChunks.isEmpty()) {
                    long[] fcArr = new long[job.forcedChunks.size()];
                    int fi = 0;
                    for (long cp : job.forcedChunks) {
                        fcArr[fi++] = cp;
                    }
                    jTag.putLongArray("forcedChunks", fcArr);
                }

                ListTag placedTag = new ListTag();
                for (BlockPos p : job.placedMovePositions) {
                    CompoundTag pTag = new CompoundTag();
                    pTag.putInt("x", p.getX());
                    pTag.putInt("y", p.getY());
                    pTag.putInt("z", p.getZ());
                    placedTag.add(pTag);
                }
                jTag.put("placedMovePositions", placedTag);

                ListTag scafTag = new ListTag();
                for (BlockPos p : job.tempScaffolding) {
                    CompoundTag sTag = new CompoundTag();
                    sTag.putInt("x", p.getX());
                    sTag.putInt("y", p.getY());
                    sTag.putInt("z", p.getZ());
                    scafTag.add(sTag);
                }
                jTag.put("tempScaffolding", scafTag);

                jobsList.add(jTag);
            }
            root.put("jobs", jobsList);
            ListTag supplyList = new ListTag();
            supplyChests.forEach((owner, chests) -> chests.forEach(chest -> {
                CompoundTag sTag = new CompoundTag();
                sTag.putString("owner", owner);
                sTag.putString("dim", chest.dimId());
                sTag.putInt("x", chest.pos().getX());
                sTag.putInt("y", chest.pos().getY());
                sTag.putInt("z", chest.pos().getZ());
                supplyList.add(sTag);
            }));
            root.put("supply", supplyList);
            ListTag marks = new ListTag();
            selections.forEach((owner, sel) -> {
                if (sel.dimId == null || (sel.pos1 == null && sel.dest == null)) return;
                CompoundTag mTag = new CompoundTag();
                mTag.putString("owner", owner);
                mTag.putString("dim", sel.dimId);
                putCell(mTag, "pos1", sel.pos1);
                putCell(mTag, "pos2", sel.pos2);
                putCell(mTag, "dest", sel.dest);
                marks.add(mTag);
            });
            root.put("marks", marks);
            NbtIo.writeCompressed(root, tmp);
            Files.move(tmp, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            return true;
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed to save persisted builder jobs: {}", ex.toString());
            return false;
        }
    }

    private void loadPersistedJobs(MinecraftServer server) {
        if (server == null) return;
        Path target = getJobsPersistencePath(server);
        if (!Files.isRegularFile(target)) return;
        try {
            CompoundTag root = NbtIo.readCompressed(target, NbtAccounter.create(JOBS_NBT_BYTES));
            ListTag supplyList = root.getListOrEmpty("supply");
            for (int i = 0; i < supplyList.size(); i++) {
                CompoundTag sTag = supplyList.getCompoundOrEmpty(i);
                supplyChests.computeIfAbsent(sTag.getStringOr("owner", ""), k -> new java.util.concurrent.CopyOnWriteArrayList<>())
                        .add(new SupplyChest(sTag.getStringOr("dim", ""), new BlockPos(sTag.getIntOr("x", 0), sTag.getIntOr("y", 0), sTag.getIntOr("z", 0))));
            }
            ListTag marks = root.getListOrEmpty("marks");
            for (int i = 0; i < marks.size(); i++) {
                CompoundTag mTag = marks.getCompoundOrEmpty(i);
                Selection sel = new Selection();
                sel.dimId = mTag.getStringOr("dim", sel.dimId);
                sel.pos1 = getCell(mTag, "pos1");
                sel.pos2 = getCell(mTag, "pos2");
                sel.dest = getCell(mTag, "dest");
                selections.putIfAbsent(mTag.getStringOr("owner", ""), sel);
            }
            ListTag jobsList = root.getListOrEmpty("jobs");
            if (jobsList.isEmpty()) return;
            var blockLookup = server.overworld().holderLookup(Registries.BLOCK);
            for (int i = 0; i < jobsList.size(); i++) {
                CompoundTag jTag = jobsList.getCompoundOrEmpty(i);
                String bot = jTag.getStringOr("bot", "");
                String owner = jTag.getStringOr("owner", "");
                if (bot.isEmpty() || owner.isEmpty()) continue;
                ActiveJob job = new ActiveJob(
                        bot,
                        owner,
                        jTag.getStringOr("mode", "BLUEPRINT"),
                        jTag.getStringOr("label", "RestoredJob"),
                        jTag.getStringOr("tier", "journeyman"),
                        Math.max(1, jTag.getIntOr("ticksPerOp", 12)),
                        new BlockPos(jTag.getIntOr("ax", 0), jTag.getIntOr("ay", 64), jTag.getIntOr("az", 0)),
                        jTag.getStringOr("dim", "minecraft:overworld"),
                        new BlockPos(jTag.getIntOr("sx", 0), jTag.getIntOr("sy", 64), jTag.getIntOr("sz", 0))
                );
                job.totalOps = jTag.getIntOr("totalOps", 0);
                job.fee = jTag.getIntOr("fee", 0);
                job.free = jTag.getBooleanOr("free", false);
                job.sods = jTag.getIntOr("sods", 0);
                job.doneOps = jTag.getIntOr("doneOps", 0);
                job.reclaimedFill = jTag.getIntOr("reclaimedFill", 0);
                job.paused = true;
                job.pauseReason = "server_restarted";
                job.restoredPauseReason = jTag.getStringOr("pauseReason", "");

                int[] bridge = jTag.getIntArray("bridge").orElse(new int[0]);
                if (bridge.length == 6) {
                    job.bridge = new BridgePlan(bridge[0], bridge[1], bridge[2], bridge[3], bridge[4], bridge[5]);
                    job.bridgeMaterial = jTag.getStringOr("bridgeMaterial", "oak_planks");
                    job.bridgeNext = jTag.getIntOr("bridgeNext", 0);
                    job.fallWatch = FALL_WATCH_TICKS;
                }
                loadCompactQueue(jTag, job.queue, blockLookup);
                ListTag qTag = jTag.getListOrEmpty("queue");
                for (int q = 0; q < qTag.size(); q++) {
                    CompoundTag oTag = qTag.getCompoundOrEmpty(q);
                    BlockPos pos = new BlockPos(oTag.getIntOr("x", 0), oTag.getIntOr("y", 64), oTag.getIntOr("z", 0));
                    BlockState targetSt = NbtUtils.readBlockState(blockLookup, oTag.getCompoundOrEmpty("target"));
                    boolean consume = oTag.getBooleanOr("consume", false);
                    Identifier itemId = Identifier.tryParse(oTag.getStringOr("item", "minecraft:air"));
                    Item reqItem = (itemId != null) ? BuiltInRegistries.ITEM.getValue(itemId) : Items.AIR;
                    BlockState expPrev = oTag.contains("expectedPrev")
                            ? NbtUtils.readBlockState(blockLookup, oTag.getCompoundOrEmpty("expectedPrev"))
                            : null;
                    job.queue.add(new BlockOp(pos, targetSt, consume, reqItem, expPrev));
                }

                ListTag escTag = jTag.getListOrEmpty("escrow");
                for (int e = 0; e < escTag.size(); e++) {
                    CompoundTag eTag = escTag.getCompoundOrEmpty(e);
                    int cnt = eTag.getIntOr("count", 0);
                    if (cnt <= 0) continue;
                    BlockState st = null;
                    if (eTag.contains("state")) {
                        st = NbtUtils.readBlockState(blockLookup, eTag.getCompoundOrEmpty("state"));
                    } else {
                        Identifier bId = Identifier.tryParse(eTag.getStringOr("block", ""));
                        if (bId != null) {
                            Block blk = BuiltInRegistries.BLOCK.getValue(bId);
                            if (blk != Blocks.AIR) {
                                st = blk.defaultBlockState();
                            }
                        }
                    }
                    if (st != null && !st.isAir()) {
                        job.escrow.merge(st, cnt, Integer::sum);
                    }
                }
                jTag.getLongArray("forcedChunks").ifPresent(arr -> {
                    for (long cp : arr) {
                        job.forcedChunks.add(cp);
                    }
                });
                ListTag placedTag = jTag.getListOrEmpty("placedMovePositions");
                for (int p = 0; p < placedTag.size(); p++) {
                    CompoundTag pTag = placedTag.getCompoundOrEmpty(p);
                    job.placedMovePositions.add(new BlockPos(
                            pTag.getIntOr("x", 0),
                            pTag.getIntOr("y", 64),
                            pTag.getIntOr("z", 0)
                    ));
                }
                ListTag scafTag = jTag.getListOrEmpty("tempScaffolding");
                for (int s = 0; s < scafTag.size(); s++) {
                    CompoundTag sTag = scafTag.getCompoundOrEmpty(s);
                    job.tempScaffolding.add(new BlockPos(
                            sTag.getIntOr("x", 0),
                            sTag.getIntOr("y", 64),
                            sTag.getIntOr("z", 0)
                    ));
                }
                ServerLevel jobLevel = resolveLevel(server, job.dimId);
                if (jobLevel != null && !job.tempScaffolding.isEmpty()) {
                    int scafCount = job.tempScaffolding.size();
                    cleanupScaffolding(jobLevel, job, null);
                    jobsStateDirty = true;
                    HumanAiManager.LOGGER.info(
                            "[MC1-HUMAN-AI] BUILDER_RESTORE_SCAFFOLD_CLEANED bot={} count={}",
                            job.botName, scafCount
                    );
                }
                activeJobs.put(bot.toLowerCase(Locale.ROOT)
                        + (jTag.getBooleanOr("parked", false) ? PARKED_SEP + owner.toLowerCase(Locale.ROOT) : ""), job);
                if ("MOVE".equals(job.mode)) {
                    int skippedStale = 0;
                    int legacyNoExpectedPrev = 0;
                    if (jobLevel != null) {
                        Set<BlockPos> pendingDismantlePositions = new java.util.HashSet<>();
                        for (BlockOp op : job.queue) {
                            if (op.targetState.isAir() && !jobLevel.getBlockState(op.pos).isAir()) {
                                pendingDismantlePositions.add(op.pos);
                            }
                        }
                        Deque<BlockOp> reconciled = new ArrayDeque<>();
                        for (BlockOp op : job.queue) {
                            BlockState live = jobLevel.getBlockState(op.pos);
                            if (op.targetState.isAir()) {
                                if (live.isAir()) {
                                    skippedStale++;
                                    continue;
                                }
                                reconciled.add(op);
                                continue;
                            }
                            RebuildReconcileAction action = classifyMoveRebuildOp(
                                    live.equals(op.targetState),
                                    pendingDismantlePositions.contains(op.pos),
                                    job.placedMovePositions.contains(op.pos),
                                    op.expectedPrevState != null,
                                    op.expectedPrevState != null && op.expectedPrevState.equals(op.targetState)
                            );
                            switch (action) {
                                case KEEP -> reconciled.add(op);
                                case SKIP_ALREADY_PLACED, SKIP_MATCHED_ORIGINAL -> skippedStale++;
                                case SKIP_LEGACY_NO_EXPECTED_PREV -> {
                                    legacyNoExpectedPrev++;
                                    skippedStale++;
                                }
                                case SKIP_CONSUME_ESCROW -> {
                                    job.placedMovePositions.add(op.pos.immutable());
                                    if (!isSecondaryMultiBlockPart(op.targetState)) {
                                        consumeEscrowState(job.escrow, op.targetState);
                                    }
                                    skippedStale++;
                                }
                            }
                        }
                        job.queue.clear();
                        job.queue.addAll(reconciled);
                    }
                    if (legacyNoExpectedPrev > 0) {
                        HumanAiManager.LOGGER.warn(
                                "[MC1-HUMAN-AI] BUILDER_RESTORE_LEGACY_NO_EXPECTED_PREV bot={} count={} (escrow not deducted)",
                                job.botName, legacyNoExpectedPrev
                        );
                    }
                    int escrowTotal = job.escrow.values().stream().mapToInt(Integer::intValue).sum();
                    if (jobLevel != null) {
                        acquireMoveForcedChunks(jobLevel, job);
                    }
                    HumanAiManager.LOGGER.info(
                            "[MC1-HUMAN-AI] BUILDER_RESTORE_AUDIT bot={} owner={} mode=MOVE skippedStale={} legacyNoExpectedPrev={} remaining={} escrowTotal={}",
                            job.botName, job.ownerName, skippedStale, legacyNoExpectedPrev, job.queue.size(), escrowTotal
                    );
                } else {
                    if (job.bridge != null && jobLevel != null) {
                        acquireMoveForcedChunks(jobLevel, job);
                    }
                    HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] Restored paused builder job {} for {} (remaining={}, escrowTypes={})",
                            job.label, job.ownerName, job.queue.size(), job.escrow.size());
                }
            }
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed to load persisted builder jobs: {}", ex.toString());
        }
    }

    // =========================================================================
    // Planners: FLATTEN, MOVE & 5 Fantasy BLUEPRINTS
    // =========================================================================
    private static FlattenPlan planFlattenOps(ServerLevel level, Selection sel) {
        List<BlockOp> ops = new ArrayList<>();
        int skippedOres = 0;
        int liquids = 0;
        int minX = Math.min(sel.pos1.getX(), sel.pos2.getX()), maxX = Math.max(sel.pos1.getX(), sel.pos2.getX());
        int minY = Math.min(sel.pos1.getY(), sel.pos2.getY());
        int maxY = H6BramPolicy.flattenTop(minY, Math.max(sel.pos1.getY(), sel.pos2.getY()));
        int minZ = Math.min(sel.pos1.getZ(), sel.pos2.getZ()), maxZ = Math.max(sel.pos1.getZ(), sel.pos2.getZ());

        // Pass 1: Clear blocks above floorY (top-down so trees/sand fall cleanly!)
        // Skip all ore blocks and Ancient Debris so FLATTEN cannot be exploited as a free silk-less quarry!
        // Grass, flowers and snow break by themselves with the block under them: no work of their own, and no charge
        Set<BlockPos> goes = new java.util.HashSet<>();
        for (int y = minY + 1; y <= maxY; y++) {
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    BlockPos p = new BlockPos(x, y, z);
                    BlockState st = level.getBlockState(p);
                    if (st.isAir() || isProtectedBlock(st)) continue;
                    if (isOreOrDebris(st)) {
                        skippedOres++;
                        continue;
                    }
                    if (isLiquid(level, p, st)) { // digging it changes nothing: it stays and costs nothing
                        liquids++;
                        continue;
                    }
                    boolean falls = goes.contains(p.below()) && (st.getBlock() instanceof VegetationBlock || st.is(Blocks.SNOW));
                    goes.add(p);
                    if (falls) continue;
                    ops.add(new BlockOp(p, Blocks.AIR.defaultBlockState(), false, Items.AIR));
                }
            }
        }
        sortForWalking(ops, maxY, H6BramPolicy.DIG_LAYERS_PER_PASS);
        // Pass 2: Level floorY (fill holes and puddles with dirt/cobblestone, but not the bed of a pond that stays)
        List<BlockOp> fill = new ArrayList<>();
        for (int x = minX; x <= maxX; x++) {
            for (int z = minZ; z <= maxZ; z++) {
                BlockPos p = new BlockPos(x, minY, z);
                BlockState st = level.getBlockState(p);
                if (st.is(Blocks.GRASS_BLOCK)) {
                    fill.add(new BlockOp(p, Blocks.DIRT.defaultBlockState(), false, Items.DIRT));
                } else if (st.canBeReplaced() && !isLiquid(level, p.above(), level.getBlockState(p.above()))) {
                    fill.add(new BlockOp(p, Blocks.DIRT.defaultBlockState(), true, Items.DIRT));
                }
            }
        }
        sortForWalking(fill, minY);
        ops.addAll(fill);
        return new FlattenPlan(ops, skippedOres, liquids);
    }

    private static boolean isLiquid(ServerLevel level, BlockPos p, BlockState st) {
        return !st.getFluidState().isEmpty() && st.getCollisionShape(level, p).isEmpty();
    }

    private static boolean isSecondaryMultiBlockPart(BlockState st) {
        if (st == null) return false;
        if (st.hasProperty(BlockStateProperties.DOUBLE_BLOCK_HALF)
                && st.getValue(BlockStateProperties.DOUBLE_BLOCK_HALF) == DoubleBlockHalf.UPPER) {
            return true;
        }
        return st.hasProperty(BlockStateProperties.BED_PART)
                && st.getValue(BlockStateProperties.BED_PART) == BedPart.HEAD;
    }

    private static BlockPos getPrimaryMultiBlockPos(BlockPos secondaryPos, BlockState st) {
        if (st.hasProperty(BlockStateProperties.DOUBLE_BLOCK_HALF)
                && st.getValue(BlockStateProperties.DOUBLE_BLOCK_HALF) == DoubleBlockHalf.UPPER) {
            return secondaryPos.below();
        }
        if (st.hasProperty(BlockStateProperties.BED_PART)
                && st.getValue(BlockStateProperties.BED_PART) == BedPart.HEAD
                && st.hasProperty(HorizontalDirectionalBlock.FACING)) {
            Direction facing = st.getValue(HorizontalDirectionalBlock.FACING);
            return secondaryPos.relative(facing.getOpposite());
        }
        return null;
    }

    private static List<BlockOp> planMoveOps(ServerLevel level, Selection sel, BlockPos destOrigin) {
        int minX = Math.min(sel.pos1.getX(), sel.pos2.getX()), maxX = Math.max(sel.pos1.getX(), sel.pos2.getX());
        int minY = Math.min(sel.pos1.getY(), sel.pos2.getY()), maxY = Math.max(sel.pos1.getY(), sel.pos2.getY());
        int minZ = Math.min(sel.pos1.getZ(), sel.pos2.getZ()), maxZ = Math.max(sel.pos1.getZ(), sel.pos2.getZ());

        List<BlockOp> dismantle = new ArrayList<>();
        List<BlockOp> rebuild = new ArrayList<>();
        List<BlockOp> rebuildSecondary = new ArrayList<>();

        // Snapshot non-air, non-liquid, non-ore blocks preserving exact BlockState!
        for (int y = maxY; y >= minY; y--) {
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    BlockPos src = new BlockPos(x, y, z);
                    BlockState st = level.getBlockState(src);
                    if (st.isAir() || isProtectedBlock(st) || isOreOrDebris(st) || st.getBlock() instanceof LiquidBlock) continue;
                    dismantle.add(new BlockOp(src, Blocks.AIR.defaultBlockState(), false, Items.AIR, st));
                }
            }
        }
        for (int y = minY; y <= maxY; y++) {
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    BlockPos src = new BlockPos(x, y, z);
                    BlockState st = level.getBlockState(src);
                    if (st.isAir() || isProtectedBlock(st) || isOreOrDebris(st) || st.getBlock() instanceof LiquidBlock) continue;
                    BlockPos dst = destOrigin.offset(x - minX, y - minY, z - minZ);
                    // Record destination's original state so restore only deducts escrow if Bram actually changed it!
                    BlockState dstOriginal = level.getBlockState(dst);
                    BlockOp op = new BlockOp(dst, st, false, Items.AIR, dstOriginal);
                    if (isSecondaryMultiBlockPart(st)) {
                        rebuildSecondary.add(op);
                    } else {
                        rebuild.add(op);
                    }
                }
            }
        }
        dismantle.addAll(rebuild);
        dismantle.addAll(rebuildSecondary);
        return dismantle;
    }

    private BlueprintPlan loadOrGenerateBlueprintOps(ServerLevel level, BlockPos origin, String rawName, Rotation rot) {
        // 1. Check custom / Git-mounted Vanilla Structure `.nbt` files first (zero restart needed!)
        Path nbtPath = findNbtBlueprintFile(rawName);
        if (nbtPath != null) {
            return loadNbtBlueprintOps(level, origin, nbtPath, rot);
        }
        // 2. Fallback to built-in Fantasy blueprints (also supports 4-way rotation!)
        List<BlockOp> base = generateBlueprintOps(BlockPos.ZERO, rawName);
        return new BlueprintPlan(applyRotationAndOffset(base, origin, rot), 0);
    }

    private record CachedDesign(java.nio.file.attribute.FileTime modified, BlueprintPlan design) {}

    /** The last designs read, unrotated: a quote, its repeats and the start read a file of 50,000 blocks only once. */
    private final Map<Path, CachedDesign> designs = new LinkedHashMap<>(8, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<Path, CachedDesign> eldest) {
            return size() > 4;
        }
    };

    final BlueprintCatalog catalog = new BlueprintCatalog(this);

    /** Every design by name with a number that changes when its file does. Safe on any thread. */
    Map<String, Long> blueprintStamps() {
        Map<String, Long> out = new HashMap<>();
        for (String name : BUILTIN_BLUEPRINTS) out.put(name, 0L);
        for (Path dir : List.of(BUNDLED_BP_DIR, RUNTIME_BP_DIR)) { // a file of the players goes before one of the server
            if (!Files.isDirectory(dir)) continue;
            try (Stream<Path> st = Files.list(dir)) {
                for (Path p : st.filter(f -> f.getFileName().toString().toLowerCase(Locale.ROOT).endsWith(".nbt")).toList()) {
                    String slug = sanitizeBlueprintName(p.getFileName().toString());
                    if (!slug.isEmpty()) out.put(slug, Files.getLastModifiedTime(p).toMillis() * 31 + Files.size(p));
                }
            } catch (Exception ex) {
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Cannot list blueprints in {}: {}", dir, ex.toString());
            }
        }
        return out;
    }

    private static final int MAX_DRAWN_CELLS = 16_000_000;

    /** Size, blocks, materials and pictures of a design; null when it cannot be read. Safe on any thread. */
    BlueprintCatalog.Design describe(ServerLevel level, String slug) {
        Path file = findNbtBlueprintFile(slug);
        BlueprintPlan plan;
        try {
            plan = file != null ? readDesign(level, file) : new BlueprintPlan(generateBlueprintOps(BlockPos.ZERO, slug), 0);
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading .nbt blueprint {}: {}", slug, ex.toString());
            return null;
        }
        if (plan.ops().isEmpty()) return null;
        BlockPos min = plan.ops().get(0).pos, max = min;
        for (BlockOp op : plan.ops()) {
            min = BlockPos.min(min, op.pos);
            max = BlockPos.max(max, op.pos);
        }
        int sx = max.getX() - min.getX() + 1, sy = max.getY() - min.getY() + 1, sz = max.getZ() - min.getZ() + 1;
        byte[][] pictures = new byte[4][];
        int step = 1; // a huge design is drawn coarser: one cell for so many blocks each way
        while ((long) (sx / step + 1) * (sy / step + 1) * (sz / step + 1) > MAX_DRAWN_CELLS) step++;
        int dx = (sx - 1) / step + 1, dy = (sy - 1) / step + 1, dz = (sz - 1) / step + 1;
        short[] cells = new short[dx * dy * dz];
        Map<BlockState, Integer> known = new HashMap<>();
        List<BlueprintPainter.Look> looks = new ArrayList<>();
        for (BlockOp op : plan.ops()) {
            int look = known.computeIfAbsent(op.targetState, st -> {
                looks.add(lookOf(st));
                return looks.size();
            });
            cells[BlueprintPainter.index(dx, dz, (op.pos.getX() - min.getX()) / step, (op.pos.getY() - min.getY()) / step,
                    (op.pos.getZ() - min.getZ()) / step)] = (short) look;
        }
        BlueprintPainter painter = new BlueprintPainter(dx, dy, dz, cells, looks.toArray(new BlueprintPainter.Look[0]));
        for (int corner = 0; corner < 4; corner++) pictures[corner] = painter.paint(corner);
        List<BlockOp> walked = applyRotationAndOffset(plan.ops(), BlockPos.ZERO, Rotation.NONE);
        return new BlueprintCatalog.Design(slug, sx, sy, sz, plan.ops().size(), walkingDistance(walked), plan.leftOut(), summarizeMaterials(plan.ops()), pictures);
    }

    private static BlueprintPainter.Look lookOf(BlockState st) {
        var world = net.minecraft.world.level.EmptyBlockGetter.INSTANCE;
        var shape = st.getShape(world, BlockPos.ZERO);
        int color = st.getMapColor(world, BlockPos.ZERO).id;
        if (color == 0 && st.getBlock().getDescriptionId().contains("glass")) color = net.minecraft.world.level.material.MapColor.ICE.id;
        if (shape.isEmpty()) return new BlueprintPainter.Look(st.getFluidState().isEmpty() ? 0 : color, 0, 0, 0, 1, 1, 1);
        AABB b = shape.bounds();
        return new BlueprintPainter.Look(color, b.minX, b.minY, b.minZ, b.maxX, b.maxY, b.maxZ);
    }

    private BlueprintPlan loadNbtBlueprintOps(ServerLevel level, BlockPos origin, Path nbtPath, Rotation rot) {
        try {
            var modified = Files.getLastModifiedTime(nbtPath);
            CachedDesign known = designs.get(nbtPath);
            if (known != null && known.modified().equals(modified)) {
                return new BlueprintPlan(applyRotationAndOffset(known.design().ops(), origin, rot), known.design().leftOut());
            }
            BlueprintPlan design = readDesign(level, nbtPath);
            if (!design.ops().isEmpty()) designs.put(nbtPath, new CachedDesign(modified, design));
            return new BlueprintPlan(applyRotationAndOffset(design.ops(), origin, rot), design.leftOut());
        } catch (Exception ex) {
            HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Failed loading .nbt blueprint {}: {}", nbtPath.getFileName(), ex.toString());
            return new BlueprintPlan(List.of(), 0);
        }
    }

    /** The blocks of a design file as Bram builds them, not turned. */
    private static BlueprintPlan readDesign(ServerLevel level, Path nbtPath) throws java.io.IOException {
        CompoundTag root = NbtIo.readCompressed(nbtPath, NbtAccounter.create(BLUEPRINT_NBT_BYTES));
        if (root.contains("DataVersion")) { // a design of an older game: its blocks would all read as air
            root = DataFixTypes.STRUCTURE.updateToCurrentVersion(
                    level.getServer().getFixerUpper(), root, NbtUtils.getDataVersion(root));
        }
        ListTag paletteTag = root.getListOrEmpty("palette");
        if (paletteTag.isEmpty()) {
            ListTag palettes = root.getListOrEmpty("palettes");
            if (!palettes.isEmpty()) {
                paletteTag = palettes.getListOrEmpty(0);
            }
        }
        if (paletteTag.isEmpty()) return new BlueprintPlan(List.of(), 0);

        var blockLookup = level.holderLookup(Registries.BLOCK);
        List<BlockState> palette = new ArrayList<>(paletteTag.size());
        for (int i = 0; i < paletteTag.size(); i++) {
            palette.add(NbtUtils.readBlockState(blockLookup, paletteTag.getCompoundOrEmpty(i)));
        }

        ListTag blocksTag = root.getListOrEmpty("blocks");
        List<BlockOp> rawOps = new ArrayList<>(blocksTag.size());
        int leftOut = 0;
        for (int i = 0; i < blocksTag.size(); i++) {
            CompoundTag bTag = blocksTag.getCompoundOrEmpty(i);
            int stateIdx = bTag.getIntOr("state", -1);
            if (stateIdx < 0 || stateIdx >= palette.size()) continue;
            BlockState st = palette.get(stateIdx);
            if (st.isAir() || st.is(Blocks.STRUCTURE_VOID)) continue;
            if (isProtectedBlock(st)) {
                if (st.getBlock().asItem() != Items.AIR && !(st.getBlock() instanceof StructureBlock)) leftOut++;
                continue;
            }
            ListTag posTag = bTag.getListOrEmpty("pos");
            if (posTag.size() < 3) continue;
            BlockPos rel = new BlockPos(posTag.getIntOr(0, 0), posTag.getIntOr(1, 0), posTag.getIntOr(2, 0));
            addPaidOps(rawOps, rel, st);
        }
        return new BlueprintPlan(rawOps, leftOut);
    }

    /**
     * One op per item the block costs a player: a double slab is two slabs, four candles are four, a potted plant is
     * a pot and a plant. The second half of a door, bed or tall plant costs nothing.
     */
    private static void addPaidOps(List<BlockOp> ops, BlockPos rel, BlockState st) {
        Block block = st.getBlock();
        Item item = block.asItem();
        if (isSecondaryMultiBlockPart(st)) {
            ops.add(new BlockOp(rel, st, false, Items.AIR));
            return;
        }
        if (block instanceof net.minecraft.world.level.block.FlowerPotBlock pot && block != Blocks.FLOWER_POT) {
            ops.add(new BlockOp(rel, Blocks.FLOWER_POT.defaultBlockState(), true, Items.FLOWER_POT));
            item = pot.getPotted().asItem();
        } else if (block == Blocks.LAVA || block == Blocks.LAVA_CAULDRON) {
            item = Items.LAVA_BUCKET;
        } else if (block == Blocks.DIRT_PATH || block == Blocks.FARMLAND || block == Blocks.GRASS_BLOCK) {
            item = Items.DIRT; // made from dirt with a tool, or overgrown in time
        } else if (st.hasProperty(BlockStateProperties.SLAB_TYPE)
                && st.getValue(BlockStateProperties.SLAB_TYPE) == net.minecraft.world.level.block.state.properties.SlabType.DOUBLE) {
            ops.add(new BlockOp(rel, st.setValue(BlockStateProperties.SLAB_TYPE,
                    net.minecraft.world.level.block.state.properties.SlabType.BOTTOM), true, item));
        }
        for (var prop : st.getProperties()) {
            if (prop instanceof net.minecraft.world.level.block.state.properties.IntegerProperty count
                    && STACKED_PIECES.contains(count.getName())) {
                for (int n = 1; n < st.getValue(count); n++) ops.add(new BlockOp(rel, st.setValue(count, n), true, item));
            }
        }
        ops.add(new BlockOp(rel, st, item != Items.AIR, item));
    }

    private static final Set<String> STACKED_PIECES =
            Set.of("candles", "pickles", "eggs", "layers", "flower_amount", "segment_amount");

    /** Items one block is made of: two for a double slab, four for four candles, otherwise one. */
    private static int pieces(BlockState st) {
        if (st.hasProperty(BlockStateProperties.SLAB_TYPE)
                && st.getValue(BlockStateProperties.SLAB_TYPE) == net.minecraft.world.level.block.state.properties.SlabType.DOUBLE) {
            return 2;
        }
        for (var prop : st.getProperties()) {
            if (prop instanceof net.minecraft.world.level.block.state.properties.IntegerProperty count
                    && STACKED_PIECES.contains(count.getName())) return st.getValue(count);
        }
        return 1;
    }

    private static List<BlockOp> applyRotationAndOffset(List<BlockOp> relOps, BlockPos origin, Rotation rot) {
        if (relOps.isEmpty()) return List.of();
        List<BlockPos> transformed = new ArrayList<>(relOps.size());
        int minX = Integer.MAX_VALUE, minY = Integer.MAX_VALUE, minZ = Integer.MAX_VALUE;
        for (BlockOp op : relOps) {
            BlockPos tp = (rot == Rotation.NONE)
                    ? op.pos
                    : StructureTemplate.transform(op.pos, Mirror.NONE, rot, BlockPos.ZERO);
            transformed.add(tp);
            if (tp.getX() < minX) minX = tp.getX();
            if (tp.getY() < minY) minY = tp.getY();
            if (tp.getZ() < minZ) minZ = tp.getZ();
        }
        List<BlockOp> finalOps = new ArrayList<>(relOps.size());
        for (int i = 0; i < relOps.size(); i++) {
            BlockOp op = relOps.get(i);
            BlockPos tp = transformed.get(i);
            BlockPos worldPos = origin.offset(tp.getX() - minX, tp.getY() - minY, tp.getZ() - minZ);
            BlockState rotState = (rot == Rotation.NONE) ? op.targetState : op.targetState.rotate(rot);
            finalOps.add(new BlockOp(worldPos, rotState, op.consumeMaterial, op.requiredItem));
        }
        sortForWalking(finalOps, origin.getY());
        return finalOps;
    }

    private static List<BlockOp> generateBlueprintOps(BlockPos origin, String rawName) {
        String bp = (rawName == null ? "" : rawName.trim().toLowerCase(Locale.ROOT));
        List<BlockOp> ops = new ArrayList<>();
        switch (bp) {
            case "watchtower", "tower" -> {
                // 5x10x5 Valoria Watchtower (demonstrates scaffolding climbing up to Y+9!)
                for (int y = 0; y <= 9; y++) {
                    for (int x = 0; x <= 4; x++) {
                        for (int z = 0; z <= 4; z++) {
                            boolean edgeX = (x == 0 || x == 4);
                            boolean edgeZ = (z == 0 || z == 4);
                            boolean corner = edgeX && edgeZ;
                            Block b = null;
                            if (y == 0) {
                                b = Blocks.COBBLESTONE;
                            } else if (y <= 7) {
                                if (corner) b = Blocks.OAK_LOG;
                                else if (edgeX || edgeZ) {
                                    if (y <= 2 && x == 2 && z == 0) b = null; // doorway
                                    else if ((y == 4 || y == 5) && (x == 2 || z == 2)) b = Blocks.GLASS;
                                    else b = (y <= 2) ? Blocks.COBBLESTONE : Blocks.OAK_PLANKS;
                                }
                            } else if (y == 8) {
                                b = Blocks.OAK_PLANKS; // top platform
                            } else {
                                // Battlements at y == 9
                                if ((edgeX || edgeZ) && ((x + z) % 2 == 0)) b = Blocks.COBBLESTONE;
                                else if (x == 2 && z == 2) b = Blocks.LANTERN;
                            }
                            if (b != null) addOp(ops, origin.offset(x, y, z), b);
                        }
                    }
                }
            }
            case "cottage", "house" -> {
                // 7x6x7 Medieval Timber Cottage
                for (int y = 0; y <= 5; y++) {
                    for (int x = 0; x <= 6; x++) {
                        for (int z = 0; z <= 6; z++) {
                            boolean edgeX = (x == 0 || x == 6);
                            boolean edgeZ = (z == 0 || z == 6);
                            boolean corner = edgeX && edgeZ;
                            Block b = null;
                            if (y == 0) {
                                b = Blocks.COBBLESTONE;
                            } else if (y <= 3) {
                                if (corner) b = Blocks.OAK_LOG;
                                else if (edgeX || edgeZ) {
                                    if (y <= 2 && x == 3 && z == 0) b = null; // doorway
                                    else if (y == 2 && (x == 3 || z == 3)) b = Blocks.GLASS;
                                    else b = Blocks.OAK_PLANKS;
                                }
                            } else if (y == 4) {
                                if (edgeX || edgeZ) b = Blocks.SPRUCE_PLANKS;
                            } else {
                                if (x >= 1 && x <= 5 && z >= 1 && z <= 5) b = Blocks.SPRUCE_PLANKS;
                            }
                            if (b != null) addOp(ops, origin.offset(x, y, z), b);
                        }
                    }
                }
                addHangingLantern(ops, origin.offset(3, 4, 3));
            }
            case "storage_barn", "barn", "storage" -> {
                // 9x6x7 Guild Storage Hall
                for (int y = 0; y <= 5; y++) {
                    for (int x = 0; x <= 8; x++) {
                        for (int z = 0; z <= 6; z++) {
                            boolean edgeX = (x == 0 || x == 8);
                            boolean edgeZ = (z == 0 || z == 6);
                            boolean pillar = (edgeX || edgeZ) && (x % 4 == 0 && (z == 0 || z == 6));
                            Block b = null;
                            if (y == 0) b = Blocks.STONE_BRICKS;
                            else if (y <= 3) {
                                if (pillar) b = Blocks.OAK_LOG;
                                else if (edgeX || edgeZ) {
                                    if (y <= 2 && x == 4 && z == 0) b = null;
                                    else b = (y == 1) ? Blocks.STONE_BRICKS : Blocks.OAK_PLANKS;
                                }
                            } else if (y == 4) {
                                if (edgeX || edgeZ) b = Blocks.SPRUCE_PLANKS;
                            } else {
                                if (x >= 1 && x <= 7 && z >= 1 && z <= 5) b = Blocks.SPRUCE_PLANKS;
                            }
                            if (b != null) addOp(ops, origin.offset(x, y, z), b);
                        }
                    }
                }
                addHangingLantern(ops, origin.offset(2, 4, 3));
                addHangingLantern(ops, origin.offset(6, 4, 3));
            }
            case "bridge" -> {
                // 11x3x5 Arched Stone Bridge
                for (int x = 0; x <= 10; x++) {
                    int archY = (x >= 2 && x <= 8) ? ((x >= 4 && x <= 6) ? 2 : 1) : 0;
                    for (int z = 0; z <= 4; z++) {
                        addOp(ops, origin.offset(x, archY, z), Blocks.COBBLESTONE);
                        if (z == 0 || z == 4) {
                            addOp(ops, origin.offset(x, archY + 1, z), (x % 5 == 0) ? Blocks.OAK_LOG : Blocks.OAK_FENCE);
                            if (x == 5) addOp(ops, origin.offset(x, archY + 2, z), Blocks.LANTERN);
                        }
                    }
                }
            }
            case "wall_segment", "wall" -> {
                // 9x6x3 Fortress Battlement Wall
                for (int y = 0; y <= 5; y++) {
                    for (int x = 0; x <= 8; x++) {
                        for (int z = 0; z <= 2; z++) {
                            if (y <= 4) {
                                if (z == 0 || z == 2 || y == 4) addOp(ops, origin.offset(x, y, z), Blocks.STONE_BRICKS);
                            } else {
                                if ((z == 0 || z == 2) && (x % 2 == 0)) addOp(ops, origin.offset(x, y, z), Blocks.STONE_BRICKS);
                            }
                        }
                    }
                }
            }
            default -> {
                return List.of();
            }
        }
        // Sort bottom-to-top so builder constructs naturally from foundation upward!
        ops.sort(Comparator.comparingInt((BlockOp o) -> o.pos.getY())
                .thenComparingInt(o -> o.pos.getX())
                .thenComparingInt(o -> o.pos.getZ()));
        return ops;
    }

    private static void addOp(List<BlockOp> ops, BlockPos pos, Block block) {
        ops.add(new BlockOp(pos.immutable(), block.defaultBlockState(), true, block.asItem()));
    }

    private static void addHangingLantern(List<BlockOp> ops, BlockPos pos) {
        ops.add(new BlockOp(pos.immutable(), Blocks.LANTERN.defaultBlockState().setValue(BlockStateProperties.HANGING, true), true, Items.LANTERN));
    }

    private static Map<String, Integer> summarizeMaterials(List<BlockOp> ops) {
        Map<String, Integer> counts = new LinkedHashMap<>();
        for (BlockOp op : ops) {
            if (!op.consumeMaterial || op.requiredItem == null || op.requiredItem == Items.AIR) continue;
            String id = BuiltInRegistries.ITEM.getKey(op.requiredItem).getPath();
            counts.merge(id, 1, Integer::sum);
        }
        return counts;
    }

    private static String formatMats(Map<String, Integer> mats) {
        StringBuilder sb = new StringBuilder();
        List<Map.Entry<String, Integer>> most = new ArrayList<>(mats.entrySet());
        most.sort(Map.Entry.<String, Integer>comparingByValue().reversed());
        for (Map.Entry<String, Integer> e : most) {
            if (!sb.isEmpty()) sb.append(',');
            sb.append(e.getKey()).append(':').append(e.getValue());
        }
        return sb.toString();
    }

    private static ServerPlayer findPlayer(MinecraftServer server, String name) {
        if (server == null || name == null || name.isBlank()) return null;
        for (ServerPlayer sp : server.getPlayerList().getPlayers()) {
            if (sp.getScoreboardName().equalsIgnoreCase(name)) return sp;
        }
        return null;
    }
}
