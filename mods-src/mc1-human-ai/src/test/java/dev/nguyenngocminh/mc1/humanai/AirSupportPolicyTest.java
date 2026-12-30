package dev.nguyenngocminh.mc1.humanai;
import java.util.UUID;
import net.minecraft.core.UUIDUtil;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;
import org.joml.Quaternionf;
import org.joml.Vector3f;
public final class AirSupportPolicyTest {
    private static void check(boolean c,String m) { if(!c) throw new AssertionError(m); }
    private static void near(double a,double b) { check(Math.abs(a-b)<0.0001,a+" != "+b); }
    public static void main(String[] args) {
        UUID expected=UUIDUtil.createOfflinePlayerUUID("MoonGrumKnight");
        check(expected.equals(UUID.fromString("e75f0426-9932-3b63-aeb8-733510d5ed25")),"actual Minecraft offline identity utility");
        check(AirSupportPolicy.identity("MoonGrumKnight",expected,expected,false),"admitted identity");
        check(!AirSupportPolicy.identity("moongrumknight",expected,expected,false),"exact case");
        check(!AirSupportPolicy.identity("MoonGrumKnight",UUID.randomUUID(),expected,false),"wrong UUID");
        check(!AirSupportPolicy.identity("MoonGrumKnight",expected,expected,true),"fake excluded");
        check(!AirSupportPolicy.identity("Other",expected,expected,false),"name mismatch");
        check(!NpcSpawnPolicy.ownedAuxiliary(false,java.util.Set.of(AirSupportPolicy.ENTITY_TAG)),"helicopter independent from NPC suppression");
        check(AirSupportPolicy.ownedDisplay(true,java.util.Set.of(AirSupportPolicy.ENTITY_TAG)),"owned display cleanup");
        check(!AirSupportPolicy.ownedDisplay(false,java.util.Set.of(AirSupportPolicy.ENTITY_TAG)),"never clean up tagged living entities");
        check(!AirSupportPolicy.ownedDisplay(true,java.util.Set.of("mc1_bubble")),"never clean up unrelated displays");
        check(!AirSupportPolicy.expired(50,1249,1200),"alive until fixed expiry");
        check(AirSupportPolicy.expired(50,1250,1200),"ends at duration boundary");
        for(int t=0;t<1200;t++) {
            var o=AirSupportPolicy.orbit(173.25,64,-241.5,24,18,t);
            near(Math.hypot(o.x()-173.25,o.z()+241.5),24);near(o.y(),82);
            Quaternionf q=new Quaternionf().rotateY((float)o.heading()).rotateZ((float)o.bank());
            Vector3f up=q.transform(new Vector3f(0,1,0));
            check(up.x*(173.25-o.x())+up.z*(-241.5-o.z())>0,"bank up points toward fixed center");
            Vector3f door=q.transform(new Vector3f(AirSupportPolicy.SEAT_X,.05f,0));
            check(door.y<0,"inward door banks down");
        }
        near(AirSupportPolicy.MUZZLE_LENGTH,1.8*AirSupportPolicy.GUN_SCALE);
        near(AirSupportPolicy.GUN_HEIGHT,1.35*AirSupportPolicy.MOUNT_SCALE);
        check(AirSupportPolicy.ROTOR_STEP<Math.PI/8 && AirSupportPolicy.TAIL_ROTOR_STEP<Math.PI/4 && AirSupportPolicy.BARREL_STEP<Math.PI/6,"sub-symmetry rotor steps reduce aliasing");
        var origin=AirSupportPolicy.orbit(-20,10,25,24,18,0);var circle=AirSupportPolicy.orbit(-20,10,25,24,18,480);
        near(origin.x(),circle.x());near(origin.z(),circle.z());
        var t=new AirSupportPolicy.Trigger();int seq=0;
        for(int tick=0;tick<20;tick++) {check(t.accept(seq++,true,tick),"hold accepted");check(!t.shoot(tick,20),"no early shot");}
        check(t.accept(seq++,true,20)&&t.shoot(20,20),"shot after spinup");check(!t.shoot(20,20),"one shot per cadence");
        check(t.accept(seq++,false,21),"release accepted");check(!t.shoot(21,20),"release stops");
        for(int tick=22;tick<42;tick++) { t.accept(seq++,true,tick); check(!t.shoot(tick,20),"new hold spins again"); }
        t.accept(seq++,true,42);check(t.shoot(42,20),"second full spin");
        check(!t.held(51),"lost heartbeat resets");t.accept(seq++,true,52);check(!t.shoot(52,20),"timeout needs full spin");
        check(!t.accept(seq-1,true,53)&&!t.held(53),"stale input resets, not firing");
        check(!t.accept(Integer.MAX_VALUE,true,54),"sequence jump rejected");check(!t.accept(-1,true,55),"negative sequence");
        t.accept(seq++,true,56);check(t.accept(seq++,false,56)&&!t.held(56),"same-tick release processed");
        check(t.accept(500,true,500),"long packet-loss gap can resume with a bounded newer sequence");
        check(!t.shoot(500,20),"long gap still requires full spinup");
        var batch=new AirSupportPolicy.Trigger(); int batchSeq=0,shots=0;
        for(int tick=0;tick<120;tick++) {
            if(tick%4==0) { check(batch.accept(batchSeq++,true,tick),"batch edge"); check(batch.accept(batchSeq++,true,tick),"batch refresh"); }
            if(batch.shoot(tick,20)) shots++;
        }
        check(shots==50,"batched hold fires at server cadence after spinup");
        check(batch.accept(batchSeq++,false,120),"release in batch");
        check(batch.accept(batchSeq++,true,120),"fresh press in same tick");
        check(batch.accept(batchSeq++,true,120),"refresh is idempotent");
        check(batch.spin(120)==0 && !batch.shoot(120,20),"release+press requires full new spin");
        for(int i=0;i<100;i++) batch.accept(batchSeq++,true,121);
        batch.accept(batchSeq++,false,121); check(!batch.held(121),"flood cannot bypass release");
        // Crosshair ray intersection uses real MC AABB clipping; behind/off-axis targets do not hit.
        Vec3 eye=new Vec3(0,1.62,0),end=new Vec3(0,1.62,96);
        near(new AABB(-1,0,10,1,3,11).clip(eye,end).orElseThrow().z,10);
        check(new AABB(2,0,10,3,3,11).clip(eye,end).isEmpty(),"off-axis target");
        check(new AABB(-1,0,-11,1,3,-10).clip(eye,end).isEmpty(),"behind shooter");
        var record=new AirSupport.Origin(expected.toString(),"minecraft:overworld",1.5,64,2.5,90,0,false);
        check(record.valid(),"valid recovery");near(record.position().x,1.5);
        check(!new AirSupport.Origin(expected.toString(),"bad dimension",1,64,1,0,0,false).valid(),"bad dimension");
        check(!new AirSupport.Origin(expected.toString(),"minecraft:overworld",Double.NaN,64,1,0,0,false).valid(),"nonfinite recovery");
        check(!new AirSupport.Origin(UUID.randomUUID().toString(),"minecraft:overworld",1,64,1,0,0,false).valid(),"unrelated recovery identity");
        System.out.println("AirSupportPolicyTest passed: identity, orbit/bank, timing/release/timeout, stale input, MC ray geometry and recovery validation");
    }
}
