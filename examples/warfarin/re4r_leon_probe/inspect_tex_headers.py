import sys
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules.tex.file_re_tex import RE_TexFile
S=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon\ref\shu\Shu-Arknights\natives\STM\_Chainsaw\Character\ch\Shu')
for f in sorted(S.glob('*.tex.*')):
    t=RE_TexFile(); t.read(str(f)); h=t.tex.header
    print(f.name, f.stat().st_size, 'ver',h.version,'size',h.width,h.height,'mips',h.mipCount,'format',getattr(h,'formatString',None),'fmt',getattr(h,'format',None),'images',h.imageCount)
    print(' attrs', {k:v for k,v in h.__dict__.items() if isinstance(v,(int,float,str,bool))})
