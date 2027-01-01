import sys, json, numpy as np
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules import gen_functions as gf
from RE_Mesh_Editor.modules.mesh import file_re_mesh as fmesh

def _rs(fo):
    b=bytearray()
    while True:
        c=fo.read(1)
        if not c or c==b'\x00': break
        b.extend(c)
    return b.decode('utf-8','replace')
gf.read_string=_rs; fmesh.read_string=_rs
from RE_Mesh_Editor.modules.mesh.file_re_mesh import readREMesh
from RE_Mesh_Editor.modules.mesh.re_mesh_parse import ParsedREMesh
p=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon\ref\shu\Shu-Arknights\natives\STM\_Chainsaw\Character\ch\cha0\cha000\00\cha000_00.mesh.221108797')
rm=readREMesh(str(p)); pm=ParsedREMesh(); pm.ParseREMesh(rm)
for s in pm.mainMeshLODList[0].visconGroupList[0].subMeshList[:1]:
    V=np.array(s.vertexPosList); N=np.array(s.normalList); F=np.array(s.faceList).reshape(-1,3)
    d=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]])
    dots=(d*N[F].mean(1)).sum(1)
    print('Shu sub',s.materialIndex,'dot>0 ratio',float((dots>0).mean()),'median',float(np.median(dots)))
src=np.load(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE6_Leon\build\source.npz')
V=src['v']*[1,1,-1]; N=src['n']*[1,1,-1]; F=src['faces']
d=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]])
dots=(d*N[F].mean(1)).sum(1)
print('Source (pmx coords) dot>0 ratio',float((dots>0).mean()),'median',float(np.median(dots)))
V=src['v']; N=src['n']; F=src['faces']
d=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]])
dots=(d*N[F].mean(1)).sum(1)
print('Source (re6 npz) dot>0 ratio',float((dots>0).mean()),'median',float(np.median(dots)))
