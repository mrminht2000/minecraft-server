package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.ChatFormatting;
import net.minecraft.core.component.DataComponents;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.network.protocol.game.ClientboundSetSubtitleTextPacket;
import net.minecraft.network.protocol.game.ClientboundSetTitleTextPacket;
import net.minecraft.network.protocol.game.ClientboundSetTitlesAnimationPacket;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerBossEvent;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.world.BossEvent;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.equipment.Equippable;
import net.minecraft.world.item.equipment.trim.ArmorTrim;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * How an NPC with a fighting style appears: his own face and clothes instead of plain armour, an entrance, an aura, and for the
 * bosses a name on the screen and a bar with their health. Only looks: nothing here hurts, heals or changes the world.
 */
final class NpcPresence {

    static final boolean ENABLED = !"false".equalsIgnoreCase(System.getenv("MC1_NPC_EFFECTS"));
    private static final double BAR_SEEN_FROM = 48.0;
    private static final int ENTRANCE_TICKS = 30;

    private static final class Look {
        final HumanAiState state;
        ServerBossEvent bar;
        int age;
        boolean fought;
        boolean enraged;

        Look(HumanAiState state) {
            this.state = state;
        }
    }

    private final HumanAiManager manager;
    private final Map<String, Look> looks = new HashMap<>();

    NpcPresence(HumanAiManager manager) {
        this.manager = manager;
    }

    void tick(MinecraftServer server) {
        for (HumanAiState st : manager.listStates()) {
            Look look = looks.get(st.key);
            if (look == null || look.state != st) {
                if (look != null) hideBar(look);
                look = new Look(st);
                looks.put(st.key, look);
            }
        }
        looks.values().removeIf(look -> {
            if (manager.getState(look.state.botName) == look.state) return false;
            hideBar(look);
            return true;
        });
        for (Look look : looks.values()) {
            ServerPlayer bot = manager.findOnlinePlayer(server, look.state.botName);
            if (bot == null || !bot.isAlive()) continue;
            if (look.age % 20 == 0) dress(bot, look.state);
            if (ENABLED) show(bot, look);
            look.age++;
        }
    }

    private void show(ServerPlayer bot, Look look) {
        NpcTheme theme = NpcTheme.of(look.state.key);
        boolean outlaw = !look.state.isCompanion && look.state.stance != HumanAiState.Stance.PATROL && !look.state.duelMode;
        if (outlaw && look.age < ENTRANCE_TICKS) entrance(bot, theme, look.age);
        boolean fights = outlaw && look.state.stance == HumanAiState.Stance.HOSTILE && look.state.walkingAwayTicks == 0 && !look.state.surrendered;
        if (!fights) {
            hideBar(look);
            look.fought = look.fought && look.state.stance == HumanAiState.Stance.HOSTILE;
            if (outlaw && theme.isBoss() && look.age % 6 == 0) aura(bot, theme, look, false);
            return;
        }
        float share = bot.getHealth() / Math.max(1.0f, bot.getMaxHealth());
        if (theme.isBoss()) {
            if (!look.fought) announce(bot, theme);
            bar(bot, theme, look, share);
        }
        look.fought = true;
        if (share > 0.7f) look.enraged = false;
        if (share <= 0.5f && !look.enraged) {
            look.enraged = true;
            rage(bot, theme);
        }
        if (look.age % (theme.isBoss() ? 3 : 6) == 0) aura(bot, theme, look, look.enraged);
    }

    // ------------------------------------------------------------------ clothes

    /** Armour covers the skin, so it protects without being drawn. The boots stay: they show the metal, and carry his trim. */
    private static void dress(ServerPlayer bot, HumanAiState state) {
        for (EquipmentSlot slot : new EquipmentSlot[]{EquipmentSlot.HEAD, EquipmentSlot.CHEST, EquipmentSlot.LEGS}) {
            ItemStack worn = bot.getItemBySlot(slot);
            Equippable how = worn.isEmpty() || worn.is(net.minecraft.world.item.Items.ELYTRA) ? null : worn.get(DataComponents.EQUIPPABLE);
            if (how != null && how.assetId().isPresent()) worn.set(DataComponents.EQUIPPABLE, Equippable.builder(slot).build());
        }
        ItemStack boots = bot.getItemBySlot(EquipmentSlot.FEET);
        if (boots.isEmpty() || boots.has(DataComponents.TRIM) || !boots.has(DataComponents.EQUIPPABLE)) return;
        NpcTheme theme = NpcTheme.of(state.key);
        var all = bot.level().registryAccess();
        boots.set(DataComponents.TRIM, new ArmorTrim(all.lookupOrThrow(Registries.TRIM_MATERIAL).getOrThrow(theme.metal()),
                all.lookupOrThrow(Registries.TRIM_PATTERN).getOrThrow(theme.pattern())));
    }

    // ------------------------------------------------------------------ entrance

