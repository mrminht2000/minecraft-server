package dev.nguyenngocminh.mc1.humanai.mixin;

import carpet.patches.EntityPlayerMPFake;
import dev.nguyenngocminh.mc1.humanai.NpcSpawnControl;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.Level;
import net.minecraft.world.phys.Vec3;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Covers Carpet manual /player spawn too, without banning unrelated fake players. */
@Mixin(value = EntityPlayerMPFake.class, remap = false)
public abstract class NpcFakeSpawnMixin {
    @Inject(method = "createFake", at = @At("RETURN"))
    private static void mc1$failed(String name, MinecraftServer server, Vec3 pos, double yaw, double pitch,
                                  ResourceKey<Level> dimension, GameType mode, boolean flying,
                                  CallbackInfoReturnable<Boolean> ci) {
        if (!ci.getReturnValueZ() && NpcSpawnControl.INSTANCE != null) NpcSpawnControl.INSTANCE.fakeSpawnFailed(name);
    }

    @Inject(method = "createFake", at = @At("HEAD"), cancellable = true)
    private static void mc1$gate(String name, MinecraftServer server, Vec3 pos, double yaw, double pitch,
                                ResourceKey<Level> dimension, GameType mode, boolean flying,
                                CallbackInfoReturnable<Boolean> ci) {
        NpcSpawnControl control = NpcSpawnControl.INSTANCE;
        if (control != null && !control.beginFakeSpawn(server, name)) ci.setReturnValue(false);
    }
}
