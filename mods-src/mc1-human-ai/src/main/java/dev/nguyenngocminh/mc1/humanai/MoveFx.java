package dev.nguyenngocminh.mc1.humanai;

import com.mojang.math.Transformation;
import dev.nguyenngocminh.mc1.humanai.mixin.AirDisplayAccessor;
import dev.nguyenngocminh.mc1.humanai.mixin.AirItemDisplayAccessor;
import net.minecraft.core.Holder;
import net.minecraft.core.particles.ColorParticleOption;
import net.minecraft.core.particles.DustParticleOptions;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.network.protocol.game.ClientboundAddEntityPacket;
import net.minecraft.network.protocol.game.ClientboundEntityPositionSyncPacket;
import net.minecraft.network.protocol.game.ClientboundLevelParticlesPacket;
import net.minecraft.network.protocol.game.ClientboundRemoveEntitiesPacket;
import net.minecraft.network.protocol.game.ClientboundSetEntityDataPacket;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.SoundEvent;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.entity.Display;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.item.ItemDisplayContext;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.phys.Vec3;
import org.joml.Quaternionf;
import org.joml.Vector3f;

import java.util.ArrayList;
import java.util.List;

/** What the strong moves look and sound like: particles in shapes, and things in the air that only the clients know of. */
final class MoveFx {

    private static final double SEEN_FROM = 80.0;

    private MoveFx() {
    }

    // ------------------------------------------------------------------ particles

    private static final double DRAWN_WITHIN = 64.0;

    private static void send(ServerLevel level, ParticleOptions what, double x, double y, double z, int count, double dx, double dy, double dz, double speed) {
        ClientboundLevelParticlesPacket packet = null;
        for (ServerPlayer p : level.players()) {
            if (p instanceof carpet.patches.EntityPlayerMPFake || p.distanceToSqr(x, y, z) > DRAWN_WITHIN * DRAWN_WITHIN) continue;
            if (packet == null) packet = new ClientboundLevelParticlesPacket(what, true, false, x, y, z, (float) dx, (float) dy, (float) dz, (float) speed, count);
            p.connection.send(packet);
        }
    }

    static DustParticleOptions dust(int color, float size) {
        return new DustParticleOptions(color, size);
    }

    static void at(ServerLevel level, ParticleOptions what, Vec3 at, int count, double spread, double speed) {
        send(level, what, at.x, at.y, at.z, count, spread, spread, spread, speed);
    }

    /** One particle that flies this way. */
    static void fly(ServerLevel level, ParticleOptions what, Vec3 from, double x, double y, double z, double speed) {
        send(level, what, from.x, from.y, from.z, 0, x, y, z, speed);
    }

    static void points(ServerLevel level, Vec3 middle, List<double[]> points, ParticleOptions what) {
        for (double[] p : points) send(level, what, middle.x + p[0], middle.y + p[1], middle.z + p[2], 1, 0, 0, 0, 0);
    }

    static void line(ServerLevel level, Vec3 from, Vec3 to, double step, ParticleOptions what) {
        int n = (int) Math.max(1, Math.min(120, from.distanceTo(to) / step));
        for (int i = 0; i <= n; i++) {
            Vec3 p = from.lerp(to, (double) i / n);
            send(level, what, p.x, p.y, p.z, 1, 0, 0, 0, 0);
        }
    }

    static void ring(ServerLevel level, Vec3 at, double radius, ParticleOptions... of) {
        for (double[] p : SignaturePolicy.ring(radius, (int) (radius * 9))) {
            for (ParticleOptions what : of) send(level, what, at.x + p[0], at.y + 0.15, at.z + p[1], 1, 0.0, 0.0, 0.0, 0.0);
        }
    }

    /** Runs outward over the ground from here. */
    static void shockwave(ServerLevel level, Vec3 at, ParticleOptions what, int points, double speed) {
        for (double[] p : SignaturePolicy.ring(1.0, points)) fly(level, what, at.add(p[0] * 0.6, 0.25, p[1] * 0.6), p[0], 0.05, p[1], speed);
    }

    /** Bursts to all sides. */
    static void burst(ServerLevel level, Vec3 at, ParticleOptions what, int points, double speed) {
        for (double[] p : MoveShapes.ball(1.0, points)) fly(level, what, at, p[0], p[1], p[2], speed);
    }

    /** Is drawn in from all sides. */
    static void implode(ServerLevel level, Vec3 at, ParticleOptions what, double radius, int points, double speed) {
        for (double[] p : MoveShapes.ball(1.0, points)) fly(level, what, at.add(p[0] * radius, p[1] * radius, p[2] * radius), -p[0], -p[1], -p[2], speed);
    }

    static void flash(ServerLevel level, Vec3 at, int color) {
        at(level, ColorParticleOption.create(ParticleTypes.FLASH, 0xFF000000 | color), at, 1, 0, 0);
    }

