package dev.nguyenngocminh.mc1.humanai;

import java.util.UUID;

/** Pure, deterministic rules; all times are SERVER ticks, never client timestamps. */
public final class AirSupportPolicy {
    public static final String PILOT = "MoonGrumKnight";
    // World-space presentation dimensions; muzzle ray uses the same scaled barrel length.
    public static final float SEAT_X=-1.60f, GUN_HEIGHT=.45f, GUN_SCALE=.50f;
    public static final float MOUNT_SCALE=GUN_HEIGHT/1.35f, MUZZLE_LENGTH=1.8f*GUN_SCALE;
    public static final double ROTOR_STEP=.25, TAIL_ROTOR_STEP=.40, BARREL_STEP=.40;
    public static final String ENTITY_TAG = "mc1_air_support_v1";
    public static boolean ownedDisplay(boolean itemDisplay, java.util.Set<String> tags) {
        return itemDisplay && tags.contains(ENTITY_TAG);
    }
    public static boolean expired(long start,long now,int duration) { return now-start>=duration; }
    public static final int PROTOCOL = 2, INPUT_TIMEOUT = 8, SHOT_INTERVAL = 2;
    private AirSupportPolicy() {}
    public static boolean identity(String name, UUID actual, UUID expected, boolean fake) {
        return !fake && PILOT.equals(name) && expected.equals(actual);
    }
    public record Orbit(double x, double y, double z, double heading, double bank) {}
    public static Orbit orbit(double x, double y, double z, double radius, double height, long age) {
        double a = age * (Math.PI * 2 / 480.0);
        // Local +Z is forward; +X is outward. Positive roll lowers the inward (-X) side.
        return new Orbit(x + Math.cos(a)*radius, y + height, z + Math.sin(a)*radius, -a, Math.toRadians(12));
    }
    public static final class Trigger {
        private int sequence = -1;
        private long lastPacket = Long.MIN_VALUE/2, started = -1, lastShot = Long.MIN_VALUE/2;
        private boolean held;
        private long budgetTick=Long.MIN_VALUE;
        private int packets;
        public boolean accept(int seq, boolean down, long tick) {
            if (seq < 0 || seq > 10000 || seq <= sequence) {
                reset(); return false;
            }
            if (budgetTick!=tick) { budgetTick=tick; packets=0; }
            // Bound processing without confusing ordinary ordered delivery batches with release.
            // Releases always stop, including over-budget packets; shots remain server-timed.
            if (++packets>64) { sequence=seq; reset(); return !down; }
            if (tick - lastPacket > INPUT_TIMEOUT) reset();
            sequence = seq; lastPacket = tick;
            if (!down) reset();
            else if (!held) { held = true; started = tick; }
            return true;
        }
        public void reset() { held = false; started = -1; }
        public boolean held(long tick) { if (tick-lastPacket > INPUT_TIMEOUT) reset(); return held; }
        public int spin(long tick) { return held(tick) ? (int)Math.min(1000, tick-started) : 0; }
        public boolean shoot(long tick, int spinup) {
            if (!held(tick) || tick-started < spinup || tick-lastShot < SHOT_INTERVAL) return false;
            lastShot=tick; return true;
        }
    }
}
