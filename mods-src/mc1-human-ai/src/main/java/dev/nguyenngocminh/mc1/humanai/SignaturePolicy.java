package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * The strong moves an outlaw keeps for the second half of a fight, without Minecraft types: who has which, when it may come,
 * what is shouted, and where on the ground it strikes. Every move is announced, leaves a way out, and is gone when it is over.
 */
public final class SignaturePolicy {

    /** kind: its name in the log and in {@link BigMovePolicy}; "spell_..." is cast with raised hands. hint: what to do, after the name. */
    public enum Move {
        STORM("spell_storm", 24, " calls down the storm!", 0),
        BOLT("spell_bolt", 14, " points at the clouds. Leave the sparks!", 6),
        RIPTIDE("riptide", 15, " will ride the rain at you. Sidestep!", 3),
        SKYFALL("skyfall", 20, " leaps for the sky. Run from the ring!", 14),
        LAVA("spell_lava", 20, " pulls lava from above. Leave the flames!", 5),
        SNOW("spell_snow", 20, " calls an avalanche. Run from the ring!", 5),
        FANGS("spell_fangs", 16, " wakes the fangs. Step off the line!", 0),
        RIFT("spell_rift", 18, " opens a rift. Run from its heart!", 0),
        VOLLEY("spell_volley", 16, " shoots at the sky. Leave the ring!", 9),
        SANDSTORM("spell_sand", 18, " raises a sandstorm. Out of its way!", 0),
        PLAGUE("spell_plague", 18, " spills a plague. Leave the green ground!", 0);

        public final String kind;
        public final int warnTicks;
        public final String hint;
        /** Free blocks it needs overhead. */
        public final int headroom;

        Move(String kind, int warnTicks, String hint, int headroom) {
            this.kind = kind;
            this.warnTicks = warnTicks;
            this.hint = hint;
            this.headroom = headroom;
        }
    }

    public static final float FROM_HEALTH = 0.55f;      // the second half of the fight
    public static final int PAUSE_TICKS = 18 * 20;
    public static final int BROKEN_OFF_TICKS = 6 * 20;  // after a wind-up somebody broke
    public static final int STORM_TICKS = 45 * 20;
    /** From the mark on the ground to the blow: long enough to run out of it. */
    public static final int FALL_TICKS = 20;
    public static final int LAVA_STAYS_TICKS = 40;
    public static final int SNOW_STAYS_TICKS = 50;
    public static final int RIFT_TICKS = 34;
    public static final int SAND_TICKS = 50;
    public static final int PLAGUE_TICKS = 60;
    public static final double RIFT_PULL = 9.0;
    public static final double RIFT_BURST = 3.0;
    public static final double RING = 2.6;
    public static final int FANGS = 12;

    private static final Map<String, List<Move>> OWN = Map.ofEntries(
            Map.entry("ignis", List.of(Move.LAVA)), Map.entry("malakor", List.of(Move.LAVA)), Map.entry("bjorn", List.of(Move.SNOW)),
            Map.entry("kaelen", List.of(Move.FANGS)), Map.entry("morrigan", List.of(Move.FANGS)),
            Map.entry("valkyr", List.of(Move.RIFT)), Map.entry("malrec", List.of(Move.RIFT)),
            Map.entry("vexia", List.of(Move.VOLLEY)), Map.entry("kiana", List.of(Move.VOLLEY)), Map.entry("duskshot", List.of(Move.VOLLEY)),
            Map.entry("zahir", List.of(Move.SANDSTORM)), Map.entry("sylas", List.of(Move.PLAGUE)));

