package dev.nguyenngocminh.mc1.humanai;

/**
 * Wind-up of one strong move (no Minecraft classes): about a second in which the player sees it coming and can dodge.
 * It is broken off when the NPC takes a heavy blow or loses its target, and never follows another strong move at once.
 */
public final class BigMovePolicy {

    public enum Phase { NO, WAIT, GO }

    public static final int DEFAULT_WARN_TICKS = 20;
    public static final int MIN_WARN_TICKS = 10;
    public static final int MAX_WARN_TICKS = 60;
    public static final long GAP_TICKS = 60L;           // 3 s of ordinary fighting between two strong moves
    public static final int GO_WINDOW_TICKS = 5;        // the move has to start right after the wind-up
    public static final int LOST_SIGHT_TICKS = 10;
    public static final float STAGGER_HP_RATIO = 0.25f;
    public static final float STAGGER_MIN_DAMAGE = 8.0f; // with little health a quarter would be any single blow

    private String kind = "";
    private int ticksLeft;
    private String ready = "";
    private long readyUntil;
    private long lastEnd = -100000L;
    private float damage;
    private int blindTicks;

    /** Ask every tick while the move is wanted: NO = not now, WAIT = winding up, GO = do it now (said once). */
    public Phase ask(String wanted, int ticks, long now) {
        if (!ready.isEmpty() && now > readyUntil) {
            ready = "";
        }
        if (ready.equals(wanted) && !wanted.isEmpty()) {
            ready = "";
            return Phase.GO;
        }
        if (ticksLeft > 0) {
            return kind.equals(wanted) ? Phase.WAIT : Phase.NO;
        }
        if (!ready.isEmpty() || now - lastEnd < GAP_TICKS) {
            return Phase.NO;
        }
        kind = wanted;
        ticksLeft = Math.max(MIN_WARN_TICKS, Math.min(MAX_WARN_TICKS, ticks));
        damage = 0.0f;
        blindTicks = 0;
        return Phase.WAIT;
    }

    public boolean isWindingUp() {
        return ticksLeft > 0;
    }

    public int ticksLeft() {
        return ticksLeft;
    }

    public String kind() {
        return kind;
    }

    public void onHurt(float amount) {
        if (ticksLeft > 0) {
            damage += Math.max(0.0f, amount);
        }
    }

    /** One tick of the wind-up. NO = broken off, WAIT = goes on, GO = finished: ask() now answers GO. */
    public Phase tick(boolean hasTarget, boolean seesTarget, float maxHealth, long now) {
        if (ticksLeft <= 0) {
            return Phase.NO;
        }
        blindTicks = seesTarget ? 0 : blindTicks + 1;
        if (!hasTarget || blindTicks > LOST_SIGHT_TICKS || damage >= Math.max(STAGGER_MIN_DAMAGE, maxHealth * STAGGER_HP_RATIO)) {
            cancel(now);
            return Phase.NO;
        }
        if (--ticksLeft > 0) {
            return Phase.WAIT;
        }
        ready = kind;
        readyUntil = now + GO_WINDOW_TICKS;
        lastEnd = now;
        return Phase.GO;
    }

    public void cancel(long now) {
        if (ticksLeft > 0) {
            ticksLeft = 0;
            lastEnd = now;
        }
        ready = "";
    }
}
