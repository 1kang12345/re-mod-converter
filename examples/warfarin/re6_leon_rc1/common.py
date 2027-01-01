"""Local RE6 PC Leon conversion. Only deploy_rc1.py can write into the game."""
import sys, os, hashlib, json, re, struct, shutil, subprocess, zipfile, zlib
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
PREV=ROOT.parent/'Warfarin_RE6_Sherry'
GAME=Path(r'D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9')
EDITOR=Path(r'D:\tools\blender\portable\extensions\user_default\re6_model_editor')
CODEX=Path(r'D:\tools\arctool\codex-gui')
ARC=Path(r'D:\tools\arctool\fluffyquack\ARCtool.exe')
sys.path[:0]=[str(EDITOR),str(CODEX)]
from core import arc,bc,tex,mrl,mod211,model,validate
NAME='Warfarin_Leon_RE6_v0.1_RC1'
ZIP=Path('dist')/(NAME+'.zip')
NAMES={'MenuLeon.arc'}|{f'uPl00{part}Leon{zone}.arc' for part in ['','Head','HandLeft','HandRight','AcHead'] for zone in ['Asia','Usa']}|{f'uPlTex{base}_{i}.arc' for base,n in [('0000',3),('0010',4)] for i in range(n)}
MODELS={'Usa':('pl0000',54),'Asia':('pl0010',45)}
ORIG=ROOT/'original'
ATLAS=ROOT/'build'/'Warfarin_BM.tex'
def sha(b):return hashlib.sha256(b).hexdigest()
def read(f):return json.loads(Path(f).read_text('utf-8-sig'))
def report(f,obj):Path('reports',f).write_text(json.dumps(obj,indent=2,ensure_ascii=False),'utf8')
def normalize(a):return a/np.maximum(1.e-12,np.linalg.norm(a,axis=1,keepdims=True))
def getarc(f,tail):
    match=[a for n,*a in arc.read_table(f) if n.endswith('/'+tail.lower())]
    assert len(match)==1,(f,tail)
    return arc.read_entry(f,*match[0])
def refbytes(zone):
    return getarc(ORIG/f'uPl00Leon{zone}.arc',MODELS[zone][0]+'.mod')
def runarc(folder,mode,file):
    args=[str(ARC),'-RE6','-pc','-txt']
    if mode=='pack':args+=['-v','7','-c',Path(file).stem,file+'.txt']
    else:args+=['-x',file]
    cp=subprocess.run(args,cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=150)
    Path('reports',folder.name+'_'+file+'.'+mode+'.log').write_bytes(cp.stdout)
    if cp.returncode or (b'Used file order from text file.' if mode=='pack' else b'Process complete') not in cp.stdout:
        raise RuntimeError((args,cp.returncode,cp.stdout[-400:]))
def entries(f):
    data=f.read_bytes()
    assert data[:6]==b'ARC\0\x07\0'
    for i in range(struct.unpack_from('<H',data,6)[0]):
        k,h,size,flags,off=struct.unpack_from('<64sIIII',data,8+80*i)
        key=k.split(b'\0')[0].decode('ascii').replace('\\','/')
        b=data[off:off+size]
        try:b=zlib.decompress(b)
        except zlib.error:assert len(b)==flags&0x1fffffff
        assert len(b)==flags&0x1fffffff
        yield (key,h,flags>>29),sha(b)
if __name__=='__main__':
    assert len(NAMES)==18 and not NAMES.intersection(read(PREV/'reports/manifest.json'))
    ORIG.mkdir(exist_ok=False)
    for file in sorted(NAMES):
        source=GAME/file
        assert source.is_file() and source.resolve()==source
        shutil.copy2(source,ORIG/file)
        assert source.read_bytes()==(ORIG/file).read_bytes()
    baselines={f:sha((ORIG/f).read_bytes()) for f in sorted(NAMES)}
    report('baseline.json',baselines)
    assert getarc(ORIG/'MenuLeon.arc','pl0000.mod')==refbytes('Usa')
    print('Verified original ARC backup',len(baselines),sum(f.stat().st_size for f in ORIG.glob('*.arc')))
    for k in ['build/source.npz','build/Warfarin_BM.tex','build/Warfarin_BM.dds','reports/preset.json','reports/materials.json','reports/source.json']:
        shutil.copy2(PREV/k,ROOT/k)
    assert sha(ATLAS.read_bytes())==read(PREV/'reports/audit.json')['textures'][0]['sha256']
    assert sha(Path(r'D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx').read_bytes())=='8fa9dc2703a709adcc834b14b3a910b79cc502685671a64a64318de4c403bdc6'
    for f in sorted(NAMES):
        work=ROOT/'work'/Path(f).stem
        work.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ORIG/f,work/f)
        runarc(work,'unpack',f)
        paths=(work/(f+'.txt')).read_text('ascii').splitlines()
        assert len(list(entries(work/f)))==len(paths)==len(set(paths))
        for p,(_,digest) in zip(paths,entries(work/f)):
            assert sha((work/Path(f).stem/p).read_bytes())==digest
    print('Verified ARCtool extraction and input order')
