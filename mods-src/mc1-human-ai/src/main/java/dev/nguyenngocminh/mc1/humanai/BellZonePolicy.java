package dev.nguyenngocminh.mc1.humanai;

/** Decides when a player is told about entering or leaving a Bell zone, and when the status icon is shown. */
public final class BellZonePolicy {
    /** Same minimum gap for both messages, so walking along the border does not spam the player. */
    public static final long NOTICE_GAP_TICKS = 1200L; // 60s
    /** The icon outlives one missed check (checks run every 60 ticks) and disappears by itself after a relog. */
    public static final int ICON_TICKS = 200;

    public enum Notice { NONE, ENTER, LEAVE }

    private boolean inside;
    private int outsideChecks;
    private long lastNoticeTick = -NOTICE_GAP_TICKS;

    public boolean isInside() {
        return inside;
    }

    /** Feed one zone check. Leaving counts only after two checks in a row outside the zone. */
    public Notice update(boolean nearBell, long tick) {
        if (nearBell) {
            outsideChecks = 0;
            if (inside) return Notice.NONE;
            inside = true;
            return notice(Notice.ENTER, tick);
        }
        if (!inside || ++outsideChecks < 2) return Notice.NONE;
        inside = false;
        return notice(Notice.LEAVE, tick);
    }

    private Notice notice(Notice kind, long tick) {
        if (tick - lastNoticeTick < NOTICE_GAP_TICKS) return Notice.NONE;
        lastNoticeTick = tick;
        return kind;
    }

    public static String text(Notice kind, boolean vietnamese) {
        return switch (kind) {
            case ENTER -> vietnamese ? "🔔 Vùng Bell: cướp không xuất hiện ở đây." : "🔔 Bell zone: no new outlaws here.";
            case LEAVE -> vietnamese ? "Bạn đã rời vùng Bell." : "You left the Bell zone.";
            case NONE -> "";
        };
    }
}
