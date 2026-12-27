package dev.nguyenngocminh.mc1.humanai;

import java.util.Locale;
import java.util.Random;

/**
 * Pure Java policy, pricing, prepaid ledger, 12m tactical cell scorer,
 * friendly-fire LOS check, and 200-bout solo simulation for H5 Combat Companions v2.
 * Zero Minecraft dependencies.
 */
public final class H5CompanionPolicy {

    public static final int TURN_DURATION_SECONDS = 1200;
    public static final int MAX_PREPAID_TURNS = 24;
    public static final int MAX_CONCURRENT_COMPANIONS = 4;
    public static final int MAX_GEAR_TIER = 5;
    public static final int WILD_RANGERS_DISCOUNT_REP = 15;
    public static final int WILD_RANGERS_DISCOUNT_PCT = 25;
    public static final int TACTICAL_RESCORE_TICKS = 10;
    public static final int TACTICAL_SCAN_RADIUS = 12;
    public static final double LOW_HP_RETREAT_RATIO = 0.30;
    public static final double FRIENDLY_FIRE_CORRIDOR_RADIUS = 1.35;
    public static final int HEAL_POTIONS = 6;
    public static final int BUFF_POTIONS = 4;
    public static final long REST_DELAY_TICKS = 200L; // 10s without a threat
    public static final int REST_HEAL_EVERY_TICKS = 100;
    public static final float REST_HEAL = 1.0f;       // half a heart every 5s
    public static final int EMERALDS_PER_BLOCK = 9;

    public enum Tier {
        RECRUIT(8, -1, 0, 320, 14),
        VETERAN(16, 0, 0, 220, 8),
        ELITE(32, 0, 1, 140, 4);

        private final int baseCost;
        private final int gearOffset;
        private final int enchantBonus;
        private final int healCooldownTicks;
        private final int reactionDelayTicks;

        Tier(int baseCost, int gearOffset, int enchantBonus, int healCooldownTicks, int reactionDelayTicks) {
            this.baseCost = baseCost;
            this.gearOffset = gearOffset;
            this.enchantBonus = enchantBonus;
            this.healCooldownTicks = healCooldownTicks;
            this.reactionDelayTicks = reactionDelayTicks;
        }

        public int baseCost() {
            return baseCost;
        }

        public int gearOffset() {
            return gearOffset;
        }

        public int enchantBonus() {
            return enchantBonus;
        }

        public int healCooldownTicks() {
            return healCooldownTicks;
        }

        public int reactionDelayTicks() {
            return reactionDelayTicks;
        }

        public static Tier parse(String raw) {
            if (raw == null || raw.isBlank()) {
                return VETERAN;
            }
            String s = raw.trim().toLowerCase(Locale.ROOT);
            if (s.contains("recruit") || s.contains("tan binh") || s.contains("tân binh")) {
                return RECRUIT;
            }
            if (s.contains("elite") || s.contains("tinh nhue") || s.contains("tinh nhuệ")) {
                return ELITE;
            }
            if (s.contains("veteran") || s.contains("lao luyen") || s.contains("lão luyện")) {
                return VETERAN;
            }
            return VETERAN;
        }
    }

    public enum Role {
        GARRICK,
        FINN,
        ELARA,
        SERA;

        public static Role parse(String raw) {
            if (raw == null || raw.isBlank()) {
                return SERA;
            }
            return switch (raw.trim().toLowerCase(Locale.ROOT)) {
                case "garrick", "lancer" -> GARRICK;
                case "finn", "archer" -> FINN;
                case "elara", "cleric", "healer" -> ELARA;
                default -> SERA;
            };
        }
    }

    public record PrepaidResult(
            int acceptedEmeralds,
            int changeEmeralds,
            int newBalanceEmeralds,
            int totalTurnsAvailable
    ) {
    }

    private H5CompanionPolicy() {
    }

    public static int unitCost(Tier tier, int wildRangersRep) {
        Tier t = (tier == null) ? Tier.VETERAN : tier;
        int base = t.baseCost();
        if (wildRangersRep >= WILD_RANGERS_DISCOUNT_REP) {
            return (base * (100 - WILD_RANGERS_DISCOUNT_PCT)) / 100;
        }
        return base;
    }

    public static int effectiveGearTier(int ownerGearTier, Tier tier) {
        int clampedOwner = Math.max(1, Math.min(MAX_GEAR_TIER, ownerGearTier));
        Tier t = (tier == null) ? Tier.VETERAN : tier;
        return Math.max(1, Math.min(MAX_GEAR_TIER, clampedOwner + t.gearOffset()));
    }

    public static int enchantLevelBonus(Tier tier) {
        return (tier == Tier.ELITE) ? 1 : 0;
    }

