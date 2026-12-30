package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Pure Java policy rules for H0.3 / H0.4 worker contracts, pay-chest wage deduction,
 * rotate/multiple scheduling, MSPT load brake, and escrow conservation (zero MC dependencies).
 */
public final class H0WorkerPolicy {

    public static final long UNPAID_EXPIRE_MS = 7L * 24L * 3600L * 1000L;
    public static final int MAX_PAY_CHEST_KITS_PER_DAY = 3;
    public static final long IDLE_LOGOUT_TICKS = 120L * 20L;    // 2 minutes
    public static final long WAKE_SCAN_TICKS = 60L * 20L;       // 60 seconds
    public static final long ERROR_RETRY_MS = 60_000L;
    public static final long WAKE_MIN_GAP_MS = 5L * 60_000L;    // 5 minutes
    public static final double QUIET_DISTANCE_BLOCKS = 64.0;
    public static final double MSPT_BRAKE_HIGH = 45.0;
    public static final long MSPT_BRAKE_HOLD_MS = 30_000L;
    public static final double MSPT_BRAKE_RESUME = 40.0;
    /** For a bot nobody hired. Odette out greeting a player is exempt, see OdetteBrokerManager.isGreeting. */
    public static final long NO_CONTRACT_LOGOUT_MS = 4L * 60_000L;
    /** A worker this far outside the site of the contract it should serve is brought there by logout and wake. */
    public static final int WRONG_SITE_BLOCKS = 64;
    /** So far from the edge of the site a chest for goods may stand. The pay chest and Mira's chests may stand anywhere. */
    public static final int CHEST_REACH_BLOCKS = 128;

    public static String contractId(String workerType, String ownerName) {
        String typeKey = workerType == null ? "" : workerType.trim().toLowerCase(Locale.ROOT);
        String ownerKey = ownerName == null ? "" : ownerName.trim().toLowerCase(Locale.ROOT);
        // Use '-' (not ':') so contract IDs pass Brigadier StringArgumentType.word() unquoted.
        return typeKey + "-" + ownerKey;
    }

    public static final class ChestInv {
        public int looseEmeralds;
        public int emeraldBlocks;

        public ChestInv(int looseEmeralds, int emeraldBlocks) {
            this.looseEmeralds = Math.max(0, looseEmeralds);
            this.emeraldBlocks = Math.max(0, emeraldBlocks);
        }

        public int totalEmeralds() {
            return looseEmeralds + emeraldBlocks * 9;
        }
    }

    public static final class PayState {
        public int creditBalance;
        public int wagesPaid;
        public int lowBalanceWarnedFlag;

        public PayState(int creditBalance, int wagesPaid, int lowBalanceWarnedFlag) {
            this.creditBalance = Math.max(0, creditBalance);
            this.wagesPaid = Math.max(0, wagesPaid);
            this.lowBalanceWarnedFlag = lowBalanceWarnedFlag;
        }
    }

    public enum BrakeAction {
        NONE,
        PAUSE_EXTRA_THEN_FARTHEST,
        STAY_PAUSED,
        RESUME
    }

    public static final class RotateSlot {
        public final String ownerLower;
        public boolean hasFunds;
        public boolean hasWork;

        public RotateSlot(String ownerLower, boolean hasFunds, boolean hasWork) {
            this.ownerLower = ownerLower.toLowerCase(Locale.ROOT);
            this.hasFunds = hasFunds;
            this.hasWork = hasWork;
        }
    }

    public static final class RotateScheduler {
        private final long turnDurationMs;
        private int activeIdx = 0;
        private long turnStartMs = -1L;

        public RotateScheduler(long turnDurationMs) {
            this.turnDurationMs = Math.max(60_000L, turnDurationMs);
        }

        public String pickActive(List<RotateSlot> slots, long nowMs) {
            if (slots == null || slots.isEmpty()) {
                return null;
            }
            if (activeIdx >= slots.size()) {
                activeIdx = 0;
            }
            RotateSlot cur = slots.get(activeIdx);
            boolean curEligible = cur.hasFunds && cur.hasWork;
            if (!curEligible || turnStartMs < 0L || (nowMs - turnStartMs) >= turnDurationMs) {
                int start = (!curEligible || turnStartMs < 0L) ? activeIdx : (activeIdx + 1) % slots.size();
                if (turnStartMs >= 0L && curEligible) {
                    start = (activeIdx + 1) % slots.size();
                } else if (turnStartMs >= 0L && !curEligible) {
                    start = (activeIdx + 1) % slots.size();
                }
                for (int offset = 0; offset < slots.size(); offset++) {
                    int idx = (start + offset) % slots.size();
                    RotateSlot cand = slots.get(idx);
                    if (cand.hasFunds && cand.hasWork) {
                        activeIdx = idx;
                        turnStartMs = nowMs;
                        return cand.ownerLower;
                    }
                }
                return null;
            }
            return cur.ownerLower;
        }

