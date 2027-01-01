"""Raw + Blender readback audit, .tex decode roundtrip, and save a readback blend for preview."""
import sys, os, json, hashlib, shutil, traceback, builtins
from pathlib import Path
import numpy as np
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules import gen_functions as gf
from RE_Mesh_Editor.modules.mesh import file_re_mesh as fmesh
from RE_Mesh_Editor.modules.mdf import file_re_mdf as fmdf

def _read_string_bugfix(fo):
    buf=bytearray()
    while True:
        c=fo.read(1)
        if not c or c==b'\x00': break
        buf.extend(c)
    return buf.decode('utf-8','replace')
gf.read_string=_read_string_bugfix; fmesh.read_string=_read_string_bugfix; fmdf.read_string=_read_string_bugfix

from RE_Mesh_Editor.modules.mesh.file_re_mesh import readREMesh
from RE_Mesh_Editor.modules.mesh.re_mesh_parse import ParsedREMesh
from RE_Mesh_Editor.modules.mdf.file_re_mdf import readMDF
from RE_Mesh_Editor.modules.tex.file_re_tex import RE_TexFile
from RE_Mesh_Editor.modules.tex.re_tex_utils import convertTexFileToDDS
from Modding_Toolkit.core import texconv_native as tcn
import bpy

MAIN=ROOT/'work/pkg/Warfarin_RE4R_Leon'
ADDON=ROOT/'work/pkg/Warfarin_RE4R_Leon (LILTOON)'
SIM=ROOT/'work/installed_sim'
REL_BODY=Path('natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797')
REL_FACE=Path('natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mesh.221108797')
REL_HAIR=Path('natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mesh.221108797')
TEX_DIR=Path('natives/STM/_Chainsaw/Character/ch/Warfarin')

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def raw_parse_mesh(path, expected_group):
    rm=readREMesh(str(path)); pm=ParsedREMesh(); pm.ParseREMesh(rm)
    sk=pm.skeleton
    subs=[]
    total_v=0; total_t=0; unweighted=0; neg=0; maxinfl=0; max_sum_err=0.0
    target_mass={}
    for g in pm.mainMeshLODList[0].visconGroupList:
        for s in g.subMeshList:
            mat=pm.materialNameList[s.materialIndex]
            V=len(s.vertexPosList); T=len(s.faceList)
            wi=np.asarray(s.weightIndicesList); ww=np.asarray(s.weightList,dtype=np.float64)
            if wi.size==0:
                infl=np.zeros(V,dtype=int); sums=np.zeros(V)
            else:
                infl=(ww>1e-9).sum(1); sums=ww.sum(1)
                assert wi.shape[1]>=8 and ww.shape[1]>=8
                assert wi.max() < len(sk.weightedBones), (mat,wi.max(),len(sk.weightedBones))
                # zero-weight slots may retain a valid index after 8-bit weight quantization; they are ignored by the skinner
                for slot in range(ww.shape[1]):
                    msk=ww[:,slot]>0
                    if not msk.any(): continue
                    idxs=wi[msk,slot]
                    assert idxs.max() < len(sk.weightedBones)
                    for idx,mass in zip(idxs.tolist(), ww[msk,slot].tolist()):
                        bn=sk.weightedBones[idx]
                        target_mass[bn]=target_mass.get(bn,0.0)+float(mass)
            unweighted+=int((sums<=0).sum()); neg+=int((ww<0).sum()); maxinfl=max(maxinfl,int(infl.max())); max_sum_err=max(max_sum_err,float(np.max(np.abs(sums-1.0))) if len(sums) else 0.0)
            subs.append({'material':mat,'subIndex':s.subMeshIndex,'vertices':V,'triangles':T,
                         'maxInfluences':int(infl.max()) if len(infl) else 0,'minWeightSum':float(sums.min()) if len(sums) else 0.0,'maxWeightSum':float(sums.max()) if len(sums) else 0.0})
            total_v+=V; total_t+=T
    return pm,{'file':path.name,'bytes':path.stat().st_size,'sha256':sha(path),'skeletonBones':len(sk.boneList),
               'weightedBones':len(sk.weightedBones),'weightedBoneNames':list(sk.weightedBones),'submeshes':subs,
               'totalVertices':total_v,'totalTriangles':total_t,'unweightedVertices':unweighted,'negativeWeights':neg,
               'maxInfluences':maxinfl,'maxWeightSumError':max_sum_err,'targetWeightMass':target_mass}

