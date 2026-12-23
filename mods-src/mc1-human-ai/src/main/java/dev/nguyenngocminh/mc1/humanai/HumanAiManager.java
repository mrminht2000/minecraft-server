package dev.nguyenngocminh.mc1.humanai;

import carpet.fakes.ServerPlayerInterface;
import carpet.patches.EntityPlayerMPFake;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.phys.Vec3;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Manages all active human-like AI Fake Players, tick loop, instant self-defense
 * provocation hooks, and loot-safe death handling.
 */
public final class HumanAiManager {

    public static final Logger LOGGER = LoggerFactory.getLogger("mc1-human-ai");

    private static final class TrackedBubble {
        final String hostKey;
        final String bubbleTag;
        UUID bubbleUuid;
        int remainingTicks;

        TrackedBubble(String hostKey, String bubbleTag, UUID bubbleUuid, int remainingTicks) {
            this.hostKey = hostKey;
            this.bubbleTag = bubbleTag;
            this.bubbleUuid = bubbleUuid;
            this.remainingTicks = remainingTicks;
        }
    }

    private final Map<String, HumanAiState> active = new ConcurrentHashMap<>();
    private final Map<String, TrackedBubble> bubbles = new ConcurrentHashMap<>();

    public HumanAiState attach(ServerPlayer bot, CombatStyle style, HumanAiState.Stance stance, Vec3 homePos) {
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        HumanAiState state = new HumanAiState(
                bot.getScoreboardName(),
                style,
                stance,
                homePos != null ? homePos : bot.position(),
                bot.getYRot(),
                bot.getXRot()
        );
        active.put(key, state);
        LOGGER.info("[MC1-HUMAN-AI] ATTACHED {} style={} stance={} home=({},{},{})",
                bot.getScoreboardName(), style.name(), stance.name(),
                Math.round(state.homePos.x), Math.round(state.homePos.y), Math.round(state.homePos.z));
        return state;
    }

