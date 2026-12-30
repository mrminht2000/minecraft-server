package mc1.airtest;

import static mc1.airtest.ServerBoundary.*;
import dev.nguyenngocminh.mc1.humanai.AirSupportBow;
import net.minecraft.core.*;
import net.minecraft.core.registries.*;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.server.level.*;
import net.minecraft.util.RandomSource;
import net.minecraft.world.damagesource.*;
import net.minecraft.world.entity.*;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.projectile.arrow.Arrow;
import net.minecraft.world.item.*;
import net.minecraft.world.item.enchantment.*;
import net.minecraft.world.phys.*;
import net.minecraft.tags.*;
import net.fabricmc.fabric.api.entity.event.v1.ServerLivingEntityEvents;
import java.util.*;

/** Real 26.4.1 arrow/enchantment/ignition and Fabric-transformed damage methods.
 * Uninitialized shells substitute world/network/health sinks only. Never starts a world. */
public final class BowBoundary {
    static ServerLevel level;
    static DamageSources sources;
    static ItemStack bow;
    static boolean veto;
    static int callbacks;
    static final RuntimeException CAPTURE=new RuntimeException("native damage captured");
    static void near(double a,double b){check(Math.abs(a-b)<1e-6,a+" != "+b);}
    static void bindTags(Holder.Reference<?> holder,Collection<?> tags)throws Exception {
        var m=Holder.Reference.class.getDeclaredMethod("bindTags",Collection.class);m.setAccessible(true);m.invoke(holder,tags);
    }
    public static class TestLevel extends ServerLevel {
        public TestLevel(){super(null,Runnable::run,null,null,null,null,List.of(),false);}
        @Override public void broadcastDamageEvent(Entity e,DamageSource s){}
        @Override public long getGameTime(){return 0;}
    }
    public static class Probe extends LivingEntity {
        double resistance,burning,armor; int frozen,pushes; float raw,applied; int fireAtDamage;
        boolean immune,accept,capture,nativeDamage,fail,shield;
        Vec3 pushed;
        public Probe(){super(EntityTypes.ZOMBIE,null);}
        @Override public HumanoidArm getMainArm(){return HumanoidArm.RIGHT;}
        @Override public ServerLevel level(){return level;}
        @Override public boolean fireImmune(){return immune;}
        @Override public int getTicksFrozen(){return frozen;}
        @Override public void setTicksFrozen(int n){frozen=n;}
        @Override public double getAttributeValue(Holder<net.minecraft.world.entity.ai.attributes.Attribute> a){
            if(a==Attributes.KNOCKBACK_RESISTANCE)return resistance;
            if(a==Attributes.BURNING_TIME)return burning;
            if(a==Attributes.ARMOR)return armor;
            return 0;
        }
        @Override public void push(double x,double y,double z){pushes++;pushed=pushed.add(x,y,z);}
        @Override public boolean hurtServer(ServerLevel l,DamageSource s,float amount){
            raw=amount;fireAtDamage=getRemainingFireTicks();
            if(capture)throw CAPTURE;
            if(fail)throw new IllegalStateException("test callback failure");
            return nativeDamage?super.hurtServer(l,s,amount):accept;
        }
        @Override public boolean isInvulnerableTo(ServerLevel l,DamageSource s){return false;}
        @Override public boolean isDeadOrDying(){return false;}
        @Override public float getHealth(){return 100-applied;}
        @Override public float getAbsorptionAmount(){return 0;}
        @Override public boolean isSleeping(){return false;}
        @Override public boolean isSilent(){return true;}
        @Override public boolean hasEffect(Holder<net.minecraft.world.effect.MobEffect> e){return false;}
        @Override public ItemStack getUseItem(){return ItemStack.EMPTY;}
        @Override public ItemStack getItemBlockingWith(){return shield?shieldStack:null;}
        @Override public net.minecraft.world.InteractionHand getUsedItemHand(){return net.minecraft.world.InteractionHand.MAIN_HAND;}
        @Override public void onEquippedItemBroken(ItemStack item,EquipmentSlot slot){}
        @Override public ItemStack getItemBySlot(EquipmentSlot slot){return ItemStack.EMPTY;}
        @Override protected void actuallyHurt(ServerLevel l,DamageSource s,float amount){applied+=getDamageAfterArmorAbsorb(s,amount);}
        @Override protected void hurtArmor(DamageSource s,float a){}
        @Override public int getArmorValue(){return (int)armor;}
        @Override protected void resolveMobResponsibleForDamage(DamageSource s){}
        @Override protected net.minecraft.world.entity.player.Player resolvePlayerResponsibleForDamage(DamageSource s){return null;}
        @Override public void dealDefaultKnockback(DamageSource s,float a,boolean blocked){}
        @Override protected void playHurtSound(DamageSource s){}
        @Override public Collection<net.minecraft.world.effect.MobEffectInstance> getActiveEffects(){return List.of();}
    }
    static ItemStack shieldStack;
    public static class NativeArrow extends Arrow {
        public NativeArrow(){super(EntityTypes.ARROW,null);}
        @Override public ServerLevel level(){return level;}
        @Override public Entity getOwner(){return null;}
        @Override public DamageSources damageSources(){return sources;}
        @Override public ItemStack getWeaponItem(){return bow;}
        @Override public byte getPierceLevel(){return 0;}
        @Override public boolean isCritArrow(){return true;}
        @Override public boolean isOnFire(){return true;}
        void impact(Probe target){super.onHitEntity(new EntityHitResult(target));}
        void punch(Probe target,DamageSource source){super.doKnockback(target,source);}
    }
    static Probe probe()throws Exception {
        Probe p=shell(Probe.class);p.burning=1;p.accept=true;p.pushed=Vec3.ZERO;
        set(p,"position",Vec3.ZERO);set(p,"level",level);set(p,"type",EntityTypes.ZOMBIE);
        return p;
    }
    public static void run()throws Exception {
        net.minecraft.SharedConstants.tryDetectVersion();net.minecraft.server.Bootstrap.bootStrap();
        var lookup=VanillaRegistries.createWorldLookup();
        level=shell(TestLevel.class);set(level,"random",RandomSource.create(1));
        var server=shell(net.minecraft.server.dedicated.DedicatedServer.class);set(level,"server",server);
        var reload=new net.minecraft.server.ReloadableServerRegistries.Holder(lookup);
        var managers=shell(net.minecraft.server.ReloadableServerResources.class);set(managers,"fullRegistryHolder",reload);
        var resourcesType=Class.forName("net.minecraft.server.MinecraftServer$ReloadableResources");
        var ctor=resourcesType.getDeclaredConstructors()[0];ctor.setAccessible(true);
        set(server,"resources",ctor.newInstance(null,managers));
        sources=new DamageSources(lookup);
        var arrowType=lookup.lookupOrThrow(Registries.DAMAGE_TYPE).getOrThrow(DamageTypes.ARROW);
        bindTags(arrowType,List.of(DamageTypeTags.IS_PROJECTILE));
        // Bootstrap has no resource reload: bind the official two-member arrows tag fixture.
        ((MappedRegistry<EntityType<?>>)BuiltInRegistries.ENTITY_TYPE).bindTags(Map.of(EntityTypeTags.ARROWS,
            List.of(EntityTypes.ARROW.builtInRegistryHolder(),EntityTypes.SPECTRAL_ARROW.builtInRegistryHolder())));
        for(var components:BuiltInRegistries.DATA_COMPONENT_INITIALIZERS.build(lookup))components.apply();
        bindTags(EntityTypes.ARROW.builtInRegistryHolder(),List.of(EntityTypeTags.ARROWS));
        bindTags(EntityTypes.ZOMBIE.builtInRegistryHolder(),List.of());
        bow=new ItemStack(Items.BOW);
        bow.enchant(lookup.lookupOrThrow(Registries.ENCHANTMENT).getOrThrow(Enchantments.POWER),5);
        bow.enchant(lookup.lookupOrThrow(Registries.ENCHANTMENT).getOrThrow(Enchantments.PUNCH),2);
        bow.enchant(lookup.lookupOrThrow(Registries.ENCHANTMENT).getOrThrow(Enchantments.FLAME),1);
        shieldStack=new ItemStack(Items.SHIELD);
        shieldStack.set(net.minecraft.core.component.DataComponents.UNBREAKABLE,net.minecraft.util.Unit.INSTANCE);
        var arrow=shell(NativeArrow.class);set(arrow,"type",EntityTypes.ARROW);set(arrow,"level",level);set(arrow,"position",new Vec3(0,0,3));
        set(arrow,"firedFromWeapon",bow);arrow.setBaseDamage(2);arrow.setDeltaMovement(new Vec3(0,0,3));
        var arrowSource=sources.arrow(arrow,null);
        Probe p=probe();
        near(BowItem.getPowerForTime(20),1);near(BowItem.getPowerForTime(200),1);
        near(EnchantmentHelper.modifyDamage(level,bow,p,arrowSource,2),5);
        near(EnchantmentHelper.modifyKnockback(level,bow,p,arrowSource,0),2);
        boolean[] rolls=new boolean[9];
        for(int seed=0;seed<1000;seed++) {
            p=probe();p.capture=true;set(arrow,"random",RandomSource.create(seed));
            try{arrow.impact(p);throw new AssertionError("must reach native hurt");}catch(RuntimeException e){if(e!=CAPTURE)throw e;}
            int expected=AirSupportBow.damage(RandomSource.create(seed));near(p.raw,expected);rolls[expected-15]=true;
            check(p.fireAtDamage==100,"native flame is 100 ticks before hurt");
        }
        for(boolean seen:rolls)check(seen,"every critical roll covered");
        for(Vec3 dir:List.of(new Vec3(3,-8,4),new Vec3(-4,9,3),new Vec3(0,1,0)))for(double r:new double[]{0,.5,1,1.5}){
            p=probe();p.resistance=r;arrow.setDeltaMovement(dir);arrow.punch(p,arrowSource);
            Probe ours=probe();ours.resistance=r;
            check(AirSupportBow.hit(level,ours,arrowSource,dir,RandomSource.create(1)),"accepted hit");
            near(ours.pushed.x,p.pushed.x);near(ours.pushed.y,p.pushed.y);near(ours.pushed.z,p.pushed.z);
            check(ours.pushes==p.pushes,"native zero-horizontal/full-resistance push gating");
        }
        for(int old:new int[]{-20,0,37,180})for(double burn:new double[]{0,.15,1,2}){
            p=probe();p.burning=burn;p.setRemainingFireTicks(old);p.frozen=70;
            AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(2));
            check(p.getRemainingFireTicks()==Math.max(old,(int)Math.ceil(100*burn)),"native burn attribute/old duration");check(p.frozen==0,"native thaw");
        }
        for(boolean error:new boolean[]{false,true})for(int old:new int[]{-20,0,37,180}){
            p=probe();p.accept=false;p.fail=error;p.setRemainingFireTicks(old);p.frozen=70;
            try{check(!AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(2)),"rejected");check(!error,"error propagated");}
            catch(IllegalStateException expected){check(error,"unexpected exception");}
            check(p.getRemainingFireTicks()==old&&p.frozen==70&&p.pushes==0,"rejected/exception rollback exact");
        }
        p=probe();p.immune=true;p.frozen=70;
        AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(1));
        check(p.getRemainingFireTicks()==0&&p.frozen==70&&p.pushes==1,"fire immunity only suppresses Flame");
        // Real transformed LivingEntity.hurtServer: Fabric veto executes before world effects.
        ServerLivingEntityEvents.ALLOW_DAMAGE.register((entity,source,amount)->{callbacks++;return !veto;});
        p=probe();p.nativeDamage=true;p.frozen=70;p.setRemainingFireTicks(17);veto=true;
        check(!AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(3)),"Fabric veto");
        check(callbacks==1&&p.raw>=15&&p.applied==0&&p.pushes==0&&p.getRemainingFireTicks()==17&&p.frozen==70,"Fabric veto rolled back");veto=false;
        // Real vanilla cooldown early-return, not a stubbed damage result.
        p=probe();p.nativeDamage=true;p.damageCooldownTime=20;set(p,"lastHurt",23f);p.setRemainingFireTicks(11);
        check(!AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(4)),"native cooldown rejects");
        check(p.damageCooldownTime==20&&p.applied==0&&p.pushes==0&&p.getRemainingFireTicks()==11,"cooldown not reset/bypassed");
        // Native shield resolution, including direction, feeds the actual hurtServer rejection.
        p=probe();p.nativeDamage=true;p.shield=true;
        // Head yaw zero looks +Z; arrow/source is in front at +Z.
        var blocked=p.applyItemBlocking(level,arrowSource,23);check(blocked.isPresent()&&blocked.get()==23,"native shield fully blocks front arrow");
        check(!AirSupportBow.hit(level,p,arrowSource,new Vec3(0,0,-1),RandomSource.create(4)),"native shield hit rejected");
        check(p.pushes==0&&p.getRemainingFireTicks()==0,"shield receives no Punch/Flame");
        // Positive controls run native hurtServer, with a counting health sink and real armor reduction.
        p=probe();p.nativeDamage=true;
        check(AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(5)),"native accepted hit");
        near(p.applied,p.raw);check(p.damageCooldownTime==20&&p.pushes==1&&p.getRemainingFireTicks()==100,"accepted effects/cooldown");
        p=probe();p.nativeDamage=true;p.armor=20;
        check(AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(5)),"armored hit");
        check(p.applied>0&&p.applied<p.raw,"real native armor reduces accepted damage");
        p=probe();p.nativeDamage=true;p.damageCooldownTime=18;set(p,"lastHurt",14f);
        check(AirSupportBow.hit(level,p,arrowSource,new Vec3(1,0,0),RandomSource.create(5)),"higher cooldown roll accepted");
        near(p.applied,p.raw-14);check(p.damageCooldownTime==18,"higher roll only damage delta, no cooldown reset");
        // Production source retains shooter identity/tags but positions shields at the muzzle.
        var registry=new MappedRegistry<DamageType>(Registries.DAMAGE_TYPE,com.mojang.serialization.Lifecycle.stable());
        Registry.register(registry,DamageTypes.ARROW,arrowType.value());registry.freeze();
        bindTags(registry.getOrThrow(DamageTypes.ARROW),List.of(DamageTypeTags.IS_PROJECTILE));
        set(level,"registryAccess",new RegistryAccess.ImmutableRegistryAccess(List.of(registry)));
        var shooter=shell(ServerPlayer.class);Vec3 muzzle=new Vec3(0,0,3);
        var source=AirSupportBow.source(level,shooter,muzzle);
        check(source.getEntity()==shooter&&source.getDirectEntity()==shooter&&source.is(DamageTypeTags.IS_PROJECTILE)&&source.getSourcePosition().equals(muzzle)&&source.getWeaponItem()==null,"production attribution/tags/muzzle/fixed weapon");
        p=probe();p.shield=true;
        check(p.applyItemBlocking(level,source,23).orElse(0f)==23,"production muzzle in shield front");
        check(p.applyItemBlocking(level,AirSupportBow.source(level,shooter,new Vec3(0,0,-3)),23).isEmpty(),"production muzzle behind shield unblocked");
        System.out.println("BOW_BOUNDARY_PASS: native Power/Punch helpers; 1000 exact critical rolls (15..23); 12 native Punch vectors; 16 native burn cases; 8 rejected/error rollbacks; fire immunity; transformed Fabric veto; native hurt cooldown; native front shield; accepted/armor/higher-roll delta controls; production shooter/muzzle shield direction");
    }
}
