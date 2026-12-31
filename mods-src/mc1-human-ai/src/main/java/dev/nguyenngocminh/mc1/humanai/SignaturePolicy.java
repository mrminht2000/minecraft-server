package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * The strong moves of the outlaws, without Minecraft types: who has which, when it may come, what is shouted, and where on
 * the ground it strikes. Every move is announced and has an answer: run, sidestep, or a raised shield. It is gone when it is over.
 */
public final class SignaturePolicy {

    /** What a move is done with. A spell needs only the hands. */
    public enum Weapon { SWORD, AXE, SPEAR, BOW, CROSSBOW, MACE, TRIDENT }

    /** kind: its name in the log and in {@link BigMovePolicy}; "spell_..." is cast with raised hands. hint: what to do, after the name. */
    public enum Move {
        STORM("spell_storm", 24, " calls down the storm!", 0, Weapon.TRIDENT),
        BOLT("spell_bolt", 14, " points at the clouds. Leave the sparks!", 6, null),
        RIPTIDE("riptide", 15, " will ride the rain at you. Sidestep!", 3, Weapon.TRIDENT),
        SKYFALL("skyfall", 20, " leaps for the sky. Shield up or run!", 14, Weapon.MACE),
        LAVA("spell_lava", 20, " pulls lava from above. Leave the flames!", 5, null),
        SNOW("spell_snow", 20, " calls an avalanche. Run from the ring!", 5, null),
        FANGS("spell_fangs", 16, " wakes the fangs. Step off the line!", 0, null),
        RIFT("spell_rift", 18, " opens a rift. Run from its heart!", 0, null),
        VOLLEY("spell_volley", 16, " shoots at the sky. Leave the ring!", 9, Weapon.BOW),
        SANDSTORM("spell_sand", 18, " raises a sandstorm. Out of its way!", 0, null),
        PLAGUE("spell_plague", 18, " spills a plague. Leave the green ground!", 0, null),

        EXCALIBUR("excalibur", 32, " gathers light. Step off the line!", 3, Weapon.SWORD),
        SWORD_WAVE("sword_wave", 18, " charges the blade. Dodge the arc!", 0, Weapon.SWORD),
        AXE_THROW("axe_throw", 18, " will throw the axe. Dodge, don't block!", 0, Weapon.AXE),
        THUNDER("spell_thunder", 20, " calls lightning on you. Keep moving!", 6, null),
        SPEAR_DIVE("spear_dive", 20, " aims the spear. Sidestep!", 2, Weapon.SPEAR),
        SPEAR_RAIN("spear_rain", 18, " hurls a spear up high. Leave the ring!", 8, Weapon.SPEAR),
        CAVALRY("cavalry", 18, " whistles for a horse. Shield up!", 3, Weapon.SPEAR),
        ARROW_RAIN("arrow_rain", 18, " darkens the sky. Get out or shield!", 9, Weapon.BOW),
        DEADEYE("deadeye", 36, " never misses this shot. Shield up!", 0, Weapon.BOW),
        RAPID("rapid_fire", 26, " loads every bolt. Take cover!", 0, Weapon.CROSSBOW),
        FAN("fan_volley", 22, " loads a wide volley. Between the bolts!", 0, Weapon.CROSSBOW),
        RUN_GUN("run_gun", 12, " shoots on the run. Cut the way off!", 0, Weapon.CROSSBOW),
        TIDE_WAVE("spell_wave", 22, " raises the sea. Run to the side!", 3, null),
        METEOR("spell_meteor", 24, " pulls a star down. Leave the ring!", 10, null),
        BEASTS("spell_beasts", 26, " calls the beasts. Strike now!", 0, null),
        HEX("spell_hex", 18, " juggles foul flasks. Get out of there!", 3, null),
        BLESS("spell_bless", 26, " prays for the others. Strike now!", 0, null);

        public final String kind;
        public final int warnTicks;
        public final String hint;
        /** Free blocks it needs overhead. */
        public final int headroom;
        /** Null: nothing but hands. */
        public final Weapon with;

        Move(String kind, int warnTicks, String hint, int headroom, Weapon with) {
            this.kind = kind;
            this.warnTicks = warnTicks;
            this.hint = hint;
            this.headroom = headroom;
            this.with = with;
        }

        /** He is all this move while it lasts, instead of fighting on beside it. */
        boolean isHeld() {
            return this == RAPID || this == FAN || this == RUN_GUN || this == CAVALRY;
        }

