package dev.nguyenngocminh.mc1.humanai;

import carpet.helpers.EntityPlayerActionPack;
import com.mojang.datafixers.util.Pair;
import net.minecraft.ChatFormatting;
import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.BlockParticleOption;
import net.minecraft.core.particles.DustParticleOptions;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.network.protocol.game.ClientboundAddEntityPacket;
import net.minecraft.network.protocol.game.ClientboundBlockUpdatePacket;
import net.minecraft.network.protocol.game.ClientboundGameEventPacket;
import net.minecraft.network.protocol.game.ClientboundRemoveEntitiesPacket;
import net.minecraft.network.protocol.game.ClientboundSetEquipmentPacket;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvent;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.tags.ItemTags;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.damagesource.DamageType;
import net.minecraft.world.damagesource.DamageTypes;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.entity.LightningBolt;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.projectile.EvokerFangs;
import net.minecraft.world.entity.projectile.arrow.AbstractArrow;
import net.minecraft.world.entity.projectile.arrow.Arrow;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayList;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ThreadLocalRandom;

/**
 * Plays the strong moves of {@link SignaturePolicy}. The world is never changed: lava, snow and the storm are shown to the
 * players around and exist for their clients only, so nothing burns, nothing flows and nothing is left behind, even when the
 * server stops in the middle. Damage is the game's own (lava, frost, lightning, arrows) and hits only who is in this fight.
 */
final class SignatureMoves {

    static final boolean ENABLED = !"false".equalsIgnoreCase(System.getenv("MC1_SIGNATURE_MOVES"));
    /** On fangs and arrows of a move: they pass everybody who is not in the fight. */
    private static final String TAG = "mc1_move";
    static final String BEAST = "mc1_beast";
    private static final double SEEN_FROM = 64.0;
    private static final double SMASH_FALL = 2.0; // blocks a smash counts as against iron, whatever the height was; more against better armour
    private static final int AIM_UNTIL = 7;       // of the ten ticks he hangs in the air; then he dives, and follows only at a walk
    private static final int DIVE_LOCK_TICKS = 3;
    private static final int HANG_TICKS = 10;
    private static final int FANG_BITES_AFTER = 8;

    /** What a fighter does in the air. LEAP: the short one of the mace. SPEAR: behind his own spear. */
    enum Flight { NO, RISE, GLIDE, HANG, DIVE, TIDE, LEAP, SPEAR }

    static final class Effect {
        final ServerPlayer bot;
        final HumanAiState state;
        final ServerLevel level;
        final SignaturePolicy.Move move;
        final List<Vec3> spots = new ArrayList<>();
        final List<Entity> things = new ArrayList<>();
        final Set<UUID> struck = new HashSet<>();
        final List<MoveFx.Prop> falling = new ArrayList<>();
        final List<Vec3[]> paths = new ArrayList<>();
        MoveFx.Prop prop;
        ServerPlayer target;
        Vec3 way = Vec3.ZERO;
        int age;

        Effect(ServerPlayer bot, HumanAiState state, SignaturePolicy.Move move) {
            this.bot = bot;
            this.state = state;
            this.level = bot.level();
            this.move = move;
        }
    }

    private static final class Ghost {
        final ServerLevel level;
        int ticks;

        Ghost(ServerLevel level, int ticks) {
            this.level = level;
            this.ticks = ticks;
        }
    }

    private static final class Storm {
        final ServerPlayer bot;
        final ServerLevel level;
        final Set<UUID> wet = new HashSet<>();
        int ticks = SignaturePolicy.STORM_TICKS;

        Storm(ServerPlayer bot) {
            this.bot = bot;
            this.level = bot.level();
        }
    }

    private final HumanAiManager manager;
    private final List<Effect> effects = new ArrayList<>();
    private final Map<ServerLevel, Map<BlockPos, Ghost>> ghosts = new HashMap<>();
    private final Map<UUID, Storm> storms = new HashMap<>();
    private final Map<Integer, Integer> bolts = new HashMap<>(); // entity id shown to clients -> ticks left
    private final List<ServerPlayer> boltWatchers = new ArrayList<>();

    private final Map<String, Map<SignaturePolicy.Move, int[]>> lessons = new HashMap<>();
    private final Map<UUID, Vec3> lastAt = new HashMap<>();
    private final Map<UUID, Vec3> speeds = new HashMap<>();
    final WeaponMoves weapons;
    private MinecraftServer server;

    SignatureMoves(HumanAiManager manager) {
        this.manager = manager;
        weapons = new WeaponMoves(this, manager);
    }

    // ------------------------------------------------------------------ the fighter's side

