package dev.nguyenngocminh.mc1.humanai;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

public final class NpcSpawnPolicyTest {
    private static void check(boolean value, String why) { if (!value) throw new AssertionError(why); }
    private interface IO { void run() throws IOException; }
    private static void fails(IO f, String why) throws Exception {
        try { f.run(); throw new AssertionError(why); } catch (IOException expected) { }
    }
    public static void main(String[] args) throws Exception {
        Path root = Files.createTempDirectory("mc1-spawn-policy-test");
        try {
            Path file = root.resolve("mode");
            NpcSpawnPolicy p = new NpcSpawnPolicy();
            check(p.suppressed(), "before world load must fail closed");
            p.load(file);
            check(!p.suppressed() && p.permits(0), "new world default OFF");
            p.set(true);
            check(p.suppressed() && p.pending() && p.generation() == 1, "ON persists pending cancellation");
            check(!p.permits(0) && !p.permits(1), "ON blocks old and current commands");
            p.set(true);
            check(p.generation() == 1, "idempotent ON");
            fails(() -> p.set(false), "OFF must wait for refund settlement");
            fails(() -> p.acknowledge(0), "stale acknowledgment");
            NpcSpawnPolicy restarted = new NpcSpawnPolicy();
            restarted.load(file);
            check(restarted.suppressed() && restarted.pending(), "restart honors pending ON");
            restarted.acknowledge(1);
            restarted.set(false);
            check(!restarted.suppressed() && restarted.generation() == 2, "OFF resumes future spawning");
            check(!restarted.permits(0) && !restarted.permits(1) && restarted.permits(2), "OFF never replays prior generation");
            NpcSpawnPolicy again = new NpcSpawnPolicy();
            again.load(file);
            check(again.permits(2), "OFF persists too");
            Path tmp = file.resolveSibling("mode.tmp");
            Files.createDirectory(tmp);
            fails(() -> again.set(true), "failed disk write must report failure");
            check(again.permits(2), "failed persistence does not change running state");
            Files.delete(tmp);
            Files.writeString(file, "corrupt");
            again.load(file);
            check(again.suppressed() && !again.healthy(), "corruption fails closed");
            fails(() -> again.set(false), "corrupt state cannot silently reset OFF");
            for (boolean tagged : new boolean[]{false, true}) for (boolean registered : new boolean[]{false, true}) {
                check(!NpcSpawnPolicy.ownedFake(false, tagged, registered), "a real human is safe even with NPC tags/name registration");
            }
            check(!NpcSpawnPolicy.ownedFake(true, false, false), "unrelated Carpet bot is safe");
            check(NpcSpawnPolicy.ownedFake(true, true, false), "owned fake removed");
            check(NpcSpawnPolicy.ownedFake(true, false, true), "registered project fake removed");
            for (String tag : java.util.List.of("mc1_npc", "mc1_roaming", "mc1_role", "mc1_guard", "mc1_minion", "mc1_probe", "mc1_bubble", "mc1_mount", "mc1_seat")) {
                check(NpcSpawnPolicy.ownedAuxiliary(false, java.util.Set.of(tag)), "owned auxiliary removed: " + tag);
                check(!NpcSpawnPolicy.ownedAuxiliary(true, java.util.Set.of(tag)), "tagged human never removed: " + tag);
            }
            check(!NpcSpawnPolicy.ownedAuxiliary(false, java.util.Set.of()), "vanilla mobs untouched");
            check(!NpcSpawnPolicy.ownedAuxiliary(false, java.util.Set.of("unrelated")), "unrelated entities untouched");
            System.out.println("NpcSpawnPolicyTest PASS");
        } finally {
            try (var files = Files.walk(root)) {
                for (Path f : files.sorted(java.util.Comparator.reverseOrder()).toList()) Files.deleteIfExists(f);
            }
        }
    }
}
