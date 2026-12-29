package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.tags.FluidTags;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntitySpawnReason;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.entity.vehicle.boat.AbstractBoat;
import net.minecraft.world.entity.vehicle.boat.Boat;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.UUID;

/**
 * A boat race between a player and an NPC, past floating marks. The marks are display entities, never blocks. They and
 * the NPC's boat go when the race ends; one that a crash left behind goes when its chunk loads (NpcSpawnControl).
 */
final class BoatRaceManager {
    static final String TAG = "mc1_race";

    private record Mark(int[] at, UUID id) {
    }

    private static final class Race {
        ServerPlayer player;
        ServerPlayer bot;
        HumanAiState state;
        ServerLevel level;
        Boat boat;
        double startX;
        double startZ;
        double herX;
        double herY;
        double herZ;
        final Deque<Mark> his = new ArrayDeque<>(); // the marks the player still has to pass
        final Deque<int[]> hers = new ArrayDeque<>();
        long startTick;
        long goTick = -1L;
        int outOfBoat;
        long wonTick = -1L; // he is through: she still rows to the last mark, so that they can talk
    }

    private final HumanAiManager manager;
    private final Map<UUID, Race> races = new HashMap<>(); // by player
    private final Set<UUID> own = new HashSet<>();

    BoatRaceManager(HumanAiManager manager) {
        this.manager = manager;
    }

    boolean isOwn(UUID entity) {
        return own.contains(entity);
    }

    boolean isRacing(ServerPlayer bot) {
        return races.values().stream().anyMatch(r -> r.bot == bot);
    }

