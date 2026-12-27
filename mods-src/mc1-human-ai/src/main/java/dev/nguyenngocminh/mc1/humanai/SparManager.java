package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.DamageTypeTags;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Practice duels between one player and one PvP NPC. Nobody dies, nobody else takes part, and the player gets back
 * the health, hunger and effects he had. Runs on the NPC's duel mode; the director brings the NPC and takes it away.
 */
final class SparManager {
    private static final class Spar {
        ServerPlayer player;
        ServerPlayer bot;
        HumanAiState state;
        ServerLevel level;
        Vec3 startPos;
        float health;
        float absorption;
        int food;
        float saturation;
        List<MobEffectInstance> effects;
        long startTick;
        long overTick = -1L; // set once it is over: both rest for a moment
    }

    private final HumanAiManager manager;
    private final Map<UUID, Spar> spars = new ConcurrentHashMap<>(); // by player

    SparManager(HumanAiManager manager) {
        this.manager = manager;
    }

    String check(MinecraftServer server, String playerName) {
        ServerPlayer p = manager.findOnlinePlayer(server, playerName);
        if (p == null || p.isRemoved() || !p.isAlive() || manager.isFakeOrManagedPlayer(p)) return "ERR offline";
        Spar cur = spars.get(p.getUUID());
        if (cur != null && cur.overTick < 0L) return "ERR already";
        if (p.isCreative() || p.isSpectator()) return "ERR gamemode";
        if (!p.onGround() || p.isPassenger() || p.isInWater() || p.isInLava() || p.isOnFire()) return "ERR ground";
        if (manager.isInCombatTicks(p.getUUID(), SparPolicy.COMBAT_BLOCK_TICKS)) return "ERR in_combat";
        for (HumanAiState st : manager.listStates()) {
            if (!st.isCompanion && st.stance == HumanAiState.Stance.HOSTILE && p.getUUID().equals(st.targetUuid)) {
                return "ERR in_combat";
            }
        }
        return "SPAR_READY";
    }