        /** Holds a foe where his friends want him. */
        boolean sets() {
            return this == SNOW || this == RIFT || this == SANDSTORM || this == HEX || this == TIDE_WAVE || this == PLAGUE;
        }
    }

    public static final float SECOND_HALF = 0.55f;
    public static final int FIRST_AFTER_TICKS = 6 * 20;
    public static final int PAUSE_TICKS = 16 * 20;
    public static final int PAUSE_LATE_TICKS = 10 * 20; // in the second half
    /** A friend holds the foe in place: strike now. */
    public static final int FOLLOW_UP_TICKS = 16;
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
    public static final double CRATER = 4.0;            // a smash from the air: the blow itself in the middle, less toward the edge
    public static final double CRATER_CORE = 1.6;
    public static final int LINE_FIXED_TICKS = 9;       // before the great cut: from here on its line does not turn
    public static final double LINE_WIDE = 1.7;
    public static final double LINE_LONG = 15.0;
    public static final int SPEARS = 14;
    public static final int WAVE_TICKS = 30;
    public static final double WAVE_WIDE = 3.5;
    public static final int FANGS = 12;

    private static final Map<String, List<Move>> OWN = Map.ofEntries(
            Map.entry("ignis", List.of(Move.METEOR, Move.EXCALIBUR, Move.LAVA, Move.SKYFALL)),
            Map.entry("malakor", List.of(Move.AXE_THROW, Move.LAVA, Move.METEOR)),
            Map.entry("bjorn", List.of(Move.AXE_THROW, Move.SNOW, Move.THUNDER)),
            Map.entry("kaelen", List.of(Move.SWORD_WAVE, Move.FANGS, Move.EXCALIBUR, Move.CAVALRY)),
            Map.entry("morrigan", List.of(Move.HEX, Move.FANGS, Move.BEASTS)),
            Map.entry("valkyr", List.of(Move.SWORD_WAVE, Move.RIFT, Move.DEADEYE)),
            Map.entry("malrec", List.of(Move.RIFT, Move.EXCALIBUR, Move.BEASTS, Move.SKYFALL)),
            Map.entry("vexia", List.of(Move.VOLLEY, Move.DEADEYE, Move.RAPID)),
            Map.entry("kiana", List.of(Move.RUN_GUN, Move.VOLLEY, Move.DEADEYE)),
            Map.entry("duskshot", List.of(Move.ARROW_RAIN, Move.DEADEYE, Move.FAN)),
            Map.entry("zahir", List.of(Move.SPEAR_DIVE, Move.SANDSTORM, Move.SPEAR_RAIN, Move.CAVALRY)),
            Map.entry("vanguard", List.of(Move.SPEAR_DIVE, Move.SWORD_WAVE, Move.SPEAR_RAIN, Move.CAVALRY)),
            Map.entry("sylas", List.of(Move.PLAGUE, Move.HEX, Move.BEASTS)),
            Map.entry("acolyte", List.of(Move.BLESS, Move.HEX, Move.BOLT)),
            Map.entry("doc", List.of(Move.BLESS, Move.HEX)),
            Map.entry("thalassa", List.of(Move.TIDE_WAVE, Move.RUN_GUN)),
            Map.entry("talon", List.of(Move.SKYFALL, Move.AXE_THROW)),
            Map.entry("brute", List.of(Move.AXE_THROW)),
            Map.entry("riven", List.of(Move.SWORD_WAVE)), Map.entry("rosalind", List.of(Move.SWORD_WAVE)));
    /** Foes for beginners: no strong moves at all, or none before the second half. */
    private static final Set<String> PLAIN = Set.of("garrett", "pip");
    private static final Set<String> LATE = Set.of("riven", "rosalind", "sylas");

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
            Map.entry("malrec:SKYFALL", List.of("Even the sky serves me!", "I shall write your end from above!")),
            Map.entry("kaelen:EXCALIBUR", List.of("Light of my broken oath, cut one last time!", "Kneel before the blade I betrayed!")),
            Map.entry("ignis:EXCALIBUR", List.of("Burn a road through them, Cinderbrand!", "One cut. One river of fire.")),
            Map.entry("malrec:EXCALIBUR", List.of("The void has an edge. This is it!", "I part the dark, and you with it!")),
            Map.entry("ignis:METEOR", List.of("A star dies for you tonight!", "The heavens burn at my word!")),
            Map.entry("malakor:METEOR", List.of("Eat brimstone!", "The Nether throws stones!")),
            Map.entry("kaelen:CAVALRY", List.of("To me, old friend! One more charge!", "My lance remembers glory!")),
            Map.entry("zahir:CAVALRY", List.of("The dunes ride with me!", "Eat my dust, stranger!")),
            Map.entry("vanguard:CAVALRY", List.of("Cavalry, forward!", "Hold the line? I break lines!")),
            Map.entry("bjorn:THUNDER", List.of("Sky-father, throw me a hammer!", "Ha! Dance under the thunder!")),
            Map.entry("morrigan:BEASTS", List.of("Come, my pretty ones. Supper!", "The wood sends its children.")),
            Map.entry("sylas:BEASTS", List.of("Meet my little helpers!", "They bite. I take notes.")),
            Map.entry("malrec:BEASTS", List.of("Crawl out of the dark, my own!", "The void breeds. Behold!")),
            Map.entry("acolyte:BLESS", List.of("Dawn, lift them up again!", "No friend of mine falls today!")),
            Map.entry("doc:BLESS", List.of("On your feet, big one!", "Patched up. Go hit something!")),
            Map.entry("thalassa:TIDE_WAVE", List.of("The sea takes what it wants!", "Brace, landling!")),
            Map.entry("vexia:DEADEYE", List.of("One arrow, darling. Just one.", "Hold still. Or don't. No matter.")),
            Map.entry("kiana:DEADEYE", List.of("I have your heartbeat. Breathe out.", "This one has your name.")),
            Map.entry("duskshot:DEADEYE", List.of("Target set. No wind.", "Shield, or grave. Choose.")));
    private static final Map<Move, List<String>> ANYBODY = Map.ofEntries(
            Map.entry(Move.STORM, List.of("You wanted a storm? Here it is!", "Sky, do your worst!")),
            Map.entry(Move.BOLT, List.of("Strike them down!", "Light them up!", "The clouds have picked you!")),
            Map.entry(Move.RIPTIDE, List.of("Catch me if you can!", "Here comes the tide!", "Out of my way, or through you!")),
            Map.entry(Move.SKYFALL, List.of("From up there you look so small!", "Mind your head!")),
            Map.entry(Move.SWORD_WAVE, List.of("My blade reaches further than you think!", "Cut the wind, cut the foe!")),
            Map.entry(Move.AXE_THROW, List.of("Catch!", "Hide behind that shield. Go on!")),
            Map.entry(Move.SPEAR_DIVE, List.of("Straight through the heart!", "One line, one spear!")),
            Map.entry(Move.SPEAR_RAIN, List.of("Look up! It rains iron!", "One goes up. Many come down.")),
            Map.entry(Move.ARROW_RAIN, List.of("We fight in the shade!", "Every arrow I have!")),
            Map.entry(Move.RAPID, List.of("Count them, if you can!", "No pause for you!")),
            Map.entry(Move.FAN, List.of("Left, right, everywhere!", "Try to dodge a wall!")),
            Map.entry(Move.RUN_GUN, List.of("Too slow! Over here!", "Chase me, then!")),
            Map.entry(Move.HEX, List.of("A little something I brewed!", "Drink up!")));

    private SignaturePolicy() {
    }

    /** What this fighter can do now, in turns: his own moves, as far as he has the weapon for them, and what a weapon he learned brings. */
    static List<Move> movesOf(String key, Set<Weapon> has, boolean storming) {
        if (PLAIN.contains(key)) return List.of();
        if (has.contains(Weapon.TRIDENT) && !storming) return List.of(Move.STORM);
        List<Move> out = new ArrayList<>();
        for (Move m : OWN.getOrDefault(key, List.of())) {
            if (m.with == null || has.contains(m.with) || m == Move.VOLLEY && has.contains(Weapon.CROSSBOW)) out.add(m);
        }
        if (has.contains(Weapon.MACE) && !out.contains(Move.SKYFALL)) out.add(Move.SKYFALL);
        if (has.contains(Weapon.TRIDENT)) out.addAll(List.of(Move.RIPTIDE, Move.BOLT));
        if (has.contains(Weapon.SPEAR) && out.stream().noneMatch(m -> m.with == Weapon.SPEAR)) out.add(Move.SPEAR_DIVE);
        if (has.contains(Weapon.CROSSBOW) && out.stream().noneMatch(m -> m.with == Weapon.CROSSBOW || m == Move.VOLLEY)) out.add(Move.RAPID);
        return out;
    }

    /** Moves of others he has picked up in lost fights: one at each of these levels of experience with this player. */
    private static final int[] LEARNS_AT = {3, 6, 9};
    private static final List<Move> SPELLS = List.of(Move.METEOR, Move.THUNDER, Move.HEX, Move.SNOW, Move.TIDE_WAVE, Move.FANGS);

    /** {@link #movesOf} and what he learned: only for weapons he carries, and spells only for somebody who casts. Each NPC learns in an order of his own. */
    static List<Move> movesOf(String key, Set<Weapon> has, boolean storming, int experience) {
        List<Move> own = movesOf(key, has, storming);
        if (own.isEmpty() || own.contains(Move.STORM)) return own;
        boolean casts = own.stream().anyMatch(m -> m.with == null);
        List<Move> more = new ArrayList<>();
        for (Move m : Move.values()) {
            boolean can = m.with == null ? casts && SPELLS.contains(m) : has.contains(m.with) && m != Move.CAVALRY && m != Move.STORM;
            if (can && !own.contains(m)) more.add(m);
        }
        more.sort(java.util.Comparator.comparingInt(m -> (key + m.name()).hashCode()));
        List<Move> out = new ArrayList<>(own);
        for (int i = 0; i < LEARNS_AT.length && i < more.size(); i++) if (experience >= LEARNS_AT[i]) out.add(more.get(i));
        return out;
    }

    /**
     * The next move, never the same twice when there is another: what struck this player before comes more often, what he always
     * gets out of comes seldom, but nothing is ever given up. `seen`: move -> {times used, times it struck}. `luck` in [0, 1).
     */
    static Move pick(List<Move> usable, Map<Move, int[]> seen, Move last, double luck) {
        List<Move> from = usable.size() > 1 ? usable.stream().filter(m -> m != last).toList() : usable;
        if (from.isEmpty()) return null;
        double all = 0;
        for (Move m : from) all += weight(seen.get(m));
        double at = luck * all;
        for (Move m : from) if ((at -= weight(seen.get(m))) < 0) return m;
        return from.get(from.size() - 1);
    }

    private static double weight(int[] s) {
        return s == null ? 1.5 : 0.35 + 1.3 * (Math.min(s[0], s[1]) + 1.0) / (s[0] + 1.0); // what he has not tried on him yet comes first
    }

    static boolean mayStart(String key, float healthShare, long fightTicks, int pause, boolean practice) {
        return !practice && pause <= 0 && fightTicks >= FIRST_AFTER_TICKS && (healthShare <= SECOND_HALF || !LATE.contains(key));
    }

    static int pauseAfter(Move move, float healthShare) {
        return move == Move.STORM ? 60 : healthShare <= SECOND_HALF ? PAUSE_LATE_TICKS : PAUSE_TICKS;
    }

    static boolean reaches(Move move, double dist) {
        return switch (move) {
            case RIPTIDE -> dist >= 2.5 && dist <= 13.0;
            case SKYFALL -> dist <= 16.0;
            case FANGS -> dist >= 2.0 && dist <= 11.0;
            case STORM, BLESS, BEASTS -> dist <= 24.0;
            case EXCALIBUR -> dist >= 1.5 && dist <= 12.0;
            case SPEAR_DIVE -> dist >= 4.0 && dist <= 14.0;
            case CAVALRY -> dist <= 14.0;
            case TIDE_WAVE -> dist >= 2.5 && dist <= 13.0;
            case AXE_THROW, SWORD_WAVE -> dist >= 2.5 && dist <= 15.0;
            case DEADEYE, RAPID, FAN, RUN_GUN -> dist >= 4.0 && dist <= 26.0;
            default -> dist >= 1.5 && dist <= 18.0;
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
            case PLAGUE, HEX, METEOR -> 3;
            case BOLT -> 2;
            default -> 0;
        };
        List<double[]> out = new ArrayList<>();
        out.add(new double[]{0.0, 0.0});
        for (int i = 0; i < around; i++) {
            double a = turnBy + 2 * Math.PI * i / around;
            out.add(new double[]{Math.cos(a) * (move == Move.METEOR ? 7.0 : 5.0), Math.sin(a) * (move == Move.METEOR ? 7.0 : 5.0)});
        }
        return out;
    }

    /** How far from the middle of a spot it still strikes. */
    static double radius(Move move) {
        return switch (move) {
            case LAVA -> 1.5;
            case BOLT -> 2.0;
            case PLAGUE, HEX, SANDSTORM, THUNDER -> 2.0;
            case METEOR -> 2.8;
            case SPEAR_RAIN -> 3.4;
            case ARROW_RAIN -> 6.5;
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

    /** The same points with a height of 0. */
    static List<double[]> ring3(double radius, int points) {
        return ring(radius, points).stream().map(p -> new double[]{p[0], 0.0, p[1]}).toList();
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
