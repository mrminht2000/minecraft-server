package dev.nguyenngocminh.mc1.humanai;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;

/** World-local, atomic suppression state. ON removes NPCs; OFF never replays them. */
public final class NpcSpawnPolicy {
    private Path path;
    private boolean suppressed = true;
    private boolean pending = true;
    private boolean healthy;
    private long generation;

    public void load(Path file) {
        path = file;
        suppressed = true;
        pending = true;
        healthy = false;
        try {
            if (!Files.exists(file)) {
                generation = 0;
                suppressed = false;
                pending = false;
            } else {
                String[] fields = Files.readString(file).strip().split(" ");
                if (fields.length != 4 || !fields[0].equals("1")
                        || !(fields[1].equals("on") || fields[1].equals("off"))
                        || !(fields[3].equals("true") || fields[3].equals("false"))) {
                    throw new IOException("invalid spawn policy");
                }
                generation = Long.parseLong(fields[2]);
                if (generation < 0) throw new IOException("invalid generation");
                suppressed = fields[1].equals("on");
                pending = Boolean.parseBoolean(fields[3]);
                if (!suppressed && pending) throw new IOException("invalid pending mode");
            }
            healthy = true;
        } catch (Exception ex) {
            suppressed = true;
            pending = true;
        }
    }

    public static boolean ownedFake(boolean fake, boolean tagged, boolean registered) {
        return fake && (tagged || registered);
    }

    public static boolean ownedAuxiliary(boolean player, java.util.Set<String> tags) {
        return !player && (tags.contains("mc1_npc") || tags.contains("mc1_roaming") || tags.contains("mc1_role")
                || tags.contains("mc1_guard") || tags.contains("mc1_minion") || tags.contains("mc1_probe")
                || tags.contains("mc1_bubble") || tags.contains("mc1_mount") || tags.contains("mc1_seat"));
    }

    public boolean suppressed() { return suppressed || !healthy; }
    public boolean healthy() { return healthy; }
    public void failClosed() { healthy = false; suppressed = true; pending = true; }
    public boolean pending() { return pending; }
    public long generation() { return generation; }
    public boolean permits(long epoch) { return healthy && !suppressed && epoch == generation; }

    public void set(boolean on) throws IOException {
        if (!healthy) throw new IOException("spawn policy unreadable; repair world file before changing mode");
        if (!on && pending) throw new IOException("NPC settlement pending; retry ON through ai-director first");
        if (on == suppressed) return;
        persist(on, Math.addExact(generation, 1), on);
    }

    public void acknowledge(long epoch) throws IOException {
        if (!healthy || !suppressed || epoch != generation) throw new IOException("stale settlement");
        persist(true, generation, false);
    }

    private void persist(boolean on, long epoch, boolean workPending) throws IOException {
        Path tmp = path.resolveSibling(path.getFileName() + ".tmp");
        Files.createDirectories(path.getParent());
        Files.writeString(tmp, "1 " + (on ? "on" : "off") + " " + epoch + " " + workPending + "\n");
        // No non-atomic fallback: a failed write must not change the running policy.
        Files.move(tmp, path, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        suppressed = on;
        generation = epoch;
        pending = workPending;
    }

    public String status() {
        return "SPAWNMODE " + (suppressed() ? "on" : "off") + " epoch=" + generation
                + " pending=" + pending + " healthy=" + healthy;
    }
}
