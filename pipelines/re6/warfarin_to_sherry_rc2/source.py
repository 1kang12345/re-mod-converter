"""Export the MMD Tools importer's native PMX data without welding, IK or the staff."""
from pathlib import Path
import bpy, numpy as np, json, collections
from bl_ext.user_default.mmd_tools.core import pmx
from bl_ext.user_default.re6_model_editor.blender import importer
base=Path(__file__).resolve().parent
src=Path(r'D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx')
p=pmx.load(str(src))
assert len(p.vertices)==51645 and len(p.bones)==268 and len(p.materials)==24
out=dict(name=p.name,name_e=p.name_e,credit=p.comment,credit_e=p.comment_e,materials=[],bones=[])
v=np.array([x.co for x in p.vertices])*[1,1,-1]
n=np.array([x.normal for x in p.vertices])*[1,1,-1]
uv=np.array([x.uv for x in p.vertices])
faces=np.array(p.faces)
d=np.cross(v[faces[:,1]]-v[faces[:,0]],v[faces[:,2]]-v[faces[:,0]])
if np.sum(np.sum(d*n[faces].mean(1),axis=1)>0)<len(faces)/2: faces=faces[:,::-1]
weights=np.zeros((len(v),4)); ids=np.zeros_like(weights,dtype=np.int32)
for i,x in enumerate(p.vertices):
    w=x.weight
    if w.type==0: ws=[1]
    elif w.type==1: ws=[w.weights[0],1-w.weights[0]]
    elif w.type==2: ws=w.weights
    elif w.type==3: ws=[w.weights.weight,1-w.weights.weight]
    else: raise ValueError(w.type)
    for j,(b,z) in enumerate(zip(w.bones,ws)):
        if z>0:
            assert 0<=b<len(p.bones)
            weights[i,j]=z; ids[i,j]=b
assert np.min(weights.sum(1))>0
weights=weights/weights.sum(1,keepdims=True)
start=0
for a in p.materials:
    end=start+a.vertex_count//3
    ix=np.unique(faces[start:end])
    out['materials'].append(dict(name=a.name,tex=Path(p.textures[a.texture].path).name if a.texture!=-1 else None,
        diffuse=list(a.diffuse),two_sided=a.is_double_sided,start=start,end=end,n=len(ix),
        uv=[uv[ix].min(0).tolist(),uv[ix].max(0).tolist()],box=[v[ix].min(0).tolist(),v[ix].max(0).tolist()]))
    start=end
assert start==len(faces)
for i,b in enumerate(p.bones):
    out['bones'].append(dict(index=i,name=b.name,parent=b.parent,p=(np.array(b.location)*[1,1,-1]).tolist(),
        hits=int(((ids==i)&(weights>0)).sum()),mass=float(weights[ids==i].sum())))
(base/'reports/source.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),'utf8')
np.savez(base/'build/source.npz',v=v,n=n,uv=uv,faces=faces,ids=ids,weights=weights)
ref=next((base/'build/uPl05SherryEurope').rglob('pl0500.mod'))
info=importer.import_mod(str(ref),loadMaterials=False,importAllLODs=True,report=print)
print(info);assert info['bones']==51
print('Source and target read')
