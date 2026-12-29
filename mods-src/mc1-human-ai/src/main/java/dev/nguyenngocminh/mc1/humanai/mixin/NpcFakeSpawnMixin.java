package dev.nguyenngocminh.mc1.humanai.mixin;

import carpet.patches.EntityPlayerMPFake;
import com.mojang.authlib.GameProfile;
import dev.nguyenngocminh.mc1.humanai.NpcSkins;
import dev.nguyenngocminh.mc1.humanai.NpcSpawnControl;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.Level;
import net.minecraft.world.phys.Vec3;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Unique;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

import java.util.UUID;
import java.util.concurrent.CompletableFuture;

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
        mc1$name = name;
    }

    /** Whom createFake is making now: the next method only knows his number. */
    @Unique
    private static String mc1$name = "";

    /** Carpet asks Mojang who this is. For an NPC the answer lies here, with his skin. */
    @Inject(method = "fetchGameProfile", at = @At("HEAD"), cancellable = true)
    private static void mc1$ownSkin(MinecraftServer server, UUID id, CallbackInfoReturnable<CompletableFuture<GameProfile>> ci) {
        GameProfile npc = NpcSkins.profile(id, mc1$name);
        if (npc != null) ci.setReturnValue(CompletableFuture.completedFuture(npc));
    }
}
