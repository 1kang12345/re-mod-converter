import json
from pathlib import Path
d=json.load(open(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon\meta\shu_structure.json',encoding='utf-8'))
key='natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797'
m=d['meshes'][key]; s=m['skeleton']
print('BONES',len(s['bones']),'WEIGHTED',len(s['weightedBones']))
print(' | '.join(f"{b['i']}:{b['name']}(p{b['parent']})" for b in s['bones']))
print('SUBMESHES', [(x['sub'],x['materialName'],x['verts'],x['faces']) for g in m['lods'][0]['groups'] for x in g['submeshes']])
print('WEIGHTED:',s['weightedBones'])
print('\nCHAINS')
for k,v in d['chains'].items():
    print(k,v['size'],v['strings'])
