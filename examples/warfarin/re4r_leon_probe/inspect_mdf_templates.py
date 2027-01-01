import sys, json
from pathlib import Path
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules.mdf.file_re_mdf import readMDF
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
L=ROOT/'ref/shu/Shu-Arknights (LILTOON)/natives/STM/_Chainsaw/Character/ch/cha0/cha000'
B=ROOT/'ref/shu/Shu-Arknights/natives/STM/_Chainsaw/Character/ch/cha0/cha000'
for tag,path in [('LIL_BODY',L/'00/cha000_00.mdf2.32'),('LIL_FACE',L/'10/cha000_10.mdf2.32'),('LIL_HAIR',L/'20/cha000_20.mdf2.32'),('BASE_BODY',B/'00/cha000_00.mdf2.32'),('BASE_FACE',B/'10/cha000_10.mdf2.32'),('BASE_HAIR',B/'20/cha000_20.mdf2.32')]:
    mf=readMDF(str(path)); print('\n==',tag,path.name,'mats',len(mf.materialList))
    for m in mf.materialList:
        props={p.propName:list(p.propValue) for p in m.propertyList}
        print(' MAT',repr(m.materialName),'shader',m.shaderType,'flags',hex(m.flags.asInt32),hex(m.flagsB.asInt32),'mmtr',m.mmtrPath)
        keys=['BaseColor','Roughness','Metallic','Translucency','EmissiveIntensity','EmissiveColor','LIL_Switch','LIL_Light','LIL_RimColor','LIL_ShadowColor','LIL_Shadow2ndColor','LIL_BacklightColor','LIL_LightDir','SSSChannel','Cavity','Sheen','AlphaTestRef']
        print('   props', {k:props.get(k) for k in keys if k in props}, 'nprops',len(props))
        print('   tex', [(t.textureType,t.texturePath) for t in m.textureList])
