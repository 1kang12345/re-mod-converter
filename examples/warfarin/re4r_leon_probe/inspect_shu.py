import sys, os, json, struct, hashlib, re, traceback
from pathlib import Path
ADDON = Path(r'D:\tools\blender\portable\scripts\addons')
sys.path.insert(0, str(ADDON))
from RE_Mesh_Editor.modules import gen_functions as gf
from RE_Mesh_Editor.modules.mesh import file_re_mesh as fmesh
from RE_Mesh_Editor.modules.mesh.file_re_mesh import readREMesh
from RE_Mesh_Editor.modules.mesh.re_mesh_parse import ParsedREMesh
from RE_Mesh_Editor.modules.mdf import file_re_mdf as fmdf
from RE_Mesh_Editor.modules.mdf.file_re_mdf import readMDF
import numpy as np

def _read_string(file_object):
    buf = bytearray()
    while True:
        c = file_object.read(1)
        if not c or c == b'\x00':
            break
        buf.extend(c)
    return buf.decode('utf-8', 'replace')

gf.read_string = _read_string
fmesh.read_string = _read_string
fmdf.read_string = _read_string

ROOT = Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
SHU = ROOT / 'ref' / 'shu' / 'Shu-Arknights'
LIL = ROOT / 'ref' / 'shu' / 'Shu-Arknights (LILTOON)'

def dump_mesh(path):
    p = str(path)
    rm = readREMesh(p)
    pm = ParsedREMesh(); pm.ParseREMesh(rm)
    out = {'path': p, 'fileHeader': {k:v for k,v in rm.fileHeader.__dict__.items() if isinstance(v,(int,float,str,bool))}}
    if pm.skeleton:
        bones=[]
        for b in pm.skeleton.boneList:
            wm=b.worldMatrix
            wd={k:v for k,v in wm.__dict__.items()} if hasattr(wm,'__dict__') else {}
            bones.append({'i':b.boneIndex,'name':b.boneName,'parent':b.parentIndex,'child':b.nextChildIndex,'sibling':b.nextSiblingIndex,'sym':b.symmetryBoneIndex,'wm':wd})
        out['skeleton']={'boneCount':len(pm.skeleton.boneList),'weightedBones':pm.skeleton.weightedBones,'bones':bones}
    out['materialNameList']=pm.materialNameList
    lods=[]
    for li,lod in enumerate(pm.mainMeshLODList):
        groups=[]
        for gi,g in enumerate(lod.visconGroupList):
            subs=[]
            for si,s in enumerate(g.subMeshList):
                subs.append({'sub':si,'material':s.materialIndex,'materialName':pm.materialNameList[s.materialIndex] if s.materialIndex < len(pm.materialNameList) else '?',
                             'verts':len(s.vertexPosList),'faces':len(s.faceList)//3,'reused':s.isReusedMesh,
                             'hasWeights':bool(s.weightList),'hasUV2':bool(s.uv2List),'hasColor':bool(s.colorList),
                             'bounds':[np.min(np.array(s.vertexPosList),axis=0).tolist() if s.vertexPosList else None, np.max(np.array(s.vertexPosList),axis=0).tolist() if s.vertexPosList else None]})
            groups.append({'group':gi,'submeshes':subs})
        lods.append({'lod':li,'groups':groups})
    out['lods']=lods
    return out

def dump_mdf(path):
    mf = readMDF(str(path))
    out={'path':str(path),'fileVersion':mf.fileVersion,'header':mf.Header.__dict__,'materials':[]}
    for m in mf.materialList:
        mm={'name':m.materialName,'shaderType':m.shaderType,'mmtrPath':m.mmtrPath,'flags':m.flags.asInt32,'flagsB':m.flagsB.asInt32,'shaderLODNum':m.shaderLODNum,'hideInGame':m.hideInGame,'props':[],'textures':[]}
        for p in m.propertyList:
            mm['props'].append({'name':p.propName,'value':list(p.propValue)})
        for t in m.textureList:
            mm['textures'].append({'type':t.textureType,'path':t.texturePath})
        if getattr(m,'mmtrsData',None) is not None:
            mm['mmtrs']=str(m.mmtrsData.__dict__)
        out['materials'].append(mm)
    return out

def strings_from_bin(b):
    return [s.decode('ascii','replace') for s in re.findall(rb'[\x20-\x7e]{4,}', b)]

def inspect_chain(path):
    b=Path(path).read_bytes()
    return {'path':str(path),'size':len(b),'sha256':hashlib.sha256(b).hexdigest(),
            'u32_head':list(struct.unpack_from('<32I',b,0)),
            'u16_head':list(struct.unpack_from('<48H',b,0)),
            'strings':strings_from_bin(b)[:120]}

def main():
    files=[]
    for top in [SHU,LIL]:
        for f in sorted(top.rglob('*')):
            if f.is_file():
                files.append({'root':top.name,'rel':f.relative_to(top).as_posix(),'size':f.stat().st_size})
    report={'fileCount':len(files),'files':files}
    mesh_files=[SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/21/cha000_21.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/50/cha000_50.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/11/cha000_11.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/12/cha000_12.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha002/01/cha002_01.mesh.221108797',
                SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha005/10/cha005_10_tu1.mesh.221108797']
    report['meshes']={}
    for f in mesh_files:
        try:
            report['meshes'][f.relative_to(SHU).as_posix()]=dump_mesh(f)
        except Exception as e:
            report['meshes'][f.relative_to(SHU).as_posix()]={'error':repr(e),'trace':traceback.format_exc()}
    mdf_files=[SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32',
               SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mdf2.32',
               SHU/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mdf2.32',
               LIL/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32',
               LIL/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mdf2.32',
               LIL/'natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mdf2.32']
    report['mdfs']={}
    for f in mdf_files:
        try:
            report['mdfs'][str(f.relative_to(ROOT/'ref'/'shu'))]=dump_mdf(f)
        except Exception as e:
            report['mdfs'][str(f.relative_to(ROOT/'ref'/'shu'))]={'error':repr(e),'trace':traceback.format_exc()}
    report['chains']={}
    for f in sorted((SHU/'natives/STM/_Chainsaw/Character/ch/cha0').glob('*.chain.53')):
        report['chains'][f.name]=inspect_chain(f)
    out=ROOT/'meta'/'shu_structure.json'
    out.write_text(json.dumps(report,indent=2,ensure_ascii=False,default=lambda o:o.tolist() if hasattr(o,'tolist') else str(o)),encoding='utf-8')
    print('wrote',out, out.stat().st_size)
    for k,v in report['meshes'].items():
        if 'error' in v: print('ERR',k,v['error'],v.get('trace','')[-600:]); continue
        print('MESH',k,'bones',v.get('skeleton',{}).get('boneCount'),'mats',v.get('materialNameList'),'lods',[(len(l['groups']),sum(len(g['submeshes']) for g in l['groups'])) for l in v['lods']])
    for k,v in report['mdfs'].items():
        if 'error' in v: print('ERR',k,v['error'],v.get('trace','')[-600:]); continue
        print('MDF',k,'mats',[(m['name'],m['shaderType'],m['mmtrPath']) for m in v['materials']])
    print('CHAINS',{k:(v['size'],v['u32_head'][:12]) for k,v in report['chains'].items()})

if __name__=='__main__':
    main()