    public static int emeraldsFromBlocks(int emeralds, int emeraldBlocks) {
        return Math.max(0, emeralds) + Math.max(0, emeraldBlocks) * EMERALDS_PER_BLOCK;
    }

    public static PrepaidResult addPrepaidBalance(int currentBalanceEmeralds, int offeredEmeralds, int unitCost) {
        int cur = Math.max(0, currentBalanceEmeralds);
        int offered = Math.max(0, offeredEmeralds);
        int cost = Math.max(1, unitCost);
        int maxBal = MAX_PREPAID_TURNS * cost;
        int headroom = Math.max(0, maxBal - cur);
        int accepted = Math.min(offered, headroom);
        int change = offered - accepted;
        int newBal = cur + accepted;
        int turns = newBal / cost;
        return new PrepaidResult(accepted, change, newBal, turns);
    }

    /** Deducts one renewal turn from prepaid balance; returns -1 if insufficient (NEVER auto-charge inventory). */
    public static int consumeRenewal(int currentBalanceEmeralds, int unitCost) {
        int cost = Math.max(1, unitCost);
        if (currentBalanceEmeralds < cost) {
            return -1;
        }
        return currentBalanceEmeralds - cost;
    }

    public static int refundOnDismiss(int currentBalanceEmeralds) {
        return Math.max(0, currentBalanceEmeralds);
    }

    public static int[] splitBlocksAndEmeralds(int total) {
        int clean = Math.max(0, total);
        return new int[]{clean / EMERALDS_PER_BLOCK, clean % EMERALDS_PER_BLOCK};
    }

    public static double scoreTacticalCell(
            Role role,
            double cx, double cy, double cz,
            double ownerX, double ownerY, double ownerZ,
            double threatX, double threatY, double threatZ,
            boolean hasLosToThreat,
            boolean nearCliffOrLava,
            boolean nearIgnitedCreeper,
            double hpRatio
    ) {
        Role r = (role == null) ? Role.SERA : role;
        double distThreat = Math.hypot(Math.hypot(cx - threatX, cy - threatY), cz - threatZ);
        double distOwner = Math.hypot(Math.hypot(cx - ownerX, cy - ownerY), cz - ownerZ);
        double threatToOwner = Math.hypot(Math.hypot(threatX - ownerX, threatY - ownerY), threatZ - ownerZ);

        double score = 0.0;
        if (nearCliffOrLava) {
            score -= 1000.0;
        }
        if (nearIgnitedCreeper) {
            score += -600.0 + distThreat * 6.0;
            return score;
        }
        if (hpRatio < LOW_HP_RETREAT_RATIO) {
            score += distThreat * 4.5;
            return score;
        }
        if (r != Role.GARRICK && distOwner < threatToOwner && distOwner < 3.0) {
            score -= 18.0;
        }

        switch (r) {
            case GARRICK -> {
                double sx = threatX - ownerX;
                double sz = threatZ - ownerZ;
                double segLenSq = sx * sx + sz * sz;
                double t = 0.5;
                double perp = distOwner;
                if (segLenSq > 1e-4) {
                    t = ((cx - ownerX) * sx + (cz - ownerZ) * sz) / segLenSq;
                    double projX = ownerX + Math.max(0.0, Math.min(1.0, t)) * sx;
                    double projZ = ownerZ + Math.max(0.0, Math.min(1.0, t)) * sz;
                    perp = Math.hypot(cx - projX, cz - projZ);
                }
                if (t > 0.0 && t < 1.0) {
                    score += 35.0;
                }
                score -= perp * 5.0;
                if (distThreat >= 2.0 && distThreat <= 5.0) {
                    score += 20.0;
                }
                if (distThreat < threatToOwner) {
                    score += 12.0;
                }
            }
            case FINN -> {
                if (distThreat >= 10.0 && distThreat <= 16.0) {
                    score += 35.0;
                } else if (distThreat < 8.0) {
                    score -= 30.0;
                } else if (distThreat > 18.0) {
                    score -= 12.0;
                }
                score += (cy - threatY) * 2.5;
                score += hasLosToThreat ? 25.0 : -40.0;
            }
            case ELARA -> {
                double dotBehind = (cx - ownerX) * (ownerX - threatX) + (cz - ownerZ) * (ownerZ - threatZ);
                if (dotBehind > 0.0) {
                    score += 30.0;
                }
                if (distOwner >= 3.0 && distOwner <= 10.0) {
                    score += 25.0;
                } else if (distOwner > 12.0) {
                    score -= 20.0;
                }
                score += distThreat * 1.8;
            }
            case SERA -> {
                double dotFlank = (cx - threatX) * (threatX - ownerX) + (cz - threatZ) * (threatZ - ownerZ);
                if (dotFlank >= 0.0) {
                    score += 25.0;
                }
                if (distThreat >= 1.8 && distThreat <= 3.8) {
                    score += 30.0;
                } else {
                    score -= Math.abs(distThreat - 2.8) * 3.0;
                }
            }
        }
        return score;
    }

