package dev.nguyenngocminh.mc1.humanai;

import java.util.ArrayList;
import java.util.List;

/** The geometry behind the strong moves and the auras, without Minecraft types. Points are {x, y, z} seen from the middle. */
public final class MoveShapes {

    /** A leap follows its mark until so many ticks before it lands: the last moment to sidestep the blow itself. */
    public static final int LEAP_LOCK_TICKS = 4;
    public static final double LEAP_MAX_SPEED = 0.95;
    /** A dive from the sky follows at a walk: who runs from the first moment gets out of the middle, who strolls does not. */
    public static final double DIVE_FOLLOW = 0.22;

    private MoveShapes() {
    }

    /** Ticks until somebody `above` blocks over the mark with this upward speed is down at its height. */
    static int airTicks(double vy, double above) {
        int t = 0;
        for (double y = above, v = vy; t < 80 && (v > 0 || y > 0); t++) {
            y += v;
            v = (v - 0.08) * 0.98;
        }
        return Math.max(1, t);
    }

    /** Flat speed {x, z} that brings him over the mark just when he comes down. */
    static double[] leapSpeed(double dx, double dz, int ticksLeft) {
        double far = Math.hypot(dx, dz), speed = Math.min(LEAP_MAX_SPEED, far / Math.max(1, ticksLeft));
        return far < 0.05 ? new double[]{0, 0} : new double[]{dx / far * speed, dz / far * speed};
    }

    /** What of a blow is left at this distance from its middle: all of it inside `core`, then less, nothing outside `edge`. */
    static double falloff(double far, double core, double edge) {
        return far <= core ? 1.0 : far >= edge ? 0.0 : 1.0 - 0.7 * (far - core) / (edge - core);
    }

    /** A blade of air: a bow of `degrees` around the direction (x, z), leaning by `tilt` radians. */
    static List<double[]> crescent(double x, double z, double radius, double degrees, double tilt, int points) {
        List<double[]> out = new ArrayList<>();
        double yaw = Math.atan2(z, x), half = Math.toRadians(degrees) / 2;
        for (int i = 0; i < points; i++) {
            double a = -half + 2 * half * i / Math.max(1, points - 1), side = Math.sin(a) * radius;
            double front = Math.cos(a) * radius, flat = side * Math.cos(tilt);
            out.add(new double[]{Math.cos(yaw) * front - Math.sin(yaw) * flat, side * Math.sin(tilt), Math.sin(yaw) * front + Math.cos(yaw) * flat});
        }
        return out;
    }

    /** `strands` lines winding up around the middle. */
    static List<double[]> helix(double radius, double height, double turns, double phase, int strands, int points) {
        List<double[]> out = new ArrayList<>();
        for (int s = 0; s < strands; s++) {
            for (int i = 0; i < points; i++) {
                double up = (double) i / Math.max(1, points - 1), a = phase + 2 * Math.PI * (s / (double) strands + turns * up);
                out.add(new double[]{Math.cos(a) * radius, up * height, Math.sin(a) * radius});
            }
        }
        return out;
    }

    /** Even points on a ball. */
    static List<double[]> ball(double radius, int points) {
        List<double[]> out = new ArrayList<>();
        for (int i = 0; i < points; i++) {
            double y = 1 - 2 * (i + 0.5) / points, r = Math.sqrt(1 - y * y), a = Math.PI * (1 + Math.sqrt(5)) * i;
            out.add(new double[]{Math.cos(a) * r * radius, y * radius, Math.sin(a) * r * radius});
        }
        return out;
    }

    /** A pair of wings behind somebody who looks along `yaw` (degrees, as the game counts them); `beat` -1..1 folds and spreads them. */
    static List<double[]> wings(double yaw, double beat, double span) {
        List<double[]> out = new ArrayList<>();
        double rad = Math.toRadians(yaw), lookX = -Math.sin(rad), lookZ = Math.cos(rad), open = 0.75 + 0.2 * beat;
        for (int side = -1; side <= 1; side += 2) {
            for (int i = 1; i <= 7; i++) {
                double out1 = i / 7.0 * span, up = Math.sin(i / 7.0 * Math.PI * 0.8) * span * 0.55;
                for (int feather = 0; feather < 2; feather++) {
                    double drop = feather * (0.25 + 0.45 * i / 7.0), flat = out1 * open, back = 0.3 + out1 * (1 - open) * 1.4;
                    out.add(new double[]{lookZ * side * flat - lookX * back, 1.25 + up - drop, -lookX * side * flat - lookZ * back});
                }
            }
        }
        return out;
    }

    /** How far beside the line from (0,0) along the unit direction (wx, wz) a point lies; infinite behind it or beyond `length`. */
    static double besideLine(double x, double z, double wx, double wz, double length) {
        double along = x * wx + z * wz;
        return along < 0 || along > length ? Double.POSITIVE_INFINITY : Math.abs(x * wz - z * wx);
    }

    /** The unit direction (x, z) turned toward (tx, tz) by at most `max` radians. */
    static double[] turn(double x, double z, double tx, double tz, double max) {
        double now = Math.atan2(z, x), want = Math.atan2(tz, tx), by = Math.IEEEremainder(want - now, 2 * Math.PI);
        double a = now + Math.max(-max, Math.min(max, by));
        return new double[]{Math.cos(a), Math.sin(a)};
    }
}
