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
    public static final long DEFAULT_DOOR_CLOSE_DELAY_TICKS = 14L;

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

    public static final int LOST_TICKS = 100;             // 5s without getting nearer: the way leads somewhere else
    public static final int LOST_STUCK_TICKS = 60;        // standing at the end of a path that does not get there
    public static final int LOST_RESCUE_TICKS = 400;      // 20s
    public static final int WAY_OUT_NODES = 60_000;
    public static final int WAY_OUT_NODES_PER_TICK = 500; // of one NPC
    public static final int WAY_OUT_TICK_BUDGET = 1000;   // of all NPCs, taken from the shared budget
    public static final int WAY_OUT_THINK_TICKS = 160;
    public static final int WAY_OUT_RETRY_TICKS = 600;
    public static final int WAY_OUT_STALL_TICKS = 100;
    public static final int MAX_CLIMB = 40;

    /** Climbing out on blocks of his own is worth a detour of about a hundred steps on foot. */
    public static double climbCost(int height) {
        return height < 2 || height > MAX_CLIMB ? Double.POSITIVE_INFINITY : 100.0 + height * 3.0;
    }

    /** Everybody who searches in a tick gets the same part of the budget, otherwise the last in line would get nothing. */
    public static int wayOutShare(int seekers, int remaining) {
        return Math.min(Math.min(WAY_OUT_NODES_PER_TICK, remaining), WAY_OUT_TICK_BUDGET / Math.max(1, seekers));
    }

    /** When the short search leads nowhere and it is time for the big one. */
    public static boolean shouldSeekWayOut(int lostTicks, int stuckTicks, long ticksSinceLastSeek) {
        return ticksSinceLastSeek >= WAY_OUT_RETRY_TICKS && (lostTicks >= LOST_TICKS || stuckTicks >= LOST_STUCK_TICKS);
    }

    /** Ticks without getting nearer to the goal. Neither a goal that moves away nor one that comes closer counts. */
    public static final class LostMeter {
        private static final double ANOTHER_GOAL = 8.0;
        private double goalX, goalY, goalZ;
        private double best = Double.NaN;
        private int ticks;

        public void update(double x, double y, double z, double toX, double toY, double toZ) {
            double dist = distance(x, y, z, toX, toY, toZ);
            double moved = distance(goalX, goalY, goalZ, toX, toY, toZ);
            if (Double.isNaN(best) || moved > ANOTHER_GOAL) {
                best = dist;
                ticks = 0;
            } else {
                best += dist - distance(x, y, z, goalX, goalY, goalZ); // what the goal did, not the NPC
                if (dist < best - 1.0) {
                    best = dist;
                    ticks = 0;
                } else if (moved < 0.02) {
                    ticks++;
                }
            }
            goalX = toX;
            goalY = toY;
            goalZ = toZ;
        }

        public int ticks() {
            return ticks;
        }

        public void reset() {
            best = Double.NaN;
            ticks = 0;
        }

        private static double distance(double x, double y, double z, double toX, double toY, double toZ) {
            return Math.sqrt((x - toX) * (x - toX) + (y - toY) * (y - toY) + (z - toZ) * (z - toZ));
        }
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

    /** A jump lifts a player 1.25 blocks: enough for a block, not for a fence, a wall or a closed gate (1.5). */
    public static boolean canRise(double fromTop, double toTop) {
        return toTop - fromTop <= 1.2;
    }

    public static final int MAX_LEAP_GAP = 3;

    /** Cost of a running jump over a gap of 1..3 blocks. Over lava only a single block is worth the risk. */
    public static double leapCost(int gap, boolean overLava) {
        if (gap < 1 || gap > MAX_LEAP_GAP || (overLava && gap > 1)) {
            return Double.POSITIVE_INFINITY;
        }
        return 1.0 + gap * 3.0 + (overLava ? 8.0 : 0.0);
    }

    /**
     * Feet stay on safe ground while circling an enemy: the other side first, then straight, then sideways, then not at all.
     * unsafe: {as wanted, other side, straight only, sideways only}.
     */
    public static float[] safeMove(float forward, float strafe, boolean[] unsafe) {
        if (!unsafe[0]) return new float[]{forward, strafe};
        if (strafe != 0.0f && !unsafe[1]) return new float[]{forward, -strafe};
        if (strafe != 0.0f && forward != 0.0f && !unsafe[2]) return new float[]{forward, 0.0f};
        if (strafe != 0.0f && forward != 0.0f && !unsafe[3]) return new float[]{0.0f, strafe};
        return new float[]{0.0f, 0.0f};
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

        /** Somebody stands in it: look again in a moment. */
        public synchronized void postpone(DoorKey key, long nowTick) {
            pending.putIfAbsent(key, nowTick + 2L);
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
