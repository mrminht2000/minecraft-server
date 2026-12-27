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
    private final Map<String, Request> pending = new HashMap<>();
    private static String key(String name) { return name.toLowerCase(Locale.ROOT); }

    public boolean begin(String name, boolean projectName, boolean directorOwned, NpcSpawnPolicy policy) {
        if (!projectName) return true; // no ownership or interference with unrelated Carpet bots
        if (policy.suppressed() || pending.containsKey(key(name))) return false;
        pending.put(key(name), new Request(policy.generation(), directorOwned));
        return true;
    }
    public boolean contains(String name) { return pending.containsKey(key(name)); }
    public Request complete(String name) { return pending.remove(key(name)); }
    public void failed(String name) { pending.remove(key(name)); }
    public void clear() { pending.clear(); }
}
