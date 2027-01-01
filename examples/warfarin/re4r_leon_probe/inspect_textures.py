import sys, os, json
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules.tex.file_re_tex import RE_TexFile
from PIL import Image
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
S=ROOT/'ref/shu/Shu-Arknights/natives/STM/_Chainsaw/Character/ch/Shu'
for f in sorted(S.glob('*.tex.*')):
    t=RE_TexFile(); t.read(str(f))
    h=t.tex.header
    print(f.name, f.stat().st_size, 'ver',h.version,'size',h.width,h.height,'mips',h.mipCount,'format',getattr(h,'format',None),getattr(h,'formatString',None),'images',h.imageCount)
src=Path(r'D:\re6test\warfarin\extracted\Warfarin\textures')
for f in sorted(src.glob('*.png')):
    try:
        im=Image.open(f)
        print('SRC',repr(f.name),f.stat().st_size,im.size,im.mode)
    except Exception as e:
        print('ERR',f.name,e)
