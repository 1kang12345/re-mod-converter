import sys, os, json, traceback
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules import gen_functions as gf
from RE_Mesh_Editor.modules.mesh import file_re_mesh as fmesh
from RE_Mesh_Editor.modules.mdf import file_re_mdf as fmdf

def _read_string(fo):
    buf=bytearray()
    while True:
        c=fo.read(1)
        if not c or c==b'\x00': break
        buf.extend(c)
    return buf.decode('utf-8','replace')
gf.read_string=_read_string; fmesh.read_string=_read_string; fmdf.read_string=_read_string
import bpy, numpy as np
from RE_Mesh_Editor.modules.mesh.blender_re_mesh import importREMeshFile
print('start')
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
mesh=ROOT/'ref/shu/Shu-Arknights/natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797'
mdf=ROOT/'ref/shu/Shu-Arknights/natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32'
opts={"clearScene":True,"createCollections":True,"loadMaterials":False,"loadMDFData":False,"loadShellFur":False,"loadUnusedTextures":False,"loadUnusedProps":False,"useBackfaceCulling":False,"reloadCachedTextures":False,"mdfPath":str(mdf),"importAllLODs":False,"importBlendShapes":False,"rotate90":True,"mergeArmature":"","importArmatureOnly":False,"mergeGroups":False,"importShadowMeshes":False,"importOcclusionMeshes":False,"importBoundingBoxes":False}
try:
    importREMeshFile(str(mesh),opts)
except Exception:
    traceback.print_exc()
print('objects:')
for o in bpy.data.objects:
    print(o.name,o.type,'loc',tuple(round(x,3) for x in o.location),'rot',tuple(round(x,3) for x in o.rotation_euler),'scale',tuple(round(x,3) for x in o.scale),'parent',o.parent.name if o.parent else None,'coll',[c.name for c in o.users_collection])
    if o.type=='MESH':
        vs=np.array([o.matrix_world@v.co for v in o.data.vertices])
        print('  verts',len(o.data.vertices),'polys',len(o.data.polygons),'bounds',vs.min(0),vs.max(0),'mats',[m.name for m in o.data.materials],'mods',[(m.name,m.type) for m in o.modifiers])
    if o.type=='ARMATURE':
        print('  bones',len(o.data.bones),'first',[b.name for b in o.data.bones[:8]],'last',[b.name for b in o.data.bones[-4:]])
        for n in ['root','Hip','Spine_0','Spine_1','Spine_2','Neck_0','Neck_1','Head','L_UpperArm','L_Forearm','L_Hand','L_Thumb1','L_Thigh','L_Shin','L_Foot','L_Toe']:
            b=o.data.bones.get(n)
            if b: print('   bone',n,'head_world',tuple(round(x,4) for x in (o.matrix_world@b.head_local)),'tail_world',tuple(round(x,4) for x in (o.matrix_world@b.tail_local)))
print('collections',[(c.name,len(c.objects)) for c in bpy.data.collections])
