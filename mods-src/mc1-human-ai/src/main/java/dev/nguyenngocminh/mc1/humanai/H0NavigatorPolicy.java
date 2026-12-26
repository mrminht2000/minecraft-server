package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Pure Java policy rules for H0.2 shared multi-leg Navigator (zero Minecraft dependencies).
 */
public final class H0NavigatorPolicy {

    public static final String TEMP_MOUNT_TAG = "mc1_mount";
    public static final double MIN_LEG_LEN = 32.0;
    public static final double MAX_LEG_LEN = 48.0;
    public static final double DEFAULT_LEG_LEN = 40.0;
    public static final int DEFAULT_TICK_NODE_BUDGET = 2400;
    public static final long STUCK_STEP_TICKS = 30L;   // 1.5s
    public static final long MAX_STUCK_TICKS = 200L;   // 10.0s hard cap
    public static final long DEFAULT_DOOR_CLOSE_DELAY_TICKS = 20L;

    public enum TransportMode {
        FOOT,
        SWIM,
        BOAT,
        HORSE,
        ELYTRA
    }

    public enum UnstuckTier {
        NONE,
        REPATH_AVOID,    // Tier 1: repath avoiding stuck cell
        JUMP_OPEN_DOOR,  // Tier 2: jump, strafe, open door/gate
        TEMP_BLOCK,      // Tier 3: temporary block pillar/step
        PATH_BLINK,      // Tier 4: blink to next calculated path waypoint
        RESCUE_BLINK     // Tier 5: blink back to work/anchor + NAV_RESCUE log
    }

    public record DoorKey(String dim, int x, int y, int z) {
    }

    private H0NavigatorPolicy() {
    }

    /** Slices a long destination into a sub-goal leg of 32..48 blocks (or direct if shorter). */
    public static double[] computeSubGoal(
            double fromX, double fromY, double fromZ,
            double toX, double toY, double toZ,
            double requestedLegLen
    ) {
        double dx = toX - fromX;
        double dz = toZ - fromZ;
        double horiz = Math.hypot(dx, dz);
        double leg = Math.max(MIN_LEG_LEN, Math.min(MAX_LEG_LEN, requestedLegLen));
        if (horiz <= leg || horiz < 1e-4) {
            return new double[]{toX, toY, toZ};
        }
        double scale = leg / horiz;
        return new double[]{
                fromX + dx * scale,
                fromY + (toY - fromY) * scale,
                fromZ + dz * scale
        };
    }

    /** Shared global A* node budget per server tick across all NPCs. */
    public static final class TickNodeBudget {
        private final int maxNodesPerTick;
        private long activeTick = Long.MIN_VALUE;
        private int usedNodes = 0;

        public TickNodeBudget(int maxNodesPerTick) {
            this.maxNodesPerTick = Math.max(1, maxNodesPerTick);
        }

        private void syncTick(long serverTick) {
            if (serverTick != activeTick) {
                activeTick = serverTick;
                usedNodes = 0;
            }
        }

        public synchronized boolean tryConsume(long serverTick, int nodes) {
            if (nodes < 0) {
                return false;
            }
            syncTick(serverTick);
            if (usedNodes + nodes > maxNodesPerTick) {
                return false;
            }
            usedNodes += nodes;
            return true;
        }

        public synchronized int remaining(long serverTick) {
            syncTick(serverTick);
            return Math.max(0, maxNodesPerTick - usedNodes);
        }
    }

    public static final long REPATH_TICKS = 12L;
    public static final long GOAL_MOVED_REPATH_TICKS = 5L;
    private static final int EMPTY_PATH_JITTER = 9; // an empty result waits 12..20 ticks

    /** When an NPC may run A* again. "No path" waits too, otherwise the full search repeats every tick. */
    public static boolean shouldRepath(boolean pathEmpty, boolean goalMoved, long ticksSinceLastPath, int npcSalt) {
        if (pathEmpty) {
            return ticksSinceLastPath >= REPATH_TICKS + Math.floorMod(npcSalt, EMPTY_PATH_JITTER);
        }
        return ticksSinceLastPath >= (goalMoved ? GOAL_MOVED_REPATH_TICKS : REPATH_TICKS);
    }

