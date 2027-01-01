import json
from pathlib import Path
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
mp=json.loads((ROOT/'meta/warfarin_to_re4r_bone_map.json').read_text('utf-8-sig'))
print('DIRECT',len(mp['directMap']))
for k,v in mp['directMap'].items(): print(repr(k),'->',v)
print('FOLD',len(mp['foldToAncestorMap']))
for k,v in mp['foldToAncestorMap'].items(): print(repr(k),'->',v)
print('UNRESOLVED',mp['unresolved'])
src=json.loads((Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE6_Leon\reports\source.json')).read_text('utf-8'))
print('SOURCE BONES',len(src['bones']))
for b in src['bones']:
    if b['hits']>0 or b['index']<30 or '肩' in b['name'] or '首' in b['name'] or '頭' in b['name']:
        print(b['index'],repr(b['name']),'parent',b['parent'],'p',[round(x,3) for x in b['p']],'hits',b['hits'])