    String start(MinecraftServer server, String botName, String playerName) {
        ServerPlayer p = manager.findOnlinePlayer(server, playerName);
        ServerPlayer bot = manager.findOnlinePlayer(server, botName);
        HumanAiState st = manager.getState(botName);
        if (p == null || bot == null || st == null || bot.level() != p.level() || isRacing(bot) || races.containsKey(p.getUUID())) return "ERR no_opponent";
        if (manager.isInCombatTicks(p.getUUID(), SparPolicy.COMBAT_BLOCK_TICKS) || st.stance == HumanAiState.Stance.HOSTILE) return "ERR in_combat";
        if (!(p.getVehicle() instanceof AbstractBoat) || p.getVehicle().getFirstPassenger() != p) return "ERR no_boat";
        ServerLevel level = p.level();
        int y = p.getVehicle().blockPosition().getY();
        int surface = isWater(level, p.getBlockX(), y, p.getBlockZ()) ? y : y - 1;
        List<int[]> course = RacePolicy.course(p.getBlockX(), p.getBlockZ(), (x, z) -> isOpen(level, x, surface, z), new Random());
        if (course == null) return "ERR no_water";

        Race r = new Race();
        r.player = p;
        r.bot = bot;
        r.state = st;
        r.level = level;
        r.startX = p.getX();
        r.startZ = p.getZ();
        r.startTick = manager.getServerTick();
        double away = Math.atan2(course.get(0)[1] - p.getZ(), course.get(0)[0] - p.getX()) + Math.PI / 2.0;
        double bx = p.getX() + Math.cos(away) * 3.0, bz = p.getZ() + Math.sin(away) * 3.0;
        if (!isOpen(level, (int) Math.floor(bx), surface, (int) Math.floor(bz))) {
            bx = p.getX();
            bz = p.getZ();
        }
        r.boat = EntityTypes.OAK_BOAT.create(level, EntitySpawnReason.COMMAND);
        if (r.boat == null) return "ERR no_boat";
        r.herX = bx;
        r.herY = surface + 0.55;
        r.herZ = bz;
        r.boat.setPos(bx, r.herY, bz);
        r.boat.setPermanentlyInvulnerable(true);
        r.boat.addTag("mc1_mount");
        r.boat.addTag(TAG);
        own.add(r.boat.getUUID());
        level.addFreshEntity(r.boat);
        bot.stopRiding();
        if (bot instanceof carpet.fakes.ServerPlayerInterface spi) spi.getActionPack().stopAll(); // who crouches leaves a boat at once
        bot.setPos(bx, surface + 1.0, bz);
        if (!bot.startRiding(r.boat, true, false)) {
            own.remove(r.boat.getUUID());
            r.boat.discard();
            return "ERR no_boat";
        }
        String dim = level.dimension().identifier().toString();
        for (int[] at : course) {
            UUID id = UUID.randomUUID();
            own.add(id); // before the entity loads, or it would be taken for a leftover
            long hi = id.getMostSignificantBits(), lo = id.getLeastSignificantBits();
            server.getCommands().performPrefixedCommand(
                    server.createCommandSourceStack().withSuppressedOutput(),
                    String.format(Locale.ROOT, "execute in %s run summon minecraft:block_display %d.0 %d.7 %d.0 {UUID:[I;%d,%d,%d,%d],"
                                    + "Tags:[\"mc1_npc\",\"mc1_probe\",\"%s\"],Glowing:%db,view_range:3f,block_state:{id:\"minecraft:sea_lantern\"},"
                                    + "brightness:{sky:15,block:15},transformation:{left_rotation:[0f,0f,0f,1f],right_rotation:[0f,0f,0f,1f],"
                                    + "translation:[0.25f,0f,0.25f],scale:[0.5f,3f,0.5f]}}",
                            dim, at[0], surface, at[1], (int) (hi >> 32), (int) hi, (int) (lo >> 32), (int) lo, TAG, r.his.isEmpty() ? 1 : 0)); // only the next one glows
            r.his.add(new Mark(at, id));
            r.hers.add(at);
        }
        st.peaceful = true;
        races.put(p.getUUID(), r);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] RACE_START {} VS {}", st.botName, p.getScoreboardName());
        return "RACE_STARTED marks=" + course.size();
    }

    String stop(String playerName) {
        for (Race r : new ArrayList<>(races.values())) {
            if (playerName.isEmpty() || r.player.getScoreboardName().equalsIgnoreCase(playerName)) finish(r, "LEFT");
        }
        return "RACE_STOPPED";
    }

    void tick() {
        if (races.isEmpty()) return;
        long now = manager.getServerTick();
        for (Race r : new ArrayList<>(races.values())) {
            ServerPlayer p = r.player;
            if (p.isRemoved() || !p.isAlive() || p.level() != r.level || r.bot.isRemoved() || manager.getState(r.state.botName) != r.state
                    || r.boat.isRemoved() || now - r.startTick > RacePolicy.MAX_TICKS || p.distanceTo(r.bot) > RacePolicy.MAX_AWAY) {
                finish(r, "LEFT");
                continue;
            }
            if (r.wonTick >= 0L) {
                row(r);
                if (r.hers.isEmpty() || now - r.wonTick > 300L) clear(r);
                continue;
            }
            boolean rows = p.getVehicle() instanceof AbstractBoat;
            r.outOfBoat = rows ? 0 : r.outOfBoat + 1;
            if (r.outOfBoat > RacePolicy.OUT_OF_BOAT_TICKS) {
                finish(r, "LEFT");
                continue;
            }
            if (r.goTick < 0L) {
                long left = r.startTick + RacePolicy.COUNTDOWN_TICKS - now;
                if (left > 0L && Math.hypot(p.getX() - r.startX, p.getZ() - r.startZ) < 3.0) { // off too early: she goes as well
                    if (left % 20L == 0L) say(r, "✦ " + left / 20L + "...", 1.0f);
                    continue;
                }
                r.goTick = now;
                say(r, "✦ Row! " + r.his.size() + " marks ahead", 1.6f);
            }
            if (rows && RacePolicy.passes(p.getX(), p.getZ(), r.his.peek().at())) {
                remove(r.level, r.his.poll().id());
                if (r.his.isEmpty()) {
                    r.wonTick = now;
                    end(r, "WON");
                    continue;
                }
                Entity next = r.level.getEntity(r.his.peek().id());
                if (next != null) next.setGlowingTag(true);
                say(r, "✦ " + r.his.size() + (r.his.size() == 1 ? " mark left" : " marks left"), 1.3f);
            }
            if (now % 10L == 0L) {
                int[] at = r.his.peek().at();
                r.level.sendParticles(p, ParticleTypes.END_ROD, true, true, at[0] + 0.5, p.getY() + 4.0, at[1] + 0.5, 12, 0.1, 2.5, 0.1, 0.0);
            }
            row(r);
            if (r.hers.isEmpty()) {
                finish(r, "LOST");
            }
        }
    }

    private void row(Race r) {
        if (r.bot.getVehicle() != r.boat) {
            r.bot.setShiftKeyDown(false);
            r.bot.startRiding(r.boat, true, false);
        }
        int[] to = r.hers.peek();
        double dx = to[0] + 0.5 - r.herX, dz = to[1] + 0.5 - r.herZ, left = Math.hypot(dx, dz);
        if (left < 2.0) {
            r.hers.poll();
            return;
        }
        float yaw = (float) (Math.toDegrees(Math.atan2(dz, dx)) - 90.0);
        r.boat.setYRot(yaw);
        r.bot.setYRot(yaw);
        r.bot.setYHeadRot(yaw);
        r.boat.setPaddleState(true, true);
        r.herX += dx / left * RacePolicy.HER_SPEED; // her place is kept here: whatever the boat itself does, she keeps her pace
        r.herZ += dz / left * RacePolicy.HER_SPEED;
        r.boat.setDeltaMovement(net.minecraft.world.phys.Vec3.ZERO);
        r.boat.setPos(r.herX, r.herY, r.herZ);
        if (manager.getServerTick() % 5L == 0L) {
            r.level.sendParticles(ParticleTypes.SPLASH, r.boat.getX(), r.boat.getY() + 0.3, r.boat.getZ(), 4, 0.5, 0.1, 0.5, 0.05);
        }
    }

    private static void say(Race r, String text, float pitch) {
        r.player.sendSystemMessage(Component.literal(text).withStyle(net.minecraft.ChatFormatting.AQUA), true);
        r.level.playSound(null, r.player.getX(), r.player.getY(), r.player.getZ(), SoundEvents.NOTE_BLOCK_BELL.value(), SoundSource.PLAYERS, 0.8f, pitch);
    }

    private void finish(Race r, String result) {
        if (r.wonTick < 0L) end(r, result);
        clear(r);
    }

    private void clear(Race r) {
        races.remove(r.player.getUUID());
        r.his.forEach(m -> remove(r.level, m.id()));
        r.bot.stopRiding();
        remove(r.level, r.boat.getUUID());
        r.state.peaceful = false;
        r.state.homePos = r.bot.position(); // or she swims back to where she was called
    }

    private static void end(Race r, String result) {
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] RACE_END {} VS {} {}", r.state.botName, r.player.getScoreboardName(), result);
    }

    /** In a chunk that is not loaded now it goes when it loads. */
    private void remove(ServerLevel level, UUID id) {
        own.remove(id);
        Entity e = level.getEntity(id);
        if (e != null) e.discard();
    }

    private static boolean isWater(ServerLevel level, int x, int y, int z) {
        return level.getFluidState(new BlockPos(x, y, z)).is(FluidTags.WATER);
    }

    private static boolean isOpen(ServerLevel level, int x, int y, int z) {
        BlockPos at = new BlockPos(x, y, z);
        return level.isLoaded(at) && isWater(level, x, y, z) && level.getBlockState(at.above()).isAir() && level.getBlockState(at.above(2)).isAir();
    }
}
