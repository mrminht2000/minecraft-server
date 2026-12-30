package dev.nguyenngocminh.mc1.airclient;
import net.minecraft.world.phys.Vec3;
/** Render-only interpolation. Never mutates player coordinates, look, input or acknowledgements. */
public final class AirCameraSmoother {
    public static final double MAX_LAG=.35;
    private Vec3 shown;
    private long last;
    public void clear() { shown=null;last=0; }
    public Vec3 sample(Vec3 target,long now) {
        double dt=(now-last)/1_000_000_000.0;last=now;
        if(shown==null || dt<0 || dt>.25 || shown.distanceToSqr(target)>16) return shown=target;
        double alpha=1-Math.exp(-dt/.05);
        shown=shown.add(target.subtract(shown).scale(alpha));
        Vec3 lag=shown.subtract(target);
        if(lag.lengthSqr()>MAX_LAG*MAX_LAG) shown=target.add(lag.normalize().scale(MAX_LAG));
        return shown;
    }
}
