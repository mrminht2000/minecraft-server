package dev.nguyenngocminh.mc1.reconnect;

import com.google.inject.Inject;
import com.velocitypowered.api.event.Subscribe;
import com.velocitypowered.api.event.player.KickedFromServerEvent;
import com.velocitypowered.api.event.proxy.ProxyInitializeEvent;
import com.velocitypowered.api.plugin.Plugin;
import com.velocitypowered.api.proxy.ConnectionRequestBuilder;
import com.velocitypowered.api.proxy.Player;
import com.velocitypowered.api.proxy.ProxyServer;
import com.velocitypowered.api.proxy.server.RegisteredServer;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.slf4j.Logger;

import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Zero-Disconnect Velocity Auto-Reconnect Plugin for MC1 (Valoria).
 *
 * When backend server `mc1` restarts during CI/CD updates:
 * 1. Catches unexpected disconnect / shutdown kicks from `mc1` and seamlessly
 *    transfers players into the ultra-lightweight PicoLimbo `limbo` server.
 * 2. Preserves real Whitelist / Ban / Outdated-Client rejections (never bypasses whitelist!).
 * 3. Polls `mc1` every 2 seconds ONLY when players are waiting in `limbo`, and
 *    automatically pulls everyone right back to `mc1` as soon as it is ready.
 */
@Plugin(
        id = "mc1-velocity-reconnect",
        name = "MC1 Velocity Auto-Reconnect",
        version = "1.0.0",
        description = "Seamless Limbo fallback and automatic reconnect for MC1 Valoria",
        authors = {"mrminht2000"}
)
public final class Mc1ReconnectPlugin {

    private static final String MAIN_SERVER = "mc1";
    private static final String LIMBO_SERVER = "limbo";

    private static final List<String> HARD_REJECT_KEYWORDS = List.of(
            "whitelist",
            "white-list",
            "banned",
            "ban ",
            "outdated",
            "incompatible",
            "already connected",
            "duplicate",
            "kicked by an operator",
            "invalid session",
            "not allowed"
    );

    private final ProxyServer proxy;
    private final Logger logger;
    private final AtomicInteger consecutivePingsOk = new AtomicInteger(0);
    private final Set<UUID> reconnecting = ConcurrentHashMap.newKeySet();

    @Inject
    public Mc1ReconnectPlugin(ProxyServer proxy, Logger logger) {
        this.proxy = proxy;
        this.logger = logger;
    }

    @Subscribe
    public void onProxyInit(ProxyInitializeEvent event) {
        proxy.getScheduler()
                .buildTask(this, this::pollLimboAndReconnect)
                .repeat(2, TimeUnit.SECONDS)
                .schedule();
        logger.info("[MC1-RECONNECT] Auto-Reconnect initialized (main='{}', limbo='{}').", MAIN_SERVER, LIMBO_SERVER);
    }

    @Subscribe
    public void onKickedFromServer(KickedFromServerEvent event) {
        if (!MAIN_SERVER.equalsIgnoreCase(event.getServer().getServerInfo().getName())) {
            return;
        }
        Optional<RegisteredServer> limboOpt = proxy.getServer(LIMBO_SERVER);
        if (limboOpt.isEmpty()) {
            return;
        }

        String plainReason = event.getServerKickReason()
                .map(c -> PlainTextComponentSerializer.plainText().serialize(c))
                .orElse("")
                .trim();
        String lowerReason = plainReason.toLowerCase(Locale.ROOT);

        // Security guard: NEVER bypass Whitelist, Ban, or Version rejections!
        for (String kw : HARD_REJECT_KEYWORDS) {
            if (lowerReason.contains(kw)) {
                return;
            }
        }

        // Redirect cleanly to Limbo so the player NEVER sees "Connection Lost"!
        Player player = event.getPlayer();
        consecutivePingsOk.set(0);
        Component notice = Component.text("✦ ", NamedTextColor.AQUA)
                .append(Component.text("Valoria is updating — holding you in Sanctuary and reconnecting automatically!", NamedTextColor.GOLD));
        event.setResult(KickedFromServerEvent.RedirectPlayer.create(limboOpt.get(), notice));
        logger.info("[MC1-RECONNECT] Redirected {} to '{}' (reason='{}')",
                player.getUsername(), LIMBO_SERVER, plainReason.isEmpty() ? "server restart" : plainReason);
    }

    private void pollLimboAndReconnect() {
        Optional<RegisteredServer> limboOpt = proxy.getServer(LIMBO_SERVER);
        Optional<RegisteredServer> mainOpt = proxy.getServer(MAIN_SERVER);
        if (limboOpt.isEmpty() || mainOpt.isEmpty()) {
            return;
        }

        Collection<Player> waiting = limboOpt.get().getPlayersConnected();
        if (waiting.isEmpty()) {
            consecutivePingsOk.set(0);
            return;
        }

        RegisteredServer main = mainOpt.get();
        main.ping().whenComplete((ping, err) -> {
            if (err != null || ping == null) {
                consecutivePingsOk.set(0);
                Component bar = Component.text("✦ Valoria is restarting — waiting for world to boot... ✦", NamedTextColor.AQUA);
                for (Player p : waiting) {
                    p.sendActionBar(bar);
                }
                return;
            }

            // Wait 1 extra 2s cycle after first ping success so Fabric chunks/mods are 100% ready
            int okCount = consecutivePingsOk.incrementAndGet();
            if (okCount < 2) {
                Component bar = Component.text("✦ Valoria is almost ready — preparing portal... ✦", NamedTextColor.GREEN);
                for (Player p : waiting) {
                    p.sendActionBar(bar);
                }
                return;
            }

            for (Player player : waiting) {
                if (!reconnecting.add(player.getUniqueId())) {
                    continue;
                }
                player.sendMessage(
                        Component.text("✦ ", NamedTextColor.AQUA)
                                .append(Component.text("Valoria is back online! Returning you to the realm...", NamedTextColor.GREEN))
                );
                player.createConnectionRequest(main).connect().whenComplete((result, connErr) -> {
                    reconnecting.remove(player.getUniqueId());
                    if (connErr != null || result == null) {
                        return;
                    }
                    if (result.getStatus() == ConnectionRequestBuilder.Status.SERVER_DISCONNECTED) {
                        String reason = result.getReasonComponent()
                                .map(c -> PlainTextComponentSerializer.plainText().serialize(c))
                                .orElse("")
                                .toLowerCase(Locale.ROOT);
                        for (String kw : HARD_REJECT_KEYWORDS) {
                            if (reason.contains(kw)) {
                                // Player joined while mc1 was offline and is actually NOT whitelisted -> disconnect cleanly
                                player.disconnect(result.getReasonComponent().orElse(
                                        Component.text("You are not whitelisted on this server.", NamedTextColor.RED)
                                ));
                                return;
                            }
                        }
                    }
                });
            }
        });
    }
}