    static void sound(ServerLevel level, Vec3 at, SoundEvent what, float loud, float pitch) {
        level.playSound(null, at.x, at.y, at.z, what, SoundSource.PLAYERS, loud, pitch);
    }

    static void sound(ServerLevel level, Vec3 at, Holder<SoundEvent> what, float loud, float pitch) {
        sound(level, at, what.value(), loud, pitch);
    }

    // ------------------------------------------------------------------ things in the air

    /** A weapon or a block that flies by itself. The server's world never has it, so it cannot stay behind. */
    static final class Prop {
        private final ServerLevel level;
        private final Display.ItemDisplay entity;
        private final List<ServerPlayer> seenBy;
        private int ticks;

        private Prop(ServerLevel level, ItemStack what, Vec3 at, Quaternionf turn, float size, int ticks) {
            this.level = level;
            this.ticks = ticks;
            entity = new Display.ItemDisplay(EntityTypes.ITEM_DISPLAY, level);
            ((AirItemDisplayAccessor) entity).mc1$item(what.copy());
            ((AirItemDisplayAccessor) entity).mc1$context(ItemDisplayContext.FIXED);
            ((AirDisplayAccessor) entity).mc1$interpolation(2);
            ((AirDisplayAccessor) entity).mc1$positionInterpolation(2);
            ((AirDisplayAccessor) entity).mc1$viewRange(2.0f);
            entity.setPos(at.x, at.y, at.z);
            shape(turn, size);
            seenBy = new ArrayList<>(level.players().stream().filter(p -> !(p instanceof carpet.patches.EntityPlayerMPFake) && p.position().distanceToSqr(at) < SEEN_FROM * SEEN_FROM).toList());
            ClientboundAddEntityPacket add = new ClientboundAddEntityPacket(entity.getId(), entity.getUUID(), at.x, at.y, at.z, 0f, 0f,
                    EntityTypes.ITEM_DISPLAY, 0, Vec3.ZERO, 0.0);
            var data = entity.getEntityData().getNonDefaultValues();
            for (ServerPlayer p : seenBy) {
                p.connection.send(add);
                if (data != null) p.connection.send(new ClientboundSetEntityDataPacket(entity.getId(), data));
            }
            entity.getEntityData().packDirty();
        }

        private void shape(Quaternionf turn, float size) {
            ((AirDisplayAccessor) entity).mc1$transform(new Transformation(new Vector3f(), turn, new Vector3f(size), new Quaternionf()));
            ((AirDisplayAccessor) entity).mc1$delay(0);
        }

        /** Stays for `ticks` more, unless it is moved again. */
        void move(Vec3 at, Quaternionf turn, float size, int ticks) {
            this.ticks = ticks;
            entity.setPos(at.x, at.y, at.z);
            shape(turn, size);
            var data = entity.getEntityData().packDirty();
            ClientboundEntityPositionSyncPacket where = ClientboundEntityPositionSyncPacket.of(entity);
            for (ServerPlayer p : seenBy) {
                if (p.isRemoved()) continue;
                p.connection.send(where);
                if (data != null) p.connection.send(new ClientboundSetEntityDataPacket(entity.getId(), data));
            }
        }

        Vec3 at() {
            return entity.position();
        }

        boolean fadedOut() {
            return ticks <= 0;
        }

        private boolean fades() {
            if (--ticks > 0) return false;
            for (ServerPlayer p : seenBy) if (!p.isRemoved()) p.connection.send(new ClientboundRemoveEntitiesPacket(entity.getId()));
            return true;
        }
    }

    /** All things in the air. One nobody moves any more is gone a moment later, however its move ended. */
    static final class Props {
        private final List<Prop> all = new ArrayList<>();

        Prop show(ServerLevel level, ItemStack what, Vec3 at, Quaternionf turn, float size, int ticks) {
            Prop p = new Prop(level, what, at, turn, size, ticks);
            all.add(p);
            return p;
        }

        void tick() {
            all.removeIf(Prop::fades);
        }
    }

    /**
     * The turn that lets the picture of a weapon point this way. In the picture of sword, axe, spear, mace and trident the tip is
     * at the upper right, and it is shown just so: FIXED turns it by half a circle, the renderer of item displays turns it back.
     */
    static Quaternionf pointing(Vec3 way) {
        float d = (float) Math.sqrt(0.5);
        Vec3 w = way.lengthSqr() < 1.0e-6 ? new Vec3(0, 1, 0) : way.normalize();
        return new Quaternionf().rotationTo(new Vector3f(d, d, 0), new Vector3f((float) w.x, (float) w.y, (float) w.z));
    }

    /** End over end around the axis across its flight. */
    static Quaternionf tumbling(Vec3 way, double angle) {
        Vec3 w = way.multiply(1, 0, 1);
        double yaw = w.lengthSqr() < 1.0e-6 ? 0 : Math.atan2(-w.z, w.x);
        return new Quaternionf().rotateY((float) yaw).rotateZ((float) -angle);
    }
}