        public int queuePosition(List<RotateSlot> slots, String ownerLower) {
            if (slots == null || slots.isEmpty() || ownerLower == null) {
                return -1;
            }
            String key = ownerLower.toLowerCase(Locale.ROOT);
            int pos = 0;
            for (int offset = 0; offset < slots.size(); offset++) {
                int idx = (activeIdx + offset) % slots.size();
                RotateSlot s = slots.get(idx);
                if (!s.hasFunds || !s.hasWork) continue;
                if (s.ownerLower.equals(key)) {
                    return pos;
                }
                pos++;
            }
            return -1;
        }

        public int etaMinutes(List<RotateSlot> slots, String ownerLower, long nowMs) {
            int pos = queuePosition(slots, ownerLower);
            if (pos <= 0) {
                return 0;
            }
            long elapsed = (turnStartMs < 0L) ? 0L : Math.max(0L, nowMs - turnStartMs);
            long remCurMs = Math.max(0L, turnDurationMs - elapsed);
            long totalMs = remCurMs + (long) (pos - 1) * turnDurationMs;
            return (int) Math.max(1L, (totalMs + 59_999L) / 60_000L);
        }
    }

    /** Pure string-keyed item+component escrow counter for conservation tests. */
    public static final class EscrowCounter {
        private final Map<String, Integer> counts = new HashMap<>();

        public void add(String itemWithComponentKey, int count) {
            if (itemWithComponentKey == null || count <= 0) return;
            counts.merge(itemWithComponentKey, count, Integer::sum);
        }

        public boolean take(String itemWithComponentKey, int count) {
            if (itemWithComponentKey == null || count <= 0) return false;
            int cur = counts.getOrDefault(itemWithComponentKey, 0);
            if (cur < count) return false;
            if (cur == count) {
                counts.remove(itemWithComponentKey);
            } else {
                counts.put(itemWithComponentKey, cur - count);
            }
            return true;
        }

        public int countOf(String itemWithComponentKey) {
            return counts.getOrDefault(itemWithComponentKey, 0);
        }

        public int totalCount() {
            int sum = 0;
            for (int v : counts.values()) {
                sum += v;
            }
            return sum;
        }
    }

    private H0WorkerPolicy() {
    }

    /**
     * Exact single-Emerald wage deduction conserving total Emeralds:
     * 1) If creditBalance > 0, spend 1 credit.
     * 2) Else if loose Emerald in chest, take 1 loose Emerald.
     * 3) Else if Emerald Block in chest, take 1 block (+9 credits) and spend 1 (-> +8 net).
     */
    public static boolean deductOneEmerald(ChestInv chest, PayState pay) {
        if (pay == null || chest == null) {
            return false;
        }
        if (pay.creditBalance > 0) {
            pay.creditBalance -= 1;
            pay.wagesPaid += 1;
            return true;
        }
        if (chest.looseEmeralds > 0) {
            chest.looseEmeralds -= 1;
            pay.wagesPaid += 1;
            return true;
        }
        if (chest.emeraldBlocks > 0) {
            chest.emeraldBlocks -= 1;
            pay.creditBalance += 8; // +9 minus 1 spent now
            pay.wagesPaid += 1;
            return true;
        }
        return false;
    }

    public static boolean shouldWarnLowBalance(int totalRemainingEmeralds, double unitsPerMinute, boolean alreadyWarned) {
        if (alreadyWarned || unitsPerMinute <= 0.0) {
            return false;
        }
        double estMinutes = totalRemainingEmeralds / unitsPerMinute;
        return estMinutes <= 10.0;
    }

    public static boolean isUnpaidExpired(long unpaidSinceMs, long nowMs) {
        return unpaidSinceMs > 0L && (nowMs - unpaidSinceMs) >= UNPAID_EXPIRE_MS;
    }

