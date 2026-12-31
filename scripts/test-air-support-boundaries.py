#!/usr/bin/env python3
"""Exact-version no-world boundary tests. Requires explicitly isolated resolved artifacts.
No EULA, world, login, production mount or network connection. Unsafe shells are test-only.
"""
import argparse, json, os, pathlib, shutil, subprocess, zipfile
ROOT=pathlib.Path(__file__).resolve().parent.parent

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--artifacts',type=pathlib.Path,required=True)
    ap.add_argument('--bow-only',action='store_true',help='Only native enchanted-hitscan server regressions')
    args=ap.parse_args();a=args.artifacts.resolve()
    out=a/'bow-upgrade/boundaries' if args.bow_only else a/'corrections';classes=out/'classes';classes.mkdir(parents=True,exist_ok=True)
    libs=sorted((a/'classpath/libraries').rglob('*.jar'))
    alljars=sorted({p for d in ['client-classpath','classpath','fapi'] for p in (a/d).rglob('*.jar')})
    cp=os.pathsep.join(map(str,[a/'server-classes',ROOT/'modpack/overrides/mods/mc1-air-support-client-1.0.1.jar',*alljars]))
    entry=out/'BoundaryEntry.java'
    entry.write_text('''package mc1.airtest;
public final class BoundaryEntry implements net.fabricmc.loader.api.entrypoint.PreLaunchEntrypoint {
 public void onPreLaunch(){try {if(Boolean.getBoolean("mc1.test.client")){ClientBoundary.run();CameraBoundary.run();CutawayBoundary.run();}else {if(!Boolean.getBoolean("mc1.test.bowOnly"))ServerBoundary.run();BowBoundary.run();}System.exit(0);}catch(Throwable t){t.printStackTrace();System.exit(8);}}
}''')
    subprocess.run(['javac','--release','25','-cp',cp,'-d',str(classes),str(entry),*map(str,(ROOT/'scripts/air-support-tests').glob('*.java'))],check=True)
    jar=out/'boundary.jar'
    with zipfile.ZipFile(jar,'w') as z:
        for p in classes.rglob('*.class'):z.write(p,p.relative_to(classes).as_posix())
        for p in (a/'server-classes/dev/nguyenngocminh/mc1/humanai').glob('AirSupportPolicy*.class'):z.write(p,p.relative_to(a/'server-classes').as_posix())
        z.writestr('fabric.mod.json',json.dumps({'schemaVersion':1,'id':'mc1-air-boundary-test','version':'1','environment':'*','entrypoints':{'preLaunch':['mc1.airtest.BoundaryEntry']}}))
    for side in (['server'] if args.bow_only else ['server','client']):
        run=out/('boundary-'+side);mods=run/'mods';mods.mkdir(parents=True,exist_ok=True)
        sources=[jar,*((a/'classpath/mods').glob('fabric-api-*.jar'))]
        if side=='server':sources += [ROOT/'mods-custom/mc1-human-ai-1.0.0.jar',*list((a/'classpath/mods').glob('fabric-carpet-*.jar'))]
        else:sources += [ROOT/'modpack/overrides/mods/mc1-air-support-client-1.0.1.jar']
        # Test sandbox only: remove obsolete companion versions so duplicate mod IDs cannot mask the current build.
        for p in mods.glob('mc1-air-support-client-*.jar'):
            if p.name not in {s.name for s in sources}:p.unlink()
        for p in sources:shutil.copyfile(p,mods/p.name)
        runtime=libs+[a/'classpath/versions/26.4.1/server-26.4.1.jar'] if side=='server' else libs+list((a/'client-classpath').rglob('*.jar'))
        log=out/('boundary-'+side+'.log')
        with log.open('w') as f:
            result=subprocess.run(['java','-Xmx1g','-Dmixin.debug.export=true','-Dmc1.test.bowOnly='+str(args.bow_only).lower(),'-Dmc1.test.client='+str(side=='client').lower(),'-cp',os.pathsep.join(map(str,runtime)),'net.fabricmc.loader.impl.launch.knot.Knot'+side.title()],cwd=run,stdout=f,stderr=subprocess.STDOUT,timeout=90)
        print(log.read_text()[-5000:]);result.check_returncode()
    if args.bow_only:return
    with (out/'renderer-boundary.log').open('w') as f:
        subprocess.run(['java','-cp',str(classes)+os.pathsep+cp,'mc1.airtest.RendererBoundary',str(out/'render-poses.json')],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True)
    print((out/'renderer-boundary.log').read_text())
    for name,arguments in [('AtlasBoundary',[str(ROOT/'resourcepack/pack'),str(a/'client-classpath/minecraft-client.jar'),'10']),
                           ('ViewProjectionBoundary',[str(ROOT/'resourcepack/pack'),str(out/'projection.json')]),
                           ('CutawayProjectionBoundary',[str(ROOT/'resourcepack/pack'),str(out/'cutaway-projection.json')])]:
        log=out/(name+'.log')
        with log.open('w') as f:
            subprocess.run(['java','-cp',str(classes)+os.pathsep+cp,'mc1.airtest.'+name,*arguments],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True)
        print(log.read_text()[-1500:])
    expected=ROOT/'scripts/air-support-tests/render-poses.json'
    if json.loads(expected.read_text())!=json.loads((out/'render-poses.json').read_text()):
        raise SystemExit('Native pose capture differs from preview fixture; inspect and regenerate previews')
if __name__=='__main__':main()
