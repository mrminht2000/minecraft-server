#!/usr/bin/env python3
"""Offline regression checks: model constraints and BOTH exported companion pack formats."""
import importlib.util, json, pathlib, tempfile, zipfile, unittest
ROOT=pathlib.Path(__file__).resolve().parent.parent
spec=importlib.util.spec_from_file_location('pack',ROOT/'scripts/validate-and-build-pack.py')
pack=importlib.util.module_from_spec(spec);spec.loader.exec_module(pack)
PARTS=('helicopter','rotor','tail_rotor','gatling','barrels','mount')
class AirAssetsTest(unittest.TestCase):
    def test_original_geometry_and_models(self):
        base=ROOT/'resourcepack/pack/assets/mc1'
        geometry=json.loads((base/'air-support-geometry.json').read_text())
        self.assertEqual(set(PARTS),set(geometry));self.assertGreater(len(geometry['helicopter']),90)
        self.assertEqual(6,sum(e['name']=='distinct barrel' for e in geometry['barrels']))
        for name in PARTS:
            model=json.loads((base/f'models/air/{name}.json').read_text())
            self.assertEqual(len(geometry[name]),len(model['elements']))
            item=json.loads((base/f'items/air/{name}.json').read_text())
            self.assertEqual(item['model']['model'],'mc1:air/'+name)
            for e in model['elements']:
                for axis in range(3):
                    self.assertLess(e['from'][axis],e['to'][axis]);self.assertGreaterEqual(e['from'][axis],-16);self.assertLessEqual(e['to'][axis],32)
                if 'rotation'in e:self.assertIn(e['rotation']['angle'],[-45,-22.5,0,22.5,45])
                for face in e['faces'].values():
                    tex=model['textures'][face['texture'][1:]].split(':')[1]
                    self.assertTrue((base/f'textures/{tex}.png').is_file())
    def test_item_atlas_registration(self):
        atlas=json.loads((ROOT/"resourcepack/pack/assets/minecraft/atlases/items.json").read_text())
        self.assertIn({"type":"minecraft:directory","source":"air","prefix":"air/"},atlas["sources"])

    def test_client_jar_and_both_distributions(self):
        jar=ROOT/'modpack/overrides/mods/mc1-air-support-client-1.0.1.jar'
        with zipfile.ZipFile(jar) as z:
            metadata=json.loads(z.read('fabric.mod.json'));self.assertEqual(metadata['environment'],'client')
            self.assertEqual(metadata['depends']['minecraft'],'26.4.1')
            self.assertIn('dev/nguyenngocminh/mc1/humanai/AirSupportWire$Input.class',z.namelist())
        (ROOT/'build').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as td:
            out=pathlib.Path(td);pack.build_client_packages({},'26.4.1','0.20.1','test',out,True)
            for filename,prefix in [('mc1-vanilla-qol-26.4.1.mrpack','overrides/'),('mc1-vanilla-qol-26.4.1-mods.zip','')]:
                with zipfile.ZipFile(out/filename) as z:self.assertEqual(z.read(prefix+'mods/'+jar.name),jar.read_bytes())
    def test_server_guards_are_scoped(self):
        base=ROOT/'mods-src/mc1-human-ai/src/main/java/dev/nguyenngocminh/mc1/humanai'
        guard=(base/'mixin/AirSupportPacketMixin.java').read_text()
        for method in ['handleMovePlayer','handleAttack','handlePunch','handlePlayerAction','handleUseItemOn','handleContainerClick','handleSetCreativeModeSlot','handlePlayerAbilities','handleCustomPayload']:
            self.assertIn(method,guard)
        self.assertIn('locked(player)',guard)
        server=(base/'AirSupport.java').read_text()
        self.assertIn('f.player!=ctx.player()',server);self.assertIn('f.token.equals(payload.session())',server)
        self.assertNotIn('getInventory().clear',server);self.assertNotIn('setGameMode(',server)
        self.assertIn('AirSupportPolicy.ownedDisplay(e instanceof Display.ItemDisplay,e.entityTags())',server)
        self.assertNotIn('spawnControl.',server)
        self.assertIn('if(hit!=null && eligible(p,hit))',server)
        self.assertIn('if(result==InteractionResult.PASS) AirSupportBow.hit(',server)
        self.assertIn('AirSupportBow.source(f.level,p,muzzle)',server)
        for guard in ['WorkerContractManager.isProtectedWorkerEntity(target)', 'isNearSanctuaryBell',
                      'isPvpAllowed()', 'p.canHarmPlayer(other)', 'isProtectedAfkTarget(other)']:
            self.assertIn(guard,server)
        bow=(base/'AirSupportBow.java').read_text()
        self.assertIn('target.hurtServer(level,source,damage)',bow)
        self.assertNotIn('damageCooldownTime',bow)
        self.assertNotIn('addFreshEntity',bow)
if __name__=='__main__':unittest.main(verbosity=2)
