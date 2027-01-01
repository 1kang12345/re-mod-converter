"""Bake Warfarin PMX separately for Leon USA and Asia using each native bind pose."""
from common import *
from scipy.spatial.transform import Rotation
zone=sys.argv[1]
stem,nb=MODELS[zone]
OUT=Path('build')/(stem+'.mod')
s=np.load('build/source.npz')
v,n,uv,faces,ids,w=[s[k].copy() for k in ('v','n','uv','faces','ids','weights')]
src=read('reports/source.json'); bones=src['bones']
slots=read('reports/materials.json')
preset=read('reports/preset.json')
ref=mod211.Mod211.parse(refbytes(zone))
doc=model.from_mod(ref)
skin=doc.materials.index(0x68b3d093)
assert len(doc.bones)==nb
roles=dict(root=0,waist=15,spine_0=1,spine_1=2,neck=3,head=4)
for side,arm,leg in [('r',5,16),('l',10,20)]:
    roles.update({side+'_'+label:arm+j for j,label in enumerate(['clavicle','upperarm','forearm','hand'])})
    roles.update({side+'_'+label:leg+j for j,label in enumerate(['thigh','calf','foot','toe'])})
byfn={b.fn_id:b.index for b in doc.bones}
dst={k:byfn[i] for k,i in roles.items()}
abc={**preset['directMap'],**preset['foldToAncestorMap']}
lookup=np.full(len(bones),-1,dtype=int)
bindlog=[]
for i,b in enumerate(bones):
    if b['hits']==0:continue
    j=i
    while j>=0 and bones[j]['name'] not in abc:
        j=bones[j]['parent']
    assert j>=0,(i,b)
    k=abc[bones[j]['name']]
    method='parent' if j!=i else ('direct' if b['name'] in preset['directMap'] else 'fold')
    if method=='parent':assert i in (33,34,42,46,50,54,69,70,78,82,86,90,91,96)
    lookup[i]=dst[k]
    bindlog.append(dict(index=i,source=b['name'],method=method,resolved_by=bones[j]['name'],role=k,target=doc.bones[dst[k]].name,index_in_mod=dst[k],vertices=b['hits']))
assert len(bindlog)==244 and (lookup[ids[w>0]]>=0).all()
report(zone+'_binding.json',bindlog)
tb=model.bind_positions(doc.bones)
sp=np.array([b['p'] for b in bones])
target=np.zeros((len(v),nb))
np.add.at(target,(np.arange(len(v))[:,None],np.maximum(lookup[ids],0)),w)
assert np.allclose(target.sum(1),1)
# Preserve the head and torso proportions. Adapt the hip, knee, ankle and ground plane with continuous interpolation.
scale=tb[dst['l_upperarm'],1]/sp[22,1]
anchors=[0.,sp[94,1],sp[93,1],sp[92,1],sp[22,1],sp[14,1],sp[15,1],21.]
landmarks=['l_foot','l_calf','l_thigh','l_upperarm','neck','head']
points=tb[[dst[k] for k in landmarks]]
height=[0.,*points[:,1],points[-1,1]+(21.-sp[15,1])*scale]
d=points[:,2]-sp[[94,93,92,22,14,15],2]*scale
depth=[d[0],*d,d[-1]]
wide=points[:,0]-sp[[94,93,92,22,14,15],0]*scale
assert np.all(np.diff(height)>0)
def body(q):
    z=q*scale
    z[:,1]=np.interp(q[:,1],anchors,height)
    z[:,2]+=np.interp(q[:,1],anchors,depth)
    dx=np.interp(q[:,1],anchors,[wide[0],*wide[:3],0,0,0,0])
    z[:,0]+=dx*np.clip(q[:,0]/.54,-1,1)
    # Ease the collar and shoulder into the wider shoulder joint without stretching the face.
    arm_blend=np.interp(q[:,1],[12.5,14.4,14.9,15.5],[0,1,1,0])
    z[:,0]+=wide[3]*np.clip(q[:,0]/sp[22,0],-1,1)*arm_blend
    return z
pos=body(v); normals=n.copy()
# Map the A-pose arm segments from their own joints, retaining the radial dimension.
def segment(q,N,a,b,A,B,hand=False):
    r=b-a; u=r/np.linalg.norm(r)
    t=B-A; U=t/np.linalg.norm(t)
    axis=np.cross(u,U); angle=np.arctan2(np.linalg.norm(axis),u@U)
    R=Rotation.from_rotvec(angle*axis/np.linalg.norm(axis)).as_matrix()
    stretch=scale if hand else np.linalg.norm(t)/np.linalg.norm(r)
    M=R@(scale*np.eye(3)+(stretch-scale)*np.outer(u,u))
    return (q-(b if hand else a))@M.T+(B if hand else A),normalize(N@np.linalg.inv(M))
arm_report=[]
for side,h in [('l',22),('r',58)]:
    a,b,c=sp[[h,h+5,h+10]]
    upper,lower,palm=[dst[side+'_'+key] for key in ('upperarm','forearm','hand')]
    A,B,C=tb[[upper,lower,palm]]
    assert np.sign(a[0])==np.sign(A[0])
    for idx,u,l,U,L,hand in [(upper,a,b,A,B,False),(lower,b,c,B,C,False),(palm,b,c,B,C,True)]:
        mass=target[:,idx,None]
        q,N=segment(v,n,u,l,U,L,hand)
        pos+=mass*(q-body(v))
        normals+=mass*(N-n)
    arm_report.append(dict(side=side,src=[a.tolist(),b.tolist(),c.tolist()],dst=[A.tolist(),B.tolist(),C.tolist()]))
