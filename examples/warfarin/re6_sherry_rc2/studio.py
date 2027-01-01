"""Blender 4.3 studio comparison. Read-only with respect to the input PMX, RC archives and the game.
Usage: blender -b --python-exit-code 1 -P studio.py -- rc1 head match pose
"""
from pathlib import Path
import bpy,sys,os,math,json,hashlib
import numpy as np
from mathutils import Vector,Matrix
from bl_ext.user_default.re6_model_editor.core import tex,model,mod211,validate
from bl_ext.user_default.re6_model_editor.blender import importer
from bl_ext.user_default.mmd_tools.core import pmx
HERE=Path(__file__).resolve().parent
os.chdir(HERE)
RC1=HERE.parent
src=Path(r'D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx')
case,*shots=sys.argv[sys.argv.index('--')+1:]
assert case in ('pmx','rc1','rc2','trial')
samples=int(os.getenv('WF_SAMPLES','24'))
ratio=int(os.getenv('WF_PERCENT','100'))
out=HERE/'compare'
digest=lambda b:hashlib.sha256(b).hexdigest()
bpy.ops.wm.read_homefile(use_empty=True)
scene=bpy.context.scene
for obj in list(scene.objects):bpy.data.objects.remove(obj,do_unlink=True)
scene.render.engine='CYCLES'
c=scene.cycles
c.samples=samples;c.use_denoising=True;c.max_bounces=4;c.diffuse_bounces=2;c.glossy_bounces=2
c.transparent_max_bounces=8;c.use_adaptive_sampling=True;c.adaptive_threshold=.016;c.seed=113
scene.render.threads_mode='FIXED';scene.render.threads=8
prefs=bpy.context.preferences.addons['cycles'].preferences
try:
    prefs.compute_device_type='OPTIX';prefs.get_devices()
    for d in prefs.devices: d.use=(d.type=='OPTIX')
    if any(d.use for d in prefs.devices):c.device='GPU'
except Exception as e: print('CPU fallback',str(e))
scene.view_settings.view_transform='AgX'
scene.view_settings.look='AgX - Medium High Contrast'
scene.view_settings.exposure=-.22
scene.render.resolution_percentage=ratio
scene.render.image_settings.file_format='PNG'
scene.render.image_settings.color_mode='RGB'
scene.render.image_settings.color_depth='8'
scene.world=bpy.data.worlds.new('Neutral studio')
scene.world.color=(.34,.36,.4)
scene.render.film_transparent=False
scene.render.use_file_extension=True
def surface(name,path=None,base=None,alpha=False):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    nt=m.node_tree; shader=nt.nodes.get('Principled BSDF')
    shader.inputs['Roughness'].default_value=.68
    shader.inputs['Specular IOR Level'].default_value=.075
    if path:
        im=bpy.data.images.load(str(path),check_existing=True)
        im.colorspace_settings.name='sRGB'
        if not im.packed_file:im.pack()
        image=nt.nodes.new('ShaderNodeTexImage');image.image=im;image.location=(-580,300)
        nt.links.new(image.outputs['Color'],shader.inputs['Base Color'])
        if alpha: nt.links.new(image.outputs['Alpha'],shader.inputs['Alpha'])
    else:shader.inputs['Base Color'].default_value=(*base,1)
    return m
def light(name,point,target,watts,size,color):
    lamp=bpy.data.lights.new(name,'AREA')
    lamp.energy=watts;lamp.shape='DISK';lamp.size=size;lamp.color=color
    obj=bpy.data.objects.new(name,lamp);scene.collection.objects.link(obj)
    obj.location=point;obj.rotation_euler=(Vector(target)-Vector(point)).to_track_quat('-Z','Y').to_euler()
