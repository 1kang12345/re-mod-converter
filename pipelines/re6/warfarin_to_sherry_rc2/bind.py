"""Bake Warfarin PMX onto the Sherry reference bind pose. Use the installed editor as the only MOD writer."""
from common import *
from scipy.spatial.transform import Rotation
s=np.load('build/source.npz')
v,n,uv,faces,ids,w=[s[k].copy() for k in ('v','n','uv','faces','ids','weights')]
src=read('reports/source.json'); bones=src['bones']
slots=read('reports/materials.json')
preset=read('reports/preset.json')
ref=reference()
doc=model.from_mod(ref)
mat=doc.parts[80]
assert (mat.material,mat.group,mat.lod,mat.lod_mask,mat.fmt)==(3,0,255,0xfdf7,0x14d40020)
assert doc.materials[3]==0x68b3d093
assert len(doc.bones)==51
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
report('binding.json',bindlog)
tb=model.bind_positions(doc.bones)
sp=np.array([b['p'] for b in bones])
target=np.zeros((len(v),51))
np.add.at(target,(np.arange(len(v))[:,None],np.maximum(lookup[ids],0)),w)
assert np.allclose(target.sum(1),1)
# Preserve the head and torso proportions. Adapt the hip, knee, ankle and ground plane with continuous interpolation.
scale=tb[dst['l_upperarm'],1]/sp[22,1]
anchors=[0.,sp[94,1],sp[93,1],sp[92,1],sp[22,1],sp[14,1],sp[15,1],21.]
height=[0.,12.,52.,95.,140.2,145.,152.,152.+(21.-sp[15,1])*scale]
depth=[-2.-sp[94,2]*scale,-2.-sp[94,2]*scale,-2.-sp[93,2]*scale,-2.-sp[92,2]*scale,
       -1.7-sp[22,2]*scale,-3.-sp[14,2]*scale,-.5-sp[15,2]*scale,-.5-sp[15,2]*scale]
def body(q):
    z=q*scale
    z[:,1]=np.interp(q[:,1],anchors,height)
    z[:,2]+=np.interp(q[:,1],anchors,depth)
    dx=np.interp(q[:,1],anchors,[8.2-sp[a,0]*scale for a in [94,94,93,92]]+[0.]*4)
    z[:,0]+=dx*np.clip(q[:,0]/.54,-1,1)
    return z
base=body(v)
pos=base.copy(); normals=n.copy()
# A rigid head should not receive the centimetre-scale neck shear from the height map.
# Its own anchor and the positions of the eyes, mouth, ears and hair stay in one frame.
head=target[:,dst['head'],None]
head_space=(v-sp[15])*scale+tb[dst['head']]
pos+=head*(head_space-base)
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
cloak_vertices=np.zeros(len(v),bool)
cloak_mat=src['materials'][11]
cloak_vertices[np.unique(faces[cloak_mat['start']:cloak_mat['end']])]=True
for side,h in [('l',22),('r',58)]:
    a,b,c=sp[[h,h+5,h+10]]
    upper,lower,palm=[dst[side+'_'+key] for key in ('upperarm','forearm','hand')]
    A,B,C=tb[[upper,lower,palm]]
    assert np.sign(a[0])==np.sign(A[0])
    for idx,u,l,U,L,hand in [(upper,a,b,A,B,False),(lower,b,c,B,C,False),(palm,b,c,B,C,True)]:
        mass=target[:,idx,None]
        q,N=segment(v,n,u,l,U,L,hand)
        pos+=mass*(q-base)
        normals+=mass*(N-n)
    # Invert the *blended* rotation at the shoulder instead of linearly blending
    # two already-inverted positions. This preserves shoulder volume in the lowered pose.
    blend=target[:,upper]
    near=np.linalg.norm(v-a,axis=1)
    mask=cloak_vertices&(near<1.85)&(v[:,0]*a[0]>0)&(target[:,lower]+target[:,palm]<1e-8)
    ix=np.where(mask)[0]
    u=(b-a)/np.linalg.norm(b-a)
    U=(B-A)/np.linalg.norm(B-A)
    axis=np.cross(U,u)
    back=Rotation.from_rotvec(np.arctan2(np.linalg.norm(axis),U@u)*axis/np.linalg.norm(axis)).as_matrix()
    # Conserve the authored shoulder radius. Distribute the arm length correction
    # along the segment, transitioning back to the old elbow fit before the joint.
    t=(v[ix]-a)@u/np.linalg.norm(b-a)
    smooth=lambda u:np.clip(u,0,1)**2*(3-2*np.clip(u,0,1))
    amount=(1-smooth((near[ix]-.75)/1.10))*smooth((np.abs(v[ix,0])-.42)/.47)
    delta=np.linalg.norm(B-A)-scale*np.linalg.norm(b-a)
    relaxed=A+(v[ix]-a)*scale+np.maximum(t-.22,0)[:,None]*delta*u
    mass=blend[ix,None]
    mix=np.eye(3)[None,:,:]+mass[:,:,None]*(back-np.eye(3))
    rest=relaxed-A
    fit=A+np.linalg.solve(mix,rest[...,None])[...,0]
    pos[ix]+=amount[:,None]*(fit-pos[ix])
    arm_report.append(dict(side=side,src=[a.tolist(),b.tolist(),c.tolist()],dst=[A.tolist(),B.tolist(),C.tolist()]))
