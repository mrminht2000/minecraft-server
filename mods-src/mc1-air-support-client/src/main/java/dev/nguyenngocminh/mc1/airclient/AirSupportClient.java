package dev.nguyenngocminh.mc1.airclient;
import dev.nguyenngocminh.mc1.humanai.AirSupportWire;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.networking.v1.*;
import net.minecraft.client.Minecraft;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.gui.screens.inventory.AbstractContainerScreen;
import net.minecraft.resources.Identifier;
import java.util.UUID;

/** Physical left-button edges (not attack key rebinding), fenced to the server-issued session. */
public final class AirSupportClient implements ClientModInitializer {
    private static final AirCameraSmoother CAMERA=new AirCameraSmoother();
    public static net.minecraft.world.phys.Vec3 smoothCamera(net.minecraft.world.phys.Vec3 target,long now) { return CAMERA.sample(target,now); }
    private static UUID session=AirSupportWire.NONE;
    private static net.minecraft.client.CameraType previousCamera;
    private static volatile boolean active;
    private static boolean physical, held, requireRelease;
    private static int sequence, ticks, lastState, lastSent=-100;
    public static boolean active() { return active; }
    public static String gunSession(net.minecraft.world.item.ItemStack item) {
        var model=item.get(net.minecraft.core.component.DataComponents.ITEM_MODEL);
        if(model==null || !model.getNamespace().equals("mc1") || !java.util.Set.of("air/gatling","air/barrels","air/mount").contains(model.getPath()))return "";
        var data=item.get(net.minecraft.core.component.DataComponents.CUSTOM_DATA);
        return data==null?"":data.copyTag().getStringOr("mc1_air_session","");
    }
    public static boolean cutaway(String token,net.minecraft.client.renderer.state.level.CameraRenderState camera) {
        var mc=Minecraft.getInstance();
        return active && !token.isEmpty() && session.toString().equals(token) && camera.isFirstPerson
            && mc.player!=null && mc.getCameraEntity()==mc.player;
    }
    private static boolean focused(Minecraft mc) { return mc.player!=null && mc.isWindowActive() && mc.gui.screen()==null && mc.gui.overlay()==null && mc.mouseHandler.isMouseGrabbed(); }
    public static void button(boolean down) {
        physical=down;
        if(!active) return;
        if(!down) { held=false; requireRelease=false; send(); }
        else if(focused(Minecraft.getInstance()) && !requireRelease) { held=true; send(); }
    }
    private static void send() {
        if(active && ClientPlayNetworking.canSend(AirSupportWire.Input.TYPE)) {
            ClientPlayNetworking.send(new AirSupportWire.Input(session,sequence++,held)); lastSent=ticks;
        }
    }
    public static void suspend() {
        if(active) { boolean was=held; held=false; requireRelease=true; if(was) send(); }
    }
    public static void suppressKeys(Minecraft mc) {
        if(!active) return;
        var o=mc.options;
        for(KeyMapping k:new KeyMapping[]{o.keyUp,o.keyDown,o.keyLeft,o.keyRight,o.keyJump,o.keyShift,o.keySprint,
            o.keyInventory,o.keySwapOffhand,o.keyDrop,o.keyUse,o.keyAttack,o.keyPickItem,o.keySaveHotbarActivator,
            o.keyLoadHotbarActivator,o.keyRepeatRecipeOrTrade,o.keyAdvancements,o.keyTogglePerspective}) clear(k);
        for(KeyMapping k:o.keyHotbarSlots) clear(k);
    }
    private static void clear(KeyMapping k) { k.setDown(false); while(k.consumeClick()) {} }
    private static void reset() { reset(true); }
    private static void reset(boolean forgetSession) {
        active=false;held=false;requireRelease=true;CAMERA.clear();
        if(forgetSession) { session=AirSupportWire.NONE;sequence=0; }
        if(previousCamera!=null) { Minecraft.getInstance().options.setCameraType(previousCamera); previousCamera=null; }
    }
    private static void resumeSession(UUID token) {
        if(!session.equals(token)) { CAMERA.clear();session=token;sequence=0;held=false;requireRelease=physical; }
        // Same-token watchdog recovery preserves sequence and fresh physical release requirement.
    }
    @Override public void onInitializeClient() {
        AirSupportWire.register();
        ClientPlayNetworking.registerGlobalReceiver(AirSupportWire.State.TYPE,(s,ctx)->{
            if(!s.active()) { if(session.equals(s.session())) reset(); return; }
            boolean entering=!active;
            resumeSession(s.session());
            if(entering) {
                var options=Minecraft.getInstance().options;
                if(previousCamera==null) previousCamera=options.getCameraType();
                options.setCameraType(net.minecraft.client.CameraType.FIRST_PERSON);
            }
            active=true;lastState=ticks;
        });
        ClientPlayConnectionEvents.DISCONNECT.register((handler,mc)->reset());
        ClientTickEvents.START_CLIENT_TICK.register(mc->{
            ticks++;
            if(mc.player==null || mc.getConnection()==null) { reset(); return; }
            if(ticks%100==0 && ClientPlayNetworking.canSend(AirSupportWire.Hello.TYPE)) {
                boolean assets=true;
                for(String name:new String[]{"helicopter","rotor","tail_rotor","gatling","barrels","mount"})
                    assets &= mc.getResourceManager().getResource(Identifier.fromNamespaceAndPath("mc1","models/air/"+name+".json")).isPresent();
                // A model JSON can exist while every face resolves to missingno. Check the baked item atlas too.
                try {
                    for(String material:new String[]{"olive","edge","dark","steel","glass","rubber","amber","red","seat","light"}) {
                        var id=Identifier.fromNamespaceAndPath("mc1","air/"+material);
                        var sprite=mc.getAtlasManager().get(new net.minecraft.client.resources.model.sprite.SpriteId(
                            net.minecraft.client.renderer.texture.TextureAtlas.LOCATION_ITEMS,id));
                        assets &= sprite!=null && sprite.contents().name().equals(id);
                    }
                } catch(IllegalStateException notLoaded) { assets=false; }
                ClientPlayNetworking.send(new AirSupportWire.Hello(AirSupportWire.VERSION,assets));
            }
            if(!active) return;
            if(ticks-lastState>40) { suspend();reset(false);return; }
            if(!focused(mc)) suspend();
            suppressKeys(mc);
            if(mc.gui.screen() instanceof AbstractContainerScreen<?>) mc.setScreenAndShow(null);
            if(ticks-lastSent>=2) send();
        });
    }
}
