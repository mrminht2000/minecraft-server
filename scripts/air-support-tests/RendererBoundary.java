package mc1.airtest;
import com.mojang.blaze3d.vertex.PoseStack;
import dev.nguyenngocminh.mc1.humanai.AirSupport;
import net.minecraft.client.renderer.*;
import net.minecraft.client.renderer.entity.DisplayRenderer.ItemDisplayRenderer;
import net.minecraft.client.renderer.entity.state.ItemDisplayEntityRenderState;
import org.joml.*;
import java.lang.reflect.*;
public final class RendererBoundary {
 public static void main(String[] args)throws Exception {
  var f=sun.misc.Unsafe.class.getDeclaredField("theUnsafe");f.setAccessible(true);var unsafe=(sun.misc.Unsafe)f.get(null);
  ItemDisplayRenderer renderer=(ItemDisplayRenderer)unsafe.allocateInstance(ItemDisplayRenderer.class);
  ItemDisplayEntityRenderState state=new ItemDisplayEntityRenderState();state.item.newLayer();
  Matrix4f[] matrix={null};
  SubmitNodeCollector collector=(SubmitNodeCollector)Proxy.newProxyInstance(RendererBoundary.class.getClassLoader(),new Class[]{SubmitNodeCollector.class},(p,m,a)->{if(m.getName().equals("submitItem"))matrix[0]=new Matrix4f(((PoseStack)a[0]).last().pose());return null;});
  Vector3f[] points={new Vector3f(-1.45f,.015f,.1f),new Vector3f(0,1.5f,-6.5f),new Vector3f(0,0,0),new Vector3f(0,0,1.8f)};
  String[] labels={"footplate","tail attachment","gun receiver","muzzle"};
  for(int age=0;age<480;age+=8) {
   var orbit=dev.nguyenngocminh.mc1.humanai.AirSupportPolicy.orbit(0,64,0,24,18,age);
   Quaternionf root=new Quaternionf().rotateY((float)orbit.heading()).rotateZ((float)orbit.bank());
   for(int i=0;i<points.length;i++) {
    Quaternionf q=i<2?root:new Quaternionf().rotationTo(new Vector3f(0,0,1),new Vector3f(-.8f,.3f,.5f).normalize());
    PoseStack stack=new PoseStack();stack.mulPose(AirSupport.displayTransformation(q,1));renderer.submitInner(state,stack,collector,0,0);
    Vector3f model=new Vector3f(points[i]).mul(2).add(8,8,8).div(16);
    Vector3f actual=matrix[0].transformPosition(model),expected=q.transform(new Vector3f(points[i]));
    if(actual.distance(expected)>.00001)throw new AssertionError(labels[i]+" actual "+actual+" expected "+expected);
   }
  }
  if(args.length>0) {
   var poses=new com.google.gson.JsonObject();
   Quaternionf root=new Quaternionf().rotateZ((float)java.lang.Math.toRadians(12));
   Vector3f mount=root.transform(new Vector3f(-1.72f,.05f,.25f));
   Vector3f gun=new Vector3f(mount).add(root.transform(new Vector3f(0,dev.nguyenngocminh.mc1.humanai.AirSupportPolicy.GUN_HEIGHT,0)));
   String[] names={"helicopter","rotor","tail_rotor","mount","gatling","barrels"};
   Vector3f[] shifts={new Vector3f(),root.transform(new Vector3f(0,2.8f,0)),root.transform(new Vector3f(.25f,1.5f,-6.5f)),mount,gun,gun};
   Quaternionf gunQ=new Quaternionf().rotationTo(new Vector3f(0,0,1),new Vector3f(-1,0,0));
   Quaternionf[] rotations={root,root,new Quaternionf(root).rotateY((float)java.lang.Math.PI/2),root,gunQ,gunQ};
   for(int i=0;i<names.length;i++) {
    PoseStack stack=new PoseStack();stack.translate(shifts[i].x,shifts[i].y,shifts[i].z);float scale=i==3?dev.nguyenngocminh.mc1.humanai.AirSupportPolicy.MOUNT_SCALE:i>=4?dev.nguyenngocminh.mc1.humanai.AirSupportPolicy.GUN_SCALE:1;
    stack.mulPose(AirSupport.displayTransformation(rotations[i],scale));
    renderer.submitInner(state,stack,collector,0,0);
    var arr=new com.google.gson.JsonArray();for(float v:matrix[0].get(new float[16]))arr.add(v);poses.add(names[i],arr);
   }
   java.nio.file.Files.writeString(java.nio.file.Path.of(args[0]),new com.google.gson.GsonBuilder().setPrettyPrinting().create().toJson(poses)+"\n");
  }
  System.out.println("RENDERER_BOUNDARY_PASS: 240 actual MC26.4.1 submitInner coordinate checks; exported units -> centering -> Y-pi -> corrective right rotation -> scale -> physical pose; footplate/tail/receiver/muzzle");
 }
}
