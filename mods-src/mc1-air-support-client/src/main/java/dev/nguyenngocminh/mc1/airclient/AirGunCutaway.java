package dev.nguyenngocminh.mc1.airclient;

import com.mojang.blaze3d.vertex.PoseStack;
import java.lang.reflect.*;
import java.util.*;
import net.minecraft.client.model.geom.builders.UVPair;
import net.minecraft.client.renderer.*;
import net.minecraft.client.renderer.state.level.CameraRenderState;
import net.minecraft.client.resources.model.geometry.*;
import org.joml.*;

/** Pilot-only near-gun cutaway. Never translates geometry or invents a viewmodel muzzle. */
public final class AirGunCutaway {
    public static final float TOP=.90f;
    private AirGunCutaway() {}
    public interface State {
        String mc1$gunSession();
        void mc1$gunSession(String token);
    }
    public static SubmitNodeCollector wrap(SubmitNodeCollector target, CameraRenderState camera) {
        // Native entity poses are camera-relative; view rotation is applied separately by LevelRenderer.
        Matrix4f viewProjection=new Matrix4f(camera.projectionMatrix).mul(camera.viewRotationMatrix);
        return (SubmitNodeCollector)Proxy.newProxyInstance(AirGunCutaway.class.getClassLoader(),new Class<?>[]{SubmitNodeCollector.class},
            (proxy,method,args)-> {
                if(method.getName().equals("submitItem")) {
                    Matrix4f clip=new Matrix4f(viewProjection).mul(((PoseStack)args[0]).last().pose());
                    args[6]=clip((ItemQuads)args[6],clip);
                }
                try { return method.invoke(target,args); }
                catch(InvocationTargetException failure) { throw failure.getCause(); }
            });
    }
    private record Vertex(Vector3fc p,long uv) {}
    private static float distance(Vector3fc p, Vector4f plane) {
        return plane.x*p.x()+plane.y*p.y()+plane.z*p.z()+plane.w;
    }
    private static Vertex interpolate(Vertex a,Vertex b,float t) {
        return new Vertex(new Vector3f(a.p).lerp(b.p,t),UVPair.pack(
            UVPair.unpackU(a.uv)+(UVPair.unpackU(b.uv)-UVPair.unpackU(a.uv))*t,
            UVPair.unpackV(a.uv)+(UVPair.unpackV(b.uv)-UVPair.unpackV(a.uv))*t));
    }
    private static BakedQuad quad(BakedQuad source,Vertex a,Vertex b,Vertex c,Vertex d) {
        return new BakedQuad(a.p,b.p,c.p,d.p,a.uv,b.uv,c.uv,d.uv,source.direction(),source.materialInfo());
    }
    /** Clip in original model coordinates, interpolating UVs; retained points are never moved. */
    public static ItemQuads clip(ItemQuads source,Matrix4fc clip) {
        float k=2*TOP-1;
        Vector4f plane=new Vector4f(-(clip.m01()+k*clip.m03()),-(clip.m11()+k*clip.m13()),
            -(clip.m21()+k*clip.m23()),-(clip.m31()+k*clip.m33()));
        Map<BakedQuad,List<BakedQuad>> cache=new IdentityHashMap<>();
        java.util.function.Function<List<BakedQuad>,List<BakedQuad>> convert=input->{
            List<BakedQuad> output=new ArrayList<>();
            for(BakedQuad q:input)output.addAll(cache.computeIfAbsent(q,key->{
                List<Vertex> clipped=new ArrayList<>(5);boolean allInside=true;
                for(int i=0;i<4;i++) {
                    Vertex a=new Vertex(q.position(i),q.packedUV(i)),b=new Vertex(q.position((i+1)%4),q.packedUV((i+1)%4));
                    float da=distance(a.p,plane),db=distance(b.p,plane);
                    if(da>=0)clipped.add(a);else allInside=false;
                    if((da>=0)!=(db>=0))clipped.add(interpolate(a,b,da/(da-db)));
                }
                if(allInside)return List.of(q);
                if(clipped.size()<3)return List.of();
                if(clipped.size()==4)return List.of(quad(q,clipped.get(0),clipped.get(1),clipped.get(2),clipped.get(3)));
                List<BakedQuad> pieces=new ArrayList<>();
                for(int i=1;i<clipped.size()-1;i++)pieces.add(quad(q,clipped.get(0),clipped.get(i),clipped.get(i+1),clipped.get(i+1)));
                return pieces;
            }));
            return output;
        };
        return new ItemQuads(convert.apply(source.all()),convert.apply(source.solid()),convert.apply(source.translucent()));
    }
}
