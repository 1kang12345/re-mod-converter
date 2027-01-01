import sys, os, json, hashlib, traceback
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from Modding_Toolkit.core import texconv_native as tcn
from RE_Mesh_Editor.modules.tex.re_tex_utils import DDSToTex
from RE_Mesh_Editor.modules.tex.file_re_tex import RE_TexFile
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
PNG=ROOT/'work/tex_png'; DDS=ROOT/'work/tex_dds'; OUT=ROOT/'work/tex_out'
DDS.mkdir(parents=True,exist_ok=True); OUT.mkdir(parents=True,exist_ok=True)
manifest=json.loads((ROOT/'meta/texture_manifest.json').read_text('utf-8'))
report=[]
for m in manifest:
    name=m['ascii']
    png=PNG/(name+'.png')
    dds=tcn.convert_to_dds(str(png),'BC7_UNORM_SRGB',str(DDS),generate_mips=True)
    assert Path(dds).is_file(), dds
    tex=OUT/('Warfarin_'+name+'.tex.143221013')
    DDSToTex([str(dds)],143221013,str(tex))
    t=RE_TexFile(); t.read(str(tex)); h=t.tex.header
    assert (h.width,h.height)==tuple(m['size']), (h.width,h.height,m['size'])
    assert h.version==143221013 and h.format==99, (name,h.version,h.format)
    rec=dict(name=name,tex=tex.name,png_sha256=m['sha256'],dds_bytes=Path(dds).stat().st_size,
             tex_bytes=tex.stat().st_size,width=h.width,height=h.height,mips=h.mipCount,format=h.format,
             version=h.version,tex_sha256=hashlib.sha256(tex.read_bytes()).hexdigest())
    report.append(rec); print('OK',rec)
(ROOT/'meta/texture_conversion.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
print('converted',len(report),'textures total bytes',sum(x['tex_bytes'] for x in report))
