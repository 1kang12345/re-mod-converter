"""Render front/back/pose(+fingers)/detail previews from the Blender-readback LILTOON model.
Uses PNGs decoded back from the exported .tex files, proving the final textures visually.
"""
import sys, os, json, math
from pathlib import Path
import bpy
from mathutils import Vector, Matrix

ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
BLEND=ROOT/'work/Warfarin_RE4R_Leon_readback.blend'
OUT=ROOT/'compare'; OUT.mkdir(parents=True,exist_ok=True)

def main():
    bpy.ops.wm.open_mainfile(filepath=str(BLEND))
    scene=bpy.context.scene
    build=json.loads((ROOT/'meta/mesh_build_report.json').read_text('utf-8'))
    name_to_key={}
    for kind in ('body','face','hair'):
        for it in build['materials'][kind]['items']:
            name_to_key[it['name']]=it['textureKey']
    meshes=[o for o in bpy.data.objects if o.type=='MESH']
    arms=[o for o in bpy.data.objects if o.type=='ARMATURE']
    print('meshes',len(meshes),'arms',[(a.name,len(a.data.bones)) for a in arms])
    arm=next(a for a in arms if len(a.data.bones)>=300)
    # Load roundtrip PNGs (decoded from final .tex files)
    pngdir=ROOT/'work/readback_png'
    img_by_key={}
    for k in sorted(set(name_to_key.values())):
        p=pngdir/(k+'.png')
        assert p.is_file(), p
        img_by_key[k]=bpy.data.images.load(str(p),check_existing=True)
    # one simple readable Cycles material per exported material name
    newmats={}
    for name,key in name_to_key.items():
        mat=bpy.data.materials.get('PREVIEW__'+name) or bpy.data.materials.new('PREVIEW__'+name)
        mat.use_nodes=True
        nt=mat.node_tree; nt.nodes.clear(); L=nt.links.new
        tex=nt.nodes.new('ShaderNodeTexImage'); tex.image=img_by_key[key]; tex.interpolation='Linear'; tex.location=(-420,120)
        bsdf=nt.nodes.new('ShaderNodeBsdfPrincipled'); bsdf.location=(0,80)
        bsdf.inputs['Roughness'].default_value=0.72
        if 'Specular IOR Level' in bsdf.inputs: bsdf.inputs['Specular IOR Level'].default_value=0.25
        if 'Metallic' in bsdf.inputs: bsdf.inputs['Metallic'].default_value=0.0
        L(tex.outputs['Color'],bsdf.inputs['Base Color'])
        if 'Emission Color' in bsdf.inputs:
            L(tex.outputs['Color'],bsdf.inputs['Emission Color'])
            bsdf.inputs['Emission Strength'].default_value=0.28
        outnode=nt.nodes.new('ShaderNodeOutputMaterial'); outnode.location=(320,80)
        L(bsdf.outputs['BSDF'],outnode.inputs['Surface'])
        newmats[name]=mat
    missing=[]
    for o in meshes:
        if not o.data.materials: missing.append(o.name); continue
        for i,m in enumerate(list(o.data.materials)):
            nm=m.name if m else ''
            # imported material may have suffix or prefix; match by substring
            match=next((k for k in name_to_key if k in nm),None)
            if match is None:
                # try stripping .001
                base=nm.split('.')[0]
                match=base if base in name_to_key else None
            if match is None: missing.append((o.name,nm)); continue
            o.data.materials[i]=newmats[match]
    assert not missing, missing[:8]
    # world & lights
    world=bpy.data.worlds.get('PreviewWorld') or bpy.data.worlds.new('PreviewWorld')
    scene.world=world; world.use_nodes=True
    bg=world.node_tree.nodes.get('Background'); bg.inputs[0].default_value=(0.16,0.18,0.23,1.0); bg.inputs[1].default_value=0.9
    # remove old lights/cameras
    for o in list(bpy.data.objects):
        if o.type in ('LIGHT','CAMERA'):
            bpy.data.objects.remove(o,do_unlink=True)
    def add_sun(name, d, energy):
        data=bpy.data.lights.new(name,'SUN'); data.energy=energy; data.angle=math.radians(20)
        o=bpy.data.objects.new(name,data); scene.collection.objects.link(o)
        dirv=Vector(d).normalized()
        o.rotation_euler=Vector((0,0,-1)).rotation_difference(dirv).to_euler()
        return o
    add_sun('KeyFront', (0.35,0.7,-0.8), 2.6)
    add_sun('FillFront', (-0.5,0.6,-0.3), 1.0)
    add_sun('KeyBack', (-0.3,-0.7,-0.8), 2.2)
    add_sun('FillBack', (0.5,-0.6,-0.2), 0.9)
    camdata=bpy.data.cameras.new('PreviewCam'); camdata.type='ORTHO'
    cam=bpy.data.objects.new('PreviewCam',camdata); scene.collection.objects.link(cam); scene.camera=cam
    scene.render.engine='CYCLES'
    scene.cycles.samples=32
    scene.cycles.max_bounces=2
    scene.cycles.diffuse_bounces=1
    scene.cycles.glossy_bounces=1
    scene.cycles.transparent_max_bounces=2
    scene.cycles.use_denoising=True
    try: scene.cycles.denoiser='OPENIMAGEDENOISE'
    except Exception: pass
    scene.cycles.denoising_prefilter='ACCURATE' if hasattr(scene.cycles,'denoising_prefilter') else None
    scene.render.image_settings.file_format='PNG'
    scene.render.image_settings.color_mode='RGBA'
    scene.render.film_transparent=False
    scene.view_settings.view_transform='Standard'
    scene.view_settings.look='None'
    scene.render.resolution_percentage=100
    scene.render.threads_mode='FIXED'; scene.render.threads=8
    def render(name,w,h,target,offset,size):
        cam.location=Vector(target)+Vector(offset)
        cam.rotation_euler=(-Vector(offset)).to_track_quat('-Z','Y').to_euler()
        cam.data.ortho_scale=size
        scene.render.resolution_x=w; scene.render.resolution_y=h
        scene.render.filepath=str(OUT/(name+'.png'))
        bpy.ops.render.render(write_still=True)
        print('rendered',name,w,h)
    # rest T-pose
    render('front',900,1200,(0,0,0.90),(0,-6,0.04),2.05)
    render('back',900,1200,(0,0,0.90),(0,6,0.04),2.05)
    render('three_quarter',900,1200,(0,0,0.90),(2.1,-5.6,0.35),2.06)
    render('face_detail',900,900,(0,0.0,1.44),(0,-6,0.03),0.58)
    # pose: curl fingers first, then bend forearms/arms and head
    for pb in arm.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
    bpy.context.view_layer.update()
    def turn_world(name, deg, axis):
        pb=arm.pose.bones.get(name)
        if pb is None: return False
        M=arm.matrix_world @ pb.matrix
        head=M.translation.copy()
        R=Matrix.Translation(head) @ Matrix.Rotation(math.radians(deg),4,axis) @ Matrix.Translation(-head)
        pb.matrix=arm.matrix_world.inverted() @ (R @ M)
        bpy.context.view_layer.update()
        return True
    # record rest positions
    def wpos(name):
        pb=arm.pose.bones[name]; return (arm.matrix_world @ pb.matrix).translation.copy()
    rest_tip=wpos('L_MiddleF3')
    fingers=['L_IndexF1','L_IndexF2','L_IndexF3','L_MiddleF1','L_MiddleF2','L_MiddleF3','L_RingF1','L_RingF2','L_RingF3','L_PinkyF1','L_PinkyF2','L_PinkyF3']
    posed_bones=[]
    for n in fingers:
        for ang in ([38,48,32] if n.endswith(('F1','F2','F3')) else []):
            pass
    for n in fingers:
        ang=40 if n.endswith('F1') else (52 if n.endswith('F2') else 34)
        posed_bones.append((n,turn_world(n,ang,'Y')))
    # thumbs: modest curl
    for n,ang in [('L_Thumb1',22),('L_Thumb2',28),('L_Thumb3',22)]:
        posed_bones.append((n,turn_world(n,ang,'Y')))
    rfingers=['R_IndexF1','R_IndexF2','R_IndexF3','R_MiddleF1','R_MiddleF2','R_MiddleF3','R_RingF1','R_RingF2','R_RingF3','R_PinkyF1','R_PinkyF2','R_PinkyF3']
    for n in rfingers:
        ang=40 if n.endswith('F1') else (52 if n.endswith('F2') else 34)
        posed_bones.append((n,turn_world(n,-ang,'Y')))
    for n,ang in [('R_Thumb1',-22),('R_Thumb2',-28),('R_Thumb3',-22)]:
        posed_bones.append((n,turn_world(n,ang,'Y')))
    curl_tip=wpos('L_MiddleF3')
    # arms & head after finger curls
    arm_ops=[('L_Forearm',42,'Y'),('R_UpperArm',-28,'Y'),('R_Forearm',-38,'Y'),('Head',10,'Z'),('Spine_1',4,'Z')]
    for n,deg,ax in arm_ops:
        ok=turn_world(n,deg,ax); posed_bones.append((n,ok))
    assert all(ok for _,ok in posed_bones), posed_bones
    pose_tip=wpos('L_MiddleF3')
    # hand target for closeup
    hand_target=wpos('L_MiddleF1')
    print('finger tip positions: rest',tuple(round(x,4) for x in rest_tip),'curled',tuple(round(x,4) for x in curl_tip),'after arm',tuple(round(x,4) for x in pose_tip))
    render('pose_fingers',1000,1200,(0,0,0.90),(1.7,-5.8,0.35),2.06)
    render('hand_fingers_detail',900,760,tuple(hand_target),(0.25,-3,0.10),0.36)
    (ROOT/'meta/pose_check.json').write_text(json.dumps({'rest_L_MiddleF3':list(rest_tip),'curled_L_MiddleF3':list(curl_tip),'posed_L_MiddleF3':list(pose_tip),'posed_bones':posed_bones,
        'rotations_deg':{'fingers_left_formula':{'F1':40,'F2':52,'F3':34,'axis':'Y'},'fingers_right_formula':{'F1':-40,'F2':-52,'F3':-34,'axis':'Y'},'arm_ops':arm_ops}},indent=2),'utf-8')
    print('RENDER OK')

if __name__=='__main__':
    main()
