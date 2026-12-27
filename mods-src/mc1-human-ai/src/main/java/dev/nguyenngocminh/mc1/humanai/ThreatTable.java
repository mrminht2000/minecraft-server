package dev.nguyenngocminh.mc1.humanai;

import java.util.HashMap;
import java.util.Iterator;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

/**
 * Pure per-player threat table with LOS-aware decay and 110% target-switch hysteresis (Phase I5).
 * Zero Minecraft dependencies so it can be unit-tested standalone on JDK 25.
 */
public final class ThreatTable {

    public static final double NORMAL_DECAY_MULT = 0.98;   // -2% per second
    public static final double NO_LOS_DECAY_MULT = 0.90;   // -10% per second when no LOS > 5s
    public static final double SWITCH_HYSTERESIS = 1.10;   // Challenger must strictly exceed 110% of current target
    public static final double MIN_THREAT = 0.01;

    private final Map<UUID, Double> threats = new HashMap<>();
    private final Map<UUID, Integer> noLosSeconds = new HashMap<>();

    public void addThreat(UUID playerId, double amount) {
        if (playerId == null || amount <= 0.0) {
            return;
        }
        threats.merge(playerId, amount, Double::sum);
        noLosSeconds.put(playerId, 0);
    }

    public void seedIfAbsent(UUID playerId, double amount) {
        if (playerId == null || amount <= 0.0) {
            return;
        }
        threats.putIfAbsent(playerId, amount);
        noLosSeconds.putIfAbsent(playerId, 0);
    }

    public double getThreat(UUID playerId) {
        return playerId == null ? 0.0 : threats.getOrDefault(playerId, 0.0);
    }

    public void remove(UUID playerId) {
        threats.remove(playerId);
        noLosSeconds.remove(playerId);
    }

    public boolean isEmpty() {
        return threats.isEmpty();
    }

    public void clear() {
        threats.clear();
        noLosSeconds.clear();
    }

    /** Advance decay by 1 second. Players not in validWithLos increment no-LOS timer. */
    public void tickSecond(Set<UUID> validWithLos) {
        Iterator<Map.Entry<UUID, Double>> it = threats.entrySet().iterator();
        while (it.hasNext()) {
            Map.Entry<UUID, Double> entry = it.next();
            UUID id = entry.getKey();
            boolean hasLos = validWithLos != null && validWithLos.contains(id);
            int noLos = hasLos ? 0 : (noLosSeconds.getOrDefault(id, 0) + 1);
            noLosSeconds.put(id, noLos);
            double mult = (noLos > 5) ? NO_LOS_DECAY_MULT : NORMAL_DECAY_MULT;
            double next = entry.getValue() * mult;
            if (next < MIN_THREAT) {
                it.remove();
                noLosSeconds.remove(id);
            } else {
                entry.setValue(next);
            }
        }
    }

    /**
     * Select combat target using 110% hysteresis: keep currentTarget if still valid and no
     * valid challenger has threat strictly greater than currentThreat * 1.10.
     */
    public UUID selectTarget(UUID currentTarget, Set<UUID> validIds) {
        if (validIds == null || validIds.isEmpty()) {
            return null;
        }
        boolean currentValid = currentTarget != null && validIds.contains(currentTarget);
        double currentThreat = currentValid ? threats.getOrDefault(currentTarget, 0.0) : -1.0;

        UUID bestId = currentValid ? currentTarget : null;
        double bestThreat = currentThreat;

        for (UUID cand : validIds) {
            if (cand.equals(currentTarget)) {
                continue;
            }
            double t = threats.getOrDefault(cand, 0.0);
            if (!currentValid) {
                if (t > 0.0 && (bestId == null || t > bestThreat)) {
                    bestId = cand;
                    bestThreat = t;
                }
            } else if (t > 0.0 && t > currentThreat * SWITCH_HYSTERESIS && t > bestThreat) {
                bestId = cand;
                bestThreat = t;
            }
        }
        return bestId;
    }
}
