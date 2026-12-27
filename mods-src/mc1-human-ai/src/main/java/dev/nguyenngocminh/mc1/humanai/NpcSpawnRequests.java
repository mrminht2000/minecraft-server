package dev.nguyenngocminh.mc1.humanai;

import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/** Server-thread request epochs captured before Carpet's asynchronous profile lookup. */
public final class NpcSpawnRequests {
    public record Request(long generation, boolean directorOwned) {
        public boolean owned(boolean existingOwnership) { return directorOwned || existingOwnership; }
        public boolean stale(NpcSpawnPolicy policy) { return !policy.permits(generation); }
    }
    /** A profile lookup that failed never joins and never reports: after this long the name is free again. */
    private static final long EXPIRES_NANOS = 60_000_000_000L;
    private final Map<String, Request> pending = new HashMap<>();
    private final Map<String, Long> since = new HashMap<>();
    private static String key(String name) { return name.toLowerCase(Locale.ROOT); }

    public boolean begin(String name, boolean projectName, boolean directorOwned, NpcSpawnPolicy policy) {
        if (!projectName) return true; // no ownership or interference with unrelated Carpet bots
        if (policy.suppressed() || contains(name)) return false;
        pending.put(key(name), new Request(policy.generation(), directorOwned));
        since.put(key(name), System.nanoTime());
        return true;
    }
    public boolean contains(String name) {
        Long at = since.get(key(name));
        return pending.containsKey(key(name)) && at != null && System.nanoTime() - at < EXPIRES_NANOS;
    }
    public Request complete(String name) { return pending.remove(key(name)); }
    public void failed(String name) { pending.remove(key(name)); }
    public void clear() { pending.clear(); }
}
