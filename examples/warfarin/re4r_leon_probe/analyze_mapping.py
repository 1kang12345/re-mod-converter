import json, numpy as np
from pathlib import Path
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
s=np.load(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE6_Leon\build\source.npz')
v,n,uv,f,ids,w=[s[k] for k in ('v','n','uv','faces','ids','weights')]
src=json.loads(Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE6_Leon\reports\source.json').read_text('utf-8'))
pmx=json.loads((ROOT/'meta/pmx_node_clean.json').read_text('utf-8'))
mp=json.loads((ROOT/'meta/warfarin_to_re4r_bone_map.json').read_text('utf-8'))
shu=json.loads((ROOT/'meta/shu_structure.json').read_text('utf-8'))
sk=shu['meshes']['natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797']['skeleton']
canon2shu={
 'root':'root','hips':'Hip','spine_0':'Spine_0','spine_1':'Spine_1','spine_2':'Spine_2','neck_0':'Neck_0','head':'Head',
 'l_arm_clavicle':'L_Shoulder','l_arm_humerus':'L_UpperArm','l_arm_radius':'L_Forearm','l_arm_wrist':'L_Hand',
 'r_arm_clavicle':'R_Shoulder','r_arm_humerus':'R_UpperArm','r_arm_radius':'R_Forearm','r_arm_wrist':'R_Hand',
 'l_leg_femur':'L_Thigh','l_leg_tibia':'L_Shin','l_leg_ankle':'L_Foot','l_leg_ball':'L_Toe',
 'r_leg_femur':'R_Thigh','r_leg_tibia':'R_Shin','r_leg_ankle':'R_Foot','r_leg_ball':'R_Toe'}
for side,sd in [('l','L'),('r','R')]:
    for fsrc,fre in [('thumb','Thumb'),('index','Index'),('middle','Middle'),('ring','Ring'),('little','Pinky')]:
        for k in range(3): canon2shu[f'{side}_hand_{fsrc}_{k}']=f'{sd}_Thumb{k+1}' if fsrc=='thumb' else f'{sd}_{fre}F{k+1}'
shu_idx={b['name']:b['i'] for b in sk['bones']}
direct=mp['directMap']; fold=mp['foldToAncestorMap']
bm={k:{b['index']:b for b in pmx['bones']}[k] for k in []}
bones=pmx['bones']
log=[]; lookup=np.full(len(bones),-1,dtype=int)
for b in bones:
    i=b['index']; name=b['name']
    if name in direct: role=direct[name]; method='direct'
    elif name in fold: role=fold[name]; method='fold'
    else: continue
    tgt=canon2shu.get(role)
    if tgt is None: raise KeyError(role)
    lookup[i]=shu_idx[tgt]
    log.append((i,name,method,role,tgt,shu_idx[tgt]))
# weighted checks
weighted=np.where(np.bincount(ids[w>0],minlength=len(bones))>0)[0]
unmapped=[int(i) for i in weighted if lookup[i]<0]
print('weighted source bones',len(weighted),'mapped',int((lookup[weighted]>=0).sum()),'unmapped',unmapped)
print('log',len(log),'direct/fold',sum(1 for x in log if x[2]=='direct'),sum(1 for x in log if x[2]=='fold'))
# finger table
print('FINGER MAP (source weight mass -> target):')
for row in log:
    i,name,method,role,tgt,ti=row
    if role.startswith(('l_hand_','r_hand_')) and method=='direct':
        hit=int(((ids==i)&(w>0)).sum()); mass=float(w[ids==i].sum())
        print(f'  {i:3d} {name} -> {tgt} ({role}) hits={hit} mass={mass:.1f}')
fingers=[x for x in log if x[3].startswith(('l_hand_','r_hand_')) and x[2]=='direct']
print('finger direct count',len(fingers),'unique target',len({x[4] for x in fingers}))
print('finger total weight mass',float(sum(w[ids==x[0]].sum() for x in fingers)))
# check unmapped weights
badw=w[:, :].copy(); badw[:, :]=np.where((ids>=0)&(lookup[np.maximum(ids,0)]<0),badw,0)
# Actually mask per slot
mask=np.array([[(lookup[ids[i,j]]<0 if ids[i,j]>=0 else False) for j in range(4)] for i in range(len(v))])
print('vertices with unmapped bone weight',int(mask.any(1).sum()),'weight mass',float(w[mask].sum()))
# distribution max weights; negative
print('w sum range',float(w.sum(1).min()),float(w.sum(1).max()),'max nonzero per vertex',int((w>0).sum(1).max()),'negative',int((w<0).sum()))
# special bones
for nm in ['Ornaments','Ornaments.001','Ornaments.004','cloak.L','cloak.R','First aid kit','Health Potion','耳饰','earring']:
    b=next((b for b in pmx['bones'] if b['name']==nm),None)
    if b:
        i=b['index']; print('SPECIAL',i,nm,'pos',b['position'],'hits',int(((ids==i)&(w>0)).sum()),'mass',float(w[ids==i].sum()),'map',direct.get(nm) or fold.get(nm))
# material groups face/hair/body
mat_of_tri=np.zeros(len(f),dtype=int); start=0
pm=json.loads((ROOT/'meta/warfarin_pmx_clean.json').read_text('utf-8'))
for m in pm['materials']:
    cnt=m['faceCount']; mat_of_tri[start:start+cnt]=m['i']; start+=cnt
print('mat counts',len(pm['materials']),start,len(f))
# head weights fraction by material
shu_idx_head=shu_idx['Head']
headw=np.zeros(len(v)); tgt_ids=np.where(ids>=0,lookup[np.maximum(ids,0)],-1)
headw=((tgt_ids==shu_idx_head)*w).sum(1)
for m in pm['materials']:
    tri=np.where(mat_of_tri==m['i'])[0]; ix=np.unique(f[tri]); 
    print(f"MAT {m['i']:2d} {m['name']}: tris={len(tri):5d} uv={m['vertexCount'] if False else len(ix):5d} headW mean={headw[ix].mean():.2f} min={headw[ix].min():.2f} max={headw[ix].max():.2f} tex={m['texturePath']}")
# save mapping audit
out={'sourceToTarget':[{'sourceIndex':x[0],'sourceName':x[1],'method':x[2],'canonical':x[3],'targetName':x[4],'targetIndex':x[5]} for x in log],
     'weightedSourceBones':len(weighted),'mappedWeighted':int((lookup[weighted]>=0).sum()),'fingerBones':len(fingers)}
(ROOT/'meta/mapping_audit.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),'utf-8')
