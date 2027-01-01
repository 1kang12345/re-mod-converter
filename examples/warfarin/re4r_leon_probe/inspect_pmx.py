import sys, os, json
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
import addon_utils
addon_utils.enable('bl_ext.user_default.mmd_tools', default_set=True)
from bl_ext.user_default.mmd_tools.core import pmx
import numpy as np
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
src=Path(r'D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx')
p=pmx.load(str(src))
print('name',repr(p.name),repr(p.name_e),'counts',len(p.vertices),len(p.faces),len(p.bones),len(p.materials),len(p.textures))
out={'path':str(src),'name':p.name,'name_e':p.name_e,'vertexCount':len(p.vertices),'faceCount':len(p.faces),'bones':[],'materials':[],'textures':[]}
for i,t in enumerate(p.textures):
    out['textures'].append({'i':i,'path':t.path})
for i,b in enumerate(p.bones):
    out['bones'].append({'i':i,'name':b.name,'name_e':b.name_e,'parent':b.parent,'p':list(b.location)})
face_start=0
for i,m in enumerate(p.materials):
    out['materials'].append({'i':i,'name':m.name,'name_e':m.name_e,'texture':m.texture,'texturePath':p.textures[m.texture].path if m.texture!=-1 else None,
        'diffuse':list(m.diffuse),'alpha':float(m.diffuse[3]),'flags':m.is_double_sided,'faceStart':face_start,'faceCount':m.vertex_count//3})
    face_start += m.vertex_count//3
(ROOT/'meta'/'warfarin_pmx_clean.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),'utf8')
# Verify npz from previous RE6 source extraction still aligns by counts and checksum
s=np.load(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE6_Leon\build\source.npz')
print('npz', {k:s[k].shape for k in s.files})
v=np.array([x.co for x in p.vertices])
print('pmx bounds',v.min(0),v.max(0),'npz bounds',np.min(s['v'],0),np.max(s['v'],0))
print('pmx bone names:', ' | '.join(f'{i}:{b.name}' for i,b in enumerate(p.bones) if i in list(range(0,25))+list(range(40,60))+list(range(90,110))+list(range(115,130))))
