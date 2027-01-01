import sys, os, time, traceback
from pathlib import Path
sys.stdout.reconfigure(line_buffering=True)
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules.mdf import file_re_mdf as fm
from RE_Mesh_Editor.modules.mdf.file_re_mdf import readMDF, writeMDF, MDFFile
_orig_recalc = MDFFile.recalculateHashesAndOffsets
def _fixed_recalc(self, version):
    _orig_recalc(self, version)
    if self.materialList and all(len(m.gpbfBufferNameList)==0 for m in self.materialList):
        string_start = min(m.matNameOffset for m in self.materialList)
        for m in self.materialList:
            m.GPUBufferOffset = string_start
MDFFile.recalculateHashesAndOffsets = _fixed_recalc

def safe_read_unicode_string(fo):
    w = fo.read(2)
    if len(w) < 2: raise EOFError('unicode string start EOF')
    bs = bytearray(w)
    while w != b'\x00\x00':
        w = fo.read(2)
        if len(w) < 2: raise EOFError('unicode string unterminated at %d' % fo.tell())
        bs.extend(w)
    return bs.decode('utf-16le').replace('\x00','')
fm.read_unicode_string = safe_read_unicode_string
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
p=ROOT/'work/mdf_out/base_body.mdf2.32'
print('checking',p,p.stat().st_size)
try:
    mf=readMDF(str(p)); print('read ok',len(mf.materialList),[m.materialName for m in mf.materialList][:4])
except Exception:
    traceback.print_exc()
# Now try generating base face with timing and bounds
from pathlib import Path
import json, copy
build=json.loads((ROOT/'meta/mesh_build_report.json').read_text('utf-8'))
specs=build['materials']['face']['items']
tpl_path=ROOT/'ref/shu/Shu-Arknights/natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mdf2.32'
print('reading template',tpl_path)
tmpl=readMDF(str(tpl_path)); print('template read ok',len(tmpl.materialList))
base=tmpl.materialList[3]; print('base mat',base.materialName,len(base.propertyList),len(base.textureList))
out=MDFFile(); out.fileVersion=tmpl.fileVersion; out.Header=copy.deepcopy(tmpl.Header); out.materialList=[]
for spec in specs:
    m=copy.deepcopy(base); m.materialName=spec['name']
    tx=f"_Chainsaw/Character/ch/Warfarin/Warfarin_{spec['textureKey']}.tex"
    for t in m.textureList:
        if t.textureType=='BaseDielectricMap': t.texturePath=tx
        elif t.textureType=='EmissiveMap': t.texturePath=tx
    out.materialList.append(m)
print('built out',len(out.materialList))
t=time.time(); outp=ROOT/'work/mdf_out/diag_face.mdf2.32'; writeMDF(out,str(outp)); print('wrote',outp.stat().st_size,'in',time.time()-t)
print('reading back')
try:
    chk=readMDF(str(outp)); print('readback ok',len(chk.materialList))
except Exception:
    traceback.print_exc()