normals=normalize(normals)
from shoulder import relax
adjust=relax(v,pos,faces[cloak_mat['start']:cloak_mat['end']],target,tb,sp,scale)
# Reorient the authored vertex normals with the surfaces, retaining their
# original smoothing split. Limit this to warped clothing, not the stylised face.
def geometric(points,tri):
    a,b,c=points[tri].transpose(1,0,2)
    z=np.cross(b-a,c-a)
    sums=np.zeros_like(points)
    for column in tri.T:np.add.at(sums,column,z)
    return normalize(sums)
clothes=np.concatenate([faces[m['start']:m['end']] for i,m in enumerate(src['materials']) if i in (6,10,11,23)])
g0=geometric(v,clothes)
# Estimate the surface normal correction halfway through the arm arc.
# Doing this at the T pose alone overcompensates at lowered shoulders.
test_pos=pos.copy();test_norm=normals.copy()
undo=[]
for side,angle in [('l',-40.),('r',40.)]:
    chain=[dst[side+'_'+m] for m in ('upperarm','forearm','hand')]
    m=target[:,chain].sum(1)
    idx=np.where(m>0)[0]
    rot=Rotation.from_euler('z',angle,degrees=True).as_matrix()
    trans=np.eye(3)[None]+m[idx,None,None]*(rot-np.eye(3))
    origin=tb[chain[0]]
    test_pos[idx]=origin+np.einsum('nij,nj->ni',trans,pos[idx]-origin)
    test_norm[idx]=normalize(np.einsum('nij,nj->ni',trans,normals[idx]))
    undo.append((idx,trans))
g1=geometric(test_pos,clothes)
axis=np.cross(g0,g1);cosine=np.sum(g0*g1,axis=1)
ok=(np.linalg.norm(axis,axis=1)>1e-7)&(cosine>-.95)
rot=Rotation.from_rotvec(normalize(axis[ok])*np.arccos(np.clip(cosine[ok],-1,1))[:,None])
test_norm[ok]=normalize(rot.apply(n[ok]))
for idx,trans in undo:
    test_norm[idx]=normalize(np.linalg.solve(trans,test_norm[idx,...,None])[...,0])
normals[ok]=test_norm[ok]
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
# Use the actual material 3 draw properties, without the reference geometry, old LODs, visibility proxies or bound boxes.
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
       uvs=[both(uv)],ids=both(top),w=both(ws),fmt=mat.fmt,group=mat.group,material=mat.material,
       lod=mat.lod,lod_mask=mat.lod_mask,unk3=mat.unk3,wd_infl=mat.wd_infl)
    doc.parts.append(part)
packed=model.to_mod(doc)
blob=packed.serialize()
chk=mod211.Mod211.parse(blob)
errors=validate.validate(chk)
assert not errors,errors
assert chk.boneCount==51 and np.array_equal(ref.lmat,chk.lmat) and np.array_equal(ref.amat,chk.amat)
assert ref.remap==chk.remap
assert len(chk.meshes)==2 and all(x.material==3 for x in chk.meshes)
for i,part in enumerate(doc.parts):
    coded=mod211.decode_vertices(chk,i)
    decoded=coded['w']
    assert decoded.min()>=0 and decoded.max()<=1 and np.max(abs(decoded.sum(1)-1))<1e-12
    assert np.all(coded['ids'][decoded[:,3]>0,3]<51)
    assert np.all(np.isfinite(coded['pos']))
stats=dict(used=len(bindlog),parent=sum(x['method']=='parent' for x in bindlog),arms=arm_report,
           input_vertices=len(v),kept=int(assigned.sum()),scale=scale,vertices=[x.vertexCount for x in chk.meshes],
           triangles=int(chk.faces.size//3),sha256=sha(blob),weight_loss_max=float(removed.max()),
           cape_blended=int((x>0).sum()),bounds=[pos[assigned].min(0).tolist(),pos[assigned].max(0).tolist()])
OUT.write_bytes(blob)
report('geometry.json',stats)
report('shoulder.json',adjust)
print(stats)
