package dev.nguyenngocminh.mc1.humanai;
import net.minecraft.util.RandomSource;
public final class AirSupportBowTest {
    public static void main(String[] args) {
        boolean[] seen=new boolean[9];
        for(int seed=0;seed<10000;seed++) {
            RandomSource actual=RandomSource.create(seed),expected=RandomSource.create(seed);
            int base=(int)Math.ceil(3*(2+1+(5-1)*.5));
            int damage=AirSupportBow.damage(actual);
            if(damage!=base+expected.nextInt(base/2+2))throw new AssertionError("native critical RNG formula");
            if(damage<15||damage>23)throw new AssertionError("nominal Power V range");
            if(actual.nextInt()!=expected.nextInt())throw new AssertionError("exactly one damage RNG draw");
            seen[damage-15]=true;
        }
        for(boolean value:seen)if(!value)throw new AssertionError("all nine critical rolls reachable");
        System.out.println("AirSupportBowTest PASS: 10000 seeded formula/range/single-draw checks");
    }
}
