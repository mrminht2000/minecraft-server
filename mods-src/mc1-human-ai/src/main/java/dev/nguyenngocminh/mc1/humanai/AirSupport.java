package dev.nguyenngocminh.mc1.humanai;

import carpet.patches.EntityPlayerMPFake;
import com.google.gson.Gson;
import com.mojang.math.Transformation;
import dev.nguyenngocminh.mc1.humanai.mixin.AirDisplayAccessor;
import dev.nguyenngocminh.mc1.humanai.mixin.AirItemDisplayAccessor;
import net.fabricmc.fabric.api.event.lifecycle.v1.*;
import net.fabricmc.fabric.api.message.v1.ServerMessageEvents;
import net.fabricmc.fabric.api.networking.v1.*;
import net.fabricmc.fabric.api.event.player.AttackEntityCallback;
import net.minecraft.core.BlockPos;
import net.minecraft.core.UUIDUtil;
import net.minecraft.core.component.DataComponents;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.*;
import net.minecraft.world.item.*;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.storage.LevelResource;
import net.minecraft.world.phys.*;
import org.joml.Quaternionf;
import org.joml.Vector3f;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Independent from the NPC population. Only this controller owns mc1_air_support_v1 displays. */
public final class AirSupport {
    public static final AirSupport INSTANCE = new AirSupport();
    public static final String TAG = AirSupportPolicy.ENTITY_TAG;
    private static final UUID PILOT_UUID = UUIDUtil.createOfflinePlayerUUID(AirSupportPolicy.PILOT);
    private static final Gson GSON = new Gson();
    private final int duration = setting("MC1_AIRSUPPORT_SECONDS",60,10,120)*20;
    private final int radius = setting("MC1_AIRSUPPORT_RADIUS",24,16,40);
    private final int height = setting("MC1_AIRSUPPORT_HEIGHT",18,12,40);
    private final int spinup = setting("MC1_AIRSUPPORT_SPIN_TICKS",20,10,60);
    private volatile Flight flight;
    private Origin recovery;
    private boolean journalBroken;
    private Path journal;
    private long tick, helloTick = -1000, lastCall = -1000;
    private ServerPlayer helloPlayer;
    private boolean helloReady;
    private static final class Flight {
        final UUID token = UUID.randomUUID();
        final ServerPlayer player;
        final ServerLevel level;
        final Origin origin;
        final long start;
        final AirSupportPolicy.Trigger trigger = new AirSupportPolicy.Trigger();
        final List<Display.ItemDisplay> parts = new ArrayList<>();
        Vec3 gun, seat, mount;
        double barrelAngle;
        Flight(ServerPlayer p, Origin o, long t) { player=p; level=p.level(); origin=o; start=t; }
    }
    record Origin(String uuid, String dimension, double x, double y, double z, float yaw, float pitch, boolean noGravity) {
        Vec3 position() { return new Vec3(x,y,z); }
        boolean valid() { return PILOT_UUID.toString().equals(uuid) && dimension != null && dimension.length()<128 && Identifier.tryParse(dimension)!=null
            && Double.isFinite(x) && Double.isFinite(y) && Double.isFinite(z) && Math.abs(x)<30000000 && Math.abs(z)<30000000
            && y>-2048 && y<8192 && Float.isFinite(yaw) && Float.isFinite(pitch) && Math.abs(pitch)<=90; }
    }
    private static int setting(String key,int def,int min,int max) {
        try { String s=System.getenv(key); return s==null ? def : Math.max(min,Math.min(max,Integer.parseInt(s))); }
        catch(NumberFormatException e) { return def; }
    }
    public static boolean authorized(ServerPlayer p) {
        return AirSupportPolicy.identity(p.getGameProfile().name(),p.getUUID(),PILOT_UUID,p instanceof EntityPlayerMPFake);
    }
    /** Safe to read from packet thread; no world mutation here. */
    public boolean locked(ServerPlayer p) { Flight f=flight; return f!=null && f.player==p; }
    public void look(ServerPlayer p, float yaw, float pitch) {
        Flight expected=flight;
        if (!Float.isFinite(yaw)||!Float.isFinite(pitch)||Math.abs(pitch)>90) return;
        p.level().getServer().execute(()->{
            if (flight==expected && locked(p)) { p.setYRot(yaw % 360); p.setXRot(pitch); p.setYHeadRot(yaw % 360); }
        });
    }
    public void register() {
        AirSupportWire.register();
        ServerPlayNetworking.registerGlobalReceiver(AirSupportWire.Hello.TYPE,(payload,ctx)->{
            ServerPlayer p=ctx.player();
            if (authorized(p) && (helloPlayer!=p || tick-helloTick>=20)) {
                helloPlayer=p; helloTick=tick; helloReady=payload.version()==AirSupportWire.VERSION && payload.assets();
            }
        });
        ServerPlayNetworking.registerGlobalReceiver(AirSupportWire.Input.TYPE,(payload,ctx)->{
            Flight f=flight;
            if (f==null || f.player!=ctx.player() || !authorized(ctx.player()) || !f.token.equals(payload.session())) return;
            f.trigger.accept(payload.sequence(),payload.held(),tick);
        });
        ServerMessageEvents.ALLOW_CHAT_MESSAGE.register((message,p,params)->{
            String text=message.signedContent().trim();
            if (text.equals("!airsupport") || text.startsWith("!airsupport ")) { command(p,text); return false; }
            return !locked(p);
        });
        net.fabricmc.fabric.api.event.player.PlayerBlockBreakEvents.BEFORE.register((world,player,pos,state,entity)->
            !(player instanceof ServerPlayer sp) || !locked(sp));
        ServerLifecycleEvents.SERVER_STARTING.register(this::load);
        ServerTickEvents.END_SERVER_TICK.register(this::tick);
        ServerPlayConnectionEvents.DISCONNECT.register((handler,server)->{
            if(locked(handler.getPlayer())) finish(server,"Disconnected; flight ended.");
            if(helloPlayer==handler.getPlayer()) { helloPlayer=null; helloReady=false; }
        });
        ServerLifecycleEvents.SERVER_STOPPING.register(s->{ if(flight!=null) finish(s,"Server stopping; flight ended."); });
        ServerEntityEvents.ENTITY_LOAD.register((e,l)->{
            // Only our specific DISPLAY type + tag; never remove arbitrary tagged living entities.
            if(AirSupportPolicy.ownedDisplay(e instanceof Display.ItemDisplay,e.entityTags()) && (flight==null || !flight.parts.contains(e))) e.discard();
        });
    }
    private static void say(ServerPlayer p,String text) {
        if(p.connection.isAcceptingMessages()) p.sendSystemMessage(Component.literal("[Air support] "+text));
    }
    private static void send(ServerPlayer p,AirSupportWire.State state) {
        try {
            if(p.connection.isAcceptingMessages() && ServerPlayNetworking.canSend(p,AirSupportWire.State.TYPE)) ServerPlayNetworking.send(p,state);
        } catch(IllegalStateException disconnected) {
            HumanAiManager.LOGGER.debug("Air support connection closed before state notification");
        }
    }
    private void command(ServerPlayer p,String text) {
        if(!authorized(p)) { say(p,"Only MoonGrumKnight's admitted server profile may use this command."); return; }
        String arg=text.length()==11 ? "" : text.substring(11).trim();
        if(arg.equals("cancel")) { if(locked(p)) finish(p.level().getServer(),"Cancelled."); else say(p,"No active flight."); return; }
        if(arg.equals("status")) { say(p,locked(p)?"Active: "+Math.max(0,(duration-(tick-flight.start))/20)+"s remaining.":"No active flight."); return; }
        if(!arg.isEmpty()) { say(p,"!airsupport [status|cancel] — hold LEFT mouse to spin/fire; release stops."); return; }
        if(flight!=null) { say(p,"Already active; use !airsupport cancel."); return; }
        if(tick-lastCall<100) { say(p,"Please wait five seconds between activation attempts."); return; }
        lastCall=tick;
        if(journalBroken || recovery!=null) { say(p,"Recovery is pending; activation refused. Ask an operator to inspect the recovery journal."); return; }
        if(helloPlayer!=p || !helloReady || tick-helloTick>220 || !ServerPlayNetworking.canSend(p,AirSupportWire.State.TYPE)) {
            say(p,"Install MC1 Air Support client 1.0.1 (Fabric 26.4.1) and accept the MC1 resource pack, then retry."); return;
        }
        if(!p.isAlive() || p.isSpectator() || p.isPassenger() || p.isSleeping() || !p.onGround() || p.isInWater() || p.isInLava()) {
            say(p,"Stand on safe solid ground, awake and unmounted, before calling."); return;
        }
        Origin o=new Origin(p.getUUID().toString(),p.level().dimension().identifier().toString(),p.getX(),p.getY(),p.getZ(),p.getYRot(),p.getXRot(),p.isNoGravity());
        if(!safeReturn(p.level(),p,o.position())) { say(p,"Your return position is unsafe."); return; }
        // Conservative overlapping volumes cover the complete orbit; never generate/load chunks for a flight.
        for(int i=0;i<480;i+=8) if(!clearFlight(p.level(),o,i)) { say(p,"Orbit obstructed, unloaded, outside border or too close to build height. Move to open terrain."); return; }
        if(!save(o)) { say(p,"Could not persist recovery; no player state changed."); return; }
        recovery=o;
        Flight f=new Flight(p,o,tick); flight=f;
        try {
            p.closeContainer(); p.stopUsingItem(); p.setNoGravity(true); p.fallDistance=0;
            p.setLastClientInput(net.minecraft.world.entity.player.Input.EMPTY);
            p.setShiftKeyDown(false); p.setSprinting(false); p.setSwimming(false); p.setPose(Pose.STANDING);
            for(String model:List.of("helicopter","rotor","tail_rotor","gatling","barrels","mount")) f.parts.add(part(f,model));
            update(f,0); state(f,false);
            say(p,"Gunner ready. Hold LEFT mouse to spin up and fire; release stops. !airsupport cancel exits.");
        } catch(RuntimeException e) { HumanAiManager.LOGGER.error("Air support activation failed",e); finish(p.level().getServer(),"Activation failed safely."); }
    }
    private Display.ItemDisplay part(Flight f,String model) {
        Display.ItemDisplay e=new Display.ItemDisplay(EntityTypes.ITEM_DISPLAY,f.level);
        e.addTag(TAG); e.setNoGravity(true); e.setPos(f.origin.x,f.origin.y+height,f.origin.z);
        ItemStack item=new ItemStack(Items.PAPER); item.set(DataComponents.ITEM_MODEL,Identifier.fromNamespaceAndPath("mc1", "air/"+model));
        var visualTag=new net.minecraft.nbt.CompoundTag(); visualTag.putString("mc1_air_session",f.token.toString());
        item.set(DataComponents.CUSTOM_DATA,net.minecraft.world.item.component.CustomData.of(visualTag));
        ((AirItemDisplayAccessor)e).mc1$item(item); ((AirItemDisplayAccessor)e).mc1$context(ItemDisplayContext.NONE);
        ((AirDisplayAccessor)e).mc1$interpolation(1); ((AirDisplayAccessor)e).mc1$positionInterpolation(1); ((AirDisplayAccessor)e).mc1$viewRange(2);
        // Add before ENTITY_LOAD so our cleanup hook recognizes the live entity.
        f.parts.add(e);
        if(!f.level.addFreshEntity(e)) { f.parts.remove(e); throw new IllegalStateException("display rejected"); }
        f.parts.remove(e); // caller adds exactly once
        return e;
    }
    private void tick(MinecraftServer server) {
        tick++;
        if(flight==null) {
            if(recovery!=null && !journalBroken && tick%20==0) {
                ServerPlayer p=server.getPlayerList().getPlayer(PILOT_UUID);
                if(p!=null && authorized(p) && p.isAlive()) restore(server,p,recovery);
            }
            return;
        }
        Flight f=flight; ServerPlayer p=f.player; long age=tick-f.start;
        if(!p.isAlive() || p.isRemoved() || p.isPassenger() || p.level()!=f.level || !authorized(p) || AirSupportPolicy.expired(f.start,tick,duration) || f.parts.stream().anyMatch(Entity::isRemoved) || !clearFlight(f.level,f.origin,age)) {
            finish(server,"Flight ended; returning to the original location."); return;
        }
        try {
            update(f,age);
            boolean firing=f.trigger.shoot(tick,spinup);
            if(firing) shot(f);
            if(age%10==0) state(f,firing);
        } catch(RuntimeException ex) { HumanAiManager.LOGGER.error("Air support tick failed",ex); finish(server,"Flight interrupted safely."); }
    }
    private AirSupportPolicy.Orbit orbit(Origin o,long age) { return AirSupportPolicy.orbit(o.x,o.y,o.z,radius,height,age); }
    private static Quaternionf rotation(AirSupportPolicy.Orbit o) { return new Quaternionf().rotateY((float)o.heading()).rotateZ((float)o.bank()); }
    private static Vec3 offset(Vec3 center,Quaternionf q,float x,float y,float z) {
        Vector3f v=q.transform(new Vector3f(x,y,z)); return center.add(v.x,v.y,v.z);
    }
    private void update(Flight f,long age) {
        AirSupportPolicy.Orbit o=orbit(f.origin,age); Quaternionf q=rotation(o); Vec3 c=new Vec3(o.x(),o.y(),o.z());
        // Cabin open on inward (-X) side. Feet stay on banked doorway hardpoint; camera remains upright.
        f.seat=offset(c,q,AirSupportPolicy.SEAT_X,0.05f,0);
        f.mount=offset(c,q,-1.72f,0.05f,0.25f); f.gun=offset(f.mount,q,0,AirSupportPolicy.GUN_HEIGHT,0);
        f.player.setNoGravity(true); f.player.setDeltaMovement(Vec3.ZERO); f.player.fallDistance=0; f.player.setPose(Pose.STANDING);
        f.player.teleportTo(f.level,f.seat.x,f.seat.y,f.seat.z,Set.of(Relative.Y_ROT,Relative.X_ROT),0,0,false);
        transform(f.parts.get(0),c,q,1);
        transform(f.parts.get(1),offset(c,q,0,2.8f,0),new Quaternionf(q).rotateY((float)(age*AirSupportPolicy.ROTOR_STEP)),1);
        transform(f.parts.get(2),offset(c,q,0.25f,1.5f,-6.5f),new Quaternionf(q).rotateY((float)(Math.PI/2)).rotateZ((float)(age*AirSupportPolicy.TAIL_ROTOR_STEP)),1);
        Vec3 aim=aim(f).position.subtract(f.gun).normalize(); Quaternionf gunQ=new Quaternionf().rotationTo(new Vector3f(0,0,1),new Vector3f((float)aim.x,(float)aim.y,(float)aim.z));
        transform(f.parts.get(3),f.gun,gunQ,AirSupportPolicy.GUN_SCALE);
        transform(f.parts.get(5),f.mount,q,AirSupportPolicy.MOUNT_SCALE);
        if(f.trigger.held(tick)) f.barrelAngle+=Math.min(AirSupportPolicy.BARREL_STEP,f.trigger.spin(tick)/(double)spinup*AirSupportPolicy.BARREL_STEP);
        transform(f.parts.get(4),f.gun, new Quaternionf(gunQ).rotateZ((float)f.barrelAngle),AirSupportPolicy.GUN_SCALE);
    }
    private static void transform(Display.ItemDisplay e,Vec3 pos,Quaternionf q,float scale) {
        e.setPos(pos.x,pos.y,pos.z);
        ((AirDisplayAccessor)e).mc1$transform(displayTransformation(q,scale));
        ((AirDisplayAccessor)e).mc1$delay(0);
    }
    /** Cancels the exact 26.4.1 ItemDisplayRenderer Y-pi before model centering. */
    public static Transformation displayTransformation(Quaternionf q,float scale) {
        return new Transformation(new Vector3f(),q,new Vector3f(scale*8),new Quaternionf().rotateY((float)Math.PI));
    }
    private boolean clearFlight(ServerLevel level,Origin o,long age) {
        var pos=orbit(o,age);
        AABB box=new AABB(pos.x()-8,pos.y()-3,pos.z()-8,pos.x()+8,pos.y()+5,pos.z()+8);
        return loadedBounds(level,box) && level.noCollision(box);
    }
    private static boolean loadedBounds(ServerLevel l,AABB b) {
        BlockPos min=BlockPos.containing(b.minX,b.minY,b.minZ), max=BlockPos.containing(b.maxX,b.maxY,b.maxZ);
        return b.minY>=l.getMinY()+1 && b.maxY<l.getMaxY()-1 && l.getWorldBorder().isWithinBounds(min)
            && l.getWorldBorder().isWithinBounds(max) && l.hasChunksAt(min,max);
    }
    private static boolean safeReturn(ServerLevel l,ServerPlayer p,Vec3 pos) {
        AABB box=p.getBoundingBox().move(pos.subtract(p.position())).inflate(0.01,0,0.01);
        BlockPos feet=BlockPos.containing(pos), below=feet.below();
        return loadedBounds(l,box) && l.noCollision(box) && l.getFluidState(feet).isEmpty()
            && l.getBlockState(below).isCollisionShapeFullBlock(l,below)
            && !l.getBlockState(below).is(net.minecraft.world.level.block.Blocks.MAGMA_BLOCK)
            && !l.getBlockState(feet).is(net.minecraft.world.level.block.Blocks.FIRE)
            && !l.getBlockState(feet).is(net.minecraft.world.level.block.Blocks.SOUL_FIRE);
    }
    private record Aim(Vec3 position,LivingEntity entity) {}
    private Aim aim(Flight f) {
        ServerPlayer p=f.player;
        Vec3 eye=p.getEyePosition(), direction=p.getLookAngle(), end=eye;
        for(int distance=1;distance<=96;distance++) {
            Vec3 candidate=eye.add(direction.scale(distance)); BlockPos block=BlockPos.containing(candidate);
            if(!f.level.hasChunkAt(block) || !f.level.getWorldBorder().isWithinBounds(block)
                || candidate.y<f.level.getMinY()+1 || candidate.y>=f.level.getMaxY()-1) break;
            end=candidate;
        }
        BlockHitResult wall=f.level.clip(new ClipContext(eye,end,ClipContext.Block.COLLIDER,ClipContext.Fluid.NONE,p));
        Vec3 target=wall.getType()==HitResult.Type.MISS ? end : wall.getLocation();
        // Crosshair ray chooses the target, then muzzle ray must independently have clear line of sight.
        LivingEntity hit=null; double nearest=eye.distanceToSqr(target);
        for(Entity e:f.level.getEntities(p,new AABB(eye,target).inflate(1),e->e instanceof LivingEntity && e.isAlive() && !e.isSpectator())) {
            Optional<Vec3> at=e.getBoundingBox().clip(eye,target);
            if(at.isPresent() && eye.distanceToSqr(at.get())<nearest) { nearest=eye.distanceToSqr(at.get()); target=at.get(); hit=(LivingEntity)e; }
        }
        return new Aim(target,hit);
    }
    private void shot(Flight f) {
        ServerPlayer p=f.player; Aim aim=aim(f); Vec3 target=aim.position; LivingEntity hit=aim.entity;
        Vec3 direction=target.subtract(f.gun).normalize();
        // Do not shoot from a barrel extending beyond a point-blank crosshair target.
        if(target.distanceTo(f.gun)<AirSupportPolicy.MUZZLE_LENGTH+.05) return;
        Vec3 muzzle=f.gun.add(direction.scale(AirSupportPolicy.MUZZLE_LENGTH));
        if(!loadedRay(f.level,f.gun,target)) return;
        BlockHitResult muzzleWall=f.level.clip(new ClipContext(f.gun,target,ClipContext.Block.COLLIDER,ClipContext.Fluid.NONE,p));
        if(muzzleWall.getType()!=HitResult.Type.MISS && muzzleWall.getLocation().distanceToSqr(target)>0.04) { target=muzzleWall.getLocation(); hit=null; }
        // A second entity can occlude the muzzle line even if it was not on the eye ray.
        double muzzleNearest=f.gun.distanceToSqr(target);
        for(Entity e:f.level.getEntities(p,new AABB(f.gun,target).inflate(1),e->e instanceof LivingEntity && e.isAlive() && !e.isSpectator())) {
            var at=e.getBoundingBox().clip(f.gun,target);
            if(at.isPresent() && f.gun.distanceToSqr(at.get())<muzzleNearest) { muzzleNearest=f.gun.distanceToSqr(at.get()); target=at.get(); hit=(LivingEntity)e; }
        }
        if(f.level.clip(new ClipContext(f.gun,muzzle,ClipContext.Block.COLLIDER,ClipContext.Fluid.NONE,p)).getType()!=HitResult.Type.MISS) return;
        if(hit!=null && eligible(p,hit)) {
            var result=AttackEntityCallback.EVENT.invoker().interact(p,f.level,InteractionHand.MAIN_HAND,hit,new EntityHitResult(hit,target));
            if(result==InteractionResult.PASS) hit.hurtServer(f.level,new net.minecraft.world.damagesource.DamageSource(
                f.level.registryAccess().lookupOrThrow(Registries.DAMAGE_TYPE).getOrThrow(net.minecraft.world.damagesource.DamageTypes.ARROW),p,p),2.0f);
        }
        f.level.sendParticles(ParticleTypes.FLAME,muzzle.x,muzzle.y,muzzle.z,2,0.04,0.04,0.04,0);
        Vec3 delta=target.subtract(muzzle); int n=Math.min(24,(int)delta.length());
        for(int i=0;i<n;i++) { Vec3 point=muzzle.add(delta.scale(i/(double)Math.max(1,n))); f.level.sendParticles(ParticleTypes.CRIT,point.x,point.y,point.z,1,0,0,0,0); }
    }
    private static boolean loadedRay(ServerLevel level,Vec3 from,Vec3 to) {
        Vec3 delta=to.subtract(from); int steps=(int)Math.ceil(delta.length());
        for(int i=0;i<=steps;i++) {
            Vec3 point=from.add(delta.scale(i/(double)Math.max(1,steps))); BlockPos block=BlockPos.containing(point);
            if(!level.hasChunkAt(block) || !level.getWorldBorder().isWithinBounds(block)
                || point.y<level.getMinY()+1 || point.y>=level.getMaxY()-1) return false;
        }
        return true;
    }
    private static boolean eligible(ServerPlayer p,LivingEntity target) {
        if(target==p || target.isInvulnerable() || target instanceof net.minecraft.world.entity.decoration.ArmorStand
            || WorkerContractManager.isProtectedWorkerEntity(target)) return false;
        if(HumanAiMod.MANAGER.isNearSanctuaryBell(p.level(),p.blockPosition(),64)
            || HumanAiMod.MANAGER.isNearSanctuaryBell(p.level(),target.blockPosition(),64)) return false;
        if(target instanceof ServerPlayer other) {
            if(!p.level().isPvpAllowed() || !p.canHarmPlayer(other) || HumanAiMod.MANAGER.isProtectedAfkTarget(other)) return false;
        }
        return true;
    }
    private void state(Flight f,boolean firing) {
        send(f.player,new AirSupportWire.State(f.token,true,(int)Math.max(0,duration-(tick-f.start)),f.trigger.spin(tick),firing));
    }
    private void finish(MinecraftServer server,String message) {
        Flight f=flight; if(f==null) return;
        flight=null; f.trigger.reset();
        for(var part:f.parts) part.discard();
        f.player.setNoGravity(f.origin.noGravity); f.player.setDeltaMovement(Vec3.ZERO); f.player.fallDistance=0;
        send(f.player,new AirSupportWire.State(f.token,false,0,0,false));
        say(f.player,message);
        if(f.player.isAlive()) restore(server,f.player,f.origin); // death waits for the live respawn player
    }
    private void restore(MinecraftServer server,ServerPlayer p,Origin o) {
        try { restoreChecked(server,p,o); }
        catch(RuntimeException error) {
            if(tick%200==0) HumanAiManager.LOGGER.error("Air support return interrupted; player unlocked, recovery retained",error);
        }
    }
    private void restoreChecked(MinecraftServer server,ServerPlayer p,Origin o) {
        p.setNoGravity(o.noGravity); p.fallDistance=0; p.setDeltaMovement(Vec3.ZERO);
        ServerLevel l=server.getLevel(ResourceKey.create(Registries.DIMENSION,Identifier.parse(o.dimension)));
        if(l==null) { if(tick%200==0) say(p,"Original dimension unavailable. Recovery retained; you are unlocked."); return; }
        Vec3 destination=o.position();
        // Recovery may load the ORIGINAL chunk only (not the orbit), like an ordinary teleport.
        l.getChunk(BlockPos.containing(destination));
        if(!safeReturn(l,p,destination)) {
            destination=null;
            search: for(int r=1;r<=16;r++) for(int dx=-r;dx<=r;dx++) for(int dz=-r;dz<=r;dz++) {
                if(Math.abs(dx)!=r && Math.abs(dz)!=r) continue;
                int x=(int)Math.floor(o.x)+dx,z=(int)Math.floor(o.z)+dz;
                if(!l.hasChunkAt(new BlockPos(x,(int)o.y,z))) continue;
                for(int dy=-2;dy<=3;dy++) { Vec3 v=new Vec3(x+0.5,Math.floor(o.y)+dy,z+0.5); if(safeReturn(l,p,v)) {destination=v; break search;} }
                int y=l.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES,x,z);
                Vec3 v=new Vec3(x+0.5,y,z+0.5); if(safeReturn(l,p,v)) {destination=v; break search;}
            }
        }
        if(destination==null) { if(tick%200==0) say(p,"Return area obstructed. Recovery retained; you are unlocked. Clear the original area."); return; }
        if(!p.teleportTo(l,destination.x,destination.y,destination.z,Set.of(),o.yaw,o.pitch,false)) return;
        p.setNoGravity(o.noGravity); p.fallDistance=0;
        recovery=null; journalBroken=true; // already-restored fence even if saving throws or returns failure
        ((dev.nguyenngocminh.mc1.humanai.mixin.AirPlayerSaveAccessor)server.getPlayerList()).mc1$savePlayer(p);
        // Vanilla swallows save failures. Verify and force the actual on-disk restored fields.
        boolean persisted=AirSupportPersistence.confirm(server.getWorldPath(LevelResource.PLAYER_DATA_DIR).resolve(p.getStringUUID()+".dat"),
            o.dimension,destination.x,destination.y,destination.z,o.noGravity);
        if(persisted && save(null)) journalBroken=false;
        else HumanAiManager.LOGGER.error("Air support return applied but persistence unconfirmed; recovery journal retained and new flights disabled");
        if(destination.distanceToSqr(o.position())>0.01) say(p,"Original spot obstructed; returned to nearby safe ground.");
    }
    private void load(MinecraftServer s) {
        flight=null; recovery=null; helloPlayer=null; helloReady=false; tick=0; journalBroken=false;
        journal=s.getWorldPath(LevelResource.ROOT).resolve("mc1-air-support-recovery.json");
        try { if(Files.exists(journal)) { if(Files.size(journal)>4096) throw new IllegalStateException("oversized recovery"); recovery=GSON.fromJson(Files.readString(journal),Origin.class); if(recovery==null || !recovery.valid()) throw new IllegalStateException("invalid recovery"); } }
        catch(Exception e) { journalBroken=true; HumanAiManager.LOGGER.error("Air support recovery invalid; activation disabled; preserve journal for operator",e); }
    }
    private boolean save(Origin o) {
        try {
            if(o==null) { Files.deleteIfExists(journal); return true; }
            Path tmp=journal.resolveSibling(journal.getFileName()+".tmp");
            byte[] data=GSON.toJson(o).getBytes(StandardCharsets.UTF_8);
            try(FileChannel c=FileChannel.open(tmp,StandardOpenOption.CREATE,StandardOpenOption.WRITE,StandardOpenOption.TRUNCATE_EXISTING)) { ByteBuffer buffer=ByteBuffer.wrap(data); while(buffer.hasRemaining()) c.write(buffer); c.force(true); }
            Files.move(tmp,journal,StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
            return true;
        } catch(Exception e) { HumanAiManager.LOGGER.error("Air support recovery write failed",e); return false; }
    }
}
