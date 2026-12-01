from __future__ import annotations
from pathlib import Path
from PIL import Image,ImageDraw
from ruamel.yaml import YAML

CANVAS=(1024,1024)
def create_placeholder_rig(path:Path)->Path:
    path.mkdir(parents=True,exist_ok=True)
    def layer(name:str,draw_fn):
        image=Image.new("RGBA",CANVAS,(0,0,0,0));draw_fn(ImageDraw.Draw(image));image.save(path/f"{name}.png")
    layer("torso",lambda d:d.polygon([(220,1024),(310,770),(710,770),(804,1024)],fill=(40,24,77,255)))
    layer("head",lambda d:d.ellipse((332,205,692,620),fill=(232,201,168,255),outline=(60,39,65,255),width=8))
    layer("hair_back",lambda d:d.pieslice((306,162,718,642),180,360,fill=(25,15,43,255)))
    layer("hair_front",lambda d:d.pieslice((322,150,704,418),180,345,fill=(25,15,43,255)))
    def eyes(draw):
        draw.ellipse((410,365,470,399),fill=(255,255,255,255));draw.ellipse((545,365,605,399),fill=(255,255,255,255));draw.ellipse((430,369,451,395),fill=(25,15,43,255));draw.ellipse((565,369,586,395),fill=(25,15,43,255))
    layer("eyes_open",eyes)
    layer("eyes_half",lambda d:(d.line((410,382,470,382),fill=(25,15,43,255),width=10),d.line((545,382,605,382),fill=(25,15,43,255),width=10)))
    layer("eyes_closed",lambda d:(d.arc((410,364,470,400),0,180,fill=(25,15,43,255),width=8),d.arc((545,364,605,400),0,180,fill=(25,15,43,255),width=8)))
    for name,y in (("neutral",340),("raised",326),("focused",350)):
        layer(f"brows_{name}",lambda d,y=y:(d.arc((402,y,480,y+34),195,340,fill=(42,26,51,255),width=8),d.arc((537,y,615,y+34),200,345,fill=(42,26,51,255),width=8)))
    mouth_heights={"A":3,"B":6,"C":10,"D":14,"E":20,"F":26,"G":32,"H":38,"X":0}
    for key,h in mouth_heights.items():
        layer(f"mouth_{key}",lambda d,h=h:d.ellipse((488,485-h//2,536,485+h//2+2),fill=(115,43,52,255)) if h else d.line((488,485,536,485),fill=(115,43,52,255),width=5))
    doc={"canvas":list(CANVAS),"approved":False,"layers":[{"name":"hair_back","file":"hair_back.png"},{"name":"torso","file":"torso.png","breathe":True},{"name":"head","file":"head.png","follows":"head"},{"name":"eyes","set":"eyes","follows":"head"},{"name":"brows","set":"brows","follows":"head"},{"name":"mouth","set":"mouth","follows":"head"},{"name":"hair_front","file":"hair_front.png","follows":"head"}],"head_pivot":[512,620],"expressions":{"neutral":{"brows":"neutral"},"explaining":{"brows":"raised"},"focused":{"brows":"focused"}},"placement":{"corner":{"scale":0.5,"anchor":"bottom_right","margin":[48,0]},"full":{"scale":0.9,"anchor":"bottom_center","margin":[0,0]}}}
    with (path/"rig.yaml").open("w",encoding="utf-8") as f:YAML().dump(doc,f)
    return path