    private void entrance(ServerPlayer bot, NpcTheme theme, int age) {
        ServerLevel level = bot.level();
        Vec3 at = bot.position();
        double part = age / (double) ENTRANCE_TICKS;
        boolean boss = theme.isBoss();
        if (age == 0) {
            MoveFx.sound(level, at, theme.voice(), boss ? 2.0f : 1.0f, boss ? 0.8f : 1.1f);
            MoveFx.sound(level, at, SoundEvents.PORTAL_TRIGGER, 0.5f, 1.8f);
        }
        if (age < 20) { // rings close in on the place, a spiral grows
            MoveFx.ring(level, at, (boss ? 5.0 : 3.0) * (1.0 - part) + 0.4, theme.main());
            MoveFx.points(level, at, MoveShapes.helix(boss ? 1.4 : 0.9, (boss ? 5.0 : 3.0) * part + 0.4, 1.0, age * 0.4, boss ? 4 : 2, 9), MoveFx.dust(theme.color(), boss ? 1.8f : 1.2f));
            if (boss) MoveFx.implode(level, at.add(0, 1.2, 0), theme.spark(), 4.0, 14, 0.25);
        }
        if (age != 20) return;
        MoveFx.flash(level, at.add(0, 1, 0), theme.color());
        MoveFx.shockwave(level, at, theme.main(), boss ? 48 : 26, boss ? 0.6 : 0.35);
        MoveFx.shockwave(level, at, ParticleTypes.CLOUD, boss ? 36 : 18, boss ? 0.45 : 0.25);
        MoveFx.burst(level, at.add(0, 1.2, 0), theme.spark(), boss ? 60 : 24, 0.4);
        MoveFx.sound(level, at, SoundEvents.GENERIC_EXPLODE, boss ? 1.5f : 0.6f, 1.4f);
        if (theme.lightning()) manager.getSignatures().lightning(level, at);
    }

    private static void announce(ServerPlayer bot, NpcTheme theme) {
        Component name = Component.literal(theme.title()).withStyle(s -> s.withColor(theme.color()).withBold(true));
        Component second = Component.literal(theme.second()).withStyle(ChatFormatting.GRAY, ChatFormatting.ITALIC);
        for (ServerPlayer p : bot.level().players()) {
            if (p.distanceTo(bot) > BAR_SEEN_FROM) continue;
            p.connection.send(new ClientboundSetTitlesAnimationPacket(8, 40, 16));
            p.connection.send(new ClientboundSetSubtitleTextPacket(second));
            p.connection.send(new ClientboundSetTitleTextPacket(name));
        }
        MoveFx.sound(bot.level(), bot.position(), theme.voice(), 2.0f, 0.7f);
    }

    private static void rage(ServerPlayer bot, NpcTheme theme) {
        ServerLevel level = bot.level();
        Vec3 at = bot.position();
        MoveFx.flash(level, at.add(0, 1, 0), theme.color());
        MoveFx.shockwave(level, at, theme.main(), theme.isBoss() ? 50 : 24, 0.5);
        MoveFx.burst(level, at.add(0, 1.2, 0), theme.main(), theme.isBoss() ? 60 : 20, 0.35);
        MoveFx.sound(level, at, SoundEvents.RAVAGER_ROAR, 2.0f, theme.isBoss() ? 0.6f : 1.0f);
        if (theme.lightning() && theme.isBoss()) MoveFx.sound(level, at, SoundEvents.LIGHTNING_BOLT_THUNDER, 2.0f, 1.0f);
    }

    // ------------------------------------------------------------------ aura

    private static void aura(ServerPlayer bot, NpcTheme theme, Look look, boolean raging) {
        ServerLevel level = bot.level();
        Vec3 at = bot.position();
        double turn = look.age * 0.16;
        for (int i = 0; i < 2; i++) { // two motes circle him, up and down
            double a = turn + Math.PI * i, up = 1.1 + 0.6 * Math.sin(turn * 0.7 + i);
            Vec3 mote = at.add(Math.cos(a) * 0.85, up, Math.sin(a) * 0.85);
            MoveFx.at(level, MoveFx.dust(theme.color(), 1.2f), mote, 1, 0, 0);
            if (theme.isBoss()) MoveFx.at(level, theme.main(), mote, 1, 0.02, 0.005);
        }
        if (raging) MoveFx.at(level, theme.main(), at.add(0, 0.2, 0), theme.isBoss() ? 4 : 2, 0.35, 0.02);
        if (!theme.isBoss()) return;
        if (look.age % 6 == 0 && !bot.isPassenger()) {
            MoveFx.points(level, at, MoveShapes.wings(bot.getYRot(), Math.sin(look.age * 0.12), raging ? 2.3 : 1.7), MoveFx.dust(theme.color(), raging ? 1.5f : 1.1f));
        }
        if (look.age % 24 == 0) MoveFx.ring(level, at, 1.3, theme.spark());
    }

    // ------------------------------------------------------------------ the bar

    private static void bar(ServerPlayer bot, NpcTheme theme, Look look, float share) {
        if (look.bar == null) {
            look.bar = new ServerBossEvent(UUID.randomUUID(), Component.literal(theme.title() + ", " + theme.second()).withStyle(s -> s.withColor(theme.color())),
                    theme.bar(), BossEvent.BossBarOverlay.NOTCHED_10);
        }
        look.bar.setProgress(Math.clamp(share, 0.0f, 1.0f));
        if (look.age % 10 != 0) return;
        List<ServerPlayer> gone = new ArrayList<>(look.bar.getPlayers());
        for (ServerPlayer p : bot.level().players()) {
            if (p.distanceTo(bot) > BAR_SEEN_FROM || p instanceof carpet.patches.EntityPlayerMPFake) continue;
            gone.remove(p);
            if (!look.bar.getPlayers().contains(p)) look.bar.addPlayer(p);
        }
        gone.forEach(look.bar::removePlayer);
    }

    private static void hideBar(Look look) {
        if (look.bar == null) return;
        look.bar.removeAllPlayers();
        look.bar = null;
    }
}
