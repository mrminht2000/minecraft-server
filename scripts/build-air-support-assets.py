#!/usr/bin/env python3
"""Original MC1 Kestrel-H art. Generates game models/textures and optional OFFLINE previews.
Requires Pillow only for PNG/preview authoring; exported assets need no extra renderer mod.
"""
from pathlib import Path
import argparse, json, math, random
from PIL import Image, ImageDraw
ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'resourcepack/pack/assets/mc1'
COLORS={'olive':(73,88,64),'edge':(112,126,89),'dark':(27,34,32),'steel':(111,124,127),'glass':(49,129,151),'rubber':(22,25,26),'amber':(239,174,47),'red':(189,54,44),'seat':(68,73,64),'light':(218,234,217)}
PARTS={name:[] for name in ['helicopter','rotor','tail_rotor','gatling','barrels','mount']}
def box(part,name,a,b,mat='olive',rotation=None):
    e={'name':name,'from':list(a),'to':list(b),'material':mat}
    if rotation:e['rotation']={'origin':list(rotation[0]),'axis':rotation[1],'angle':rotation[2]}
    PARTS[part].append(e)
def body(name,a,b,mat='olive',rot=None):box('helicopter',name,a,b,mat,rot)
def generate():
    body('cabin floor',(-1.3,-.35,-2.1),(1.3,0,1.7))
    body('belly keel',(-.95,-.65,-1.8),(.95,-.35,1.65),'dark')
    body('rear cabin bulkhead',(-1.3,0,-2.1),(1.3,1.95,-1.85))
    body('cabin roof',(-1.35,1.95,-2.15),(1.35,2.13,1.75))
    for x in [-1.28,1.15]:
        for z in [-1.75,.82]:body('door frame',(x,0,z),(x+.13,2,z+.13),'edge')
        body('upper open door rail',(x-.08,1.83,-1.82),(x+.16,1.96,.95),'steel')
        body('slid open cabin door',(x,0.15,-2.25),(x+.09,1.78,-1.12))
        body('open door glazing',(x-.012,1.02,-2.13),(x+.105,1.61,-1.35),'glass')
        body('door handle',(x-.025,.73,-1.43),(x+.125,.79,-1.2),'steel')
    # Cockpit has transparent-coloured glazing, frame, consoles and two visible seats.
    body('nose belly',(-1.13,-.32,1.65),(1.13,.34,2.55))
    body('nose chin',(-.85,-.16,2.52),(.85,.44,2.86),'edge')
    body('windshield',(-1.07,.42,2.34),(1.07,1.72,2.41),'glass',((0,1.1,2.37),'x',-22.5))
    for x in [-1.15,1.07]:
        body('cockpit side glass',(x,.46,1),(x+.08,1.72,2.15),'glass')
        body('cockpit sill',(x,.3,1),(x+.11,.48,2.48),'edge')
        body('cockpit side upper frame',(x,1.7,1),(x+.11,1.83,2.13),'dark')
    body('windscreen center mullion',(-.045,.42,2.32),(.045,1.74,2.44),'dark',((0,1.1,2.37),'x',-22.5))
    body('cockpit brow',(-1.16,1.7,1.85),(1.16,1.88,2.22),'edge')
    for x in [-.87,.4]:
        body('pilot seat cushion',(x,.12,.83),(x+.47,.42,1.3),'seat')
        body('pilot seat back',(x,.4,.82),(x+.47,1.2,.99),'seat')
        body('instrument console',(x,.64,1.65),(x+.47,.86,2.04),'dark')
        for u in range(3):body('instrument dial',(x+.05+u*.12,.865,1.75),(x+.12+u*.12,.88,1.86),'glass')
    body('rear bench',(-1.03,.18,-1.66),(1.03,.53,-1.15),'seat')
    body('rear bench back',(-1.03,.53,-1.8),(1.03,1.15,-1.65),'seat')
    # Engine cowling, vents, exhausts, mast and transmission.
    for x in [-.95,.18]:
        body('engine fairing',(x,2.12,-1.65),(x+.78,2.55,.58))
        body('intake grille',(x+.08,2.17,.58),(x+.68,2.45,.64),'dark')
        for i in range(5):body('intake slat',(x+.09+i*.12,2.18,.645),(x+.13+i*.12,2.45,.67),'steel')
        body('exhaust',(x+.17,2.2,-2.14),(x+.59,2.48,-1.64),'steel')
        body('exhaust dark outlet',(x+.22,2.24,-2.16),(x+.54,2.44,-2.135),'dark')
    body('transmission',(-.35,2.1,-.4),(.35,2.63,.4),'dark')
    body('main mast',(-.1,2.5,-.1),(.1,2.85,.1),'steel')
    # Skids and angled landing struts.
    for x in [-1.65,1.5]:
        body('long landing skid',(x,-1.1,-2.4),(x+.15,-.94,2.47),'steel')
        body('skid upturned toe',(x,-1.06,2.3),(x+.15,-.9,2.85),'steel',((x,-.98,2.3),'x',-22.5))
        for z in [-1.2,1.3]:body('skid strut',(x+.03,-1,z),(x+.12,-.16,z+.14),'dark')
    body('door gunner footplate',(-1.8,-.02,-.4),(-1.1,.05,.6),'dark')
    for z in [-.3,.0,.3]:body('footplate grip',(-1.79,.052,z),(-1.12,.065,z+.06),'steel')
    # Tapered tail boom, fin, stabilizers and navigation lights.
    for i,(w,h) in enumerate([(1.0,.75),(.82,.62),(.64,.5),(.46,.39),(.32,.3)]):
        z=-2.1-i*.9
        body('tapered tail boom',(-w/2,.65+i*.12,z-.95),(w/2,.65+i*.12+h,z))
        body('tail seam',(-w/2-.01,.65+i*.12,z-.06),(w/2+.01,.65+i*.12+h+.01,z),'dark')
    body('vertical fin',(-.12,1.35,-6.75),(.12,3.05,-6.03),'edge',((0,1.4,-6.4),'x',-22.5))
    body('tail horizontal stabilizer',(-1.75,1.37,-5.75),(1.75,1.49,-5.12),'edge')
    body('tail beacon',(-.1,2.98,-6.8),(.1,3.13,-6.6),'red')
    body('nose lamp',(-.26,.05,2.86),(.26,.3,2.92),'light')
    for x in [-1.38,1.3]:body('navigation lamp',(x,1.8,-.02),(x+.08,1.9,.14),'red' if x<0 else 'amber')
    for x in [-1.305,1.29]:
        for z in [-1.7,-1.35,1,1.4,1.8]:body('panel rivet',(x,.19,z),(x+.015,.23,z+.035),'steel')
        body('rescue stripe',(x,.52,-2.12),(x+.02,.64,-1.8),'amber')
    # Independent moving assemblies. Game art only, no real-world mechanical design.
    box('rotor','rotor hub',(-.3,-.12,-.3),(.3,.16,.3),'steel')
    for axis in [0,1]:
        a=[-6.2,-.035,-.16];b=[6.2,.035,.16]
        if axis:a=[-.16,-.035,-6.2];b=[.16,.035,6.2]
        box('rotor','composite rotor blade',a,b,'dark')
        for sign in [-1,1]:
            if not axis:box('rotor','blade caution tip',(sign*5.8-.12,-.04,-.165),(sign*5.8+.12,.04,.165),'amber')
            else:box('rotor','blade caution tip',(-.165,-.04,sign*5.8-.12),(.165,.04,sign*5.8+.12),'amber')
    box('tail_rotor','tail hub',(-.13,-.13,-.1),(.13,.13,.1),'steel')
    box('tail_rotor','tail blade horizontal',(-.95,-.08,-.04),(.95,.08,.04),'dark')
    box('tail_rotor','tail blade vertical',(-.08,-.95,-.04),(.08,.95,.04),'dark')
    box('mount','door mount foot',(-.25,0,-.25),(.25,.12,.25),'steel')
    box('mount','door mount post',(-.075,.12,-.075),(.075,1.32,.075),'dark')
    box('mount','traverse collar',(-.17,1.17,-.17),(.17,1.37,.17),'steel')
    box('gatling','receiver',(-.24,-.22,-.38),(.24,.22,.38),'dark')
    box('gatling','upper receiver plate',(-.19,.22,-.3),(.19,.27,.23),'edge')
    box('gatling','ammo housing',(.24,-.23,-.19),(.55,.14,.19),'olive')
    for x in [-.36,.29]:box('gatling','handle',(x,-.17,-.6),(x+.07,.06,-.34),'rubber')
    for i in range(6):
        a=i*math.tau/6;x=math.cos(a)*.145;y=math.sin(a)*.145
        box('barrels','distinct barrel',(x-.045,y-.045,.28),(x+.045,y+.045,1.8),'steel')
        box('barrels','dark muzzle opening',(x-.032,y-.032,1.801),(x+.032,y+.032,1.806),'dark')
    for z in [.43,1.4]:
        for axis in [0,1]:
            a=[-.23,-.035,z];b=[.23,.035,z+.1]
            if axis:a=[-.035,-.23,z];b=[.035,.23,z+.1]
            box('barrels','barrel brace',a,b,'dark')

