package mc1.airtest;
import com.mojang.blaze3d.vertex.PoseStack;
import dev.nguyenngocminh.mc1.humanai.*;
import net.minecraft.client.renderer.*;
import net.minecraft.client.renderer.entity.DisplayRenderer.ItemDisplayRenderer;
import net.minecraft.client.renderer.entity.state.ItemDisplayEntityRenderState;
import net.minecraft.client.resources.model.cuboid.*;
import org.joml.*;
import java.lang.reflect.*;
import java.nio.file.*;
import com.google.gson.*;
public final class ViewProjectionBoundary {
 public static void main(String[] args)throws Exception {
  var f=sun.misc.Unsafe.class.getDeclaredField("theUnsafe");f.setAccessible(true);var unsafe=(sun.misc.Unsafe)f.get(null);
  var renderer=(ItemDisplayRenderer)unsafe.allocateInstance(ItemDisplayRenderer.class);
  var state=new ItemDisplayEntityRenderState();state.item.newLayer();Matrix4f[] matrix={null};
  SubmitNodeCollector collector=(SubmitNodeCollector)Proxy.newProxyInstance(ViewProjectionBoundary.class.getClassLoader(),new Class[]{SubmitNodeCollector.class},(p,m,a)->{if(m.getName().equals("submitItem"))matrix[0]=new Matrix4f(((PoseStack)a[0]).last().pose());return null;});
  JsonObject output=new JsonObject();float worstTop=1;
  for(boolean before:new boolean[]{true,false}) {
   for(int pitch=0;pitch<=40;pitch+=10)for(int yaw=-30;yaw<=30;yaw+=15) {
    Quaternionf bank=new Quaternionf().rotateZ((float)java.lang.Math.toRadians(12));
    Vector3f eye=bank.transform(new Vector3f(before?-1.35f:AirSupportPolicy.SEAT_X,.05f,0)).add(0,1.62f,0);
    Vector3f gun=bank.transform(new Vector3f(-1.72f,.05f+(before?1.35f:AirSupportPolicy.GUN_HEIGHT),.25f));
    float pr=(float)java.lang.Math.toRadians(pitch),yr=(float)java.lang.Math.toRadians(yaw);
    Vector3f forward=new Vector3f(-(float)java.lang.Math.cos(pr)*(float)java.lang.Math.cos(yr),-(float)java.lang.Math.sin(pr),(float)java.lang.Math.cos(pr)*(float)java.lang.Math.sin(yr));
    Vector3f right=new Vector3f(forward).cross(0,1,0).normalize(),up=new Vector3f(right).cross(forward).normalize();
    Vector3f direction=new Vector3f(eye).add(new Vector3f(forward).mul(96)).sub(gun).normalize();
    Quaternionf q=new Quaternionf().rotationTo(new Vector3f(0,0,1),direction);
    float scale=before?1:AirSupportPolicy.GUN_SCALE;float minY=1;JsonArray polygons=new JsonArray();
    for(String name:new String[]{"gatling","barrels"})try(var reader=Files.newBufferedReader(Path.of(args[0],"assets/mc1/models/air/"+name+".json"))) {
     var model=CuboidModel.fromStream(reader);PoseStack stack=new PoseStack();stack.translate(gun.x,gun.y,gun.z);stack.mulPose(AirSupport.displayTransformation(q,scale));renderer.submitInner(state,stack,collector,0,0);
     Vector3f visualMuzzle=matrix[0].transformPosition(new Vector3f(.5f,.5f,(8+1.8f*2)/16));
     Vector3f shotMuzzle=new Vector3f(gun).add(new Vector3f(direction).mul(before?1.8f:AirSupportPolicy.MUZZLE_LENGTH));
     if(visualMuzzle.distance(shotMuzzle)>.00001f)throw new AssertionError("Visual/authoritative muzzle mismatch");
     for(var e:((UnbakedCuboidGeometry)model.geometry()).elements()) {
      Vector3f[] corners=new Vector3f[8];int n=0;
      for(float x:new float[]{e.from().x(),e.to().x()})for(float y:new float[]{e.from().y(),e.to().y()})for(float z:new float[]{e.from().z(),e.to().z()}) {
       Vector3f world=matrix[0].transformPosition(new Vector3f(x,y,z).div(16)).sub(eye);
       corners[n++]=new Vector3f(world.dot(right),world.dot(up),world.dot(forward));
       if(world.dot(forward)>.05) {
        float sx=.5f+.5f*world.dot(right)/(world.dot(forward)*(float)java.lang.Math.tan(java.lang.Math.toRadians(35))*16/9);
        float sy=.5f-.5f*world.dot(up)/(world.dot(forward)*(float)java.lang.Math.tan(java.lang.Math.toRadians(35)));
        if(sx>=0&&sx<=1)minY=java.lang.Math.min(minY,sy);
       }
      }
      for(int[] face:new int[][]{{0,1,3,2},{4,6,7,5},{0,4,5,1},{2,3,7,6},{0,2,6,4},{1,5,7,3}}) {
       JsonArray poly=new JsonArray();for(int idx:face){JsonArray v=new JsonArray();v.add(corners[idx].x);v.add(corners[idx].y);v.add(corners[idx].z);poly.add(v);}polygons.add(poly);
      }
     }
    }
    if(!before)worstTop=java.lang.Math.min(worstTop,minY);
    if(yaw==0&&pitch==20)output.add(before?"before":"after",polygons);
    System.out.printf(java.util.Locale.ROOT,"%s pitch=%d yaw=%d top_screen_y=%.3f%n",before?"before":"after",pitch,yaw,minY);
    // Normal downward aim must keep the entire gun below the central 70% of the screen.
    if(!before && minY<.70f)throw new AssertionError("Gun obstructs normal aiming area: "+minY);
   }
  }
  Files.writeString(Path.of(args[1]),new Gson().toJson(output));
  System.out.println("NATIVE_VIEW_PROJECTION_PASS: 25 aim directions per layout, FOV70 16:9; after worst top y="+worstTop);
 }
}
