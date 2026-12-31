package mc1.airtest;
import com.mojang.blaze3d.vertex.PoseStack;
import dev.nguyenngocminh.mc1.airclient.*;
import net.minecraft.client.renderer.*;
import net.minecraft.client.renderer.entity.DisplayRenderer;
import net.minecraft.client.renderer.entity.state.*;
import net.minecraft.client.renderer.state.level.CameraRenderState;
import net.minecraft.client.resources.model.geometry.*;
import net.minecraft.client.model.geom.builders.UVPair;
import net.minecraft.core.component.DataComponents;
import net.minecraft.resources.Identifier;
import net.minecraft.world.item.*;
import java.lang.reflect.*;
import java.util.*;
import org.joml.*;
public final class CutawayBoundary {
 static void check(boolean b,String message){if(!b)throw new AssertionError(message);}
 static Field field(Class<?> c,String n)throws Exception{var f=c.getDeclaredField(n);f.setAccessible(true);return f;}
 public static void run()throws Exception {
  var u=(sun.misc.Unsafe)field(sun.misc.Unsafe.class,"theUnsafe").get(null);
  var singleton=field(net.minecraft.client.Minecraft.class,"instance");var old=singleton.get(null);
  var mc=(net.minecraft.client.Minecraft)u.allocateInstance(net.minecraft.client.Minecraft.class);
  mc.player=(net.minecraft.client.player.LocalPlayer)u.allocateInstance(net.minecraft.client.player.LocalPlayer.class);
  var game=(GameRenderer)u.allocateInstance(GameRenderer.class);var nativeCamera=(net.minecraft.client.Camera)u.allocateInstance(net.minecraft.client.Camera.class);
  field(GameRenderer.class,"mainCamera").set(game,nativeCamera);field(net.minecraft.client.Minecraft.class,"gameRenderer").set(mc,game);
  field(net.minecraft.client.Camera.class,"entity").set(nativeCamera,mc.player);singleton.set(null,mc);
  var active=field(AirSupportClient.class,"active");var session=field(AirSupportClient.class,"session");var token=UUID.randomUUID();session.set(null,token);active.setBoolean(null,true);
  var ctor=ItemStack.class.getDeclaredConstructor(net.minecraft.core.Holder.class,int.class,net.minecraft.core.component.PatchedDataComponentMap.class);ctor.setAccessible(true);
  var stack=ctor.newInstance(Items.PAPER.builtInRegistryHolder(),1,new net.minecraft.core.component.PatchedDataComponentMap(net.minecraft.core.component.DataComponentMap.EMPTY));stack.set(DataComponents.ITEM_MODEL,Identifier.fromNamespaceAndPath("mc1","air/gatling"));
  check(AirSupportClient.gunSession(stack).isEmpty(),"unmarked matching model untouched");
  var tag=new net.minecraft.nbt.CompoundTag();tag.putString("mc1_air_session",token.toString());stack.set(DataComponents.CUSTOM_DATA,net.minecraft.world.item.component.CustomData.of(tag));
  check(AirSupportClient.gunSession(stack).equals(token.toString()),"native synced custom-data marker resolves");
  stack.set(DataComponents.ITEM_MODEL,Identifier.fromNamespaceAndPath("mc1","air/helicopter"));check(AirSupportClient.gunSession(stack).isEmpty(),"helicopter not clipped");
  var camera=new CameraRenderState();camera.isFirstPerson=true;camera.projectionMatrix=new Matrix4f();camera.viewRotationMatrix=new Matrix4f();
  var state=new ItemDisplayEntityRenderState();check(state instanceof AirGunCutaway.State,"native state mixin transformed");((AirGunCutaway.State)state).mc1$gunSession(token.toString());
  Method hook=null;for(var m:DisplayRenderer.class.getDeclaredMethods())if(m.getName().contains("mc1$cutaway"))hook=m;
  check(hook!=null,"native renderer mixin transformed");hook.setAccessible(true);
  var renderer=(DisplayRenderer.ItemDisplayRenderer)u.allocateInstance(DisplayRenderer.ItemDisplayRenderer.class);
  ItemQuads[] submitted={null};
  SubmitNodeCollector collector=(SubmitNodeCollector)Proxy.newProxyInstance(CutawayBoundary.class.getClassLoader(),new Class[]{SubmitNodeCollector.class},(p,m,a)->{if(m.getName().equals("submitItem"))submitted[0]=(ItemQuads)a[6];return null;});
  var pose=new PoseStack();
  var wrapped=(SubmitNodeCollector)hook.invoke(renderer,collector,state,pose,collector,camera);check(wrapped!=collector,"scoped submission wrapped");
  var q=new BakedQuad(new Vector3f(-1,-1,0),new Vector3f(1,-1,0),new Vector3f(1,1,0),new Vector3f(-1,1,0),UVPair.pack(0,0),UVPair.pack(1,0),UVPair.pack(1,1),UVPair.pack(0,1),net.minecraft.core.Direction.SOUTH,null);
  var source=new ItemQuads(List.of(q),List.of(q),List.of());
  wrapped.submitItem(pose,ItemDisplayContext.NONE,0,0,0,new int[0],source,net.minecraft.client.renderer.item.ItemStackRenderState.FoilType.NONE);
  check(submitted[0]!=source&&!submitted[0].all().isEmpty(),"native submitItem forwarded with retained bottom fragment");
  for(var cut:submitted[0].all())for(int i=0;i<4;i++){
   var p=cut.position(i);check(p.y()<=-.8f+1e-6,"upper90 percent clear");check(p.z()==0,"world surface not moved");
   check(java.lang.Math.abs(UVPair.unpackV(cut.packedUV(i))-(p.y()+1)/2)<1e-6,"UV interpolated at cut edge");
  }
  check(q.position2().y()==1&&source.all().size()==1,"shared observer mesh unmodified");
  // Exercise the actual transformed call chain, not only its injected handler.
  state.item.newLayer().setQuads(source);
  state.renderState=new net.minecraft.world.entity.Display.RenderState(t->new com.mojang.math.Transformation(new Matrix4f()),net.minecraft.world.entity.Display.BillboardConstraints.FIXED,-1,t->0,t->0,-1);
  Matrix4f[] actualPose={null};
  SubmitNodeCollector capture=(SubmitNodeCollector)Proxy.newProxyInstance(CutawayBoundary.class.getClassLoader(),new Class[]{SubmitNodeCollector.class},(p,m,a)->{if(m.getName().equals("submitItem")){submitted[0]=(ItemQuads)a[6];actualPose[0]=new Matrix4f(((PoseStack)a[0]).last().pose());}return null;});
  renderer.submit(state,new PoseStack(),capture,camera);
  check(submitted[0]!=source&&!submitted[0].all().isEmpty(),"complete transformed DisplayRenderer.submit clips real layer");
  for(var quad:submitted[0].all())for(int i=0;i<4;i++)check(actualPose[0].transformPosition(quad.position(i),new Vector3f()).y()<=-.8f+1e-6,"complete native pose stays below cut");
  camera.isFirstPerson=false;renderer.submit(state,new PoseStack(),capture,camera);check(submitted[0]==source,"complete observer pipeline preserves exact source quads");
  // Real extractor tail must overwrite state each frame, including clearing a previously marked state.
  Method extract=null;for(var m:DisplayRenderer.ItemDisplayRenderer.class.getDeclaredMethods())if(m.getName().contains("mc1$markGun"))extract=m;
  check(extract!=null,"extractor mixin transformed");extract.setAccessible(true);
  var display=(net.minecraft.world.entity.Display.ItemDisplay)u.allocateInstance(net.minecraft.world.entity.Display.ItemDisplay.class);
  stack.set(DataComponents.ITEM_MODEL,Identifier.fromNamespaceAndPath("mc1","air/gatling"));
  field(net.minecraft.world.entity.Display.ItemDisplay.class,"itemRenderState").set(display,new net.minecraft.world.entity.Display.ItemDisplay.ItemRenderState(stack,ItemDisplayContext.NONE));
  extract.invoke(renderer,display,state,0f,new org.spongepowered.asm.mixin.injection.callback.CallbackInfo("test",false));check(((AirGunCutaway.State)state).mc1$gunSession().equals(token.toString()),"extractor forwards current marker");
  field(net.minecraft.world.entity.Display.ItemDisplay.class,"itemRenderState").set(display,null);extract.invoke(renderer,display,state,0f,new org.spongepowered.asm.mixin.injection.callback.CallbackInfo("test",false));check(((AirGunCutaway.State)state).mc1$gunSession().isEmpty(),"reused render state cannot leak marker");
  for(int control=0;control<5;control++){
   active.setBoolean(null,true);session.set(null,token);camera.isFirstPerson=true;field(net.minecraft.client.Camera.class,"entity").set(nativeCamera,mc.player);((AirGunCutaway.State)state).mc1$gunSession(token.toString());
   switch(control){case 0->active.setBoolean(null,false);case 1->camera.isFirstPerson=false;case 2->session.set(null,UUID.randomUUID());case 3->((AirGunCutaway.State)state).mc1$gunSession("");case 4->field(net.minecraft.client.Camera.class,"entity").set(nativeCamera,null);}
   check(hook.invoke(renderer,collector,state,pose,collector,camera)==collector,"observer/inactive/other-token/unmarked/other-camera identity "+control);
  }
  active.setBoolean(null,false);singleton.set(null,old);
  System.out.println("CUTAWAY_BOUNDARY_PASS: actual transformed state/renderer, submitItem interception, UV/surface preservation, five scope controls");
 }
}
