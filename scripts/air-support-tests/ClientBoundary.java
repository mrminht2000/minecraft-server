package mc1.airtest;
import dev.nguyenngocminh.mc1.humanai.AirSupportPolicy;
import java.lang.reflect.*;
import java.util.UUID;
public final class ClientBoundary {
 static Field f(String name)throws Exception {var f=Class.forName("dev.nguyenngocminh.mc1.airclient.AirSupportClient").getDeclaredField(name);f.setAccessible(true);return f;}
 static void call(String name,Class<?> type,Object arg)throws Exception {var m=Class.forName("dev.nguyenngocminh.mc1.airclient.AirSupportClient").getDeclaredMethod(name,type);m.setAccessible(true);m.invoke(null,arg);}
 static void check(boolean ok,String m){if(!ok)throw new AssertionError(m);}
 public static void run()throws Exception {
  UUID token=UUID.randomUUID();call("resumeSession",UUID.class,token);f("sequence").setInt(null,101);f("active").setBoolean(null,true);f("held").setBoolean(null,true);f("physical").setBoolean(null,true);
  var server=new AirSupportPolicy.Trigger();server.accept(100,true,200);
  call("reset",boolean.class,false); // exact client watchdog transition, no Minecraft window
  check(!f("active").getBoolean(null)&&!f("held").getBoolean(null),"timeout suspends input");
  call("resumeSession",UUID.class,token);
  check(f("sequence").getInt(null)==101&&f("requireRelease").getBoolean(null),"same token preserves counter and fresh-release fence");
  check(server.accept(f("sequence").getInt(null),false,250),"first resumed release accepted, not 101 rejected heartbeats");
  check(server.accept(102,true,250)&&!server.shoot(250,20),"fresh press spins again");
  call("resumeSession",UUID.class,UUID.randomUUID());check(f("sequence").getInt(null)==0,"new token gets new counter");
  call("reset",boolean.class,true);check(f("sequence").getInt(null)==0,"disconnect clears identity");
  System.out.println("CLIENT_BOUNDARY_PASS: actual client timeout/resume state + server Trigger, same token sequence, fresh release/spin, new token/disconnect");
 }
}
