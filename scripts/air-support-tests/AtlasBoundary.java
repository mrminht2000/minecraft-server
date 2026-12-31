package mc1.airtest;
import java.nio.file.*;
import java.util.*;
import net.minecraft.server.packs.*;
import net.minecraft.server.packs.repository.PackSource;
import net.minecraft.server.packs.resources.*;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.client.renderer.texture.atlas.*;
import net.minecraft.client.resources.model.cuboid.*;
import net.minecraft.client.resources.model.sprite.*;
/** Actual atlas resource-stack enumeration and PNG decoding; no GPU/window/world. */
public final class AtlasBoundary {
 public static void main(String[] args)throws Exception {
  net.minecraft.SharedConstants.tryDetectVersion();net.minecraft.server.Bootstrap.bootStrap();net.minecraft.client.core.registries.BuiltInClientRegistries.bootStrap();
  Path pack=Path.of(args[0]);int expected=Integer.parseInt(args[2]);
  var info=new PackLocationInfo("air-test",Component.literal("test"),PackSource.DEFAULT,Optional.empty());
  try(var fs=FileSystems.newFileSystem(Path.of(args[1]));var resources=new MultiPackResourceManager(PackType.CLIENT_RESOURCES,List.of(new PathPackResources(info,fs.getPath("/")),new PathPackResources(info,pack)))) {
   Set<Identifier> refs=new HashSet<>();int faces=0;
   for(String name:List.of("helicopter","rotor","tail_rotor","gatling","barrels","mount"))try(var reader=Files.newBufferedReader(pack.resolve("assets/mc1/models/air/"+name+".json"))) {
    var model=CuboidModel.fromStream(reader);var slots=new TextureSlots.Resolver().addLast(model.textureSlots()).resolve(()->name);
    for(var e:((UnbakedCuboidGeometry)model.geometry()).elements())for(var face:e.faces().values()){refs.add(slots.getMaterial(face.texture()).sprite());faces++;}
   }
   Set<Identifier> loaded=new HashSet<>();var decoder=SpriteResourceLoader.create(Set.of());
   for(var loader:SpriteSourceList.load(resources,Identifier.withDefaultNamespace("items")).list(resources)) {
    var sprite=loader.get((id,res)->{
     if(!refs.contains(id)) return null;
     var result=decoder.loadSprite(id,res);
     if(result==null||result.width()!=32||result.height()!=32)throw new AssertionError("PNG decode failed "+id);
     loaded.add(result.name());return result;
    });
    if(sprite!=null)sprite.close();
   }
   for(var id:refs)if(resources.getResource(id.withPath(p->"textures/"+p+".png")).isEmpty())throw new AssertionError("Missing PNG file "+id);
   if(loaded.size()!=expected)throw new AssertionError("Resolved "+loaded.size()+" expected "+expected+" refs="+refs);
   if(expected>0&&!loaded.containsAll(refs))throw new AssertionError("Some model materials not in actual item atlas");
   System.out.println("NATIVE_ATLAS_BOUNDARY: "+faces+" model faces, "+refs.size()+" existing PNG resources, "+loaded.size()+" resolved/decoded item-atlas sprites");
  }
 }
}
