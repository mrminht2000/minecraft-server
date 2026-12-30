package dev.nguyenngocminh.mc1.humanai;
import java.nio.file.*;
import net.minecraft.nbt.*;
public final class AirSupportPersistenceTest {
 private static void check(boolean value,String m) { if(!value) throw new AssertionError(m); }
 public static void main(String[] args)throws Exception {
  Path dir=Files.createTempDirectory("air-save-"), file=dir.resolve("player.dat");
  check(!AirSupportPersistence.confirm(file,"minecraft:overworld",1,64,2,false),"missing save retained");
  CompoundTag tag=new CompoundTag();tag.putString("Dimension","minecraft:overworld");
  ListTag pos=new ListTag();pos.add(DoubleTag.valueOf(1));pos.add(DoubleTag.valueOf(82));pos.add(DoubleTag.valueOf(2));tag.put("Pos",pos);tag.putBoolean("NoGravity",true);
  NbtIo.writeCompressed(tag,file);
  // Simulate vanilla returning normally without replacing an in-flight autosave.
  check(!AirSupportPersistence.confirm(file,"minecraft:overworld",1,64,2,false),"swallowed save failure cannot clear recovery");
  pos.set(1,DoubleTag.valueOf(64));tag.putBoolean("NoGravity",false);NbtIo.writeCompressed(tag,file);
  check(AirSupportPersistence.confirm(file,"minecraft:overworld",1,64,2,false),"verified forced restored save");
  check(!AirSupportPersistence.confirm(file,"minecraft:the_nether",1,64,2,false),"dimension must match");
  check(!AirSupportPersistence.confirm(file,"minecraft:overworld",1,64,2,true),"gravity must match");
  Files.writeString(file,"truncated");check(!AirSupportPersistence.confirm(file,"minecraft:overworld",1,64,2,false),"corrupt save retained");
  Files.delete(file);Files.delete(dir);System.out.println("AirSupportPersistenceTest PASS");
 }
}
