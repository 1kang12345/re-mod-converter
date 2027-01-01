"""Blender roundtrip/inspection. Uses unpacked MOD + compressed TEX, never the source mesh."""
from pathlib import Path
import os,bpy,sys,json,hashlib
import numpy as np
from mathutils import Vector
from bl_ext.user_default.re6_model_editor.blender import importer
from bl_ext.user_default.re6_model_editor.core import tex
base=Path(__file__).resolve().parent
os.chdir(base)
final='--final' in sys.argv
zone='Asia' if 'Asia' in sys.argv else 'Usa'
stem,nb,texname=('pl0010',45,'pl0010_24_hand_BM.tex') if zone=='Asia' else ('pl0000',54,'pl0000_10hand_BM.tex')
sub=Path('data/chara/pl/pl0000/model')
folder=base/'readback'/('uPl00Leon'+zone)/sub
mod=folder/(stem+'.mod') if final else base/'build'/(stem+'.mod')
texture=base/'readback'/('uPlTex'+stem[2:]+'_0')/sub/texname if final else base/'build/Warfarin_BM.tex'
tag=('zip_' if final else 'stage_')+zone
bpy.ops.wm.read_homefile(use_empty=True)
scene=bpy.context.scene
for obj in list(scene.objects):bpy.data.objects.remove(obj,do_unlink=True)
warnings=[]
def log(level,msg):
    print(level,msg)
    if 'INFO' not in level:warnings.append(msg)
info=importer.import_mod(str(mod),loadMaterials=False,importAllLODs=True,report=log)
print(info);assert not warnings and info['bones']==nb and info['meshes']==2
objs=[o for o in bpy.data.collections[info['collection']].all_objects if o.type=='MESH']
assert len(objs)==2 and all(o.data.has_custom_normals for o in objs)
assert sum(len(o.data.polygons) for o in objs)==120524
dds=base/'build'/(tag+'.dds')
dds.write_bytes(tex.to_dds(texture.read_bytes()))
im=bpy.data.images.load(str(dds))
assert tuple(im.size)==(4096,4096)
im.pack()
mat=objs[0].data.materials[0]
mat.use_nodes=True
nodes=mat.node_tree.nodes;nodes.clear()
L=mat.node_tree.links.new
def node(k,x,y):
    nd=nodes.new('ShaderNode'+k);nd.location=(x,y);return nd
img=node('TexImage',-820,100);img.image=im
geo=node('NewGeometry',-820,-230)
dot=node('VectorMath',-580,-230);dot.operation='DOT_PRODUCT';dot.inputs[1].default_value=(-.32,-.65,.69);L(geo.outputs['Normal'],dot.inputs[0])
mul=node('Math',-340,-230);mul.operation='MULTIPLY_ADD';mul.inputs[1].default_value=.32;mul.inputs[2].default_value=.78;L(dot.outputs['Value'],mul.inputs[0])
em=node('Emission',-110,90);L(img.outputs['Color'],em.inputs[0]);L(mul.outputs[0],em.inputs[1])
out=node('OutputMaterial',120,90);L(em.outputs[0],out.inputs[0])
for o in objs:o.data.materials[0]=mat
scene.world=bpy.data.worlds.new('Neutral');scene.world.color=(.15,.19,.24)
scene.view_settings.view_transform='Standard'
scene.render.engine='CYCLES';scene.cycles.samples=3;scene.cycles.max_bounces=0;scene.cycles.use_denoising=False
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'
scene.render.threads_mode='FIXED';scene.render.threads=8
bpy.ops.object.camera_add()
cam=scene.camera=bpy.context.object;cam.data.type='ORTHO'
def render(name,w,h,center,offset,size):
    cam.location=Vector(center)+Vector(offset)
    cam.rotation_euler=(-Vector(offset)).to_track_quat('-Z','Y').to_euler()
    cam.data.ortho_scale=size;scene.render.resolution_x=w;scene.render.resolution_y=h
    scene.render.filepath=str(base/'reports'/(tag+'_'+name+'.png'))
    bpy.ops.render.render(write_still=True)
render('front',1050,1110,(0,0,1.015),(0,-5,0),2.24)
render('back',960,1000,(0,0,1.015),(.44,5,.3),2.24)
render('detail',740,710,(0,-.03,1.67),(1.4,-5,.3),.84)
if final:
    render('angle',1110,1360,(0,0,1.01),(3.0,-5,.50),2.29)
    info['armature']=info['armature'].name
    info.update(mod_sha256=hashlib.sha256(mod.read_bytes()).hexdigest(),custom_normals=True,warnings=warnings)
    (base/'reports'/('blender_'+zone+'.json')).write_text(json.dumps(info,indent=2),'utf8')
    bpy.ops.wm.save_as_mainfile(filepath=str(base/('Warfarin_Leon_'+zone+'.blend')),compress=True)
from mathutils import Matrix
from math import radians
arm=next(x for x in bpy.data.objects if x.type=='ARMATURE')
def turn(i,degrees,axis):
    pb=arm.pose.bones['RE6Bone_%03d'%i]
    pt=pb.matrix.translation
    pb.matrix=Matrix.Translation(pt)@Matrix.Rotation(radians(degrees),4,axis)@Matrix.Translation(-pt)@pb.matrix
    bpy.context.view_layer.update()
for i,angle in [(6,-67),(11,67)]:turn(i,angle,'Y')
turn(7,-28,'X')
turn(12,-45,'X')
turn(4,12,'Z')
turn(16,-12,'X')
turn(17,24,'X')
render('pose',840,1110,(0,0,1.01),(-1.75,-5,.2),2.27)
print('ROUNDTRIP OK')
