package dev.nguyenngocminh.mc1.humanai;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Set;

/** Deterministic delayed-profile and unloaded-chunk lifecycle fixtures; no live world. */
public final class NpcSpawnLifecycleTest {
    private static int checks;
    private static void check(boolean value, String why) {
        checks++;
        if (!value) throw new AssertionError(why);
    }
    public static void main(String[] args) throws Exception {
        Path root = Files.createTempDirectory("mc1-spawn-lifecycle");
        try {
            Path file = root.resolve("mode");
            NpcSpawnPolicy p = new NpcSpawnPolicy();
            p.load(file);
            NpcSpawnRequests requests = new NpcSpawnRequests();
            check(requests.begin("Riven", true, false, p), "native configured request accepted while OFF");
            check(requests.begin("Sera", true, false, p), "second native profile lookup held");
            check(requests.begin("Automation", false, false, p), "unrelated request unaffected");
            check(!requests.contains("Automation"), "unrelated request is not claimed");
            Set<String> savedVillager = Set.of("mc1_role", "mc1_npc", p.auxiliaryStamp());
            Set<String> legacyMount = Set.of("mc1_mount");
            check(p.permitsAuxiliaryLoad(false, legacyMount), "legacy auxiliary is safe before first removal");
            p.set(true);
            check(p.removalGeneration() == 1, "ON persists removal watermark");
            var onJoin = requests.complete("sera");
            check(onJoin.owned(true) && onJoin.stale(p), "owned native join rejected while ON");
            check(!requests.begin("Riven", true, false, p), "ON rejects duplicate and preserves old request");
            check(requests.begin("Automation", false, false, p), "unrelated native spawn allowed while ON");
            check(!p.permitsAuxiliaryLoad(false, savedVillager), "ON rejects old auxiliary");
            p.acknowledge(1);
            p.set(false);
            check(p.removalGeneration() == 1, "OFF retains watermark");
            check(!requests.begin("RIVEN", true, true, p), "OFF cannot overwrite pending native generation/ownership");
            var delayed = requests.complete("riven");
            check(delayed.generation() == 0 && !delayed.directorOwned(), "original request retained unchanged");
            check(delayed.owned(true) && delayed.stale(p), "persistently owned native join rejected after ON then OFF");
            check(!delayed.owned(false), "unmarked same-name native bot is not claimed by name");
            check(requests.begin("Riven", true, true, p), "new director request accepted after old completion");
            var fresh = requests.complete("Riven");
            check(fresh.directorOwned() && !fresh.stale(p), "new request accepted with current generation");
            check(requests.begin("Sera", true, false, p), "failure fixture accepted");
            requests.failed("Sera");
            check(requests.begin("Sera", true, false, p), "failed request can retry");
            check(!p.permitsAuxiliaryLoad(false, savedVillager), "old chunk villager rejected after OFF");
            check(!p.permitsAuxiliaryLoad(false, legacyMount), "old unstamped mount rejected after OFF");
            Set<String> newMount = Set.of("mc1_mount", p.auxiliaryStamp());
            check(p.permitsAuxiliaryLoad(false, newMount), "new spawn after OFF remains eligible");
            NpcSpawnPolicy restarted = new NpcSpawnPolicy();
            restarted.load(file);
            check(restarted.healthy() && !restarted.suppressed(), "restarted in OFF");
            check(restarted.removalGeneration() == 1, "restart retains durable watermark");
            check(!restarted.permitsAuxiliaryLoad(false, savedVillager), "first old villager chunk load after restart rejected");
            check(!restarted.permitsAuxiliaryLoad(false, legacyMount), "legacy unloaded chunk after restart rejected");
            check(restarted.permitsAuxiliaryLoad(false, newMount), "new-generation mount survives restart");
            check(restarted.permitsAuxiliaryLoad(false, Set.of()), "untagged vanilla mob unaffected");
            check(restarted.permitsAuxiliaryLoad(true, savedVillager), "human with project and stale tags unaffected");
            check(!restarted.permitsAuxiliaryLoad(false, Set.of("mc1_role", "mc1_spawn_epoch_bad")), "malformed scoped stamp fails closed");
            check(!restarted.permitsAuxiliaryLoad(false, Set.of("mc1_role", "mc1_spawn_epoch_0", "mc1_spawn_epoch_2")), "ambiguous scoped stamps rejected");
            restarted.set(true);
            restarted.acknowledge(3);
            restarted.set(false);
            check(!restarted.permitsAuxiliaryLoad(false, newMount), "next removal retires prior new population too");
            // Backward-compatible upgrade of the original persisted format, without
            // forgetting an earlier removal when this version first starts OFF.
            Files.writeString(file, "1 off 2 false\n");
            restarted.load(file);
            check(restarted.healthy() && restarted.removalGeneration() == 1, "v1 OFF migration infers prior ON");
            check(!restarted.permitsAuxiliaryLoad(false, legacyMount), "v1 migration cannot resurrect legacy auxiliaries");
            restarted.set(true);
            check(Files.readString(file).startsWith("2 on 3 true 3"), "next write upgrades atomically to v2");
            System.out.println("NpcSpawnLifecycleTest PASS (" + checks + " checks)");
        } finally {
            try (var files = Files.walk(root)) {
                for (Path f : files.sorted(java.util.Comparator.reverseOrder()).toList()) Files.deleteIfExists(f);
            }
        }
    }
}
