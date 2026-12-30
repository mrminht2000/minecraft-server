package mc1.airtest;
import dev.nguyenngocminh.mc1.airclient.*;
import net.minecraft.world.phys.Vec3;
import java.lang.reflect.*;
/** Render interpolation against 20Hz authoritative samples, plus exact transformed camera hook. */
public final class CameraBoundary {
 static void check(boolean ok,String why){if(!ok)throw new AssertionError(why);}
 static Field field(Class<?> c,String n)throws Exception{var f=c.getDeclaredField(n);f.setAccessible(true);return f;}
 public static void run()throws Exception {
  net.minecraft.SharedConstants.tryDetectVersion();net.minecraft.server.Bootstrap.bootStrap();
  var smoother=new AirCameraSmoother();Vec3 previous=null;double maxStep=0,maxLag=0;
  for(int frame=0;frame<180;frame++) {
   int tick=frame/3;Vec3 target=new Vec3(tick*.314,82,0);Vec3 shown=smoother.sample(target,1_000_000_000L+frame*16_666_667L);
   if(previous!=null)maxStep=Math.max(maxStep,shown.distanceTo(previous));maxLag=Math.max(maxLag,shown.distanceTo(target));previous=shown;
  }
  check(maxStep<.17,"60fps render step smaller than .314-block 20Hz teleport steps");check(maxLag<=AirCameraSmoother.MAX_LAG+1e-8,"bounded lag");
  Vec3 distant=new Vec3(100,64,100);check(smoother.sample(distant,5_000_000_000L).equals(distant),"discontinuity snaps, no travel across worlds");
  smoother.clear();check(smoother.sample(Vec3.ZERO,6_000_000_000L).equals(Vec3.ZERO),"reset releases camera");
  var uf=field(sun.misc.Unsafe.class,"theUnsafe");var u=(sun.misc.Unsafe)uf.get(null);
  Class<?> mcClass=net.minecraft.client.Minecraft.class;var singleton=field(mcClass,"instance");Object previousMc=singleton.get(null);
  var mc=(net.minecraft.client.Minecraft)u.allocateInstance(mcClass);singleton.set(null,mc);
  var opts=(net.minecraft.client.Options)u.allocateInstance(net.minecraft.client.Options.class);opts.setCameraType(net.minecraft.client.CameraType.FIRST_PERSON);field(mcClass,"options").set(mc,opts);
  mc.player=(net.minecraft.client.player.LocalPlayer)u.allocateInstance(net.minecraft.client.player.LocalPlayer.class);
  var camera=(net.minecraft.client.Camera)u.allocateInstance(net.minecraft.client.Camera.class);
  field(net.minecraft.client.Camera.class,"position").set(camera,Vec3.ZERO);field(net.minecraft.client.Camera.class,"blockPosition").set(camera,new net.minecraft.core.BlockPos.MutableBlockPos());field(net.minecraft.client.Camera.class,"entity").set(camera,mc.player);
  Method hook=null;for(var m:net.minecraft.client.Camera.class.getDeclaredMethods())if(m.getName().contains("mc1$smoothFlight"))hook=m;
  check(hook!=null,"new camera mixin really transformed native target");hook.setAccessible(true);
  var active=field(AirSupportClient.class,"active");active.setBoolean(null,true);
  hook.invoke(camera,0.5f,new org.spongepowered.asm.mixin.injection.callback.CallbackInfo("test",false));
  field(net.minecraft.client.Camera.class,"position").set(camera,new Vec3(.314,0,0));
  hook.invoke(camera,0.5f,new org.spongepowered.asm.mixin.injection.callback.CallbackInfo("test",false));
  check(camera.position().x<.314,"actual hook smooths only presentation position");
  active.setBoolean(null,false);field(net.minecraft.client.Camera.class,"position").set(camera,new Vec3(9,0,0));
  hook.invoke(camera,.5f,new org.spongepowered.asm.mixin.injection.callback.CallbackInfo("test",false));check(camera.position().x==9,"inactive camera untouched");
  active.setBoolean(null,true);opts.setCameraType(net.minecraft.client.CameraType.THIRD_PERSON_BACK);hook.invoke(camera,.5f,new org.spongepowered.asm.mixin.injection.callback.CallbackInfo("test",false));check(camera.position().x==9,"third person untouched");
  active.setBoolean(null,false);singleton.set(null,previousMc);
  System.out.println("CAMERA_BOUNDARY_PASS: max 60fps step="+maxStep+" versus unsmoothed .314; max lag="+maxLag+"; transformed scoped hook, inactive/third-person/reset/discontinuity controls");
 }
}
