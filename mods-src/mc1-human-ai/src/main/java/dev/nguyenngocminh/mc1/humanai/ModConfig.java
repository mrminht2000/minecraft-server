package dev.nguyenngocminh.mc1.humanai;

import java.io.IOException;
import java.io.Reader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Properties;
import java.util.function.Consumer;
import java.util.function.Function;

/**
 * All settings of the mod: an environment variable, else the line in {@code config/mc1-human-ai.properties}, else the
 * default. The file is written on the first start and never touched again. Pure Java, read once when the server starts.
 */
public final class ModConfig {

    /** {@code min == max} is a switch, everything else a whole number. */
    record Option(String key, String def, int min, int max, String help) {
        boolean isSwitch() {
            return min == max;
        }
    }

    static final List<Option> OPTIONS = List.of(
            onOff("MC1_PLAY_TOGETHER", true, "Hired NPCs, their chests, villagers and buildings are everybody's; false: each player has his own. The director sends its own value, set it there too."),
            onOff("MC1_BUILD_OWNERSHIP", false, "Only with MC1_PLAY_TOGETHER=false: hired NPCs neither build nor dig close to a Bell another player claimed."),
            onOff("MC1_NPC_CLAIM_GUARD", true, "NPCs change no block and open no chest where the player they work for may not: spawn protection, claims of other mods."),
            onOff("MC1_BRAM_OP_FREE", true, "The builder takes no Emeralds from operators and builds on when materials are missing."),
            onOff("BRAM_CONTRACT_V2", false, "Builders work under a contract with a pay chest. The director sends its own value, set it there too."),
            onOff("MC1_COMPANION_PVP", false, "Hired fighters may fight other players."),
            onOff("MC1_SIGNATURE_MOVES", true, "Strong, announced moves of outlaws and bosses."),
            onOff("MC1_NPC_EFFECTS", true, "Entrance and aura of NPCs, name and health bar of the bosses."),
            onOff("MC1_NPC_IDLE_LIFE", true, "Idle merchants and friendly NPCs stroll, sit and look around while a player is near."),
            onOff("MC1_PLAYER_MOB_CAPS", false, "Changes the game's mob spawning: each player gets a hostile mob cap of his own, so a mob farm keeps working while others are online elsewhere."),
            onOff("MC1_COMBAT_BARKS", true, "NPCs shout during a fight."),
            number("MC1_COMBAT_BARK_SECONDS", 20, 10, 120, "Seconds between two shouts of one NPC."),
            number("MC1_PVP_BLINK_COOLDOWN_PERCENT", 100, 50, 300, "Wait between two teleports of an NPC in a fight; 200 = half as often."),
            number("MC1_NAV_BLINK_COOLDOWN_SECONDS", 5, 2, 30, "Wait between two teleports of an NPC that is stuck outside a fight."),
            number("MC1_AIRSUPPORT_SECONDS", 60, 10, 120, "Optional helicopter (one player, needs the client companion): how long it stays."),
            number("MC1_AIRSUPPORT_RADIUS", 24, 16, 40, "Helicopter: radius of its circle in blocks."),
            number("MC1_AIRSUPPORT_HEIGHT", 18, 12, 40, "Helicopter: height above the ground in blocks."),
            number("MC1_AIRSUPPORT_SPIN_TICKS", 20, 10, 60, "Helicopter: ticks until the gun fires at full speed."));

    private static volatile Map<String, String> values = resolve(new Properties(), System::getenv, warning -> {
    });

    private ModConfig() {
    }

    private static Option onOff(String key, boolean def, String help) {
        return new Option(key, String.valueOf(def), 0, 0, help);
    }

    private static Option number(String key, int def, int min, int max, String help) {
        return new Option(key, String.valueOf(def), min, max, help);
    }

    /** Must run before any class that keeps a setting in a static field is loaded. */
    static void load(Path file, Consumer<String> warn) {
        values = resolve(read(file, warn), System::getenv, warn);
    }

    static boolean on(String key) {
        return Boolean.parseBoolean(get(key));
    }

    static int number(String key) {
        return Integer.parseInt(get(key));
    }

    private static String get(String key) {
        return Objects.requireNonNull(values.get(key), key);
    }

    /** Creates the file when there is none. A file that cannot be read or written never stops the server. */
    static Properties read(Path file, Consumer<String> warn) {
        Properties fromFile = new Properties();
        try {
            if (Files.exists(file)) {
                try (Reader in = Files.newBufferedReader(file)) {
                    fromFile.load(in);
                }
            } else {
                if (file.getParent() != null) Files.createDirectories(file.getParent());
                Files.writeString(file, template());
            }
        } catch (IOException | IllegalArgumentException e) {
            warn.accept("Settings file " + file + " not usable (" + e + "), going on without it");
            return new Properties();
        }
        for (String key : fromFile.stringPropertyNames()) {
            if (OPTIONS.stream().noneMatch(o -> o.key().equals(key))) warn.accept("Unknown setting " + key + " in " + file + " is ignored");
        }
        return fromFile;
    }

    static String template() {
        StringBuilder out = new StringBuilder("""
                # Settings of MC1 Human AI. Read when the server starts.
                # An environment variable of the same name goes before the line here.
                """);
        for (Option o : OPTIONS) {
            out.append("\n# ").append(o.help()).append(o.isSwitch() ? " (true/false)" : " (" + o.min() + "-" + o.max() + ")")
                    .append('\n').append(o.key()).append('=').append(o.def()).append('\n');
        }
        return out.toString();
    }

    static Map<String, String> resolve(Properties file, Function<String, String> env, Consumer<String> warn) {
        Map<String, String> out = new HashMap<>();
        for (Option o : OPTIONS) {
            String raw = env.apply(o.key());
            if (raw == null || raw.isBlank()) raw = file.getProperty(o.key(), "");
            out.put(o.key(), raw.isBlank() ? o.def() : valid(o, raw.trim(), warn));
        }
        return Map.copyOf(out);
    }

    private static String valid(Option o, String raw, Consumer<String> warn) {
        if (o.isSwitch()) {
            switch (raw.toLowerCase(Locale.ROOT)) {
                case "true", "yes", "on", "1" -> {
                    return "true";
                }
                case "false", "no", "off", "0" -> {
                    return "false";
                }
                default -> {
                }
            }
        } else if (raw.matches("-?\\d{1,9}")) {
            int asked = Integer.parseInt(raw);
            int used = Math.max(o.min(), Math.min(o.max(), asked));
            if (used != asked) warn.accept("Setting " + o.key() + "=" + asked + " is outside " + o.min() + "-" + o.max() + ", using " + used);
            return String.valueOf(used);
        }
        // Not the value itself: a line that slipped here from another file may hold a secret
        warn.accept("Setting " + o.key() + " is not " + (o.isSwitch() ? "true or false" : "a whole number") + ", using " + o.def());
        return o.def();
    }
}
