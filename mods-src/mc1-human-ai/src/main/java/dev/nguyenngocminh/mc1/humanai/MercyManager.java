package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Mercy for beginners. The director says beforehand whom an NPC would spare (`mercy arm`); only then the blow that
 * leaves him two hearts or none ends the fight. The NPC stands and waits while the director asks for a ransom, then
 * leaves or fights on (`mercy end`). Without a promise nothing here changes the fight; without an answer it leaves.
 */
final class MercyManager {
    private static final class Mercy {
        ServerPlayer player;
        String bot; // the one that beat him
        final Set<String> bots = new LinkedHashSet<>(); // it and those that fought at its side
        long since;
        boolean leaving;
    }

    private final HumanAiManager manager;
    private final Map<UUID, Mercy> mercies = new ConcurrentHashMap<>(); // by player

    MercyManager(HumanAiManager manager) {
        this.manager = manager;
    }

    String arm(String botName, String playerName) {
        HumanAiState st = manager.getState(botName);
        if (st == null || st.isCompanion) return "ERR no_npc";
        st.mercyFor.add(playerName.toLowerCase(Locale.ROOT));
        return "MERCY_ARMED";
    }

    String end(String playerName, boolean leave) {
        for (Mercy m : mercies.values()) {
            if (m.player.getScoreboardName().equalsIgnoreCase(playerName) && !m.leaving) {
                if (leave) leave(m); else fightOn(m);
                return "MERCY_ENDED";
            }
        }
        return "ERR no_mercy";
    }

    /** Called for every wound of a real player. `deadly`: he would die of it now; true then means he lives. */
    boolean spares(ServerPlayer player, DamageSource source, boolean deadly) {
        if (mercies.containsKey(player.getUUID())) return false;
        String name = player.getScoreboardName().toLowerCase(Locale.ROOT);
        Entity attacker = source.getEntity();
        for (HumanAiState st : manager.listStates()) {
            if (!isFoeOf(st, player, name)) continue;
            boolean ownBlow = attacker instanceof ServerPlayer sp && sp.getScoreboardName().equalsIgnoreCase(st.botName);
            boolean itsDoing = MercyPolicy.isItsDoing(ownBlow, attacker != null, source.type().msgId(),
                    st.telemetry.botHitsLanded > 0 ? manager.getServerTick() - st.lastBotHitTick : Long.MAX_VALUE);
            if (MercyPolicy.sparesNow(true, itsDoing, deadly, player.getHealth()) && !manager.isUnresponsive(player, st)) {
                begin(player, name, st);
                return true;
            }
        }
        return false;
    }

    private static boolean isFoeOf(HumanAiState st, ServerPlayer player, String name) {
        return st.mercyFor.contains(name) && fights(st, player);
    }

    private static boolean fights(HumanAiState st, ServerPlayer player) {
        return st.stance == HumanAiState.Stance.HOSTILE && !st.isCompanion && !st.duelMode
                && (player.getUUID().equals(st.targetUuid) || st.threatTable.getThreat(player.getUUID()) > 0.0);
    }

