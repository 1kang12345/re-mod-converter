"""Small, bounded shoulder corrections in the exported bind pose only."""
import numpy as np
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation

def relax(v, pos, tri, target, pivots, sp, scale):
    # Use the actual PMX triangles, linking duplicate seam vertices. Units are cm.
    d=np.minimum(np.linalg.norm(v-sp[22],axis=1),np.linalg.norm(v-sp[58],axis=1))
    inside=(d<1.78)&(v[:,1]>12.95)
    tri=tri[inside[tri].any(1)]
    sub,f=np.unique(tri.ravel(),return_inverse=True)
    f=f.reshape(-1,3)
    _,group=np.unique(v[sub].round(5),axis=0,return_inverse=True)
    group=group.ravel()
    coords=pos[sub]
    a,b,c=(v[sub][f]*scale).transpose(1,0,2)
    direction=np.cross(b-a,c-a)
    area=np.linalg.norm(direction,axis=1)
    ok=area>.008
    f=f[ok];axis=direction[ok]/area[ok,None];area=area[ok]
    active=np.clip((1.78-d[sub])/.45,0,1)*np.clip((v[sub,1]-12.95)/.4,0,1)
    w=target[sub]
    samples=[]
    for angle in (0,30,56.42,67,80):
        mat=np.broadcast_to(np.eye(3),(len(sub),3,3)).copy()
        delta=np.zeros_like(coords);rot=np.zeros(len(f))
        for ids,side in [([14,15,16],-1.),([23,24,25],1.)]:
            origin=pivots[ids[0]]
            arm=w[:,ids].sum(1)
            a=Rotation.from_euler('z',-side*angle,degrees=True).as_matrix()-np.eye(3)
            mat+=arm[:,None,None]*a
            delta-=arm[:,None]*(a@origin)
            rot+=(56.42-angle)*side*arm[f].mean(1)
        ref=Rotation.from_euler('z',rot,degrees=True).apply(axis)
        samples.append((mat,delta,ref,4. if angle==80 else 1.))
    # Signed projected areas discourage folds even in poses other than rest.
    # The displacement and bound keep this from turning into a silhouette edit.
    def loss(flat):
        off=flat.reshape(-1,3)
        q=coords+active[:,None]*off[group]
        grad=np.zeros_like(q)
        total=0.
        for M,delta,ref,importance in samples:
            posed=np.einsum('nij,nj->ni',M,q)+delta
            a,b,c=posed[f].transpose(1,0,2)
            ab=b-a;ac=c-a
            projected=np.einsum('ij,ij->i',np.cross(ab,ac),ref)
            r=projected-np.clip(projected,.56*area,1.75*area)
            weight=importance/(.09+area)
            total+=np.dot(r,r*weight)
            take=np.flatnonzero(r!=0)
            local=np.zeros_like(q)
            h=2*(r[take]*weight[take])[:,None]*ref[take]
            db=np.cross(ac[take],h);dc=np.cross(h,ab[take])
            fi=f[take]
            np.add.at(local,fi[:,0],-db-dc)
            np.add.at(local,fi[:,1],db)
            np.add.at(local,fi[:,2],dc)
            grad+=np.einsum('nji,nj->ni',M,local)
        g=np.zeros_like(off)
        np.add.at(g,group,grad*active[:,None])
        return total+.32*np.dot(flat,flat),g.ravel()+.64*flat
    x=np.zeros((int(group.max())+1)*3)
    r=minimize(loss,x,jac=True,method='L-BFGS-B',bounds=[(-.28,.28)]*len(x),
               options=dict(maxiter=95,ftol=1e-7,maxcor=6))
    assert np.isfinite(r.fun) and r.fun<loss(x)[0]
    vec=r.x.reshape(-1,3)[group]*active[:,None]
    pos[sub]+=vec
    return dict(max_shift_mm=round(float(10*np.linalg.norm(vec,axis=1).max()),3),
                iterations=r.nit,initial=round(float(loss(x)[0]),3),end=round(float(r.fun),3))