def main():
    build=json.loads((ROOT/'meta/mesh_build_report.json').read_text('utf-8'))
    report={'raw':{},'mdf_checks':[],'tex_roundtrip':[],'blender_readback':{},'warnings':[]}
    # raw parse of staged meshes in MAIN
    for kind, rel, mi_name in [('body',REL_BODY,'body'),('face',REL_FACE,'face'),('hair',REL_HAIR,'hair')]:
        pm, st = raw_parse_mesh(MAIN/rel, kind)
        expected=build['materials'][kind]['order']
        assert pm.materialNameList==expected, (kind,pm.materialNameList,expected)
        for s in pm.mainMeshLODList[0].visconGroupList[0].subMeshList:
            assert len(s.vertexPosList)<=65535
        exp=build['meshes'][kind]
        assert st['totalVertices']==exp['vertices'] and st['totalTriangles']==exp['triangles'], (kind,st['totalVertices'],st['totalTriangles'],exp['vertices'],exp['triangles'])
        assert st['unweightedVertices']==0 and st['negativeWeights']==0 and st['maxInfluences']<=4 and st['maxWeightSumError']<0.005, (kind,st['unweightedVertices'],st['negativeWeights'],st['maxInfluences'],st['maxWeightSumError'])
        report['raw'][kind]=st
        print('RAW',kind,'bones',st['skeletonBones'],'weighted',st['weightedBones'],'subs',len(st['submeshes']),'verts',st['totalVertices'],'tris',st['totalTriangles'],'maxInfl',st['maxInfluences'],'maxSumErr',st['maxWeightSumError'])
    # fingerprints: 30 finger target bones should each receive weight mass; compare direct finger mapping targets
    body_mass=report['raw']['body']['targetWeightMass']
    fm=build['finger_mapping']
    assert len(fm)==30 and len({x['targetBone'] for x in fm})==30
    for x in fm:
        assert body_mass.get(x['targetBone'],0.0)>0.0, x
    report['finger_target_weight_mass']={x['targetBone']:body_mass[x['targetBone']] for x in fm}
    print('Finger target bones all positive mass:',len(fm),'min mass',min(report['finger_target_weight_mass'].values()))

    # MDF checks: base and lil staged MDF material order/names, paths
    for comp_name, comp_dir in [('main',MAIN),('addon',ADDON)]:
        for kind, rel in [('body','cha000/00/cha000_00.mdf2.32'),('face','cha000/10/cha000_10.mdf2.32'),('hair','cha000/20/cha000_20.mdf2.32')]:
            p=comp_dir/'natives/STM/_Chainsaw/Character/ch/cha0'/rel
            mf=readMDF(str(p)); names=[m.materialName for m in mf.materialList]
            expected=build['materials'][kind]['order']
            assert names==expected,(comp_name,kind,names,expected)
            lil = 'LIL_Toon_RE4.mmtr' in mf.materialList[0].mmtrPath
            assert lil == (comp_name=='addon'), (comp_name,kind,mf.materialList[0].mmtrPath)
            for m in mf.materialList:
                td={t.textureType:t.texturePath for t in m.textureList}
                assert td['BaseDielectricMap'].startswith('_Chainsaw/Character/ch/Warfarin/')
            report['mdf_checks'].append({'component':comp_name,'kind':kind,'materials':len(names),'shaderMaster':mf.materialList[0].mmtrPath,'bytes':p.stat().st_size,'sha256':sha(p)})
            print('MDFCHECK',comp_name,kind,len(names),mf.materialList[0].mmtrPath,p.stat().st_size)

    # Build installed simulation (like Fluffy installs main then addon)
    if SIM.exists(): shutil.rmtree(SIM)
    shutil.copytree(MAIN, SIM)
    for f in ADDON.rglob('*'):
        if f.is_file():
            dst=SIM/f.relative_to(ADDON); dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(f,dst)
    # Verify LIL MDF overrode main on simulated disk
    for rel in ['cha000/00/cha000_00.mdf2.32','cha000/10/cha000_10.mdf2.32','cha000/20/cha000_20.mdf2.32']:
        assert sha(SIM/'natives/STM/_Chainsaw/Character/ch/cha0'/rel)==sha(ADDON/'natives/STM/_Chainsaw/Character/ch/cha0'/rel)

    # Texture decode roundtrip: .tex -> DDS -> PNG
    rdds=ROOT/'work/readback_dds'; rpng=ROOT/'work/readback_png'
    rdds.mkdir(parents=True,exist_ok=True); rpng.mkdir(parents=True,exist_ok=True)
    tm=json.loads((ROOT/'meta/texture_conversion.json').read_text('utf-8'))
    for t in tm:
        tex=MAIN/TEX_DIR/t['tex']
        dds=rdds/(t['name']+'.dds')
        info=convertTexFileToDDS(str(tex),str(dds))
        # normalize output name (function strips .tex.<ver> and adds .dds)
        if not dds.is_file():
            cands=list(rdds.glob(t['name']+'*.dds'))
            assert cands, (t['name'],info)
            dds=cands[0]
        assert dds.is_file() and dds.stat().st_size>0
        png=tcn.convert_to_png(str(dds),str(rpng),verbose=False)
        # convert_to_png writes next to dds or out directory; locate
        pngp=rpng/(t['name']+'.png')
        if not pngp.is_file():
            alt=list(rpng.glob(t['name']+'*.png'))+list(rdds.glob(t['name']+'*.png'))
            assert alt, (t['name'],png)
            pngp=alt[0]
        assert pngp.is_file() and pngp.stat().st_size>0
        report['tex_roundtrip'].append({'name':t['name'],'tex_sha256':sha(tex),'dds':str(dds),'dds_ok':True,'png':str(pngp),'png_bytes':pngp.stat().st_size,'width':t['width'],'height':t['height'],'mips':t['mips'],'format':t['format']})
        print('TEXRT',t['name'],'dds',dds.stat().st_size,'png',pngp.stat().st_size)

    # Blender readback (LILTOON installed simulation: mesh + mdf + tex with materials)
    report['blender_readback']={}
    for mode, base in [('base_only',MAIN),('lil_installed',SIM)]:
        # reset Blender data
        if mode=='lil_installed':
            bpy.ops.wm.read_homefile(use_empty=True)
        else:
            bpy.ops.wm.read_homefile(use_empty=True)
        # preferences: in-memory only, keep cache inside project
        prefs=bpy.context.preferences.addons['RE_Mesh_Editor'].preferences
        cache=ROOT/'work/tex_cache'/mode; cache.mkdir(parents=True,exist_ok=True)
        prefs.textureCachePath=str(cache)
        try: prefs.useDDS=True
        except Exception: pass
        prefs.showConsole=False
        bpy.context.preferences.addons['RE_Mesh_Editor'].preferences.showConsole=False
        warnings=[]
        orig_print=builtins.print
        def cap_print(*a,**k):
            s=' '.join(str(x) for x in a)
            if ('WARNING:' in s) or ('Could not' in s and ('texture' in s.lower() or 'material' in s.lower())) or ('Traceback' in s):
                warnings.append(s)
            orig_print(*a,**k)
        from RE_Mesh_Editor.modules.mesh.blender_re_mesh import importREMeshFile
        base_opts={"clearScene":True,"createCollections":True,"loadMaterials":True,"loadMDFData":True,"loadShellFur":False,"loadUnusedTextures":False,"loadUnusedProps":False,"useBackfaceCulling":False,"reloadCachedTextures":False,"mdfPath":"","importAllLODs":False,"importBlendShapes":False,"rotate90":True,"mergeArmature":"","importArmatureOnly":False,"mergeGroups":False,"importShadowMeshes":False,"importOcclusionMeshes":False,"importBoundingBoxes":False}
        builtins.print=cap_print
        try:
            for kind, rel in [('body',REL_BODY),('face',REL_FACE),('hair',REL_HAIR)]:
                opts=dict(base_opts)
                meshp=base/rel
                # mdf path resolved by addon if mdfPath empty; keep explicit
                opts['clearScene']=(kind=='body')
                if kind!='body':
                    opts['mergeArmature']='cha000_00 Armature'
                # face/hair merge with body armature only if armature data name exists
                if kind!='body' and opts['mergeArmature'] not in bpy.data.armatures:
                    cand=[a.name for a in bpy.data.armatures]
                    if cand: opts['mergeArmature']=cand[0]
                importREMeshFile(str(meshp),opts)
        finally:
            builtins.print=orig_print
        armatures=[o for o in bpy.data.objects if o.type=='ARMATURE']
        meshes=[o for o in bpy.data.objects if o.type=='MESH']
        info={'armatures':[{'name':a.name,'bones':len(a.data.bones)} for a in armatures],
              'meshObjects':len(meshes),'meshVertices':int(sum(len(o.data.vertices) for o in meshes)),
              'meshPolygons':int(sum(len(o.data.polygons) for o in meshes)),
              'materials':sorted({m.name for o in meshes for m in o.data.materials if m}),
              'customNormals':all(o.data.has_custom_normals for o in meshes),
              'warnings':warnings,'textureCache':str(cache)}
        # weights / modifiers / uv / material image sanity
        maxinfl=0; maxsumerr=0.0; unweighted=0; neg=0
        for o in meshes:
            assert o.data.has_custom_normals, o.name
            assert len(o.data.uv_layers)>=1
            assert any(m.type=='ARMATURE' for m in o.modifiers), o.name
            for v in o.data.vertices:
                grp=[g for g in v.groups if g.weight>1e-8]
                s=sum(g.weight for g in grp)
                maxinfl=max(maxinfl,len(grp)); maxsumerr=max(maxsumerr,abs(s-1.0))
                if not grp: unweighted+=1
                if any(g.weight<0 for g in v.groups): neg+=1
        info.update(maxInfluences=maxinfl,maxWeightSumError=maxsumerr,unweightedVertices=unweighted,negativeWeights=neg)
        # material image nodes loaded from our exported textures
        mats={}
        for o in meshes:
            for m in o.data.materials:
                if not m: continue
                imgs=[]
                if m.use_nodes:
                    for nd in m.node_tree.nodes:
                        if nd.type=='TEX_IMAGE' and getattr(nd,'image',None):
                            imgs.append({'name':nd.image.name,'size':list(nd.image.size)})
                mats[m.name]=imgs
        info['materialImageNodes']=mats
        info['materialsWithLoadedImage']=sum(1 for v in mats.values() if any(x['size'][0]>0 for x in v))
        assert len(meshes)==24, len(meshes)
        assert info['meshVertices']==build['meshes']['body']['vertices']+build['meshes']['face']['vertices']+build['meshes']['hair']['vertices']
        assert info['meshPolygons']==62026
        assert info['customNormals'] and len(armatures)>=1 and unweighted==0 and neg==0 and maxinfl<=4 and maxsumerr<0.01
        assert info['materialsWithLoadedImage']==24, (info['materialsWithLoadedImage'], {k:v for k,v in mats.items() if not v})
        report['blender_readback'][mode]=info
        print('READBACK',mode,'armatures',info['armatures'],'meshes',len(meshes),'verts',info['meshVertices'],'polys',info['meshPolygons'],'matsWithImg',info['materialsWithLoadedImage'],'warnings',len(warnings),'maxInfl',maxinfl,'sumErr',maxsumerr)
        if mode=='lil_installed':
            blend=ROOT/'work/Warfarin_RE4R_Leon_readback.blend'
            bpy.ops.wm.save_as_mainfile(filepath=str(blend),compress=True)
            print('saved blend',blend)
    report['warnings']=report['blender_readback'].get('lil_installed',{}).get('warnings',[])
    (ROOT/'meta/readback_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
    print('READBACK AUDIT OK')

if __name__=='__main__':
    main()