def export():
    atlas=ROOT/"resourcepack/pack/assets/minecraft/atlases/items.json"
    atlas.parent.mkdir(parents=True,exist_ok=True)
    atlas.write_text(json.dumps({"sources":[{"type":"minecraft:directory","source":"air","prefix":"air/"}]},indent=2)+chr(10))
    for d in ['models/air','items/air','textures/air']:(OUT/d).mkdir(parents=True,exist_ok=True)
    rng=random.Random(71)
    for name,color in COLORS.items():
        im=Image.new('RGB',(32,32));pix=im.load()
        for y in range(32):
            for x in range(32):
                delta=rng.randint(-5,5)+(5 if x in [1,30] or y in [1,30] else 0)
                pix[x,y]=tuple(max(0,min(255,c+delta)) for c in color)
        if name=='glass':
            dr=ImageDraw.Draw(im);dr.line([(3,4),(22,23)],fill=(133,197,203),width=2);dr.line([(8,4),(27,23)],fill=(83,155,172),width=1)
        im.save(OUT/f'textures/air/{name}.png')
    for part,elems in PARTS.items():
        exported=[]
        for e in elems:
            # Display scale 8 maps model coords 8 + world*2 back to world blocks.
            out={'from':[round(8+v*2,5) for v in e['from']],'to':[round(8+v*2,5) for v in e['to']],
                 'faces':{f:{'texture':'#'+e['material'],'uv':[0,0,16,16]} for f in ['north','south','east','west','up','down']}}
            if 'rotation' in e:out['rotation']={**e['rotation'],'origin':[8+v*2 for v in e['rotation']['origin']]}
            exported.append(out)
        model={'credit':'Original MC1 Kestrel-H game art; generated by scripts/build-air-support-assets.py','textures':{k:'mc1:air/'+k for k in COLORS},'elements':exported,'ambientocclusion':False}
        (OUT/f'models/air/{part}.json').write_text(json.dumps(model,indent=2)+chr(10))
        (OUT/f'items/air/{part}.json').write_text(json.dumps({'model':{'type':'minecraft:model','model':'mc1:air/'+part}},indent=2)+chr(10))
    (OUT/'air-support-geometry.json').write_text(json.dumps(PARTS,indent=2)+chr(10))

