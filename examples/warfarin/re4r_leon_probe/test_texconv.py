import sys, os, traceback
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from Modding_Toolkit.core import texconv_native as tcn
from RE_Mesh_Editor.modules.tex.re_tex_utils import DDSToTex
from RE_Mesh_Editor.modules.tex.file_re_tex import RE_TexFile
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
out=ROOT/'work'/'tex_test'; out.mkdir(parents=True,exist_ok=True)
src=Path(r'D:\re6test\warfarin\extracted\Warfarin\textures\FF • bow_Base_color.png')
try:
    dds=tcn.convert_to_dds(str(src),'BC7_UNORM_SRGB',str(out),generate_mips=True)
    print('dds',dds,os.path.getsize(dds))
    tex=out/'Warfarin_Bow.tex.143221013'
    DDSToTex([dds],143221013,str(tex))
    print('tex',tex,os.path.getsize(tex))
    t=RE_TexFile(); t.read(str(tex)); h=t.tex.header
    print('hdr',h.version,h.width,h.height,h.mipCount,h.format)
except Exception:
    traceback.print_exc()