    public static boolean canIssuePayChestKit(int issuedToday) {
        return issuedToday < MAX_PAY_CHEST_KITS_PER_DAY;
    }

    /** A chest the mod put down goes again only when it is empty and no contract works with it. */
    public static boolean takesKitAway(boolean isKit, boolean inUse, boolean empty) {
        return isKit && !inUse && empty;
    }

    /** What the sign on such a chest says. Any worker of the owner may be paid from a pay chest, so it names only him. */
    public static List<String> kitSign(String role, String workerId, String ownerName) {
        String worker = workerId.toUpperCase(Locale.ROOT);
        return switch (role) {
            case "pay" -> List.of("Pay Chest", ownerName);
            case "drop" -> List.of("Drop Chest", worker);
            case "stock" -> List.of("For Sale", worker);
            case "supply" -> List.of("Supply", worker);
            case "output" -> List.of("Mined Goods", worker);
            case "seeds" -> List.of("For Sowing", worker);
            default -> List.of("Harvest", worker);
        };
    }

    public static int clampRotateMinutes(int minutes) {
        return Math.max(5, Math.min(240, minutes));
    }

    public static int clampExtraPercent(int percent) {
        return Math.max(0, Math.min(500, percent));
    }

    public static int clampMaxPerType(int maxPerType, int declaredCount) {
        int hard = Math.max(1, declaredCount);
        return Math.max(1, Math.min(hard, maxPerType));
    }

    public static double priceMultiplier(int activeSameTypeCount, int extraPricePercent) {
        int cnt = Math.max(0, activeSameTypeCount);
        int pct = clampExtraPercent(extraPricePercent);
        return 1.0 + (pct / 100.0) * cnt;
    }

    /** H0.6: trip-based price (e.g. Kestrel) multiplies and rounds UP. */
    public static int effectiveTripCost(int baseCost, double multiplier) {
        int b = Math.max(1, baseCost);
        double m = Math.max(1.0, multiplier);
        return Math.max(1, (int) Math.ceil(b * m));
    }

    public static double recalcDownwardOnly(double currentMultiplier, double recomputedMultiplier) {
        return Math.max(1.0, Math.min(currentMultiplier, recomputedMultiplier));
    }

    public static double multiplierAfterModeSwitch(String newMode, double currentMultiplier) {
        if ("rotate".equalsIgnoreCase(newMode)) {
            return 1.0;
        }
        return Math.max(1.0, currentMultiplier);
    }

    public static boolean canSpawnExtraWorker(
            double avgMspt1m,
            double extraMaxMspt,
            int activeOfType,
            int maxPerType,
            int totalOnlineWorkers,
            int maxOnlineWorkers
    ) {
        if (avgMspt1m > extraMaxMspt) {
            return false;
        }
        if (activeOfType >= maxPerType) {
            return false;
        }
        return totalOnlineWorkers < maxOnlineWorkers;
    }

    public static BrakeAction updateMsptBrake(double avgMspt, long durationMs, boolean currentlyPaused) {
        if (!currentlyPaused) {
            if (avgMspt > MSPT_BRAKE_HIGH && durationMs >= MSPT_BRAKE_HOLD_MS) {
                return BrakeAction.PAUSE_EXTRA_THEN_FARTHEST;
            }
            return BrakeAction.NONE;
        }
        if (avgMspt < MSPT_BRAKE_RESUME) {
            return BrakeAction.RESUME;
        }
        if (avgMspt > MSPT_BRAKE_HIGH && durationMs >= MSPT_BRAKE_HOLD_MS) {
            return BrakeAction.PAUSE_EXTRA_THEN_FARTHEST;
        }
        return BrakeAction.STAY_PAUSED;
    }

    /** Who serves a new contract and at which rate factor. */
    public record Seat(String workerId, boolean extra, double multiplier) {
    }

    /**
     * The main worker of a type carries the type's own name. Only a separate, still free character may cost more;
     * sharing the main worker in turns always costs the normal rate (H0.6).
     */
    public static Seat chooseSeat(
            String mode, String workerType, String requestedId, Collection<String> busyWorkerIds,
            double avgMspt, double extraMaxMspt, int maxPerType, int online, int maxOnline, int extraPricePercent
    ) {
        java.util.Set<String> busy = new java.util.HashSet<>(busyWorkerIds);
        boolean separate = "multiple".equals(mode) && !requestedId.equals(workerType)
                && !busy.isEmpty() && !busy.contains(requestedId);
        if (separate && canSpawnExtraWorker(avgMspt, extraMaxMspt, busy.size(), maxPerType, online, maxOnline)) {
            return new Seat(requestedId, true, priceMultiplier(busy.size(), extraPricePercent));
        }
        return new Seat(workerType, false, 1.0);
    }

