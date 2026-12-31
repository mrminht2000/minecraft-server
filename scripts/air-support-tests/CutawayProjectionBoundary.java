package mc1.airtest;
import com.mojang.blaze3d.vertex.PoseStack;
import dev.nguyenngocminh.mc1.humanai.*;
import dev.nguyenngocminh.mc1.airclient.AirGunCutaway;
import net.minecraft.client.renderer.*;
import net.minecraft.client.renderer.entity.DisplayRenderer.ItemDisplayRenderer;
import net.minecraft.client.renderer.entity.state.ItemDisplayEntityRenderState;
import net.minecraft.client.resources.model.cuboid.*;
import net.minecraft.client.resources.model.geometry.*;
import org.joml.*;
import java.lang.reflect.*;
import java.nio.file.*;
import java.util.*;
import com.google.gson.*;
/** Native submission and production cutaway; no GPU/window/world. */
public final class CutawayProjectionBoundary {
 public static void main(String[] args)throws Exception {
  var f=sun.misc.Unsafe.class.getDeclaredField("theUnsafe");f.setAccessible(true);var u=(sun.misc.Unsafe)f.get(null);
  var renderer=(ItemDisplayRenderer)u.allocateInstance(ItemDisplayRenderer.class);var state=new ItemDisplayEntityRenderState();state.item.newLayer();Matrix4f[] matrix={null};
  SubmitNodeCollector collector=(SubmitNodeCollector)Proxy.newProxyInstance(CutawayProjectionBoundary.class.getClassLoader(),new Class[]{SubmitNodeCollector.class},(p,m,a)->{if(m.getName().equals("submitItem"))matrix[0]=new Matrix4f(((PoseStack)a[0]).last().pose());return null;});
  int[][] faces={{0,1,3,2},{4,6,7,5},{0,4,5,1},{2,3,7,6},{0,2,6,4},{1,5,7,3}};
  List<ItemQuads> models=new ArrayList<>();
  for(String name:new String[]{"gatling","barrels","mount"})try(var reader=Files.newBufferedReader(Path.of(args[0],"assets/mc1/models/air/"+name+".json"))){
   List<BakedQuad> qs=new ArrayList<>();var model=CuboidModel.fromStream(reader);
   for(var e:((UnbakedCuboidGeometry)model.geometry()).elements()){
    if(e.rotation()!=null)throw new AssertionError("Unexpected rotated cuboid");Vector3f[] v=new Vector3f[8];int n=0;
    for(float x:new float[]{e.from().x(),e.to().x()})for(float y:new float[]{e.from().y(),e.to().y()})for(float z:new float[]{e.from().z(),e.to().z()})v[n++]=new Vector3f(x,y,z).div(16);
    for(var face:faces)qs.add(new BakedQuad(v[face[0]],v[face[1]],v[face[2]],v[face[3]],0,0,0,0,net.minecraft.core.Direction.UP,null));
   }models.add(new ItemQuads(qs,qs,List.of()));
  }
  int cases=0,visible=0;float worst=1,maxMuzzle=0;var output=new JsonObject();
  for(int pitch=0;pitch<=70;pitch+=10)for(int yaw=-75;yaw<=75;yaw+=15)for(int fov:new int[]{70,90})for(float lag:new float[]{0,-.35f,.35f,-.664f,.664f})for(float range:new float[]{8,24,96})for(float spin:new float[]{0,.4f,.8f}){
   var bank=new Quaternionf().rotateZ((float)java.lang.Math.toRadians(12));var eye=bank.transform(new Vector3f(AirSupportPolicy.SEAT_X,.05f,0)).add(0,1.62f,0);var camera=new Vector3f(eye).add(0,0,lag);
   var mount=bank.transform(new Vector3f(-1.72f,.05f,.25f));var gun=bank.transform(new Vector3f(-1.72f,.05f+AirSupportPolicy.GUN_HEIGHT,.25f));
   float pr=(float)java.lang.Math.toRadians(pitch),yr=(float)java.lang.Math.toRadians(yaw);
   var forward=new Vector3f(-(float)java.lang.Math.cos(pr)*(float)java.lang.Math.cos(yr),-(float)java.lang.Math.sin(pr),(float)java.lang.Math.cos(pr)*(float)java.lang.Math.sin(yr));
   var direction=new Vector3f(eye).add(new Vector3f(forward).mul(range)).sub(gun).normalize();var q=new Quaternionf().rotationTo(new Vector3f(0,0,1),direction);
   var view=new Matrix4f().lookAt(new Vector3f(),forward,new Vector3f(0,1,0));var projection=new Matrix4f().perspective((float)java.lang.Math.toRadians(fov),16f/9,.05f,256);
   JsonArray before=new JsonArray(),after=new JsonArray();float top=1;
   for(int mi=0;mi<3;mi++){
    var rq=mi==2?new Quaternionf(bank):new Quaternionf(q);if(mi==1)rq.rotateZ(spin);var pos=new Vector3f(mi==2?mount:gun).sub(camera);var stack=new PoseStack();stack.translate(pos.x,pos.y,pos.z);stack.mulPose(AirSupport.displayTransformation(rq,mi==2?AirSupportPolicy.MOUNT_SCALE:AirSupportPolicy.GUN_SCALE));renderer.submitInner(state,stack,collector,0,0);
    if(mi<2){var visual=matrix[0].transformPosition(new Vector3f(.5f,.5f,(8+1.8f*2)/16));var physical=new Vector3f(gun).sub(camera).add(new Vector3f(direction).mul(AirSupportPolicy.MUZZLE_LENGTH));maxMuzzle=java.lang.Math.max(maxMuzzle,visual.distance(physical));}
    var mv=new Matrix4f(view).mul(matrix[0]);var clip=new Matrix4f(projection).mul(mv);var cut=AirGunCutaway.clip(models.get(mi),clip);
    for(var quad:cut.all())for(int i=0;i<4;i++){
     var p=clip.transform(new Vector4f(quad.position(i),1));if(p.y+(2*AirGunCutaway.TOP-1)*p.w>1e-5f)throw new AssertionError("Retained polygon crosses cut plane");if(p.w>.05f&&java.lang.Math.abs(p.x)<=p.w){float y=.5f-.5f*p.y/p.w;top=java.lang.Math.min(top,y);if(y<.89998f)throw new AssertionError("Gun above bottom tenth: "+y+" pitch="+pitch+" yaw="+yaw+" lag="+lag);}
    }
    boolean example=(pitch==50&&yaw==30||pitch==60&&yaw==60)&&fov==70&&lag==0&&range==24&&spin==0;
    if(example)for(int pass=0;pass<2;pass++)for(var quad:(pass==0?models.get(mi):cut).all()){
     JsonArray poly=new JsonArray();for(int i=0;i<4;i++){var p=mv.transformPosition(quad.position(i),new Vector3f());JsonArray v=new JsonArray();v.add(p.x);v.add(p.y);v.add(-p.z);poly.add(v);}(pass==0?before:after).add(poly);
    }
   }
   if(top<1)visible++;worst=java.lang.Math.min(worst,top);cases++;
   if(!before.isEmpty()){output.add("pitch"+pitch+"-yaw"+yaw+"-before",before);output.add("pitch"+pitch+"-yaw"+yaw+"-after",after);System.out.println("REVIEW_CASE pitch="+pitch+" yaw="+yaw+" range24 lag0 top="+top);}
  }
  if(visible==0)throw new AssertionError("Vacuous hidden-all-gun solution");if(maxMuzzle>1e-5)throw new AssertionError("Muzzle moved");
  Files.writeString(Path.of(args[1]),new Gson().toJson(output));
  System.out.println("CUTAWAY_PROJECTION_PASS: "+cases+" cases, "+visible+" retain bottom fragments; top>="+worst+"; max native/physical muzzle error="+maxMuzzle+"; pitch0..70 yaw+/-75 FOV70/90 range8/24/96 lag0,+/-.35,+/-.664");
 }
}
