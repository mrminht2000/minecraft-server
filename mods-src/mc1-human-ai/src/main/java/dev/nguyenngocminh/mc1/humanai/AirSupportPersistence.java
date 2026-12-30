package dev.nguyenngocminh.mc1.humanai;

import java.nio.file.*;
import java.nio.channels.FileChannel;
import net.minecraft.nbt.*;

/** Fail closed on missing, stale, unreadable or unflushed player data. */
public final class AirSupportPersistence {
    private AirSupportPersistence() {}
    public static boolean confirm(Path file,String dimension,double x,double y,double z,boolean noGravity) {
        try {
            CompoundTag tag=NbtIo.readCompressed(file,NbtAccounter.create(16*1024*1024));
            ListTag pos=tag.getListOrEmpty("Pos");
            if(!dimension.equals(tag.getStringOr("Dimension","")) || pos.size()!=3
                || pos.getDoubleOr(0,Double.NaN)!=x || pos.getDoubleOr(1,Double.NaN)!=y || pos.getDoubleOr(2,Double.NaN)!=z
                || tag.getBooleanOr("NoGravity",false)!=noGravity) return false;
            try(FileChannel c=FileChannel.open(file,StandardOpenOption.WRITE)) { c.force(true); }
            try(FileChannel c=FileChannel.open(file.getParent(),StandardOpenOption.READ)) { c.force(true); }
            return true;
        } catch(Exception failure) { return false; }
    }
}
