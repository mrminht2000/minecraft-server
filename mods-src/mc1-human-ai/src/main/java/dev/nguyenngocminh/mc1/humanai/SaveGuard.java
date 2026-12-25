package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.TicketType;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;

import java.util.Collections;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Coordinates chunk persistence with builder job ledger writes (`mc1-builder-jobs.nbt`).
 *
 * Minecraft 26.4.1 eagerly saves dirty chunks roughly every 10 seconds via
 * {@code ChunkMap.saveChunksEagerly -> ChunkMap.saveChunkIfNeeded}.
 * Guarded chunks are:
 *  - Pinned in memory with a non-persisted custom {@link TicketType} (immune to `/forceload remove`).
 *  - Skipped by {@code ChunkMap.saveChunkIfNeeded} outside an active world save pass.
 *  - Flushed synchronously via {@code ChunkMap.synchronize(true)} in {@code AFTER_SAVE} before
 *    the atomic ledger write, and only released once that level was actually saved (`!noSave || force`).
 */
public final class SaveGuard {

    private static TicketType saveGuardTicket;

    private static final Map<ResourceKey<Level>, Set<Long>> GUARDED_CHUNKS = new ConcurrentHashMap<>();
    private static final Set<ResourceKey<Level>> SAVING_LEVELS = ConcurrentHashMap.newKeySet();
    private static volatile long saveStartNanos = 0L;

    public record SaveOutcome(Set<ResourceKey<Level>> savedLevels, Set<ResourceKey<Level>> skippedGuardedLevels, boolean flushedGuarded) {
        public boolean hasSkippedGuardedLevel() {
            return !skippedGuardedLevels.isEmpty();
        }
    }

    private SaveGuard() {
    }

    public static void init() {
        if (saveGuardTicket == null) {
            saveGuardTicket = Registry.register(
                    BuiltInRegistries.TICKET_TYPE,
                    Identifier.fromNamespaceAndPath("mc1_human_ai", "save_guard"),
                    new TicketType(TicketType.NO_TIMEOUT, TicketType.FLAG_LOADING | TicketType.FLAG_SIMULATION)
            );
        }
    }

    public static void markBlock(ServerLevel level, BlockPos pos) {
        if (level == null || pos == null) return;
        markChunk(level, ChunkPos.unpack(ChunkPos.pack(pos)));
    }

    public static void markChunk(ServerLevel level, ChunkPos cp) {
        if (level == null || cp == null) return;
        ResourceKey<Level> dim = level.dimension();
        Set<Long> set = GUARDED_CHUNKS.computeIfAbsent(dim, k -> ConcurrentHashMap.newKeySet());
        if (set.add(cp.pack()) && saveGuardTicket != null) {
            // Radius 2 guarantees FULL + ENTITY_TICKING status so chunk never unloads before AFTER_SAVE.
            level.getChunkSource().addTicketWithRadius(saveGuardTicket, cp, 2);
        }
    }

    public static boolean isGuarded(ServerLevel level, ChunkPos cp) {
        if (level == null || cp == null) return false;
        Set<Long> set = GUARDED_CHUNKS.get(level.dimension());
        return set != null && set.contains(cp.pack());
    }

    public static boolean isSavingLevel(ServerLevel level) {
        return level != null && SAVING_LEVELS.contains(level.dimension());
    }

    public static void beginSave(MinecraftServer server, boolean flush, boolean force) {
        SAVING_LEVELS.clear();
        saveStartNanos = System.nanoTime();
        if (server == null) return;
        for (ServerLevel level : server.getAllLevels()) {
            boolean skipSave = SharedConstants.DEBUG_DONT_SAVE_WORLD || (level.noSave && !force);
            if (!skipSave) {
                SAVING_LEVELS.add(level.dimension());
            }
        }
    }

    public static SaveOutcome flushSavedLevels(MinecraftServer server, boolean flush, boolean force) {
        if (server == null) {
            SAVING_LEVELS.clear();
            return new SaveOutcome(Collections.emptySet(), Collections.emptySet(), false);
        }
        Set<ResourceKey<Level>> saved = new HashSet<>(SAVING_LEVELS);
        SAVING_LEVELS.clear();

        Set<ResourceKey<Level>> skippedGuarded = new HashSet<>();
        boolean flushedGuarded = false;
        for (ServerLevel level : server.getAllLevels()) {
            ResourceKey<Level> dim = level.dimension();
            Set<Long> guarded = GUARDED_CHUNKS.get(dim);
            if (guarded == null || guarded.isEmpty()) continue;
            if (!saved.contains(dim)) {
                skippedGuarded.add(dim);
                HumanAiManager.LOGGER.info(
                        "[MC1-HUMAN-AI] SAVE_GUARD_SKIP_NOSAVE level={} chunks={} force={}",
                        dim.identifier(), guarded.size(), force
                );
                continue;
            }
            try {
                // Ensure queued region file writes complete before mc1-builder-jobs.nbt is atomically replaced.
                long syncStart = System.nanoTime();
                level.getChunkSource().chunkMap.synchronize(true).join();
                long syncMs = (System.nanoTime() - syncStart) / 1_000_000L;
                long totalSaveMs = (saveStartNanos > 0L) ? ((System.nanoTime() - saveStartNanos) / 1_000_000L) : -1L;
                flushedGuarded = true;
                HumanAiManager.LOGGER.info(
                        "[MC1-HUMAN-AI] SAVE_GUARD_FLUSH level={} chunks={} flush={} syncMs={} totalSaveMs={}",
                        dim.identifier(), guarded.size(), flush, syncMs, totalSaveMs
                );
            } catch (Exception ex) {
                skippedGuarded.add(dim);
                saved.remove(dim);
                HumanAiManager.LOGGER.warn(
                        "[MC1-HUMAN-AI] SAVE_GUARD_FLUSH_FAILED level={} err={}",
                        dim.identifier(), ex.toString()
                );
            }
        }
        return new SaveOutcome(saved, skippedGuarded, flushedGuarded);
    }

    public static void releaseLevels(MinecraftServer server, Set<ResourceKey<Level>> savedLevels) {
        if (server == null || savedLevels == null || savedLevels.isEmpty()) return;
        for (ServerLevel level : server.getAllLevels()) {
            ResourceKey<Level> dim = level.dimension();
            if (!savedLevels.contains(dim)) continue;
            Set<Long> guarded = GUARDED_CHUNKS.remove(dim);
            if (guarded == null || guarded.isEmpty()) continue;
            if (saveGuardTicket != null) {
                for (long packed : guarded) {
                    level.getChunkSource().removeTicketWithRadius(saveGuardTicket, ChunkPos.unpack(packed), 2);
                }
            }
        }
    }
}