    /** One tick of a fight; true while the move is all he does. */
    boolean tickFighter(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target, double dist) {
        if (!ENABLED) return false;
        float share = bot.getHealth() / Math.max(1.0f, bot.getMaxHealth());
        if (bot.getInventory().getSelectedSlot() == 0) {
            state.strikePower = bot.getAttributeValue(net.minecraft.world.entity.ai.attributes.Attributes.ATTACK_DAMAGE);
        }
        if (state.signature != null && state.tickAge > state.signatureUntil) state.signature = null; // something came between wind-up and move
        if (state.signature == null) {
            if (!SignaturePolicy.mayStart(state.key, share, manager.getServerTick() - state.combatStartTick, state.signaturePause, state.duelMode)
                    || bot.isUsingItem() || !bot.hasLineOfSight(target) || manager.isMateBusy(bot, state)) return false; // one strong move at a time, so that each can be read
            state.signature = choose(bot, state, dist);
            if (state.signature == null) return false;
        }
        SignaturePolicy.Move move = state.signature;
        switch (HumanAiController.warnBefore(bot, state, move.warnTicks, move.kind)) {
            case NO -> {
                state.signature = null;
                return false;
            }
            case WAIT -> {
                hold(bot, move);
                state.moveAim = null;
                state.signatureUntil = state.tickAge + move.warnTicks + BigMovePolicy.GO_WINDOW_TICKS + 1; // asked only once per wind-up
                shout(bot, target, SignaturePolicy.shout(state.key, move, state.signatureTurn));
                HumanAiController.sayBigMove(target, state, move.hint);
                return true;
            }
            case GO -> {
                state.signature = null;
                state.signatureTurn++;
                state.lastSignature = move;
                lessons(state.key, target.getUUID()).computeIfAbsent(move, k -> new int[2])[0]++;
                state.signaturePause = (int) (SignaturePolicy.pauseAfter(move, share) * (0.8 + 0.4 * ThreadLocalRandom.current().nextFloat()));
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] SIGNATURE {} {} at {}", state.botName, move, target.getScoreboardName());
                start(bot, state, move, target);
                return true;
            }
        }
        return false;
    }

    private SignaturePolicy.Move choose(ServerPlayer bot, HumanAiState state, double dist) {
        Set<SignaturePolicy.Weapon> has = EnumSet.noneOf(SignaturePolicy.Weapon.class);
        for (SignaturePolicy.Weapon w : SignaturePolicy.Weapon.values()) if (slotOf(bot, w) >= 0) has.add(w);
        List<SignaturePolicy.Move> usable = new ArrayList<>();
        for (SignaturePolicy.Move move : SignaturePolicy.movesOf(state.key, has, storms.containsKey(bot.getUUID()), state.policy.adaptationLevel)) {
            boolean leaps = move == SignaturePolicy.Move.SKYFALL || move == SignaturePolicy.Move.RIPTIDE || move == SignaturePolicy.Move.SPEAR_DIVE;
            if ((leaps || move == SignaturePolicy.Move.RUN_GUN) && bot.isPassenger() || !SignaturePolicy.reaches(move, dist)
                    || headroom(bot.level(), bot.blockPosition()) < move.headroom || !isOfUse(bot, state, move)) continue;
            if (leaps && !bot.onGround()) return null; // in the middle of a jump: a moment later then, not another move
            usable.add(move);
        }
        return SignaturePolicy.pick(usable, lessons(state.key, state.targetUuid), state.lastSignature, ThreadLocalRandom.current().nextDouble());
    }

    private void struck(HumanAiState st, LivingEntity victim, SignaturePolicy.Move move) {
        int[] seen = st == null || move == null ? null : lessons(st.key, victim.getUUID()).get(move);
        if (seen != null) seen[1] = Math.min(seen[0], seen[1] + 1);
    }

    /** What this NPC has seen of each move against this player: {times used, times it struck}. ponytail: kept until the server restarts. */
    private Map<SignaturePolicy.Move, int[]> lessons(String npc, UUID player) {
        return lessons.computeIfAbsent(npc + ":" + player, k -> new EnumMap<>(SignaturePolicy.Move.class));
    }

    private boolean isOfUse(ServerPlayer bot, HumanAiState state, SignaturePolicy.Move move) {
        return switch (move) {
            case BEASTS -> effects.stream().noneMatch(e -> e.bot == bot && e.move == move); // the last ones are still here
            case BLESS -> bot.getHealth() < bot.getMaxHealth() * 0.6f
                    || manager.squadMates(bot, state, 18.0).stream().anyMatch(m -> m.getHealth() < m.getMaxHealth() * 0.75f);
            default -> true;
        };
    }

    static int headroom(ServerLevel level, BlockPos feet) {
        for (int up = 2; up <= 15; up++) {
            if (!level.getBlockState(feet.above(up)).getCollisionShape(level, feet.above(up)).isEmpty()) return up - 2;
        }
        return 15;
    }

    private static int slotOf(ServerPlayer bot, net.minecraft.world.item.Item item) {
        return slotOf(bot, s -> s.is(item));
    }

    private static int slotOf(ServerPlayer bot, java.util.function.Predicate<ItemStack> wanted) {
        for (int i = 0; i < 9; i++) {
            if (wanted.test(bot.getInventory().getItem(i))) return i;
        }
        return -1;
    }

    private static int slotOf(ServerPlayer bot, SignaturePolicy.Weapon kind) {
        return switch (kind) {
            case SWORD -> slotOf(bot, s -> s.is(ItemTags.SWORDS));
            case AXE -> slotOf(bot, s -> s.is(ItemTags.AXES));
            case SPEAR -> slotOf(bot, s -> s.is(ItemTags.SPEARS));
            case BOW -> slotOf(bot, Items.BOW);
            case CROSSBOW -> slotOf(bot, Items.CROSSBOW);
            case MACE -> slotOf(bot, Items.MACE);
            case TRIDENT -> slotOf(bot, Items.TRIDENT);
        };
    }

    void select(ServerPlayer bot, SignaturePolicy.Weapon kind) {
        int slot = slotOf(bot, kind);
        if (slot >= 0) bot.getInventory().setSelectedSlot(slot);
    }

    private static void hold(ServerPlayer bot, SignaturePolicy.Move move) {
        int slot = move.with == null ? 0 : slotOf(bot, move.with);
        if (slot < 0) slot = Math.max(0, slotOf(bot, Items.CROSSBOW)); // the volley of an archer without a bow
        bot.getInventory().setSelectedSlot(slot);
    }

    /** What the others see in his hands. */
    void showHands(ServerPlayer bot, ItemStack main, ItemStack off) {
        ClientboundSetEquipmentPacket packet = new ClientboundSetEquipmentPacket(bot.getId(), List.of(
                Pair.of(EquipmentSlot.MAINHAND, main.copy()), Pair.of(EquipmentSlot.OFFHAND, off.copy())));
        for (ServerPlayer p : watchers(bot.level(), bot.position())) p.connection.send(packet);
    }

    /** How this player moved in the last tick: the server is told where people are, not how fast they go. */
    Vec3 motion(ServerPlayer p) {
        return speeds.getOrDefault(p.getUUID(), Vec3.ZERO);
    }

    /** The damage of a weapon move for the weapon he really has. */
    float scaled(HumanAiState state, float ofDiamond) {
        return ofDiamond * (float) Math.clamp(state.strikePower / 7.5, 0.5, 1.3);
    }

    ServerPlayer online(HumanAiState st) {
        return server == null ? null : manager.findOnlinePlayer(server, st.botName);
    }

    /** Heard by everybody near, as any other line of an NPC. */
    static void shout(ServerPlayer bot, ServerPlayer target, String line) {
        Component text = Component.literal("[\u2726 ").withStyle(ChatFormatting.DARK_GRAY)
                .append(Component.literal(bot.getScoreboardName()).withStyle(ChatFormatting.RED, ChatFormatting.BOLD))
                .append(Component.literal(" \u2192 ").withStyle(s -> s.withBold(false).withColor(ChatFormatting.DARK_GRAY)))
                .append(Component.literal("@" + target.getScoreboardName()).withStyle(ChatFormatting.GOLD, ChatFormatting.BOLD))
                .append(Component.literal("] ").withStyle(s -> s.withBold(false).withColor(ChatFormatting.DARK_GRAY)))
                .append(Component.literal(line).withStyle(s -> s.withBold(false).withColor(ChatFormatting.WHITE)));
        for (ServerPlayer p : bot.level().players()) {
            if (p.distanceTo(bot) <= 40.0) p.sendSystemMessage(text);
        }
    }

    private void start(ServerPlayer bot, HumanAiState state, SignaturePolicy.Move move, ServerPlayer target) {
        Vec3 at = target.position();
        if (weapons.begin(bot, state, move, target)) return;
        switch (move) {
            case STORM -> {
                storms.put(bot.getUUID(), new Storm(bot));
                sound(bot, SoundEvents.TRIDENT_THUNDER.value(), 3.0f, 1.0f);
            }
            case SKYFALL -> {
                int wind = slotOf(bot, Items.WIND_CHARGE);
                if (wind >= 0) bot.getInventory().getItem(wind).shrink(1);
                sound(bot, wind >= 0 ? SoundEvents.WIND_CHARGE_BURST.value() : SoundEvents.FIREWORK_ROCKET_LAUNCH, 1.5f, 1.0f);
                bot.level().sendParticles(wind >= 0 ? ParticleTypes.GUST_EMITTER_SMALL : ParticleTypes.FIREWORK, bot.getX(), bot.getY() + 0.3, bot.getZ(),
                        wind >= 0 ? 2 : 30, 0.4, 0.2, 0.4, 0.1);
                fly(state, Flight.RISE);
                bot.setDeltaMovement(0.0, 1.5, 0.0);
            }
            case RIPTIDE -> {
                Vec3 to = at.subtract(bot.position()).multiply(1, 0, 1).normalize();
                state.flightAim = to;
                fly(state, Flight.TIDE);
                bot.startAutoSpinAttack(14, 3.0f, bot.getMainHandItem());
                bot.setDeltaMovement(to.x * 1.15, 0.28, to.z * 1.15);
                sound(bot, SoundEvents.TRIDENT_RIPTIDE_3.value(), 1.5f, 1.0f);
            }
            default -> {
                Effect e = new Effect(bot, state, move);
                double turn = ThreadLocalRandom.current().nextDouble(2 * Math.PI);
                for (double[] s : SignaturePolicy.spots(move, turn)) e.spots.add(ground(e.level, new Vec3(at.x + s[0], at.y, at.z + s[1])));
                Vec3 to = at.subtract(bot.position()).multiply(1, 0, 1);
                e.way = to.lengthSqr() < 0.01 ? new Vec3(1, 0, 0) : to.normalize();
                if (move == SignaturePolicy.Move.SANDSTORM) e.spots.set(0, bot.position());
                weapons.place(e, target);
                effects.add(e);
            }
        }
    }

    /** The storm answers a trident that struck home: lightning gathers there and comes down a second later. */
    void onTridentHit(ServerPlayer bot, HumanAiState state, ServerPlayer victim) {
        if (!storms.containsKey(bot.getUUID())) return;
        Effect e = new Effect(bot, state, SignaturePolicy.Move.BOLT);
        e.spots.add(ground(e.level, victim.position()));
        effects.add(e);
        HumanAiController.sayBigMove(victim, state, " marked you for the lightning. Move!");
    }

    // ------------------------------------------------------------------ in the air

    static void fly(HumanAiState state, Flight how) {
        state.flight = how;
        state.flightTicks = 0;
    }

    /** From the crouch at him: up, and down on his head. `wind`: a Wind Charge under his feet, if he has one. */
    void leap(ServerPlayer bot, HumanAiState state, boolean wind) {
        int charge = wind ? slotOf(bot, Items.WIND_CHARGE) : -1;
        if (charge >= 0) bot.getInventory().getItem(charge).shrink(1);
        select(bot, SignaturePolicy.Weapon.MACE);
        fly(state, Flight.LEAP);
        state.flightAim = Vec3.ZERO;
        bot.setDeltaMovement(0.0, 0.92, 0.0);
        sound(bot, charge >= 0 ? SoundEvents.WIND_CHARGE_BURST.value() : SoundEvents.GOAT_LONG_JUMP, 1.5f, 0.8f);
        MoveFx.shockwave(bot.level(), bot.position(), ParticleTypes.CLOUD, 22, 0.4);
        MoveFx.at(bot.level(), ParticleTypes.GUST_EMITTER_SMALL, bot.position().add(0, 0.3, 0), 1, 0, 0);
        state.maceCooldownTicks = 170;
    }

    /** One tick in the air; true while he flies. */
    boolean tickFlight(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, ServerPlayer target) {
        if (state.flight == Flight.NO) return false;
        if (target == null || target.level() != bot.level() || state.surrendered || state.walkingAwayTicks > 0) {
            land(bot, state);
            return false;
        }
        state.flightTicks++;
        state.stuckTicks = 0;
        state.anchorStuckTicks = 0;
        state.waterCooldownTicks = Math.max(state.waterCooldownTicks, 20); // no bucket on the way down
        bot.resetFallDistance();
        pack.setSneaking(false);
        pack.setForward(0.0f);
        pack.setStrafing(0.0f);
        Vec3 to = target.position().subtract(bot.position());
        double flat = Math.hypot(to.x, to.z);
        switch (state.flight) {
            case RISE -> {
                look(bot, pack, state, target.position());
                bot.level().sendParticles(ParticleTypes.CLOUD, bot.getX(), bot.getY(), bot.getZ(), 4, 0.2, 0.1, 0.2, 0.02);
                if (state.flightTicks > 3 && (bot.getDeltaMovement().y < 0.25 || state.flightTicks > 24)) {
                    state.flightChest = bot.getItemBySlot(EquipmentSlot.CHEST).copy();
                    bot.setItemSlot(EquipmentSlot.CHEST, new ItemStack(Items.ELYTRA));
                    bot.startFallFlying();
                    sound(bot, SoundEvents.ELYTRA_FLYING, 0.6f, 1.4f);
                    fly(state, Flight.GLIDE);
                }
            }
            case GLIDE -> {
                look(bot, pack, state, bot.position().add(to.x, -0.3, to.z));
                double speed = Math.min(0.75, flat * 0.22);
                bot.setDeltaMovement(flat < 0.1 ? 0 : to.x / flat * speed, 0.02, flat < 0.1 ? 0 : to.z / flat * speed);
                ring(bot.level(), ground(bot.level(), target.position()), SignaturePolicy.RING, ParticleTypes.CRIT);
                if (flat < 1.5 || state.flightTicks > 34) {
                    wearChest(bot, state);
                    fly(state, Flight.HANG);
                }
            }
            case HANG -> { // the mark burns under his feet and goes with him
                if (state.flightTicks <= AIM_UNTIL) state.flightAim = ground(bot.level(), target.position().add(motion(target).scale(6)));
                look(bot, pack, state, state.flightAim);
                bot.setDeltaMovement(0.0, 0.08, 0.0);
                if (state.flightTicks % 2 == 1) {
                    ring(bot.level(), state.flightAim, SignaturePolicy.CRATER_CORE, ParticleTypes.FLAME);
                    ring(bot.level(), state.flightAim, SignaturePolicy.CRATER, NpcTheme.of(state.key).main());
                } else MoveFx.implode(bot.level(), bot.position().add(0, 1, 0), NpcTheme.of(state.key).main(), 2.5, 10, 0.2);
                if (state.flightTicks == 1) sound(bot, SoundEvents.MACE_SMASH_AIR, 2.0f, 0.7f);
                if (state.flightTicks >= HANG_TICKS) fly(state, Flight.DIVE);
            }
            case DIVE -> {
                Vec3 down = state.flightAim.subtract(bot.position());
                double steps = Math.max(1.0, Math.abs(down.y) / 1.7);
                Vec3 off = target.position().subtract(state.flightAim).multiply(1, 0, 1);
                if (steps > DIVE_LOCK_TICKS && off.lengthSqr() > 0.01) {
                    state.flightAim = ground(bot.level(), state.flightAim.add(off.normalize().scale(Math.min(off.length(), MoveShapes.DIVE_FOLLOW))));
                    down = state.flightAim.subtract(bot.position());
                }
                look(bot, pack, state, state.flightAim);
                bot.setDeltaMovement(down.x / steps, -1.7, down.z / steps);
                ring(bot.level(), state.flightAim, SignaturePolicy.CRATER_CORE, ParticleTypes.FLAME);
                MoveFx.line(bot.level(), bot.position(), bot.position().add(0, 3.5, 0), 0.4, NpcTheme.of(state.key).main());
                if (state.flightTicks > 1 && (bot.onGround() || down.y > -1.0) || state.flightTicks > 30) smash(bot, state);
            }
            case LEAP -> {
                Vec3 v = bot.getDeltaMovement();
                int left = MoveShapes.airTicks(v.y, bot.getY() - target.getY());
                if (left > MoveShapes.LEAP_LOCK_TICKS || state.flightTicks == 1) {
                    Vec3 mark = to.add(motion(target).scale(2));
                    double[] go = MoveShapes.leapSpeed(mark.x, mark.z, left);
                    state.flightAim = new Vec3(go[0], 0, go[1]);
                }
                look(bot, pack, state, target.position());
                bot.setDeltaMovement(state.flightAim.x, v.y, state.flightAim.z);
                MoveFx.at(bot.level(), NpcTheme.of(state.key).main(), bot.position().add(0, 0.6, 0), 4, 0.25, 0.02);
                if (left <= 9) ring(bot.level(), ground(bot.level(), target.position()), SignaturePolicy.CRATER_CORE, ParticleTypes.CRIT);
                if (state.flightTicks > 4 && (bot.onGround() || v.y < 0 && left <= 1) || state.flightTicks > 50) {
                    state.flightAim = ground(bot.level(), bot.position());
                    smash(bot, state);
                }
            }
            case SPEAR -> {
                if (!weapons.tickSpearDive(bot, pack, state)) land(bot, state);
            }
            case TIDE -> {
                Vec3 v = state.flightAim;
                bot.setDeltaMovement(v.x * 1.15, bot.getDeltaMovement().y, v.z * 1.15);
                bot.level().sendParticles(ParticleTypes.SPLASH, bot.getX(), bot.getY() + 0.6, bot.getZ(), 12, 0.4, 0.4, 0.4, 0.1);
                if (state.flightTicks > 12 || state.flightTicks > 2 && (bot.horizontalCollision || !bot.isAutoSpinAttack())) {
                    bot.setDeltaMovement(v.x * 0.1, Math.min(0.0, bot.getDeltaMovement().y), v.z * 0.1);
                    land(bot, state);
                    state.windedTicks = 14;
                }
            }
            default -> {
            }
        }
        return true;
    }

    /** The whole weight in the middle, a blow of earth and air around it. */
    private void smash(ServerPlayer bot, HumanAiState state) {
        Vec3 at = state.flightAim;
        ServerLevel level = bot.level();
        NpcTheme look = NpcTheme.of(state.key);
        boolean fromTheSky = state.flight == Flight.DIVE;
        BlockParticleOption earth = new BlockParticleOption(ParticleTypes.BLOCK, level.getBlockState(BlockPos.containing(at).below()));
        MoveFx.at(level, fromTheSky ? ParticleTypes.GUST_EMITTER_LARGE : ParticleTypes.GUST_EMITTER_SMALL, at.add(0, 0.3, 0), 1, 0, 0);
        for (double r = 1.0; r <= SignaturePolicy.CRATER; r += 1.0) MoveFx.points(level, at.add(0, 0.2, 0), SignaturePolicy.ring3(r, (int) (r * 10)), earth);
        MoveFx.shockwave(level, at, ParticleTypes.CLOUD, 36, 0.55);
        MoveFx.shockwave(level, at, look.main(), 30, 0.4);
        MoveFx.flash(level, at.add(0, 0.8, 0), look.color());
        sound(bot, SoundEvents.MACE_SMASH_GROUND_HEAVY, 3.0f, 0.8f);
        if (fromTheSky) sound(bot, SoundEvents.LIGHTNING_BOLT_IMPACT, 1.5f, 0.7f);
        select(bot, SignaturePolicy.Weapon.MACE);
        ServerPlayer under = null;
        double nearest = SignaturePolicy.CRATER_CORE;
        for (ServerPlayer p : foes(bot, state)) {
            double far = Math.hypot(p.getX() - at.x, p.getZ() - at.z);
            if (Math.abs(p.getY() - at.y) <= 2.6 && far <= nearest) {
                nearest = far;
                under = p;
            }
        }
        if (under != null) {
            bot.setSprinting(true); // no critical hit on top of the smash
            bot.fallDistance = SMASH_FALL + 0.3 * Math.max(0, under.getArmorValue() - 15) + (fromTheSky ? 1.0 : 0.0);
            bot.attack(under);
            if (fromTheSky) struck(state, under, SignaturePolicy.Move.SKYFALL);
            bot.resetFallDistance();
        }
        for (ServerPlayer p : foes(bot, state)) {
            double share = Math.abs(p.getY() - at.y) > 2.6 || p == under ? 0.0
                    : MoveShapes.falloff(Math.hypot(p.getX() - at.x, p.getZ() - at.z), SignaturePolicy.CRATER_CORE, SignaturePolicy.CRATER);
            if (share <= 0) continue;
            if (hurt(bot, p, DamageTypes.PLAYER_ATTACK, scaled(state, (float) (8.0 * share)), SignaturePolicy.Move.SKYFALL)) {
                Vec3 out = p.position().subtract(at).multiply(1, 0, 1);
                WeaponMoves.push(p, out.lengthSqr() < 0.01 ? Vec3.ZERO : out.normalize(), 0.45 * share, 0.5);
            }
        }
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} {} target={}", state.botName,
                (fromTheSky ? "SKYFALL" : "SMASH") + (under == null ? "_MISSED" : "_DIRECT"), under == null ? "-" : under.getScoreboardName());
        bot.setDeltaMovement(0.0, -0.1, 0.0);
        bot.resetAttackStrengthTicker();
        land(bot, state);
        state.windedTicks = under == null ? 36 : 22; // the moment to strike back
        state.maceCooldownTicks = Math.max(state.maceCooldownTicks, 170);
    }

    private static void wearChest(ServerPlayer bot, HumanAiState state) {
        if (bot.isFallFlying()) bot.stopFallFlying();
        if (state.flightChest != null) {
            bot.setItemSlot(EquipmentSlot.CHEST, state.flightChest);
            state.flightChest = null;
        }
    }

    /** Ends a flight, however it ends: his armour is back on and the fall does not hurt him. */
    static void land(ServerPlayer bot, HumanAiState state) {
        if (state.flight == Flight.NO) return;
        state.flight = Flight.NO;
        if (!bot.onGround()) bot.addEffect(new MobEffectInstance(MobEffects.SLOW_FALLING, 60, 0, false, false));
        wearChest(bot, state);
        bot.resetFallDistance();
    }

    private static void look(ServerPlayer bot, EntityPlayerActionPack pack, HumanAiState state, Vec3 at) {
        HumanAiController.lookAtNow(bot, pack, state, at);
    }

    // ------------------------------------------------------------------ on the ground

    void tick(MinecraftServer server) {
        this.server = server;
        weapons.tick();
        for (ServerPlayer p : server.getPlayerList().getPlayers()) {
            Vec3 now = p.position(), before = lastAt.put(p.getUUID(), now);
            Vec3 by = before == null ? Vec3.ZERO : now.subtract(before);
            speeds.put(p.getUUID(), by.lengthSqr() > 4.0 ? Vec3.ZERO : by.multiply(1, 0, 1)); // a teleport is no speed
        }
        if (server.getTickCount() % 1200 == 0) {
            Set<UUID> here = new HashSet<>();
            server.getPlayerList().getPlayers().forEach(p -> here.add(p.getUUID()));
            lastAt.keySet().retainAll(here);
            speeds.keySet().retainAll(here);
            if (effects.isEmpty()) born.clear();
        }
        for (Iterator<Effect> it = effects.iterator(); it.hasNext(); ) {
            Effect e = it.next();
            boolean over = !e.bot.isAlive() || e.bot.isRemoved() || e.bot.level() != e.level || e.state.surrendered;
            try {
                over = over || run(e, e.age++);
            } catch (RuntimeException ex) { // one broken move must not stop the server
                HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] Move {} of {} failed: {}", e.move, e.state.botName, ex.toString());
                over = true;
            }
            if (over) {
                e.things.forEach(Entity::discard);
                it.remove();
            }
        }
        tickGhosts();
        tickStorms();
        bolts.entrySet().removeIf(b -> {
            b.setValue(b.getValue() - 1);
            if (b.getValue() > 0) return false;
            for (ServerPlayer p : boltWatchers) if (!p.isRemoved()) p.connection.send(new ClientboundRemoveEntitiesPacket(b.getKey()));
            return true;
        });
        if (bolts.isEmpty()) boltWatchers.clear();
    }

    private final Set<UUID> born = new HashSet<>();

    /** Into the world with it. What comes back from the disk was not born here and goes, see isLeftOver(). */
    void add(ServerLevel level, Entity thing) {
        born.add(thing.getUUID());
        level.addFreshEntity(thing);
    }

    boolean isLeftOver(Entity e) {
        return (e.entityTags().contains(TAG) || e.entityTags().contains(BEAST)) && !born.contains(e.getUUID());
    }

    /** The server stops: nothing of a move is written into the world. */
    void stop() {
        effects.forEach(e -> e.things.forEach(Entity::discard));
        effects.clear();
        weapons.stop();
    }

    /** Whom this beast was called for; null when it is none of ours. */
    ServerPlayer preyOf(Entity beast) {
        return effects.stream().filter(e -> e.things.contains(beast)).map(e -> e.target).findFirst().orElse(null);
    }

    /** True when the move is over. */
    private boolean run(Effect e, int age) {
        double r = SignaturePolicy.radius(e.move);
        int fallen = age - SignaturePolicy.FALL_TICKS;
        switch (e.move) {
            case LAVA -> {
                if (fallen < 0) {
                    for (Vec3 s : e.spots) {
                        if (age % 2 == 0) ring(e.level, s, r, ParticleTypes.FLAME);
                        e.level.sendParticles(ParticleTypes.DRIPPING_LAVA, s.x, s.y + 6, s.z, 3, 0.8, 0.1, 0.8, 0);
                    }
                    if (age == 0) soundAt(e.level, e.spots.get(0), SoundEvents.LAVA_AMBIENT, 2.0f, 0.6f);
                    return false;
                }
                if (fallen <= 6) { // it comes down a block at a time
                    for (Vec3 s : e.spots) {
                        for (int[] d : SignaturePolicy.disc(1.0)) ghost(e.level, BlockPos.containing(s.x + d[0], s.y + 6 - fallen, s.z + d[1]), Blocks.LAVA.defaultBlockState(), fallen == 6 ? SignaturePolicy.LAVA_STAYS_TICKS : 3);
                    }
                }
                if (fallen == 6) {
                    soundAt(e.level, e.spots.get(0), SoundEvents.LAVA_EXTINGUISH, 1.5f, 0.7f);
                    for (Vec3 s : e.spots) MoveFx.shockwave(e.level, s, ParticleTypes.FLAME, 18, 0.25);
                }
                if (fallen >= 6 && (fallen - 6) % 10 == 0) {
                    for (ServerPlayer p : foes(e)) {
                        if (isIn(e, p, r) && hurt(e.bot, p, DamageTypes.LAVA, fallen == 6 ? 3.0f : 1.5f, e.move)) p.igniteForSeconds(4.0f);
                    }
                }
                return fallen > 6 + SignaturePolicy.LAVA_STAYS_TICKS;
            }
            case SNOW -> {
                Vec3 s = e.spots.get(0);
                if (fallen < 0) {
                    if (age % 2 == 0) ring(e.level, s, r, ParticleTypes.SNOWFLAKE);
                    e.level.sendParticles(ParticleTypes.SNOWFLAKE, s.x, s.y + 5, s.z, 14, 1.4, 0.5, 1.4, 0.05);
                    if (age == 0) soundAt(e.level, s, SoundEvents.WARDEN_SONIC_CHARGE, 1.5f, 0.6f);
                    return false;
                }
                if (fallen == 0) {
                    for (int[] d : SignaturePolicy.disc(2.3)) {
                        for (int up = 0; up < 2; up++) ghost(e.level, BlockPos.containing(s.x + d[0], s.y + up, s.z + d[1]), Blocks.POWDER_SNOW.defaultBlockState(), SignaturePolicy.SNOW_STAYS_TICKS);
                    }
                    e.level.sendParticles(ParticleTypes.CLOUD, s.x, s.y + 1, s.z, 50, 1.6, 0.8, 1.6, 0.05);
                    soundAt(e.level, s, SoundEvents.MACE_SMASH_GROUND, 1.5f, 0.6f);
                    MoveFx.shockwave(e.level, s, ParticleTypes.SNOWFLAKE, 36, 0.5);
                    MoveFx.shockwave(e.level, s, ParticleTypes.CLOUD, 20, 0.35);
                }
                if (fallen % 10 == 0) {
                    for (ServerPlayer p : foes(e)) {
                        if (!isIn(e, p, r) || !p.canFreeze()) continue; // leather keeps the cold out, as anywhere
                        if (hurt(e.bot, p, DamageTypes.FREEZE, fallen == 0 ? 3.0f : 1.0f, e.move)) {
                            p.setTicksFrozen(Math.max(p.getTicksFrozen(), p.getTicksRequiredToFreeze() + 60));
                            p.addEffect(new MobEffectInstance(MobEffects.SLOWNESS, 40, 1), e.bot);
                        }
                    }
                }
                return fallen > SignaturePolicy.SNOW_STAYS_TICKS;
            }
            case BOLT -> {
                if (fallen < 0) {
                    for (Vec3 s : e.spots) {
                        if (age % 2 == 0) ring(e.level, s, r, ParticleTypes.ELECTRIC_SPARK);
                    }
                    return false;
                }
                for (Vec3 s : e.spots) lightning(e.level, s);
                for (ServerPlayer p : foes(e)) {
                    if (isIn(e, p, r)) hurt(e.bot, p, DamageTypes.LIGHTNING_BOLT, 3.0f, e.move);
                }
                return true;
            }
            case FANGS -> {
                if (age == 0) {
                    float turn = (float) Math.atan2(e.way.z, e.way.x);
                    for (int i = 0; i < SignaturePolicy.FANGS; i++) {
                        Vec3 at = ground(e.level, e.bot.position().add(e.way.scale(1.3 + i * 1.1)));
                        EvokerFangs fang = new EvokerFangs(e.level, at.x, at.y, at.z, turn, 6 + i, e.bot);
                        fang.addTag(TAG);
                        add(e.level, fang);
                        e.things.add(fang);
                    }
                }
                // Their own bite goes through any armour and may come three times over: this one strikes once, half as hard
                for (int i = 0; i < SignaturePolicy.FANGS; i++) {
                    if (age != 6 + i + FANG_BITES_AFTER) continue;
                    Entity fang = e.things.get(i);
                    for (ServerPlayer p : foes(e)) {
                        if (p.getBoundingBox().intersects(fang.getBoundingBox().inflate(0.3, 0.6, 0.3)) && e.struck.add(p.getUUID())) {
                            hurt(e.bot, p, DamageTypes.INDIRECT_MAGIC, 3.0f, e.move);
                        }
                    }
                }
                return age > 60;
            }
            case VOLLEY -> {
                Vec3 s = e.spots.get(0);
                if (age == 0) soundAt(e.level, e.bot.position(), SoundEvents.CROSSBOW_SHOOT, 1.5f, 0.6f);
                if (fallen < 0) {
                    if (age % 2 == 0) ring(e.level, s, r, ParticleTypes.CRIT);
                    return false;
                }
                if (fallen < 12 && fallen % 2 == 0) {
                    for (int i = 0; i < 6; i++) { // small and thick; the wide one is the arrow rain
                        double a = ThreadLocalRandom.current().nextDouble(2 * Math.PI), far = Math.sqrt(ThreadLocalRandom.current().nextDouble()) * r;
                        drop(e, s.add(Math.cos(a) * far, Math.min(9, 2 + headroom(e.level, BlockPos.containing(s))), Math.sin(a) * far), 1.7, 1.7);
                    }
                }
                return fallen > 45;
            }
            case RIFT -> {
                Vec3 s = e.spots.get(0);
                e.level.sendParticles(ParticleTypes.REVERSE_PORTAL, s.x, s.y + 1.0, s.z, 24, 0.4, 0.6, 0.4, 0.3);
                if (age % 3 == 0) {
                    ring(e.level, s, r, ParticleTypes.PORTAL, ParticleTypes.WITCH);
                    MoveFx.implode(e.level, s.add(0, 1.2, 0), ParticleTypes.END_ROD, SignaturePolicy.RIFT_PULL * 0.6, 14, 0.35);
                    MoveFx.points(e.level, s, MoveShapes.helix(1.6, 3.0, 1.0, age * 0.4, 3, 9), ParticleTypes.WITCH);
                }
                if (age == 0) soundAt(e.level, s, SoundEvents.PORTAL_TRIGGER, 1.0f, 1.6f);
                for (ServerPlayer p : foes(e)) {
                    Vec3 to = s.subtract(p.position()).multiply(1, 0, 1);
                    double far = to.length();
                    if (far > SignaturePolicy.RIFT_PULL || far < 0.8 || Math.abs(s.y - p.getY()) > 4 || age % 2 != 0) continue;
                    Vec3 pull = to.scale(0.09 / far); // less than half of what a sprint gives
                    p.push(pull.x, 0.0, pull.z);
                    p.syncVelocity = true;
                }
                if (age < SignaturePolicy.RIFT_TICKS) return false;
                e.level.sendParticles(ParticleTypes.SONIC_BOOM, s.x, s.y + 1.0, s.z, 1, 0, 0, 0, 0);
                soundAt(e.level, s, SoundEvents.WARDEN_SONIC_BOOM, 1.5f, 1.2f);
                MoveFx.burst(e.level, s.add(0, 1.2, 0), ParticleTypes.END_ROD, 50, 0.6);
                MoveFx.shockwave(e.level, s, ParticleTypes.WITCH, 36, 0.6);
                for (ServerPlayer p : foes(e)) {
                    if (isIn(e, p, r) && hurt(e.bot, p, DamageTypes.INDIRECT_MAGIC, 3.5f, e.move)) {
                        p.push(0.0, 0.6, 0.0);
                        p.syncVelocity = true;
                    }
                }
                return true;
            }
            case SANDSTORM -> {
                Vec3 s = e.spots.get(0);
                ServerPlayer near = foes(e).stream().filter(p -> !e.struck.contains(p.getUUID()))
                        .min(java.util.Comparator.comparingDouble(p -> p.position().distanceToSqr(s))).orElse(null);
                if (near != null) { // it turns after him, but slowly
                    Vec3 to = near.position().subtract(s).multiply(1, 0, 1);
                    if (to.lengthSqr() > 0.01) e.way = e.way.scale(0.93).add(to.normalize().scale(0.07)).normalize();
                }
                Vec3 at = ground(e.level, s.add(e.way.scale(0.34)));
                e.spots.set(0, at);
                BlockParticleOption sand = new BlockParticleOption(ParticleTypes.FALLING_DUST, Blocks.SAND.defaultBlockState());
                for (double up = 0.2; up < 4; up += 0.5) {
                    double a = age * 0.9 + up * 1.7, wide = 0.5 + up * 0.4;
                    e.level.sendParticles(sand, at.x + Math.cos(a) * wide, at.y + up, at.z + Math.sin(a) * wide, 3, 0.2, 0.2, 0.2, 0.1);
                }
                if (age % 10 == 0) soundAt(e.level, at, SoundEvents.BREEZE_WHIRL, 1.5f, 0.7f);
                for (ServerPlayer p : foes(e)) {
                    if (!isIn(e, p, r) || !e.struck.add(p.getUUID())) continue;
                    if (hurt(e.bot, p, DamageTypes.INDIRECT_MAGIC, 2.5f, e.move)) {
                        p.addEffect(new MobEffectInstance(MobEffects.BLINDNESS, 40, 0), e.bot);
                        p.push(e.way.x * 0.4, 0.65, e.way.z * 0.4);
                        p.syncVelocity = true;
                    }
                }
                return age > SignaturePolicy.SAND_TICKS;
            }
            case PLAGUE -> {
                boolean live = fallen >= 0;
                for (Vec3 s : e.spots) {
                    if (!live && age % 2 == 0) ring(e.level, s, r, new DustParticleOptions(0x5E9B2B, 1.2f));
                    if (live) e.level.sendParticles(new DustParticleOptions(0x5E9B2B, 2.0f), s.x, s.y + 0.4, s.z, 10, 1.0, 0.3, 1.0, 0.0);
                }
                if (age == 0) soundAt(e.level, e.spots.get(0), SoundEvents.SPLASH_POTION_THROW, 1.5f, 0.6f);
                if (fallen == 0) soundAt(e.level, e.spots.get(0), SoundEvents.SPLASH_POTION_BREAK, 1.5f, 0.7f);
                if (live && fallen % 10 == 0) {
                    for (ServerPlayer p : foes(e)) {
                        if (isIn(e, p, r) && hurt(e.bot, p, DamageTypes.INDIRECT_MAGIC, 1.0f, e.move)) p.addEffect(new MobEffectInstance(MobEffects.POISON, 60, 0), e.bot);
                    }
                }
                return fallen > SignaturePolicy.PLAGUE_TICKS;
            }
            default -> {
                return weapons.run(e, age);
            }
        }
    }

    static boolean isIn(Effect e, ServerPlayer p, double radius) {
        return e.spots.stream().anyMatch(s -> Math.hypot(p.getX() - s.x, p.getZ() - s.z) <= radius && p.getY() - s.y > -1.5 && p.getY() - s.y < 2.6);
    }

    // ------------------------------------------------------------------ whom it hits

    List<ServerPlayer> foes(Effect e) {
        return foes(e.bot, e.state);
    }

    /** Everybody the fighter may strike, and the hired fighters at their side. */
    List<ServerPlayer> foes(ServerPlayer bot, HumanAiState state) {
        List<ServerPlayer> out = new ArrayList<>();
        for (ServerPlayer p : bot.level().players()) {
            if (isFoe(bot, state, p)) out.add(p);
        }
        return out;
    }

    private boolean isFoe(ServerPlayer bot, HumanAiState state, ServerPlayer p) {
        if (state.duelMode) return p.getUUID().equals(state.targetUuid) && p.isAlive() && p.level() == bot.level(); // onlookers are safe
        HumanAiState ally = manager.getState(p.getScoreboardName());
        return HumanAiController.isValidCombatTarget(bot, p, manager, state) && !HumanAiController.isLeftAlone(state, p, manager.getServerTick())
                || ally != null && ally.isCompanion && p.isAlive() && (bot.getUUID().equals(ally.mobTargetUuid)
                || ally.ownerUuid != null && bot.level().getEntity(ally.ownerUuid) instanceof ServerPlayer lord && lord != p && isFoe(bot, state, lord));
    }

    /** False for the fangs and arrows of a move that meet somebody who is not in the fight. */
    boolean allowsDamage(LivingEntity victim, DamageSource source) {
        Entity thing = source.getDirectEntity();
        if (thing == null || !thing.entityTags().contains(TAG)) return true;
        if (thing instanceof EvokerFangs) return false; // only for the eyes, see run()
        boolean meets = victim instanceof ServerPlayer p && source.getEntity() instanceof ServerPlayer bot
                && manager.getState(bot.getScoreboardName()) != null && isFoe(bot, manager.getState(bot.getScoreboardName()), p);
        if (meets) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} ARROWS target={}", source.getEntity().getScoreboardName(), victim.getScoreboardName());
            HumanAiState st = manager.getState(source.getEntity().getScoreboardName());
            struck(st, victim, st.lastSignature);
        }
        return meets;
    }

    Arrow arrow(ServerPlayer bot, Vec3 at, double damage) {
        Arrow arrow = new Arrow(bot.level(), at.x, at.y, at.z, new ItemStack(Items.ARROW), null) {
            @Override
            protected boolean canHitEntity(Entity e) { // no picture, no boat, no crystal
                HumanAiState st = manager.getState(bot.getScoreboardName());
                return e instanceof ServerPlayer p && st != null && isFoe(bot, st, p) && super.canHitEntity(e);
            }

            @Override
            protected void onHitBlock(net.minecraft.world.phys.BlockHitResult hit) { // no pot, no button: it breaks
                if (level() instanceof ServerLevel l) MoveFx.at(l, ParticleTypes.CRIT, hit.getLocation(), 2, 0.1, 0.05);
                discard();
            }
        };
        arrow.setOwner(bot);
        arrow.pickup = AbstractArrow.Pickup.DISALLOWED;
        arrow.setBaseDamage(damage);
        arrow.addTag(TAG);
        return arrow;
    }

    /** An arrow of a move that comes straight down from here; it goes when the move is over. */
    void drop(Effect e, Vec3 from, double damage, double speed) {
        Arrow arrow = arrow(e.bot, from, damage);
        arrow.setDeltaMovement(0.0, -speed, 0.0);
        add(e.level, arrow);
        e.things.add(arrow);
    }

    boolean hurt(ServerPlayer bot, ServerPlayer victim, ResourceKey<DamageType> how, float amount, SignaturePolicy.Move move) {
        var type = victim.level().registryAccess().lookupOrThrow(Registries.DAMAGE_TYPE).getOrThrow(how);
        boolean hit = victim.hurtServer(victim.level(), new DamageSource(type, bot, bot), amount);
        if (hit) {
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] PVP_SKILL {} {} target={}", bot.getScoreboardName(), move, victim.getScoreboardName());
            struck(manager.getState(bot.getScoreboardName()), victim, move);
            if (move.sets()) manager.strikeNow(bot);
        }
        return hit;
    }

    // ------------------------------------------------------------------ what is seen

    /** A block only the clients around know of. The server never has it, so nothing of it can stay. */
    void ghost(ServerLevel level, BlockPos pos, BlockState look, int ticks) {
        if (!level.isLoaded(pos) || !level.getBlockState(pos).isAir()) return;
        ghosts.computeIfAbsent(level, k -> new HashMap<>()).put(pos.immutable(), new Ghost(level, ticks));
        ClientboundBlockUpdatePacket packet = new ClientboundBlockUpdatePacket(pos.immutable(), look);
        for (ServerPlayer p : watchers(level, Vec3.atCenterOf(pos))) p.connection.send(packet);
    }

    private void tickGhosts() {
        for (Map<BlockPos, Ghost> some : ghosts.values()) {
            some.entrySet().removeIf(g -> {
                if (--g.getValue().ticks > 0) return false;
                ClientboundBlockUpdatePacket real = new ClientboundBlockUpdatePacket(g.getValue().level, g.getKey());
                for (ServerPlayer p : watchers(g.getValue().level, Vec3.atCenterOf(g.getKey()))) p.connection.send(real);
                return true;
            });
        }
        ghosts.values().removeIf(Map::isEmpty);
    }

    /** Wider than those who were told of a ghost: who walked away meanwhile must hear of its end as well. */
    private static List<ServerPlayer> watchers(ServerLevel level, Vec3 at) {
        return level.players().stream().filter(p -> p.position().distanceToSqr(at) < SEEN_FROM * SEEN_FROM * 4).toList();
    }

    private void tickStorms() {
        storms.values().removeIf(storm -> {
            storm.ticks--;
            HumanAiState st = manager.getState(storm.bot.getScoreboardName());
            boolean over = storm.ticks <= 0 || !storm.bot.isAlive() || storm.bot.isRemoved() || storm.bot.level() != storm.level
                    || st == null || st.stance != HumanAiState.Stance.HOSTILE;
            if (!over && storm.ticks % 10 != 0) return false;
            for (ServerPlayer p : List.copyOf(storm.level.getServer().getPlayerList().getPlayers())) {
                boolean in = !over && p.level() == storm.level && p.distanceTo(storm.bot) < SEEN_FROM;
                if (in && storm.wet.add(p.getUUID())) {
                    weather(p, ClientboundGameEventPacket.START_RAINING, 0.0f);
                    weather(p, ClientboundGameEventPacket.RAIN_LEVEL_CHANGE, 1.0f);
                    weather(p, ClientboundGameEventPacket.THUNDER_LEVEL_CHANGE, 1.0f);
                } else if (!in && storm.wet.remove(p.getUUID())) {
                    ServerLevel now = p.level();
                    weather(p, now.isRaining() ? ClientboundGameEventPacket.START_RAINING : ClientboundGameEventPacket.STOP_RAINING, 0.0f);
                    weather(p, ClientboundGameEventPacket.RAIN_LEVEL_CHANGE, now.getRainLevel(1.0f));
                    weather(p, ClientboundGameEventPacket.THUNDER_LEVEL_CHANGE, now.getThunderLevel(1.0f));
                }
            }
            if (!over && storm.ticks % 60 == 0) {
                double a = ThreadLocalRandom.current().nextDouble(2 * Math.PI);
                lightning(storm.level, ground(storm.level, storm.bot.position().add(Math.cos(a) * 26, 0, Math.sin(a) * 26))); // far off, for the show
            }
            return over;
        });
    }

    private static void weather(ServerPlayer p, ClientboundGameEventPacket.Type what, float level) {
        p.connection.send(new ClientboundGameEventPacket(what, level));
    }

    /** Lightning for the eyes: no fire, no charged Creeper, no struck villager. */
    void lightning(ServerLevel level, Vec3 at) {
        LightningBolt bolt = new LightningBolt(EntityTypes.LIGHTNING_BOLT, level);
        bolt.setPos(at.x, at.y, at.z);
        ClientboundAddEntityPacket packet = new ClientboundAddEntityPacket(bolt, 0, BlockPos.containing(at));
        for (ServerPlayer p : watchers(level, at)) {
            p.connection.send(packet);
            boltWatchers.add(p);
        }
        bolts.put(bolt.getId(), 20);
        level.sendParticles(ParticleTypes.ELECTRIC_SPARK, at.x, at.y + 0.6, at.z, 30, 0.6, 0.6, 0.6, 0.3);
        soundAt(level, at, SoundEvents.LIGHTNING_BOLT_THUNDER, 3.0f, 1.0f);
        soundAt(level, at, SoundEvents.LIGHTNING_BOLT_IMPACT, 1.5f, 1.0f);
    }

    private static void ring(ServerLevel level, Vec3 at, double radius, ParticleOptions... of) {
        MoveFx.ring(level, at, radius, of);
    }

    /** The floor under or just above this place. */
    static Vec3 ground(ServerLevel level, Vec3 at) {
        BlockPos.MutableBlockPos p = BlockPos.containing(at.x, at.y + 3.2, at.z).mutable();
        for (int i = 0; i < 12; i++) {
            BlockPos below = p.below();
            if (level.getBlockState(p).getCollisionShape(level, p).isEmpty() && !level.getBlockState(below).getCollisionShape(level, below).isEmpty()) {
                return new Vec3(at.x, below.getY() + level.getBlockState(below).getCollisionShape(level, below).max(net.minecraft.core.Direction.Axis.Y), at.z);
            }
            p.move(0, -1, 0);
        }
        return at;
    }

    private static void sound(ServerPlayer bot, SoundEvent what, float loud, float pitch) {
        soundAt(bot.level(), bot.position(), what, loud, pitch);
    }

    private static void soundAt(ServerLevel level, Vec3 at, SoundEvent what, float loud, float pitch) {
        level.playSound(null, at.x, at.y, at.z, what, SoundSource.PLAYERS, loud, pitch);
    }
}
