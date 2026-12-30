package dev.nguyenngocminh.mc1.humanai;
import io.netty.buffer.Unpooled;
import net.minecraft.core.RegistryAccess;
import net.minecraft.network.RegistryFriendlyByteBuf;
import java.util.UUID;
public final class AirSupportWireTest {
    private static void check(boolean b,String s) { if(!b) throw new AssertionError(s); }
    public static void main(String[] args) {
        var buf=new RegistryFriendlyByteBuf(Unpooled.buffer(),RegistryAccess.EMPTY);
        try {
            var hello=new AirSupportWire.Hello(1,true);AirSupportWire.Hello.CODEC.encode(buf,hello);
            check(buf.readableBytes()==5,"fixed hello size");check(hello.equals(AirSupportWire.Hello.CODEC.decode(buf)),"hello roundtrip");
            buf.clear();var input=new AirSupportWire.Input(UUID.randomUUID(),42,false);AirSupportWire.Input.CODEC.encode(buf,input);
            check(buf.readableBytes()==21,"fixed input size; no shooter, hit, damage or origin supplied");
            check(input.equals(AirSupportWire.Input.CODEC.decode(buf)),"release roundtrip");
            buf.clear();var state=new AirSupportWire.State(input.session(),true,1200,20,true);AirSupportWire.State.CODEC.encode(buf,state);
            check(buf.readableBytes()==26,"fixed state size");check(state.equals(AirSupportWire.State.CODEC.decode(buf)),"state roundtrip");
            for(int n=0;n<21;n++) {
                buf.clear();buf.writeZero(n);boolean failed=false;
                try { AirSupportWire.Input.CODEC.decode(buf); } catch(IndexOutOfBoundsException e) { failed=true; }
                check(failed,"truncated input rejected: "+n);
            }
            check(!AirSupportWire.Hello.TYPE.equals(AirSupportWire.Input.TYPE),"distinct packet kinds");
        } finally { buf.release(); }
        System.out.println("AirSupportWireTest passed: fixed sizes, roundtrips and every truncated input length");
    }
}