    String start(MinecraftServer server, String botName, String playerName) {
        String ready = check(server, playerName);
        if (!ready.equals("SPAR_READY")) return ready;
        ServerPlayer p = manager.findOnlinePlayer(server, playerName);
        ServerPlayer bot = manager.findOnlinePlayer(server, botName);
        HumanAiState st = manager.getState(botName);
        if (bot == null || st == null || st.isCompanion || bot.level() != p.level() || isSparring(bot)) {
            return "ERR no_opponent";
        }
        if (bot.distanceTo(p) > SparPolicy.START_RANGE) return "ERR too_far"; // he in a cave, the NPC up on the grass
        Spar s = new Spar();
        s.player = p;
        s.bot = bot;
        s.state = st;
        s.level = p.level();
        s.startPos = p.position();
        s.health = p.getHealth();
        s.absorption = p.getAbsorptionAmount();
        s.food = p.getFoodData().getFoodLevel();
        s.saturation = p.getFoodData().getSaturationLevel();
        s.effects = new ArrayList<>();
        for (MobEffectInstance e : p.getActiveEffects()) {
            s.effects.add(new MobEffectInstance(e));
        }
        s.startTick = manager.getServerTick();
        spars.put(p.getUUID(), s);
        st.stanceBeforeDuel = HumanAiState.Stance.PATROL;
        st.targetUuidBeforeDuel = null;
        st.targetNameBeforeDuel = null;
        st.duelMode = true;
        st.targetUuid = p.getUUID();
        st.targetName = p.getScoreboardName();
        st.stance = HumanAiState.Stance.HOSTILE;
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] SPAR_START {} VS {}", st.botName, p.getScoreboardName());
        return "SPAR_STARTED";
    }

    /** Ends the duel of this player, or every duel ("" = all). Answers with the names of the NPCs. */
    String stop(String playerName) {
        List<String> bots = new ArrayList<>();
        for (Spar s : spars.values()) {
            if (s.overTick < 0L && (playerName.isEmpty() || s.player.getScoreboardName().equalsIgnoreCase(playerName))) {
                finish(s, "LEFT", true);
                bots.add(s.state.botName);
            }
        }
        return ("SPAR_STOPPED " + String.join(",", bots)).trim();
    }

    boolean isSparring(Entity e) {
        for (Spar s : spars.values()) {
            if (s.overTick < 0L && (e == s.player || e == s.bot)) return true;
        }
        return false;
    }

    boolean isResting(Entity e) {
        for (Spar s : spars.values()) {
            if (s.overTick >= 0L && (e == s.player || e == s.bot)) return true;
        }
        return false;
    }

    boolean allowDamage(LivingEntity victim, DamageSource source, float amount) {
        if (spars.isEmpty()) return true;
        Entity attacker = source.getEntity();
        if (isResting(victim)) {
            return source.is(DamageTypeTags.BYPASSES_INVULNERABILITY);
        }
        if (attacker != null) {
            Spar rested = spars.get(attacker.getUUID());
            if (rested != null && rested.overTick >= 0L) {
                spars.remove(attacker.getUUID()); // he fights again, so he can be hurt again
            }
        }
        for (Spar s : spars.values()) {
            if (s.overTick < 0L && !SparPolicy.allowsDamage(s.player.getUUID(), s.bot.getUUID(), victim.getUUID(),
                    attacker == null ? null : attacker.getUUID())) {
                return false;
            }
        }
        return true;
    }

    /** True: this was the deadly blow of a practice duel, which ends it. Comes before the check for a totem. */
    boolean endsWithDeadlyBlow(LivingEntity dying, DamageSource source) {
        for (Spar s : spars.values()) {
            if (s.overTick >= 0L) continue;
            if (dying == s.player) {
                finish(s, "LOST", source.getEntity() == s.bot);
                return true;
            }
            if (dying == s.bot) {
                finish(s, "WON", true);
                return true;
            }
        }
        return false;
    }

    void onDisconnect(ServerPlayer player) {
        Spar s = spars.remove(player.getUUID());
        if (s != null && s.overTick < 0L) {
            finish(s, "LEFT", true);
        }
    }

    void tick() {
        long now = manager.getServerTick();
        if (spars.isEmpty() || now % 10L != 0L) return;
        for (Spar s : new ArrayList<>(spars.values())) {
            if (s.overTick >= 0L) {
                if (now - s.overTick >= SparPolicy.REST_TICKS) spars.remove(s.player.getUUID());
            } else if (s.player.isRemoved() || s.player.level() != s.level || s.player.isCreative() || s.player.isSpectator()
                    || s.bot.isRemoved() || manager.getState(s.state.botName) != s.state || !s.state.duelMode
                    || s.bot.distanceTo(s.player) > SparPolicy.LEASH || now - s.startTick >= SparPolicy.MAX_TICKS) {
                // Left the realm or the fight, the NPC was sent away, or neither can win
                finish(s, "LEFT", true);
            }
        }
    }

    private void finish(Spar s, String result, boolean byOpponent) {
        long now = manager.getServerTick();
        s.overTick = now;
        s.state.endDuel();
        s.state.threatTable.clear();
        s.state.mobTargetUuid = null;
        s.bot.setHealth(s.bot.getMaxHealth());

        ServerPlayer p = s.player;
        float health = SparPolicy.healthAfter(result.equals("LOST"), s.health, p.getHealth());
        p.setHealth(health);
        p.removeAllEffects();
        for (MobEffectInstance e : s.effects) {
            int left = SparPolicy.remainingEffectTicks(e.isInfiniteDuration(), e.getDuration(), now - s.startTick);
            if (left != 0) {
                p.addEffect(new MobEffectInstance(
                        e.getEffect(), left, e.getAmplifier(), e.isAmbient(), e.isVisible(), e.showIcon()));
            }
        }
        p.setHealth(health); // again: an effect may have changed his most
        p.setAbsorptionAmount(s.absorption); // given back as it was, not filled up by the effect
        p.getFoodData().setFoodLevel(Math.max(s.food, p.getFoodData().getFoodLevel()));
        p.getFoodData().setSaturation(Math.max(s.saturation, p.getFoodData().getSaturationLevel()));
        p.setAirSupply(p.getMaxAirSupply());
        if (p.level() == s.level && SparPolicy.mustReturnToStart(
                result.equals("LOST"), byOpponent, p.isInLava(), p.fallDistance)) {
            p.stopRiding();
            p.setDeltaMovement(Vec3.ZERO);
            p.teleportTo(s.startPos.x, s.startPos.y, s.startPos.z);
        }
        p.resetFallDistance();
        p.clearFire();
        HumanAiManager.LOGGER.info(String.format(Locale.ROOT, "[MC1-HUMAN-AI] SPAR_END %s VS %s %s",
                s.state.botName, p.getScoreboardName(), result));
    }
}