    /** A contract that failed while it was paused is tried again only once a minute. */
    public static boolean mayRunAfterError(boolean paused, long lastErrorMs, long nowMs) {
        return !paused || lastErrorMs == 0L || nowMs - lastErrorMs >= ERROR_RETRY_MS;
    }

    /** A contract keeps its worker in the world only while there is paid work and it is its turn. */
    public static boolean needsWorker(boolean paused, boolean unpaid, boolean hasWork, boolean ownTurn) {
        return !paused && !unpaid && hasWork && ownTurn;
    }

    /** One game day after hiring: the owner fills the pay chest, picks goods or a route, and the worker waits for it. */
    public static final long SETTLE_IN_MS = 20L * 60_000L;

    public static boolean isSettlingIn(long hiredAtMs, long nowMs) {
        return hiredAtMs > 0L && nowMs - hiredAtMs < SETTLE_IN_MS;
    }

    public static boolean shouldLogout(long unneededSinceMs, long nowMs, boolean hasContract) {
        long grace = hasContract ? IDLE_LOGOUT_TICKS * 50L : NO_CONTRACT_LOGOUT_MS;
        return nowMs - unneededSinceMs >= grace;
    }

    public static boolean mayWake(int online, int maxOnline, long sinceLastWakeMs) {
        return online < maxOnline && sinceLastWakeMs >= WAKE_MIN_GAP_MS;
    }

    /** Offsets {x, y, z} of a small box around a point, nearest first. */
    public static List<int[]> nearestOffsets(int radiusXZ, int radiusY) {
        List<int[]> out = new ArrayList<>();
        for (int x = -radiusXZ; x <= radiusXZ; x++) {
            for (int y = -radiusY; y <= radiusY; y++) {
                for (int z = -radiusXZ; z <= radiusXZ; z++) {
                    out.add(new int[]{x, y, z});
                }
            }
        }
        out.sort(java.util.Comparator.comparingInt(o -> o[0] * o[0] + o[1] * o[1] + o[2] * o[2]));
        return out;
    }

    /** Largest per-axis distance from a point to the box {minX, minY, minZ, maxX, maxY, maxZ}; 0 inside. */
    public static int distanceToBox(int x, int y, int z, int[] box) {
        int dx = Math.max(0, Math.max(box[0] - x, x - box[3]));
        int dy = Math.max(0, Math.max(box[1] - y, y - box[4]));
        int dz = Math.max(0, Math.max(box[2] - z, z - box[5]));
        return Math.max(dx, Math.max(dy, dz));
    }

    /** The smallest box around all of these. */
    public static int[] around(List<int[]> boxes, List<int[]> more) {
        int[] out = boxes.get(0).clone();
        for (List<int[]> some : List.of(boxes, more)) {
            for (int[] b : some) {
                for (int i = 0; i < 3; i++) {
                    out[i] = Math.min(out[i], b[i]);
                    out[i + 3] = Math.max(out[i + 3], b[i + 3]);
                }
            }
        }
        return out;
    }

    /** The {...} block of one worker type inside the synced price table, or "" when it is missing. */
    public static String priceBlock(String pricesJson, String workerType) {
        if (pricesJson == null || workerType == null) return "";
        String key = "\"" + workerType.toLowerCase(Locale.ROOT) + "\":{";
        int start = pricesJson.indexOf(key);
        if (start < 0) return "";
        int end = pricesJson.indexOf('}', start);
        return end < 0 ? "" : pricesJson.substring(start + key.length() - 1, end + 1);
    }

    public static int priceIn(String block, String field, int fallback) {
        if (block == null || field == null) return fallback;
        java.util.regex.Matcher m = java.util.regex.Pattern
                .compile("\"" + java.util.regex.Pattern.quote(field) + "\"\\s*:\\s*(\\d{1,9})").matcher(block);
        if (!m.find()) return fallback;
        int val = Integer.parseInt(m.group(1));
        return val >= 1 ? val : fallback;
    }
}