light('Large softbox',(-2.1,-2.85,3.5),(0,0,1.23),265,2.3,(1.,.9,.85))
light('Soft fill',(2.,-2.2,1.82),(0,0,1.33),110,2.4,(.81,.88,1.))
light('Upper rim',(1.5,1.25,2.95),(0,0,1.24),320,1.55,(.76,.84,1.))
light('Side strip',(-1.5,.7,1.55),(0,0,1.12),90,1.25,(1.,.62,.54))
# Continuous curved ground and backdrop, outside the model collection.
pairs=[(-8,-.003),(.95,-.003)]+[(.95+1.4*math.sin(t),1.397-1.4*math.cos(t)) for t in np.linspace(0,np.pi/2,40)[1:]]+[(2.35,9)]
me=bpy.data.meshes.new('Sweep')
me.from_pydata([(x,y,z) for y,z in pairs for x in (-12,12)],[],[(i,i+1,i+3,i+2) for i in range(0,2*len(pairs)-2,2)])
me.polygons.foreach_set('use_smooth',np.ones(len(me.polygons),bool))
me.materials.append(surface('Slate',base=(.078,.101,.145)))
scene.collection.objects.link(bpy.data.objects.new('Backdrop',me))
collection=bpy.data.collections.new('Review - '+case.upper());scene.collection.children.link(collection)
arm=None
data={'source':case,'samples':samples,'device':c.device,'shots':{},'shader':'Principled BSDF / shared softboxes / sRGB textures / AgX'}
if case=='pmx':
    assert digest(src.read_bytes())=='8fa9dc2703a709adcc834b14b3a910b79cc502685671a64a64318de4c403bdc6'
    source=pmx.load(str(src))
    # Keep all authored triangles. Only a similarity transform registers the head pivot.
    v=np.array([q.co for q in source.vertices])*[1,1,-1]
    n=np.array([q.normal for q in source.vertices])*[1,1,-1]
    uv=np.array([q.uv for q in source.vertices]);faces=np.array(source.faces)
    scale=140.2/source.bones[22].location[1]
    v=(v-np.array(source.bones[15].location)*[1,1,-1])*scale+[0,152,-.5]
    a,b,d=v[faces].transpose(1,0,2)
    if np.median((np.cross(b-a,d-a)*n[faces].mean(1)).sum(1))<0: faces=faces[:,::-1]
    start=0
    for i,sm in enumerate(source.materials):
        end=start+sm.vertex_count//3
        ix,sub=np.unique(faces[start:end].reshape(-1),return_inverse=True)
        part=model.Part(sm.name,v[ix],sub.reshape(-1,3),nrm=n[ix],uvs=[uv[ix]])
        path=source.textures[sm.texture].path if sm.texture>=0 else None
        surface_color=[max(0.,a)**2.2 for a in sm.diffuse[:3]]
        mat=surface(sm.name,path,surface_color,alpha=(i in (2,23)))
        importer.create_mesh_object(part,sm.name,[],None,mat,collection,None)
        start=end
    assert start==62026
    data.update(triangles=start,materials=len(source.materials),scale=scale)
