import hashlib, json
from pathlib import Path
from collections import defaultdict
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
for top in ['Shu-Arknights','Shu-Arknights (LILTOON)']:
    b=ROOT/'ref/shu'/top
    groups=defaultdict(list)
    for f in sorted(b.rglob('*')):
        if f.is_file():
            h=hashlib.sha256(f.read_bytes()).hexdigest()[:12]
            groups[h].append(f.relative_to(b).as_posix()+' ('+str(f.stat().st_size)+')')
    print('\n',top,'files',sum(len(v) for v in groups.values()),'unique',len(groups))
    for h,fs in groups.items():
        if len(fs)>1:
            print(' DUP',h,len(fs),fs[:6], '...' if len(fs)>6 else '')
