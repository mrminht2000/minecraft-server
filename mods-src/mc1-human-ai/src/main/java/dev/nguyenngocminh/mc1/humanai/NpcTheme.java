package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.Holder;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.resources.ResourceKey;
import net.minecraft.sounds.SoundEvent;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.world.BossEvent;
import net.minecraft.world.item.equipment.trim.TrimMaterial;
import net.minecraft.world.item.equipment.trim.TrimMaterials;
import net.minecraft.world.item.equipment.trim.TrimPattern;
import net.minecraft.world.item.equipment.trim.TrimPatterns;

import java.util.Map;

/** How the power of an outlaw looks and sounds. `title` is set for the bosses only: name above the fight, wings, a longer entrance. */
record NpcTheme(int color, ParticleOptions main, ParticleOptions spark, SoundEvent voice, boolean lightning,
                ResourceKey<TrimMaterial> metal, ResourceKey<TrimPattern> pattern, String title, String second, BossEvent.BossBarColor bar) {

    private static NpcTheme of(int color, ParticleOptions main, ParticleOptions spark, SoundEvent voice, ResourceKey<TrimMaterial> metal, ResourceKey<TrimPattern> pattern) {
        return new NpcTheme(color, main, spark, voice, false, metal, pattern, null, null, BossEvent.BossBarColor.WHITE);
    }

    private NpcTheme boss(String title, String second, BossEvent.BossBarColor bar) {
        return new NpcTheme(color, main, spark, voice, lightning, metal, pattern, title, second, bar);
    }

    private NpcTheme withLightning() {
        return new NpcTheme(color, main, spark, voice, true, metal, pattern, title, second, bar);
    }

    boolean isBoss() {
        return title != null;
    }

    private static final NpcTheme PLAIN = of(0xC8C8D2, ParticleTypes.CRIT, ParticleTypes.CLOUD, sound(SoundEvents.RAVAGER_ROAR), TrimMaterials.IRON, TrimPatterns.SENTRY);

    private static final Map<String, NpcTheme> ALL = Map.ofEntries(
            Map.entry("kaelen", of(0xFFC45A, ParticleTypes.SOUL_FIRE_FLAME, ParticleTypes.END_ROD, sound(SoundEvents.WITHER_SPAWN), TrimMaterials.GOLD, TrimPatterns.SILENCE)
                    .withLightning().boss("Sir Kaelen", "the Fallen Oathbreaker", BossEvent.BossBarColor.YELLOW)),
            Map.entry("ignis", of(0xFF5A14, ParticleTypes.FLAME, ParticleTypes.LAVA, sound(SoundEvents.WITHER_SPAWN), TrimMaterials.RESIN, TrimPatterns.RIB)
                    .boss("Ignis", "Sovereign of Embers", BossEvent.BossBarColor.RED)),
            Map.entry("valkyr", of(0xB46CFF, ParticleTypes.REVERSE_PORTAL, ParticleTypes.END_ROD, sound(SoundEvents.END_PORTAL_SPAWN), TrimMaterials.AMETHYST, TrimPatterns.EYE)
                    .boss("Valkyr", "Phantom of the Outer Isles", BossEvent.BossBarColor.PINK)),
            Map.entry("malrec", of(0x6A1EC8, ParticleTypes.WITCH, ParticleTypes.REVERSE_PORTAL, sound(SoundEvents.ENDER_DRAGON_GROWL), TrimMaterials.AMETHYST, TrimPatterns.SPIRE)
                    .withLightning().boss("Lord Malrec", "Void Sovereign", BossEvent.BossBarColor.PURPLE)),
            Map.entry("garrett", of(0x5B5B66, ParticleTypes.SMOKE, ParticleTypes.CRIT, sound(SoundEvents.FIRECHARGE_USE), TrimMaterials.COPPER, TrimPatterns.WAYFINDER)),
            Map.entry("riven", of(0x3C4A78, ParticleTypes.SMOKE, ParticleTypes.CRIT, sound(SoundEvents.RAVAGER_ROAR), TrimMaterials.LAPIS, TrimPatterns.RAISER)),
            Map.entry("vexia", of(0x9A4CC8, ParticleTypes.WITCH, ParticleTypes.CRIT, sound(SoundEvents.ILLUSIONER_MIRROR_MOVE), TrimMaterials.AMETHYST, TrimPatterns.VEX)),
            Map.entry("malakor", of(0xFF7828, ParticleTypes.FLAME, ParticleTypes.LAVA, sound(SoundEvents.BLAZE_SHOOT), TrimMaterials.REDSTONE, TrimPatterns.SNOUT)),
            Map.entry("vanguard", of(0xDCE6F0, ParticleTypes.CLOUD, ParticleTypes.CRIT, sound(SoundEvents.RAVAGER_ROAR), TrimMaterials.IRON, TrimPatterns.HOST)),
            Map.entry("duskshot", of(0x5A6496, ParticleTypes.SMOKE, ParticleTypes.CRIT, sound(SoundEvents.ILLUSIONER_MIRROR_MOVE), TrimMaterials.LAPIS, TrimPatterns.WILD)),
            Map.entry("acolyte", of(0xFFF0B4, ParticleTypes.END_ROD, ParticleTypes.HAPPY_VILLAGER, sound(SoundEvents.BEACON_ACTIVATE), TrimMaterials.GOLD, TrimPatterns.WARD)),
            Map.entry("morrigan", of(0x7A1E5A, ParticleTypes.WITCH, ParticleTypes.SOUL, sound(SoundEvents.EVOKER_PREPARE_SUMMON), TrimMaterials.AMETHYST, TrimPatterns.VEX)),
            Map.entry("corvus", of(0x78B4FF, ParticleTypes.ELECTRIC_SPARK, ParticleTypes.CLOUD, sound(SoundEvents.RAVAGER_ROAR), TrimMaterials.LAPIS, TrimPatterns.BOLT).withLightning()),
            Map.entry("thalassa", of(0x1EA0C8, ParticleTypes.SPLASH, ParticleTypes.NAUTILUS, sound(SoundEvents.CONDUIT_ACTIVATE), TrimMaterials.DIAMOND, TrimPatterns.TIDE)),
            Map.entry("zahir", of(0xE6B450, ParticleTypes.CLOUD, ParticleTypes.CRIT, sound(SoundEvents.BREEZE_WHIRL), TrimMaterials.GOLD, TrimPatterns.DUNE)),
            Map.entry("bjorn", of(0xB4E6FF, ParticleTypes.SNOWFLAKE, ParticleTypes.CLOUD, sound(SoundEvents.RAVAGER_ROAR), TrimMaterials.DIAMOND, TrimPatterns.COAST)),
            Map.entry("kiana", of(0x3CB43C, ParticleTypes.HAPPY_VILLAGER, ParticleTypes.CRIT, sound(SoundEvents.ILLUSIONER_MIRROR_MOVE), TrimMaterials.EMERALD, TrimPatterns.WILD)),
            Map.entry("sylas", of(0x5E9B2B, ParticleTypes.WITCH, ParticleTypes.HAPPY_VILLAGER, sound(SoundEvents.EVOKER_PREPARE_SUMMON), TrimMaterials.EMERALD, TrimPatterns.SHAPER)),
            Map.entry("rosalind", of(0xE65A78, ParticleTypes.CHERRY_LEAVES, ParticleTypes.CRIT, sound(SoundEvents.PLAYER_ATTACK_SWEEP), TrimMaterials.REDSTONE, TrimPatterns.FLOW)),
            Map.entry("talon", of(0xA0968C, ParticleTypes.CLOUD, ParticleTypes.CRIT, sound(SoundEvents.MACE_SMASH_AIR), TrimMaterials.NETHERITE, TrimPatterns.FLOW)),
            Map.entry("brute", of(0x8C5A32, ParticleTypes.CLOUD, ParticleTypes.CRIT, sound(SoundEvents.RAVAGER_ROAR), TrimMaterials.COPPER, TrimPatterns.SNOUT)),
            Map.entry("doc", of(0x50B4A0, ParticleTypes.WITCH, ParticleTypes.HAPPY_VILLAGER, sound(SoundEvents.EVOKER_PREPARE_SUMMON), TrimMaterials.EMERALD, TrimPatterns.WARD)));

    static NpcTheme of(String key) {
        return ALL.getOrDefault(key, PLAIN);
    }

    /** Some sounds of the game come wrapped. */
    private static SoundEvent sound(SoundEvent s) {
        return s;
    }

    private static SoundEvent sound(Holder<SoundEvent> s) {
        return s.value();
    }
}
