package dev.nguyenngocminh.mc1.humanai;

import java.util.UUID;
import net.minecraft.resources.Identifier;
import net.minecraft.network.RegistryFriendlyByteBuf;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;
import net.fabricmc.fabric.api.networking.v1.PayloadTypeRegistry;

/** Shared source compiled into the client companion; no server/client implementation dependencies. */
public final class AirSupportWire {
    public static final int VERSION = 1;
    public static final UUID NONE = new UUID(0,0);
    private AirSupportWire() {}
    public record Hello(int version, boolean assets) implements CustomPacketPayload {
        public static final Type<Hello> TYPE = new Type<>(Identifier.fromNamespaceAndPath("mc1","air_hello_v1"));
        public static final StreamCodec<RegistryFriendlyByteBuf,Hello> CODEC = StreamCodec.of(
            (b,p)->{ b.writeInt(p.version); b.writeBoolean(p.assets); }, b->new Hello(b.readInt(),b.readBoolean()));
        public Type<Hello> type() { return TYPE; }
    }
    public record Input(UUID session, int sequence, boolean held) implements CustomPacketPayload {
        public static final Type<Input> TYPE = new Type<>(Identifier.fromNamespaceAndPath("mc1","air_input_v1"));
        public static final StreamCodec<RegistryFriendlyByteBuf,Input> CODEC = StreamCodec.of(
            (b,p)->{ b.writeUUID(p.session); b.writeInt(p.sequence); b.writeBoolean(p.held); },
            b->new Input(b.readUUID(),b.readInt(),b.readBoolean()));
        public Type<Input> type() { return TYPE; }
    }
    public record State(UUID session, boolean active, int remaining, int spin, boolean firing) implements CustomPacketPayload {
        public static final Type<State> TYPE = new Type<>(Identifier.fromNamespaceAndPath("mc1","air_state_v1"));
        public static final StreamCodec<RegistryFriendlyByteBuf,State> CODEC = StreamCodec.of(
            (b,p)->{ b.writeUUID(p.session); b.writeBoolean(p.active); b.writeInt(p.remaining); b.writeInt(p.spin); b.writeBoolean(p.firing); },
            b->new State(b.readUUID(),b.readBoolean(),b.readInt(),b.readInt(),b.readBoolean()));
        public Type<State> type() { return TYPE; }
    }
    public static void register() {
        PayloadTypeRegistry.serverboundPlay().register(Hello.TYPE,Hello.CODEC);
        PayloadTypeRegistry.serverboundPlay().register(Input.TYPE,Input.CODEC);
        PayloadTypeRegistry.clientboundPlay().register(State.TYPE,State.CODEC);
    }
}
