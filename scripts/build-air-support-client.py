#!/usr/bin/env python3
"""Build the optional input companion, using ONLY an explicitly supplied isolated classpath.
Python stdlib + host JDK 25+; no Docker volume discovery, world start or EULA acceptance.
"""
import argparse, hashlib, os, pathlib, subprocess, tempfile, zipfile
ROOT=pathlib.Path(__file__).resolve().parent.parent
SOURCE=ROOT/'mods-src/mc1-air-support-client/src/main'
WIRE=ROOT/'mods-src/mc1-human-ai/src/main/java/dev/nguyenngocminh/mc1/humanai/AirSupportWire.java'
OUTPUT=ROOT/'modpack/overrides/mods/mc1-air-support-client-1.0.0.jar'
def build(classpath):
    jars=sorted({p for root in classpath for p in root.resolve().rglob('*.jar')})
    if not any('client' in p.name for p in jars):raise SystemExit('Classpath must contain the matching Minecraft 26.4.1 CLIENT jar')
    (ROOT/'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='air-client-',dir=ROOT/'build') as td:
        tmp=pathlib.Path(td);classes=tmp/'classes';classes.mkdir();nested=[]
        for p in jars:
            if p.name.startswith('fabric-api-'):
                with zipfile.ZipFile(p) as z:
                    for name in z.namelist():
                        if name.startswith('META-INF/jars/') and name.endswith('.jar'):
                            target=tmp/pathlib.Path(name).name;target.write_bytes(z.read(name));nested.append(target)
        cp=os.pathsep.join(map(str,jars+nested))
        sources=sorted((SOURCE/'java').rglob('*.java'))+[WIRE]
        subprocess.run(['javac','--release','25','-cp',cp,'-d',str(classes),*map(str,sources)],check=True)
        entries={p.relative_to(classes).as_posix():p.read_bytes() for p in classes.rglob('*') if p.is_file()}
        entries.update({p.relative_to(SOURCE/'resources').as_posix():p.read_bytes() for p in (SOURCE/'resources').rglob('*') if p.is_file()})
        dest=tmp/'client.jar'
        with zipfile.ZipFile(dest,'w',compression=zipfile.ZIP_STORED) as z:
            for name,data in sorted(entries.items()):
                info=zipfile.ZipInfo(name,(2026,1,1,0,0,0));info.create_system=3;info.external_attr=0o644<<16;z.writestr(info,data)
        return dest.read_bytes()
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--classpath',type=pathlib.Path,nargs='+',required=True);ap.add_argument('--check',action='store_true');a=ap.parse_args()
    data=build(a.classpath)
    if a.check:
        if not OUTPUT.exists() or OUTPUT.read_bytes()!=data:raise SystemExit('Client jar differs: rebuild and commit modpack/overrides/mods jar')
    else:OUTPUT.parent.mkdir(parents=True,exist_ok=True);OUTPUT.write_bytes(data)
    print('Client jar verified:',OUTPUT,'SHA256',hashlib.sha256(data).hexdigest())
