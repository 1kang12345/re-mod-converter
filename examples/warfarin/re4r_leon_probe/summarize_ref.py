import json, sys
from pathlib import Path
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
d=json.loads((ROOT/'meta/shu_structure.json').read_text('utf-8'))
def p(*a): print(*a)
p('files',d['fileCount'])
body=d['meshes']['natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797']
sk=body['skeleton']
p('body bones',sk['boneCount'],'weighted',len(sk['weightedBones']))
for b in sk['bones'][:140]:
    p(b['i'],b['name'],'parent',b['parent'],'child',b['child'],'sym',b['sym'],'wm',{k:(round(v,3) if isinstance(v,float) else v) for k,v in b['wm'].items()})
p('--- weighted ---')
p(sk['weightedBones'])
for k,v in d['mdfs'].items():
    p('\nMDF',k)
    for m in v['materials']:
        p(' MAT',m['name'],'shader',m['shaderType'],'flags',hex(m['flags']),'flagsB',hex(m['flagsB']),'mmtr',m['mmtrPath'])
        p('  props',[(x['name'],[round(a,3) if isinstance(a,float) else a for a in x['value']]) for x in m['props']])
        p('  tex',[(x['type'],x['path']) for x in m['textures']])
for k,v in d['chains'].items():
    p('\nCHAIN',k,v['size'],v['u32_head'][:16]); p(' strings',v['strings'])