    private static final Map<String, List<String>> SHOUTS = Map.ofEntries(
            Map.entry("corvus:STORM", List.of("Hear that? The storm is on my side!", "Thunder, old friend, come and play!")),
            Map.entry("thalassa:STORM", List.of("The sea has no shore tonight. It comes to you!", "Rise, waves! Fall, sky!")),
            Map.entry("ignis:LAVA", List.of("The sky itself will burn for me!", "Look up, ash-to-be!")),
            Map.entry("malakor:LAVA", List.of("I bring the Nether to your doorstep!", "Drink fire!")),
            Map.entry("bjorn:SNOW", List.of("The mountain buries its guests!", "Ha! Dig yourself out of this!")),
            Map.entry("kaelen:FANGS", List.of("The oath I broke has teeth!", "Rise and bite, old promises!")),
            Map.entry("morrigan:FANGS", List.of("The roots are hungry, little one.", "Something below has your scent.")),
            Map.entry("valkyr:RIFT", List.of("The void leans in. So will you.", "Fall toward me!")),
            Map.entry("malrec:RIFT", List.of("Kneel, or be pulled to your knees!", "The islands fell this way too.")),
            Map.entry("vexia:VOLLEY", List.of("Pretty stars, aren't they? They fall.", "Dance for me, darling!")),
            Map.entry("kiana:VOLLEY", List.of("The canopy rains thorns!", "Run, prey. The sky is mine.")),
            Map.entry("duskshot:VOLLEY", List.of("Volley high! Hold still!", "Eyes up. Too late.")),
            Map.entry("zahir:SANDSTORM", List.of("The desert walks with me!", "Breathe sand, stranger!")),
            Map.entry("sylas:PLAGUE", List.of("Smell that? Fresh from the bog.", "Do step in it. I need results.")),
            Map.entry("talon:SKYFALL", List.of("Look up.", "I leap. You break.")),
            Map.entry("ignis:SKYFALL", List.of("I fall like the last ember of the world!", "The throne comes down on you!")),
            Map.entry("malrec:SKYFALL", List.of("Even the sky serves me!", "I shall write your end from above!")));
    private static final Map<Move, List<String>> ANYBODY = Map.of(
            Move.STORM, List.of("You wanted a storm? Here it is!", "Sky, do your worst!"),
            Move.BOLT, List.of("Strike them down!", "Light them up!", "The clouds have picked you!"),
            Move.RIPTIDE, List.of("Catch me if you can!", "Here comes the tide!", "Out of my way, or through you!"),
            Move.SKYFALL, List.of("From up there you look so small!", "Mind your head!"));

    private SignaturePolicy() {
    }

    /** What this fighter can do now, in turns: what is his own, and what his weapon brings. */
    static List<Move> movesOf(String key, boolean trident, boolean mace, boolean storming) {
        if (trident && !storming) return List.of(Move.STORM);
        List<Move> out = new ArrayList<>(OWN.getOrDefault(key, List.of()));
        if (mace) out.add(Move.SKYFALL);
        if (trident) out.addAll(List.of(Move.RIPTIDE, Move.BOLT));
        return out;
    }

    static boolean mayStart(float healthShare, int pause, boolean practice) {
        return !practice && pause <= 0 && healthShare <= FROM_HEALTH;
    }

    static boolean reaches(Move move, double dist) {
        return switch (move) {
            case RIPTIDE -> dist >= 4.0 && dist <= 13.0;
            case SKYFALL -> dist >= 3.0 && dist <= 14.0;
            case FANGS -> dist >= 2.0 && dist <= 11.0;
            case STORM -> dist <= 24.0;
            default -> dist >= 1.5 && dist <= 16.0;
        };
    }

    static String shout(String key, Move move, int turn) {
        List<String> lines = SHOUTS.getOrDefault(key + ":" + move.name(), ANYBODY.getOrDefault(move, List.of("Now you will see what I can do!")));
        return lines.get(Math.floorMod(turn, lines.size()));
    }

    static List<String> allShouts() {
        List<String> out = new ArrayList<>();
        SHOUTS.values().forEach(out::addAll);
        ANYBODY.values().forEach(out::addAll);
        return out;
    }

    /** Middle points of what falls, seen from where the opponent stands: one on him, the others around, with gaps between them. */
    static List<double[]> spots(Move move, double turnBy) {
        int around = switch (move) {
            case LAVA -> 4;
            case PLAGUE -> 3;
            case BOLT -> 2;
            default -> 0;
        };
        List<double[]> out = new ArrayList<>();
        out.add(new double[]{0.0, 0.0});
        for (int i = 0; i < around; i++) {
            double a = turnBy + 2 * Math.PI * i / around;
            out.add(new double[]{Math.cos(a) * 5.0, Math.sin(a) * 5.0});
        }
        return out;
    }

    /** How far from the middle of a spot it still strikes. */
    static double radius(Move move) {
        return switch (move) {
            case LAVA -> 1.5;
            case BOLT -> 2.0;
            case PLAGUE -> 2.0;
            case SANDSTORM -> 2.0;
            case RIFT -> RIFT_BURST;
            default -> RING;
        };
    }

    /** Blocks around a middle block within this distance. */
    static List<int[]> disc(double radius) {
        List<int[]> out = new ArrayList<>();
        int r = (int) Math.ceil(radius);
        for (int x = -r; x <= r; x++) {
            for (int z = -r; z <= r; z++) {
                if (x * x + z * z <= radius * radius) out.add(new int[]{x, z});
            }
        }
        return out;
    }

    /** Points of a ring on the ground. */
    static List<double[]> ring(double radius, int points) {
        List<double[]> out = new ArrayList<>();
        for (int i = 0; i < points; i++) {
            double a = 2 * Math.PI * i / points;
            out.add(new double[]{Math.cos(a) * radius, Math.sin(a) * radius});
        }
        return out;
    }
}
