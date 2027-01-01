"""Compare decoded game vertices with their original IDs in the PMX export."""
from common import *
from scipy.spatial.transform import Rotation
mats=read('reports/source.json')['materials']
s=np.load('build/source.npz')
v=s['v']; faces=s['faces']
bones=np.array([b['p'] for b in read('reports/source.json')['bones']])
sc=read('reports/geometry.json')['scale']
ANGLES=(0,15,30,45,56.42,60,67,75,80)
def mid(i):return faces[mats[i]['start']:mats[i]['end']]
def fetch(file,skipped):
    g1={1,13,14,15,16,17,18,19,20}
    p=model.from_mod(mod211.Mod211.parse(file.read_bytes())).parts
    y=np.zeros_like(v); n=np.zeros_like(v);wt=np.zeros((len(v),51));uv=s['uv']*0
    for group,part in zip([g1,set(range(24))-g1-skipped],p):
        flat=np.concatenate([mid(i) for i in sorted(group)])
        ix=np.unique(flat)
        assert len(part.pos)==2*len(ix) and np.array_equal(ix[part.faces[:len(flat)]],flat)
        y[ix]=part.pos[:len(ix)]
        n[ix]=normalize(part.nrm[:len(ix)])
        uv[ix]=part.uvs[0][:len(ix)]
        np.add.at(wt,(ix[:,None],part.ids[:len(ix)]),part.w[:len(ix)])
    return y,n,wt,uv
def evaluate(file,skipped):
    y,n,wt,uv=fetch(file,skipped)
    desired=(v-bones[15])*sc+[0,152,-.5]
    face=np.unique(mid(16));head_err=np.linalg.norm(y[face]-desired[face],axis=1)
    inf=dict(face_max_offset_mm=round(float(head_err.max()*10),4),face_p95_mm=round(float(np.percentile(head_err,95)*10),4))
    f=mid(11)
    def fn(q):
        a,b,c=q[f].transpose(1,0,2)
        return np.cross(b-a,c-a)
    def area(q):return np.linalg.norm(fn(q),axis=1)
    def mis(q,n):return int(((normalize(fn(q))*n[f].mean(1)).sum(1)<0).sum())
    inf['src_cloak_normal_disagreements']=mis(v,s['n'])
    inf['t_cloak_normal_disagreements']=mis(y,n)
    source_area=area(v*sc)
    part=np.unique(f);shoulder=(abs(v[part,0])>=.8)&(abs(v[part,0])<2.07)&(v[part,1]>13.8)&(v[part,1]<15.4)
    part=part[shoulder];inf['shoulder_vertices']=len(part)
    tb=reference().local_world()
    reference_pose=v*sc+[0,0,-1.7-bones[22,2]*sc]
    def pose(theta):
        z=y.copy();norm=n.copy()
        for ids,direction in [([14,15,16],-1),([23,24,25],1)]:
            b=tb[ids[0]]; rot=Rotation.from_euler('z',-direction*theta,degrees=True)
            w=wt[:,ids].sum(1,keepdims=True)
            z+=w*(rot.apply(y-b)-(y-b))
            norm+=w*(rot.apply(n)-n)
        return z,normalize(norm)
    for theta in ANGLES:
        q,nq=pose(theta)
        val=area(q)/np.maximum(source_area,1e-6)
        inf[str(theta)]=dict(cloak_area_outliers=int(((val<.5)|(val>2)).sum()),normal_disagreements=mis(q,nq))
        if theta==56.42:
            err=np.linalg.norm(q[part]-reference_pose[part],axis=1)
            inf.update(shoulder_p95_mm=round(float(np.percentile(err,95)*10),3),shoulder_median_mm=round(float(np.median(err)*10),3))
    return inf
if __name__=='__main__':
    first=BASE/'readback/uPl05SherryEurope/data/chara/pl/pl0500/model/pl0500.mod'
    second=Path('readback/uPl05SherryEurope/data/chara/pl/pl0500/model/pl0500.mod') if '--final' in sys.argv else OUT
    if '--final' in sys.argv:
        audit=read('reports/audit.json')
        if sha(ZIP.read_bytes())!=audit['sha256'] or sha(second.read_bytes())!=audit['blender_import']['mod_sha256']:
            raise ValueError('ZIP or decoded model differs from the audited RC2 build. Run readback.py again.')
    a=evaluate(first,{2,23});b=evaluate(second,{2})
    d=dict(rc1=a,rc2=b)
    left=fetch(first,{2,23});right=fetch(second,{2})
    common=np.unique(np.concatenate([mid(i) for i in range(24) if i not in (2,23)]))
    for k,l,r in zip(['position','normals','weights','uv'],left,right):
        d[k+'_changed']=int(np.any(l[common]!=r[common],axis=1).sum())
    if d['uv_changed'] or d['weights_changed']:
        raise ValueError('UVs or skinning weights changed on vertices present in RC1.')
    for key in ('shoulder_median_mm','shoulder_p95_mm','face_max_offset_mm','face_p95_mm'):
        if not b[key]<a[key]:
            raise ValueError(f'{key} did not improve vs RC1: {a[key]} -> {b[key]}')
    for angle in map(str,ANGLES):
        for key in ('cloak_area_outliers','normal_disagreements'):
            if b[angle][key]>a[angle][key]:
                raise ValueError(f'{angle} degrees, {key}: {a[angle][key]} -> {b[angle][key]}')
    report('comparison.json',d)
    print(json.dumps(d,ensure_ascii=False,indent=2))
