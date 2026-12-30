package mc1.airtest;
import java.lang.reflect.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.locks.ReentrantReadWriteLock;
import java.util.function.BiConsumer;
import dev.nguyenngocminh.mc1.humanai.*;
import net.minecraft.server.level.*;
import net.minecraft.server.network.ServerGamePacketListenerImpl;
import net.minecraft.network.protocol.common.*;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;
import net.minecraft.network.protocol.game.*;
import net.minecraft.world.phys.Vec3;
import net.minecraft.nbt.*;
import net.minecraft.resources.Identifier;
import net.fabricmc.fabric.impl.networking.server.ServerPlayNetworkAddon;
import net.fabricmc.fabric.api.networking.v1.ServerPlayNetworking;
import carpet.network.*;

/** Actual transformed packet methods; shells/test handlers only, no world or login. */
public final class ServerBoundary {
 static final sun.misc.Unsafe U;
 static { try { var f=sun.misc.Unsafe.class.getDeclaredField("theUnsafe");f.setAccessible(true);U=(sun.misc.Unsafe)f.get(null); } catch(Exception e){throw new RuntimeException(e);} }
 static Field field(Class<?> c,String name)throws Exception { while(c!=null) { try { var f=c.getDeclaredField(name);f.setAccessible(true);return f; } catch(NoSuchFieldException e){c=c.getSuperclass();} } throw new NoSuchFieldException(name); }
 static void set(Object o,String name,Object value)throws Exception {field(o.getClass(),name).set(o,value);}
 static Object get(Object o,String name)throws Exception {return field(o.getClass(),name).get(o);}
 static <T>T shell(Class<T> c)throws Exception {return c.cast(U.allocateInstance(c));}
 static void check(boolean ok,String message){if(!ok)throw new AssertionError(message);}
 public static class TestPlayer extends ServerPlayer {
  ServerLevel testLevel; Vec3 snapped; boolean dimensionAck;
  public TestPlayer(){super(null,null,null,null);}
  @Override public ServerLevel level(){return testLevel;}
  @Override public void absSnapTo(double x,double y,double z,float yaw,float pitch){snapped=new Vec3(x,y,z);}
  @Override public void hasChangedDimension(){dimensionAck=true;}
  @Override public void setYHeadRot(float y){}
  @Override public net.minecraft.core.RegistryAccess registryAccess(){return net.minecraft.core.RegistryAccess.EMPTY;}
  @Override public net.minecraft.util.ProblemReporter.PathElement problemPath(){return ()->"air-test";}
  @Override public String getPlainTextName(){return "air-test";}
  @Override public String getStringUUID(){return "e75f0426-9932-3b63-aeb8-733510d5ed25";}
  @Override public void saveWithoutId(net.minecraft.world.level.storage.ValueOutput out){out.putString("Dimension","minecraft:overworld");}
 }
 record Payload() implements CustomPacketPayload {
  static final Type<Payload> TYPE=new Type<>(Identifier.fromNamespaceAndPath("mc1_test","side_effect"));
  public Type<Payload> type(){return TYPE;}
 }
 @SuppressWarnings("unchecked") public static void run()throws Exception {
  net.minecraft.SharedConstants.tryDetectVersion();net.minecraft.server.Bootstrap.bootStrap();
  var server=shell(net.minecraft.server.dedicated.DedicatedServer.class);
  set(server,"packetProcessor",new net.minecraft.network.PacketProcessor(Thread.currentThread()));set(server,"serverThread",Thread.currentThread());
  var level=shell(ServerLevel.class);set(level,"server",server);
  var player=shell(TestPlayer.class);player.testLevel=level;
  var listener=shell(ServerGamePacketListenerImpl.class);listener.player=player;
  var addon=shell(ServerPlayNetworkAddon.class);set(addon,"server",server);set(addon,"listener",listener);
  set(addon,"logger",org.slf4j.LoggerFactory.getLogger("air-test"));set(addon,"lock",new ReentrantReadWriteLock());
  var handlers=new HashMap<Identifier,ServerPlayNetworking.PlayPayloadHandler<?>>();set(addon,"handlers",handlers);set(listener,"addon",addon);
  int[] fabric={0},carpet={0},allowed={0};
  handlers.put(Payload.TYPE.id(),(payload,ctx)->fabric[0]++);
  handlers.put(AirSupportWire.Hello.TYPE.id(),(payload,ctx)->allowed[0]++);
  handlers.put(AirSupportWire.Input.TYPE.id(),(payload,ctx)->allowed[0]++);
  Field carpetMap=field(ServerNetworkHandler.class,"dataHandlers");
  var carpetHandlers=new HashMap<>((Map<String,BiConsumer<ServerPlayer,Tag>>)carpetMap.get(null));
  U.putObject(U.staticFieldBase(carpetMap),U.staticFieldOffset(carpetMap),carpetHandlers);
  // Replace command endpoint only in this disposable process, never run a command.
  var old=carpetHandlers.put("clientCommand",(p,t)->carpet[0]++);
  var command=new CompoundTag();command.put("clientCommand",new CompoundTag());
  var carpetPacket=new ServerboundCustomPayloadPacket(new CarpetClient.CarpetPayload(command));
  var fabricPacket=new ServerboundCustomPayloadPacket(new Payload());
  Class<?> flightType=Class.forName("dev.nguyenngocminh.mc1.humanai.AirSupport$Flight");Object flight=U.allocateInstance(flightType);set(flight,"player",player);
  set(AirSupport.INSTANCE,"flight",flight);
  listener.handleCustomPayload(fabricPacket);listener.handleCustomPayload(carpetPacket);
  check(fabric[0]==0&&carpet[0]==0,"locked payload handler side effects must be zero");
  listener.handleCustomPayload(new ServerboundCustomPayloadPacket(new AirSupportWire.Hello(1,true)));
  listener.handleCustomPayload(new ServerboundCustomPayloadPacket(new AirSupportWire.Input(UUID.randomUUID(),0,false)));
  check(allowed[0]==2,"companion allowlist remains reachable");
  listener.handleMovePlayer(new ServerboundMovePlayerPacket.Pos(999,88,999,false,false));
  check(player.snapped==null,"ordinary move canceled");
  Vec3 anchor=new Vec3(5,82,6);set(listener,"awaitingTeleport",7);set(listener,"awaitingPositionFromClient",anchor);
  listener.handleAcceptTeleportPacket(new ServerboundAcceptTeleportationPacket(7,5.1,82,6.1,30,15));
  check(get(listener,"awaitingPositionFromClient")==null&&player.dimensionAck,"ACK bookkeeping completes");
  check(anchor.equals(player.snapped),"ACK snaps only to authoritative pending anchor");
  check(player.getYRot()==30&&player.getXRot()==15,"ACK accepts validated look only");
  // A different player remains unrestricted even while the original flight exists.
  var other=shell(TestPlayer.class);other.testLevel=level;listener.player=other;
  listener.handleCustomPayload(fabricPacket);listener.handleCustomPayload(carpetPacket);
  check(fabric[0]==1&&carpet[0]==1,"unrelated player handler side effects preserved");
  listener.player=player;set(AirSupport.INSTANCE,"flight",null);
  listener.handleCustomPayload(fabricPacket);listener.handleCustomPayload(carpetPacket);
  check(fabric[0]==2&&carpet[0]==2,"unlocked payload handlers execute");
  carpetHandlers.put("clientCommand",old);
  // Exact vanilla PlayerDataStorage.save swallows a real filesystem failure.
  Path blocked=Files.createTempFile("air-player-dir-is-file-",".tmp");
  var storage=shell(net.minecraft.world.level.storage.PlayerDataStorage.class);set(storage,"playerDir",blocked.toFile());
  storage.save(player); // createTempFile beneath a regular file fails and vanilla returns normally.
  check(!AirSupportPersistence.confirm(blocked.resolve(player.getStringUUID()+".dat"),"minecraft:overworld",5,64,6,false),"swallowed player save cannot confirm recovery completion");
  Files.delete(blocked);
  System.out.println("SERVER_BOUNDARY_PASS: actual Fabric/Carpet zero locked side effects, positive unlocked controls, Hello/Input allowed, move+ACK anchor/look/bookkeeping, swallowed vanilla save failure");
 }
}
