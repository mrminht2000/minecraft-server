package dev.nguyenngocminh.mc1.humanai.mixin;
import com.mojang.math.Transformation;
import net.minecraft.world.entity.Display;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Invoker;
@Mixin(Display.class)
public interface AirDisplayAccessor {
    @Invoker("setTransformation") void mc1$transform(Transformation value);
    @Invoker("setTransformationInterpolationDuration") void mc1$interpolation(int ticks);
    @Invoker("setTransformationInterpolationDelay") void mc1$delay(int ticks);
    @Invoker("setPosRotInterpolationDuration") void mc1$positionInterpolation(int ticks);
    @Invoker("setViewRange") void mc1$viewRange(float range);
}