    private void begin(ServerPlayer player, String name, HumanAiState sparer) {
        Mercy m = new Mercy();
        m.player = player;
        m.bot = sparer.botName;
        m.since = manager.getServerTick();
        for (HumanAiState st : manager.listStates()) {
            if (fights(st, player) && MercyPolicy.stops(st.mercyFor.contains(name), st.policy.squadId, sparer.policy.squadId)) {
                m.bots.add(st.key);
                st.sparing = player.getUUID();
                st.pendingBlinkTicks = 0;
                st.mercyFor.remove(name); // once a fight
            }
        }
        player.setHealth(Math.max(player.getHealth(), MercyPolicy.SPARE_HEALTH));
        player.clearFire();
        player.removeEffect(MobEffects.POISON);
        player.removeEffect(MobEffects.WITHER);
        mercies.put(player.getUUID(), m);
        HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] MERCY {} SPARES {}", m.bot, player.getScoreboardName());
    }

    /** Neither side's blows count while the NPC waits or walks off; his own do, unless they were on their way already. */
    boolean allowDamage(LivingEntity victim, DamageSource source) {
        if (mercies.isEmpty() || !(source.getEntity() instanceof ServerPlayer attacker)) return true;
        Mercy spared = mercies.get(victim.getUUID());
        if (spared != null && spared.bots.contains(attacker.getScoreboardName().toLowerCase(Locale.ROOT))) return false;
        if (!(victim instanceof ServerPlayer bot)) return true;
        String key = bot.getScoreboardName().toLowerCase(Locale.ROOT);
        HumanAiState ally = manager.getState(attacker.getScoreboardName());
        UUID side = ally != null && ally.isCompanion ? ally.ownerUuid : attacker.getUUID();
        Mercy m = side == null ? null : mercies.get(side);
        if (m == null || !m.bots.contains(key)) return true;
        return ally == null && MercyPolicy.blowByPlayer(m.leaving, manager.getServerTick() - m.since) != MercyPolicy.Blow.IGNORED;
    }

    /** A person struck an NPC that spares somebody. */
    void onBlow(HumanAiState bot, ServerPlayer by) {
        Mercy own = mercies.get(by.getUUID());
        if (own != null && own.bots.contains(bot.key)) {
            boolean betrayed = own.leaving;
            fightOn(own);
            HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] {} {} BY {}",
                    betrayed ? "MERCY_BETRAYED" : "MERCY_REFUSED", bot.botName, by.getScoreboardName());
        } else if (bot.sparing != null) { // a friend of the spared one: the talk is over, he fights that one now
            Mercy m = mercies.get(bot.sparing);
            if (m != null) {
                m.leaving = true;
                m.since = manager.getServerTick();
                release(m);
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] MERCY_BROKEN {} BY {}", bot.botName, m.player.getScoreboardName());
            }
            bot.sparing = null;
        }
    }

    ServerPlayer sparedBy(HumanAiState bot) {
        Mercy m = bot.sparing == null ? null : mercies.get(bot.sparing);
        return m == null ? null : m.player;
    }

    void tick() {
        if (mercies.isEmpty()) return;
        long now = manager.getServerTick();
        for (Mercy m : new ArrayList<>(mercies.values())) {
            boolean gone = m.player.isRemoved() || !m.player.isAlive();
            if (!m.leaving && (gone || now - m.since >= MercyPolicy.ASK_TICKS)) {
                leave(m);
            }
            if (gone || m.bots.stream().allMatch(b -> manager.getState(b) == null)) {
                mercies.remove(m.player.getUUID());
            }
        }
    }

    private void leave(Mercy m) {
        m.leaving = true;
        m.since = manager.getServerTick();
        release(m);
        for (String key : m.bots) {
            HumanAiState st = manager.getState(key);
            if (st == null || st.stance != HumanAiState.Stance.HOSTILE) continue;
            st.walkingAwayTicks = HpCombatPolicy.WALK_AWAY_TICKS;
            st.walkAwayStartTick = m.since + 1L;
            st.walkAwayTargetName = m.player.getScoreboardName();
            st.walkAwayReason = "mercy";
            if (st.botName.equals(m.bot) && !st.telemetry.reportSent) {
                st.telemetry.reportSent = true;
                HumanAiManager.LOGGER.info("[MC1-HUMAN-AI] MATCH_REPORT {}", st.telemetry.toJson(
                        st.botName, m.player.getScoreboardName(), true, m.since, 0, st.policy.adaptationLevel));
            }
        }
    }

    private void fightOn(Mercy m) {
        mercies.remove(m.player.getUUID());
        release(m);
        for (String key : m.bots) {
            HumanAiState st = manager.getState(key);
            if (st == null) continue;
            st.walkingAwayTicks = 0;
            st.lastBotHitTick = manager.getServerTick();
            st.threatTable.seedIfAbsent(m.player.getUUID(), 1.0);
        }
    }

    private void release(Mercy m) {
        for (String key : m.bots) {
            HumanAiState st = manager.getState(key);
            if (st != null) st.sparing = null;
        }
    }
}