    /** Out-of-combat transport selection matching H0.2 spec table. */
    public static TransportMode chooseTransport(
            double dist,
            boolean waterSpan,
            boolean openWaterSurface,
            boolean flatLand,
            boolean hasMountUnlocked,
            boolean isKestrelElytraUnlocked,
            boolean openSky,
            boolean hasSafeLanding,
            boolean inCombat
    ) {
        if (inCombat) {
            return TransportMode.FOOT;
        }
        if (waterSpan) {
            if (dist >= 16.0 && openWaterSurface) {
                return TransportMode.BOAT;
            }
            return TransportMode.SWIM;
        }
        if (dist >= 96.0 && isKestrelElytraUnlocked && openSky && hasSafeLanding) {
            return TransportMode.ELYTRA;
        }
        if (dist >= 48.0 && flatLand && hasMountUnlocked) {
            return TransportMode.HORSE;
        }
        return TransportMode.FOOT;
    }

    public static boolean shouldDismountForCombat(boolean inCombat, boolean isTempBoat, boolean isWarhorse) {
        if (!inCombat) {
            return false;
        }
        if (isWarhorse && !isTempBoat) {
            return false;
        }
        return true;
    }

    /**
     * 5-tier stuck escalation (<0.5m per 30 ticks / 1.5s, hard rescue cap at 200 ticks / 10s).
     * Tiers 4 and 5 respect HpBlinkPolicy cooldowns except at the hard 200t rescue cap.
     */
    public static UnstuckTier selectUnstuckTier(
            long stuckTicks,
            int currentTier,
            boolean blinkReady,
            boolean skipTempBlock
    ) {
        if (stuckTicks < STUCK_STEP_TICKS) {
            return UnstuckTier.NONE;
        }
        if (currentTier >= 5) {
            return UnstuckTier.NONE;
        }
        if (stuckTicks >= MAX_STUCK_TICKS) {
            return UnstuckTier.RESCUE_BLINK;
        }
        if (currentTier < 1) {
            return UnstuckTier.REPATH_AVOID;
        }
        if (currentTier < 2 && stuckTicks >= STUCK_STEP_TICKS * 2L) {
            return UnstuckTier.JUMP_OPEN_DOOR;
        }
        if (currentTier < 3 && stuckTicks >= STUCK_STEP_TICKS * 3L) {
            return skipTempBlock ? UnstuckTier.PATH_BLINK : UnstuckTier.TEMP_BLOCK;
        }
        if (currentTier < 4 && stuckTicks >= STUCK_STEP_TICKS * 4L) {
            return blinkReady ? UnstuckTier.PATH_BLINK : UnstuckTier.NONE;
        }
        return UnstuckTier.NONE;
    }

    public static double climbableStepCost(boolean isClimbable) {
        return isClimbable ? 1.35 : Double.POSITIVE_INFINITY;
    }

    /** Deduplicating tracker for doors & fence gates opened by NPCs so they close behind them. */
    public static final class DoorCloseTracker {
        private final long closeDelayTicks;
        private final Map<DoorKey, Long> pending = new LinkedHashMap<>();

        public DoorCloseTracker(long closeDelayTicks) {
            this.closeDelayTicks = Math.max(1L, closeDelayTicks);
        }

        public synchronized void recordOpened(String dim, int x, int y, int z, long nowTick) {
            DoorKey key = new DoorKey(dim == null ? "minecraft:overworld" : dim, x, y, z);
            pending.put(key, nowTick + closeDelayTicks);
        }

        public synchronized List<DoorKey> drainDue(long nowTick) {
            List<DoorKey> due = new ArrayList<>();
            Iterator<Map.Entry<DoorKey, Long>> it = pending.entrySet().iterator();
            while (it.hasNext()) {
                Map.Entry<DoorKey, Long> e = it.next();
                if (nowTick >= e.getValue()) {
                    due.add(e.getKey());
                    it.remove();
                }
            }
            return due;
        }

        public synchronized void clear() {
            pending.clear();
        }
    }
}
