package dev.nguyenngocminh.mc1.humanai;

import com.google.common.collect.ImmutableMultimap;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.mojang.authlib.GameProfile;
import com.mojang.authlib.properties.Property;
import com.mojang.authlib.properties.PropertyMap;

import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

/**
 * The skins of the NPCs, signed by Mojang once and kept in this jar (mc1-npc-skins.json, made by scripts/pack-npc-skins.py).
 * An NPC has his skin from the first moment, and no service outside is asked for it.
 */
public final class NpcSkins {

    private static final Map<String, Property> SKINS = load();

    private NpcSkins() {
    }

    private static Map<String, Property> load() {
        Map<String, Property> out = new HashMap<>();
        try (var in = NpcSkins.class.getResourceAsStream("/mc1-npc-skins.json")) {
            JsonObject all = JsonParser.parseReader(new InputStreamReader(in, StandardCharsets.UTF_8)).getAsJsonObject();
            for (String name : all.keySet()) {
                JsonObject skin = all.getAsJsonObject(name);
                out.put(name.toLowerCase(Locale.ROOT), new Property("textures", skin.get("value").getAsString(), skin.get("signature").getAsString()));
            }
        } catch (Exception ex) {
            HumanAiManager.LOGGER.error("[MC1-HUMAN-AI] NPC skins not readable, they look like anybody: {}", ex.toString());
        }
        return out;
    }

    /** The profile of an NPC with his skin; null for anybody else. */
    public static GameProfile profile(UUID id, String name) {
        Property skin = SKINS.get(name.toLowerCase(Locale.ROOT));
        return skin == null ? null : new GameProfile(id, name, new PropertyMap(ImmutableMultimap.of("textures", skin)));
    }
}