def rotate(p,axis,angle,origin=(0,0,0)):
    v=[p[i]-origin[i] for i in range(3)];c=math.cos(angle);s=math.sin(angle)
    i,j={'x':(1,2),'y':(2,0),'z':(0,1)}[axis];v[i],v[j]=v[i]*c-v[j]*s,v[i]*s+v[j]*c
    return tuple(v[k]+origin[k] for k in range(3))
def preview(path,azimuth):
    im=Image.new('RGB',(1500,1000),(19,27,35));dr=ImageDraw.Draw(im)
    # Captured from actual 26.4.1 submitInner using the production display transform.
    # Column-major matrices include model centering, Y-pi, compensation, scale, bank and anchors.
    poses=json.loads((Path(__file__).parent/'air-support-tests/render-poses.json').read_text())
    polys=[];elevation=.28
    for part,elems in PARTS.items():
        matrix=poses[part]
        for e in elems:
            a,b=e['from'],e['to'];pts=[(x,y,z) for x in [a[0],b[0]] for y in [a[1],b[1]] for z in [a[2],b[2]]]
            if 'rotation'in e:
                r=e['rotation'];pts=[rotate(p,r['axis'],math.radians(r['angle']),r['origin']) for p in pts]
            pts=[tuple((8+2*v)/16 for v in p) for p in pts]
            pts=[tuple(sum(matrix[col*4+row]*p[col] for col in range(3))+matrix[12+row] for row in range(3)) for p in pts]
            pts=[rotate(rotate(p,'y',azimuth),'x',elevation) for p in pts]
            for face,shade in [([0,1,3,2],.66),([4,6,7,5],.82),([0,4,5,1],.5),([2,3,7,6],1.15),([0,2,6,4],.75),([1,5,7,3],.95)]:
                vv=[pts[i] for i in face];color=tuple(min(255,int(c*shade)) for c in COLORS[e['material']])
                polys.append((sum(p[2] for p in vv)/4,[(750+p[0]*88,560-p[1]*88) for p in vv],color))
    for _,poly,color in sorted(polys,key=lambda x:x[0]):dr.polygon(poly,fill=color,outline=tuple(int(c*.65) for c in color))
    dr.text((35,30),'MC1 KESTREL-H / ORIGINAL HELICOPTER ASSET',fill=(225,236,229),stroke_width=0)
    dr.text((35,55),'OFFLINE PREVIEW / ACTUAL MC26.4.1 POSE MATRICES - NOT AN IN-GAME SCREENSHOT',fill=(150,172,179))
    dr.text((35,925),'12-degree bank | native renderer centering + Y-pi compensation | physical door/mount/tail hardpoints',fill=(195,212,205))
    dr.text((35,951),'Reproduce: python3 scripts/build-air-support-assets.py --preview-dir <directory>',fill=(141,162,170))
    path.parent.mkdir(parents=True,exist_ok=True);im.save(path)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--preview-dir',type=Path);args=ap.parse_args()
    generate();export()
    if args.preview_dir:
        preview(args.preview_dir/'helicopter-front.png',-.65)
        preview(args.preview_dir/'helicopter-door.png',1.08)
    print('Original model elements:',{k:len(v) for k,v in PARTS.items()})