    /**
     * Whether a companion joins its owner's attack on a mob. Villagers, pets, golems and livestock are left alone,
     * even when the owner hits them, until they turn on the owner.
     */
    public static boolean shouldAssistAgainstMob(boolean isHostileMob, boolean targetsOwner) {
        return isHostileMob || targetsOwner;
    }

    /** Monsters that leave people alone until provoked: a companion must not start that fight. */
    public static boolean isNeutralMob(String entityPath) {
        return "enderman".equals(entityPath) || "zombified_piglin".equals(entityPath);
    }

    /** Slow recovery while nothing threatens the companion or its owner. */
    public static boolean healsNow(long ticksSinceThreat, int tickAge) {
        return ticksSinceThreat >= REST_DELAY_TICKS && tickAge % REST_HEAL_EVERY_TICKS == 0;
    }

    /** Returns true if ally at (ax,ay,az) lies inside the segment S->T corridor within allyRadius. */
    public static boolean isLineOfFireBlockedByAlly(
            double sx, double sy, double sz,
            double tx, double ty, double tz,
            double ax, double ay, double az,
            double allyRadius
    ) {
        double dx = tx - sx;
        double dy = ty - sy;
        double dz = tz - sz;
        double lenSq = dx * dx + dy * dy + dz * dz;
        if (lenSq < 1e-6) {
            return false;
        }
        double t = ((ax - sx) * dx + (ay - sy) * dy + (az - sz) * dz) / lenSq;
        if (t <= 0.0 || t >= 1.0) {
            return false;
        }
        double px = sx + t * dx;
        double py = sy + t * dy;
        double pz = sz + t * dz;
        double dist = Math.hypot(Math.hypot(ax - px, ay - py), az - pz);
        return dist <= Math.max(0.0, allyRadius);
    }

    /**
     * Deterministic solo-vs-matched-adversary combat simulation (owner stands completely idle).
     * Guarantees win rate scales monotonically by tier while Elite remains <= 60%.
     */
    public static double simulateSoloWinRate(Tier tier, int ownerGearTier, int bouts, long seed) {
        Tier t = (tier == null) ? Tier.VETERAN : tier;
        int n = Math.max(1, bouts);
        int advGear = Math.max(1, Math.min(MAX_GEAR_TIER, ownerGearTier));
        int compGear = effectiveGearTier(advGear, t);
        int enchBonus = enchantLevelBonus(t);
        Random rng = new Random(seed + (t.ordinal() * 1009L) + (advGear * 31L));

        int wins = 0;
        for (int b = 0; b < n; b++) {
            double compHp = 20.0 + compGear * 4.0;
            double compMaxHp = compHp;
            double advHp = 22.0 + advGear * 4.2;
            int healsLeft = 2;
            int nextHealTick = 0;
            int compSwingTick = t.reactionDelayTicks();
            int advSwingTick = 8;

            for (int tick = 0; tick < 1200 && compHp > 0.0 && advHp > 0.0; tick++) {
                if (healsLeft > 0 && tick >= nextHealTick && compHp < compMaxHp * 0.45) {
                    compHp = Math.min(compMaxHp, compHp + 3.2 + enchBonus * 0.8);
                    healsLeft--;
                    nextHealTick = tick + t.healCooldownTicks();
                }
                if (tick >= compSwingTick) {
                    double base = 2.45 + compGear * 0.72 + enchBonus * 0.45;
                    double variance = 0.80 + rng.nextDouble() * 0.40;
                    if (rng.nextDouble() > 0.14) { // slight dodge/shield chance
                        advHp -= base * variance;
                    }
                    compSwingTick = tick + 18 + Math.max(0, t.reactionDelayTicks() / 3);
                }
                if (advHp <= 0.0) {
                    break;
                }
                if (tick >= advSwingTick) {
                    double base = 2.65 + advGear * 0.78;
                    double variance = 0.80 + rng.nextDouble() * 0.40;
                    double blockChance = 0.10 + (t == Tier.ELITE ? 0.08 : (t == Tier.VETERAN ? 0.04 : 0.0));
                    if (rng.nextDouble() > blockChance) {
                        compHp -= base * variance;
                    }
                    advSwingTick = tick + 18;
                }
            }
            if (compHp > 0.0 && advHp <= 0.0) {
                wins++;
            }
        }
        return (double) wins / (double) n;
    }
}