    public boolean setStance(ServerPlayer bot, HumanAiState.Stance stance, ServerPlayer target) {
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null) {
            return false;
        }
        state.stance = stance;
        if (target != null) {
            state.targetUuid = target.getUUID();
            state.targetName = target.getScoreboardName();
        } else if (stance != HumanAiState.Stance.HOSTILE) {
            state.targetUuid = null;
            state.targetName = null;
        }
        LOGGER.info("[MC1-HUMAN-AI] STANCE {} -> {} target={}",
                bot.getScoreboardName(), stance.name(), target != null ? target.getScoreboardName() : "none");
        return true;
    }

    public boolean detach(MinecraftServer server, String name) {
        String key = name.toLowerCase(Locale.ROOT);
        HumanAiState removed = active.remove(key);
        ServerPlayer bot = findOnlinePlayer(server, name);
        if (bot instanceof ServerPlayerInterface spi) {
            spi.getActionPack().stopAll();
        }
        if (removed != null) {
            LOGGER.info("[MC1-HUMAN-AI] DETACHED {}", removed.botName);
            return true;
        }
        return false;
    }

    public HumanAiState getState(String name) {
        if (name == null) return null;
        return active.get(name.toLowerCase(Locale.ROOT));
    }

    public Collection<HumanAiState> listStates() {
        return new ArrayList<>(active.values());
    }

    public boolean isFakeOrManagedPlayer(ServerPlayer player) {
        if (player instanceof EntityPlayerMPFake) {
            return true;
        }
        String lower = player.getScoreboardName().toLowerCase(Locale.ROOT);
        return active.containsKey(lower) || lower.equals("aetherion");
    }

    /**
     * Case-insensitive online player lookup (Carpet normalizes some fake player casings).
     */
    public ServerPlayer findOnlinePlayer(MinecraftServer server, String name) {
        if (server == null || name == null || name.isBlank()) {
            return null;
        }
        ServerPlayer exact = server.getPlayerList().getPlayerByName(name);
        if (exact != null) {
            return exact;
        }
        String target = name.toLowerCase(Locale.ROOT);
        for (ServerPlayer p : server.getPlayerList().getPlayers()) {
            if (p.getScoreboardName().toLowerCase(Locale.ROOT).equals(target)) {
                return p;
            }
        }
        return null;
    }

    /**
     * Track a floating minecraft:text_display chat bubble at 20 TPS above a Fake Player
     * or tagged Villager NPC, automatically discarding it on expiry or host death.
     */
    public boolean trackBubble(MinecraftServer server, String hostKey, String bubbleTag, int durationTicks) {
        String key = hostKey.toLowerCase(Locale.ROOT);
        // Discard any previous bubble attached to the same NPC so bubbles never overlap
        TrackedBubble prev = bubbles.remove(key);
        if (prev != null) {
            discardBubbleEntity(server, prev.bubbleUuid, prev.bubbleTag);
        }
        Entity bubble = findEntityByTag(server, bubbleTag);
        if (bubble == null) {
            return false;
        }
        int clampedTicks = Math.clamp(durationTicks, 20, 400);
        TrackedBubble tb = new TrackedBubble(hostKey, bubbleTag, bubble.getUUID(), clampedTicks);
        bubbles.put(key, tb);
        // Immediately position above host on tick 0
        Entity host = findHostEntity(server, hostKey);
        if (host != null && host.level() == bubble.level()) {
            bubble.setPos(host.getX(), host.getY() + host.getBbHeight() + 0.52, host.getZ());
        }
        return true;
    }

    private Entity findHostEntity(MinecraftServer server, String hostKey) {
        ServerPlayer player = findOnlinePlayer(server, hostKey);
        if (player != null) {
            return player;
        }
        return findEntityByTag(server, hostKey);
    }

    private Entity findEntityByTag(MinecraftServer server, String tag) {
        for (ServerLevel level : server.getAllLevels()) {
            for (Entity e : level.getAllEntities()) {
                if (!e.isRemoved() && e.entityTags().contains(tag)) {
                    return e;
                }
            }
        }
        return null;
    }

    private Entity findEntityByUuid(MinecraftServer server, UUID uuid) {
        if (uuid == null) return null;
        for (ServerLevel level : server.getAllLevels()) {
            Entity e = level.getEntity(uuid);
            if (e != null && !e.isRemoved()) {
                return e;
            }
        }
        return null;
    }

    private void discardBubbleEntity(MinecraftServer server, UUID uuid, String tag) {
        Entity byUuid = findEntityByUuid(server, uuid);
        if (byUuid != null) {
            byUuid.discard();
        }
        if (tag != null && !tag.isBlank()) {
            for (ServerLevel level : server.getAllLevels()) {
                for (Entity e : level.getAllEntities()) {
                    if (!e.isRemoved() && e.entityTags().contains(tag)) {
                        e.discard();
                    }
                }
            }
        }
    }

    private void tickBubbles(MinecraftServer server) {
        if (bubbles.isEmpty()) {
            return;
        }
        for (String key : new ArrayList<>(bubbles.keySet())) {
            TrackedBubble tb = bubbles.get(key);
            if (tb == null) continue;
            tb.remainingTicks--;
            Entity bubble = findEntityByUuid(server, tb.bubbleUuid);
            if (bubble == null || bubble.isRemoved()) {
                bubbles.remove(key);
                continue;
            }
            Entity host = findHostEntity(server, tb.hostKey);
            if (tb.remainingTicks <= 0 || host == null || host.isRemoved() || !host.isAlive() || host.level() != bubble.level()) {
                bubble.discard();
                bubbles.remove(key);
                continue;
            }
            bubble.setPos(host.getX(), host.getY() + host.getBbHeight() + 0.52, host.getZ());
        }
    }

    /**
     * Called at 20 TPS from ServerTickEvents.END_SERVER_TICK.
     */
    public void tick(MinecraftServer server) {
        tickBubbles(server);
        if (active.isEmpty()) {
            return;
        }
        for (String key : new ArrayList<>(active.keySet())) {
            HumanAiState state = active.get(key);
            if (state == null) {
                continue;
            }
            ServerPlayer bot = findOnlinePlayer(server, state.botName);
            if (bot == null || bot.isRemoved()) {
                active.remove(key);
                continue;
            }
            try {
                HumanAiController.tickBot(bot, state, this);
            } catch (Exception ex) {
                LOGGER.warn("[MC1-HUMAN-AI] Tick error for {}: {}", state.botName, ex.toString());
            }
        }
    }

    /**
     * Instant self-defense hook: if ANY real player hits an attached Fake Player,
     * immediately escalate to HOSTILE targeting the attacker and emit a structured log line
     * for ai-director (<150ms latency, no polling delay!).
     */
    public void onAfterDamage(LivingEntity entity, DamageSource source, float baseDamage, float damageTaken, boolean blocked) {
        if (!(entity instanceof ServerPlayer bot)) {
            return;
        }
        if (damageTaken <= 0.0f && !blocked) {
            return;
        }
        HumanAiState state = active.get(bot.getScoreboardName().toLowerCase(Locale.ROOT));
        if (state == null) {
            return;
        }
        Entity attacker = source.getEntity();
        if (!(attacker instanceof ServerPlayer playerAttacker) || isFakeOrManagedPlayer(playerAttacker)) {
            return;
        }
        if (playerAttacker.isCreative() || playerAttacker.isSpectator()) {
            return;
        }

        HumanAiState.Stance oldStance = state.stance;
        state.targetUuid = playerAttacker.getUUID();
        state.targetName = playerAttacker.getScoreboardName();
        if (oldStance != HumanAiState.Stance.HOSTILE) {
            state.stance = HumanAiState.Stance.HOSTILE;
            LOGGER.info("[MC1-HUMAN-AI] PROVOKED {} BY {} FROM {}",
                    state.botName, playerAttacker.getScoreboardName(), oldStance.name());
        }
    }

    /**
     * Runs right BEFORE EntityPlayerMPFake.die() drops items or Graves creates a tombstone.
     * Clears the Fake Player's full-durability inventory so ai-director's rare battle-worn
     * randomized loot table controls exact drops (preventing gear farming exploits!).
     */
    public boolean onAllowDeath(LivingEntity entity, DamageSource source, float damageAmount) {
        if (!(entity instanceof ServerPlayer bot)) {
            return true;
        }
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        HumanAiState state = active.remove(key);
        if (state == null) {
            return true;
        }

        String killer = "unknown";
        Entity src = source.getEntity();
        if (src instanceof ServerPlayer kp && !isFakeOrManagedPlayer(kp)) {
            killer = kp.getScoreboardName();
        } else if (state.targetName != null && !state.targetName.isBlank()) {
            killer = state.targetName;
        }

        // Prevent vanilla/Graves from dropping full-durability enchanted NPC loadout
        bot.getInventory().clearContent();
        if (bot instanceof ServerPlayerInterface spi) {
            spi.getActionPack().stopAll();
        }

        LOGGER.info("[MC1-HUMAN-AI] KILLED {} BY {}", state.botName, killer);
        return true;
    }
}
