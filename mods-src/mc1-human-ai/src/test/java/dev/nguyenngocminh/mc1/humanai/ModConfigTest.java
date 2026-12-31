package dev.nguyenngocminh.mc1.humanai;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Properties;

public final class ModConfigTest {

    private static int checks;

    private static void eq(Object want, Object got, String what) {
        checks++;
        if (!want.equals(got)) throw new AssertionError(what + ": want " + want + ", got " + got);
    }

    public static void main(String[] args) throws Exception {
        List<String> warnings = new ArrayList<>();
        Path dir = Files.createTempDirectory("mod-config-"), file = dir.resolve("config/mc1-human-ai.properties");

        eq(true, ModConfig.read(file, warnings::add).isEmpty(), "first start: defaults");
        Properties written = ModConfig.read(file, warnings::add);
        eq(ModConfig.OPTIONS.size(), written.size(), "every setting is in the new file");
        for (ModConfig.Option o : ModConfig.OPTIONS) eq(o.def(), written.getProperty(o.key()), o.key() + " with its default");
        Map<String, String> defaults = ModConfig.resolve(new Properties(), k -> null, warnings::add);
        eq(defaults, ModConfig.resolve(written, k -> null, warnings::add), "the new file changes nothing");
        eq(List.of(), warnings, "and nothing to complain about");
        eq("false", defaults.get("MC1_PLAYER_MOB_CAPS"), "the game's own spawning unless asked");
        eq("true", defaults.get("MC1_PLAY_TOGETHER"), "friends share");

        Files.writeString(file, "MC1_NPC_EFFECTS = off\nMC1_COMBAT_BARKS=maybe\nMC1_COMBAT_BARK_SECONDS=soon\n"
                + "MC1_AIRSUPPORT_RADIUS=999\nMC1_NAV_BLINK_COOLDOWN_SECONDS=\nMC1_NPC_EFECTS=true\nMC1_COMPANION_PVP=false\n");
        Map<String, String> mine = ModConfig.resolve(ModConfig.read(file, warnings::add),
                Map.of("MC1_COMPANION_PVP", "true", "MC1_NPC_EFFECTS", " ")::get, warnings::add);
        eq("false", mine.get("MC1_NPC_EFFECTS"), "from the file; an empty variable counts as none");
        eq("true", mine.get("MC1_COMPANION_PVP"), "the environment goes first");
        eq("true", mine.get("MC1_COMBAT_BARKS"), "a broken switch");
        eq("20", mine.get("MC1_COMBAT_BARK_SECONDS"), "a broken number");
        eq("40", mine.get("MC1_AIRSUPPORT_RADIUS"), "too much is the most there is");
        eq("5", mine.get("MC1_NAV_BLINK_COOLDOWN_SECONDS"), "an empty line");
        eq(4, warnings.size(), "one warning each: " + warnings);
        for (String key : List.of("MC1_NPC_EFECTS", "MC1_COMBAT_BARKS", "MC1_COMBAT_BARK_SECONDS", "MC1_AIRSUPPORT_RADIUS")) {
            eq(1L, warnings.stream().filter(w -> w.contains(key + " ") || w.contains(key + "=")).count(), key + " is named once");
        }

        warnings.clear();
        eq(true, ModConfig.read(dir, warnings::add).isEmpty(), "a folder in its place");
        eq(1, warnings.size(), "is told, and the server starts");
        System.out.println("PASS: ModConfigTest (" + checks + " assertions)");
    }
}
