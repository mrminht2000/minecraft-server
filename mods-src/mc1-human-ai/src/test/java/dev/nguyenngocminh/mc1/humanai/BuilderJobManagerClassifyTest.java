package dev.nguyenngocminh.mc1.humanai;

import dev.nguyenngocminh.mc1.humanai.BuilderJobManager.RebuildReconcileAction;

/**
 * Standalone unit test for {@link BuilderJobManager#classifyMoveRebuildOp} and
 * {@link BuilderJobManager#shouldGuardMode}. Zero external test dependencies.
 */
public final class BuilderJobManagerClassifyTest {

    private static int passed = 0;

    private static void checkEqual(String label, Object expected, Object actual) {
        if (!java.util.Objects.equals(expected, actual)) {
            throw new AssertionError(label + ": expected=" + expected + " actual=" + actual);
        }
        passed++;
        System.out.println("[PASS] " + label + " -> " + actual);
    }

    public static void main(String[] args) {
        // classifyMoveRebuildOp: 6 branches
        checkEqual(
                "live_differs_from_target_keeps_op",
                RebuildReconcileAction.KEEP,
                BuilderJobManager.classifyMoveRebuildOp(false, false, false, true, false)
        );
        checkEqual(
                "pending_dismantle_at_pos_keeps_op",
                RebuildReconcileAction.KEEP,
                BuilderJobManager.classifyMoveRebuildOp(true, true, false, true, false)
        );
        checkEqual(
                "already_marked_placed_skips_without_deducting",
                RebuildReconcileAction.SKIP_ALREADY_PLACED,
                BuilderJobManager.classifyMoveRebuildOp(true, false, true, true, false)
        );
        checkEqual(
                "legacy_missing_expected_prev_skips_without_deducting",
                RebuildReconcileAction.SKIP_LEGACY_NO_EXPECTED_PREV,
                BuilderJobManager.classifyMoveRebuildOp(true, false, false, false, false)
        );
        checkEqual(
                "expected_prev_matches_target_skips_without_deducting",
                RebuildReconcileAction.SKIP_MATCHED_ORIGINAL,
                BuilderJobManager.classifyMoveRebuildOp(true, false, false, true, true)
        );
        checkEqual(
                "changed_by_move_consumes_escrow",
                RebuildReconcileAction.SKIP_CONSUME_ESCROW,
                BuilderJobManager.classifyMoveRebuildOp(true, false, false, true, false)
        );

        // shouldGuardMode: MOVE only
        checkEqual("guard_mode_move", true, BuilderJobManager.shouldGuardMode("MOVE"));
        checkEqual("guard_mode_blueprint", false, BuilderJobManager.shouldGuardMode("BLUEPRINT"));
        checkEqual("guard_mode_flatten", false, BuilderJobManager.shouldGuardMode("FLATTEN"));
        checkEqual("guard_mode_empty", false, BuilderJobManager.shouldGuardMode(""));
        checkEqual("guard_mode_null", false, BuilderJobManager.shouldGuardMode(null));

        System.out.println("ALL " + passed + " ASSERTIONS PASSED");
    }
}
