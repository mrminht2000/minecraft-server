#!/usr/bin/env python3
"""Render native submission-coordinate evidence, not a gameplay screenshot. Pillow authoring only."""
import argparse,json,math
from pathlib import Path
from PIL import Image,ImageDraw

def clip(poly):
    result=[]
    for a,b in zip(poly,poly[1:]+poly[:1]):
        if a[2]>=.05:result.append(a)
        if (a[2]>=.05)!=(b[2]>=.05):
            t=(.05-a[2])/(b[2]-a[2]);result.append([a[i]+t*(b[i]-a[i]) for i in range(3)])
    return result

def render(data,out,clear_top=.70):
    out.mkdir(parents=True,exist_ok=True)
    for label,polys in data.items():
        im=Image.new('RGB',(1280,720),(35,54,65));draw=ImageDraw.Draw(im)
        for y in range(80,720,80):draw.line((0,y,1280,y),fill=(45,68,78))
        for x in range(80,1280,80):draw.line((x,0,x,720),fill=(45,68,78))
        for i,p in sorted(enumerate(polys),key=lambda pair:sum(v[2] for v in pair[1])/4,reverse=True):
            poly=clip(p)
            if len(poly)<3:continue
            coords=[(640+640*v[0]/(v[2]*math.tan(math.radians(35))*16/9),360-360*v[1]/(v[2]*math.tan(math.radians(35)))) for v in poly]
            shade=65+i%6*14;draw.polygon(coords,fill=(shade,shade+10,shade+6),outline=(24,32,29))
        draw.line((625,360,655,360),fill='white',width=2);draw.line((640,345,640,375),fill='white',width=2)
        draw.rectangle((2,2,1277,int(720*clear_top)-1),outline=(93,182,144),width=2)
        draw.text((20,20),label.upper()+' / native MC26.4.1 item submission coordinates / FOV70'+(' / pitch20 / inward aim' if label in ('before','after') else ' / range24'),fill='white')
        draw.text((20,42),f'OFFLINE PROJECTION — NOT GAMEPLAY / green outline: upper {clear_top:.0%} aiming area',fill=(170,215,200))
        im.save(out/(label+'.png'))
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('data',type=Path);ap.add_argument('output',type=Path);ap.add_argument('--clear-top',type=float,default=.70);args=ap.parse_args();render(json.loads(args.data.read_text()),args.output,args.clear_top)