else:
    parent=RC1 if case=='rc1' else HERE
    folder=parent/'readback/uPl05SherryEurope/data/chara/pl/pl0500/model'
    modf,tf=(folder/'pl0500.mod',folder/'pl0520_22_hand_BM.tex') if case!='trial' else (HERE/'build/Warfarin.mod',HERE/'build/Warfarin_BM.tex')
    blob=modf.read_bytes(); texture=tf.read_bytes()
    if case=='rc1':
        assert digest(blob)=='12aeb95ec219e89856e1a077b9c09b87ce7fb93fb3896ae4d518eac99b065aa8'
        assert digest(texture)=='fc4cccd77e82ed7877b6e744e5e49e207218a9ba00415b0b6af05ed62806967b'
    mod=mod211.Mod211.parse(blob);assert not validate.validate(mod)
    doc=model.from_mod(mod)
    arm,bnames=importer.create_armature(doc,'Sherry | 51',collection,'OCTAHEDRAL',4.)
    arm.show_in_front=False;arm.hide_set(True)
    dds=HERE/'build'/(case+'_preview.dds')
    dds.write_bytes(tex.to_dds(texture))
    mat=surface('MAT3 | diffuse preview',dds)
    cnt=0
    for j,p in enumerate(doc.parts):
        # The game draws paired opposite faces. Cycles is two-sided by default.
        # Require exact reverse pairs before omitting the coincident back surface in this view only.
        k=len(p.pos)//2; h=len(p.faces)//2
        assert np.array_equal(p.faces[:h,::-1]+k,p.faces[h:])
        assert all(np.array_equal(a[:k],a[k:]) for a in (p.pos,p.uvs[0],p.ids,p.w))
        assert np.max(np.linalg.norm(p.nrm[:k]+p.nrm[k:],axis=1))<.02
        part=model.Part(p.name,p.pos[:k],p.faces[:h],nrm=p.nrm[:k],uvs=[p.uvs[0][:k]],ids=p.ids[:k],w=p.w[:k])
        obj=importer.create_mesh_object(part,p.name,bnames,arm,mat,collection,None)
        assert obj.data.has_custom_normals
        cnt+=h
    data.update(triangles=cnt,game_triangles=int(mod.faces.size//3),mod_sha256=digest(blob),tex_sha256=digest(texture))
bpy.ops.object.camera_add()
cam=scene.camera=bpy.context.object
cam.data.type='ORTHO';cam.data.clip_start=.01
def turn(i,degrees,axis):
    pb=arm.pose.bones['RE6Bone_%03d'%i]
    pt=pb.matrix.translation
    pb.matrix=Matrix.Translation(pt)@Matrix.Rotation(math.radians(degrees),4,axis)@Matrix.Translation(-pt)@pb.matrix
    bpy.context.view_layer.update()
def pose(which):
    if not arm:return
    for b in arm.pose.bones:b.matrix_basis=Matrix.Identity(4)
    bpy.context.view_layer.update()
    if which=='match':
        turn(6,-56.42,'Y');turn(11,56.42,'Y');turn(7,4.6,'Y');turn(12,-4.6,'Y')
    if which in ['pose','portrait','full','back']:
        turn(6,-67,'Y');turn(11,67,'Y');turn(7,-28,'X');turn(12,-45,'X')
        turn(4,12,'Z');turn(16,-12,'X');turn(17,24,'X')
shotspec={
 'head':(1024,1024,(0,-.042,1.64),(1.4,-5,.3),.608),
 'match':(960,1250,(0,0,.957),(0,-5,.13),2.095),
 'pose':(860,1110,(0,0,.95),(-1.75,-5,.2),2.11),
 'back':(1120,1400,(0,0,.945),(.88,5,.33),2.15),
 'full':(1360,1768,(0,0,.944),(-1.4,-5,.3),2.15),
 'portrait':(1400,1580,(0,-.03,1.47),(.55,-5,.11),1.03),
 'eye':(1080,760,(0,-.1,1.571),(.84,-5,.04),.319)}
for shot in shots:
    pose(shot)
    width,height,center,offset,size=shotspec[shot]
    cam.location=Vector(center)+Vector(offset)
    cam.rotation_euler=(-Vector(offset)).to_track_quat('-Z','Y').to_euler()
    cam.data.ortho_scale=size;scene.render.resolution_x=width;scene.render.resolution_y=height
    scene.render.filepath=str(out/(case+'_'+shot+'.png'))
    data['shots'][shot]=shotspec[shot]
    bpy.ops.render.render(write_still=True)
    print('SHOT OK',case,shot,flush=True)
    if shot=='portrait' and ratio==100 and case in ['rc1','rc2']:
        scene.render.filepath='//'+case+'_portrait.png'
        scene.render.use_file_extension=True
        scene['review']='Studio material only. The export in the game archive contains paired backfaces, this studio scene does not.'
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type=='VIEW_3D':
                    area.spaces.active.region_3d.view_perspective='CAMERA'
                    area.spaces.active.overlay.show_overlays=False
                    area.spaces.active.shading.color_type='TEXTURE'
        bpy.ops.wm.save_as_mainfile(filepath=str(HERE/'dist'/('Warfarin_'+case.upper()+'_studio.blend')),compress=True)
(HERE/'reports'/(case+'_'+shots[0]+'_studio.json')).write_text(json.dumps(data,indent=2),'utf8')