normals=normalize(normals)
assert np.all(np.isfinite(pos)) and np.linalg.norm(normals,axis=1).min()>.99
# The cloak has no target physics. Progressively transfer its lower panels to the pelvis.
# Only vertices carrying the actual cape chains are affected. Keep thigh pouches on their authored thigh.
capemass=(w*((ids>=119)&(ids<=150))).sum(1)
x=capemass*np.clip((13.6-v[:,1])/3.0,0,1)
assert (target[:,dst['spine_1']]+1e-8>=x).all()
target[:,dst['spine_1']]-=x;target[:,dst['waist']]+=x
assert target.min()>-1e-8
top=np.argsort(-target,axis=1,kind='stable')[:,:4]
ws=np.take_along_axis(target,top,axis=1)
removed=1-ws.sum(1);assert removed.max()<.05
ws/=ws.sum(1,keepdims=True)
# Last weight is implicit. Quantise the two half-precision slots down and the first SNORM slot to avoid negative residuals.
for k in [1,2]:
    f=ws[:,k].astype(np.float16)
    ws[:,k]=np.where(f.astype(float)>ws[:,k],np.nextafter(f,np.float16(0)),f)
rest=1-ws[:,1:3].sum(1)
four=ws[:,3]>0
ws[:,0]=np.floor((rest-ws[:,3])*32767+1e-9)/32767
# Slot 4 is reconstructed by the engine. For shorter rows the editor pads the
# unused joint with joint 0 of this row. Leave the residue implicit, otherwise
# the editor merges duplicate joints before it rounds the signed short again.
ws[four,3]=rest[four]-ws[four,0]
ws[~four,3]=0
assert ws.min()>=-1e-12 and np.max(np.abs(ws.sum(1)-1.))<.00004
picked=[]; assigned=np.zeros(len(v),bool)
for i,r in enumerate(slots):
    if 'excluded' in r:continue
    srcmat=src['materials'][i]
    f=faces[srcmat['start']:srcmat['end']]
    ix=np.unique(f);assert not assigned[ix].any()
    uv[ix]=(uv[ix]*r['w']+[r['x'],r['y']])/4096
    assigned[ix]=True
    picked.append((i,f))
assert uv[assigned].min()>0 and uv[assigned].max()<1
# Keep the original material table. Its skin hash has different numeric slots in the two outfits.
doc.groups={};doc.parts=[]
for b in doc.bones:b.radius=None
for group in [set([1,13,14,15,16,17,18,19,20]),set(range(24))-{1,13,14,15,16,17,18,19,20}]:
    fg=np.concatenate([f for i,f in picked if i in group])
    ix,inv=np.unique(fg.ravel(),return_inverse=True)
    k=len(ix); assert 0<2*k<=65535
    f=inv.reshape(-1,3)
    tri=np.vstack([f,f[:,::-1]+k])
    both=lambda a:np.concatenate([a[ix],a[ix]])
    tang,sign=model.compute_tangents(pos[ix],normals[ix],uv[ix],f)
    part=model.Part(name='Warfarin_'+str(len(doc.parts)),pos=both(pos),faces=tri,
       nrm=np.vstack([normals[ix],-normals[ix]]),tan=np.vstack([tang,tang]),tsign=np.r_[sign,-sign],
       uvs=[both(uv)],ids=both(top),w=both(ws),fmt=0x14d40020,group=0,material=skin,
       lod=255,lod_mask=0xfdf7,unk3=3,wd_infl=4)
    doc.parts.append(part)
packed=model.to_mod(doc)
blob=packed.serialize()
chk=mod211.Mod211.parse(blob)
errors=validate.validate(chk)
assert not errors,errors
assert chk.boneCount==nb and np.array_equal(ref.lmat,chk.lmat) and np.array_equal(ref.amat,chk.amat)
assert ref.remap==chk.remap
assert len(chk.meshes)==2 and all(x.material==skin for x in chk.meshes)
for i,part in enumerate(doc.parts):
    coded=mod211.decode_vertices(chk,i)
    decoded=coded['w']
    assert decoded.min()>=0 and decoded.max()<=1 and np.max(abs(decoded.sum(1)-1))<1e-12
    assert np.all(coded['ids']<nb)
    assert np.all(np.isfinite(coded['pos']))
stats=dict(used=len(bindlog),parent=sum(x['method']=='parent' for x in bindlog),arms=arm_report,
           input_vertices=len(v),kept=int(assigned.sum()),scale=scale,vertices=[x.vertexCount for x in chk.meshes],
           triangles=int(chk.faces.size//3),sha256=sha(blob),weight_loss_max=float(removed.max()),
           cape_blended=int((x>0).sum()),bounds=[pos[assigned].min(0).tolist(),pos[assigned].max(0).tolist()])
OUT.write_bytes(blob)
report(zone+'_geometry.json',dict(stats,zone=zone,bones=nb,material=skin))
print(zone,nb,skin,stats['vertices'],stats['bounds'],stats['sha256'])
