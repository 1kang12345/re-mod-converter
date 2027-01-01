"""All writes are relative to this project. The game and the downloaded archive stay read-only."""
import os,sys,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
EDITOR=Path(r'D:\tools\blender\portable\extensions\user_default\re6_model_editor')
CODEX=Path(r'D:\tools\arctool\codex-gui')
sys.path[:0]=[str(EDITOR),str(CODEX)]
from core import arc,bc,tex,mrl,mod211,model,validate
import numpy as np
GAME=Path(r'D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9')
SRC=Path(r'D:\re6test\warfarin\extracted\Warfarin')
MASTER=Path(r'C:\Users\user\RE6ModAssistant\examples\新收集\希丽雅替换雪莉 (1).zip')
ARC=Path(r'D:\tools\arctool\fluffyquack\ARCtool.exe')
BASE=ROOT.parent
STOCK=BASE/'backup_before_RC1/nativePC/arc/DX9'
REF=next((BASE/'build/uPl05SherryEurope').rglob('pl0500.mod'))
OUT=Path('build/Warfarin.mod')
ATLAS=Path('build/Warfarin_BM.tex')
NAME='Warfarin_Sherry_RE6_v0.2_RC2'
ZIP=Path('dist')/(NAME+'.zip')
def sha(b):return hashlib.sha256(b).hexdigest()
def read(f):return json.loads(Path(f).read_text('utf8'))
def report(f,x):Path('reports',f).write_text(json.dumps(x,ensure_ascii=False,indent=2),'utf8')
def normalize(a): return a/np.maximum(1e-12,np.linalg.norm(a,axis=1,keepdims=True))
def getarc(f,tail):
    match=[a for n,*a in arc.read_table(f) if n.endswith('/'+tail.lower())]
    assert len(match)==1,(f,tail)
    return arc.read_entry(f,*match[0])
def reference():
    b=REF.read_bytes()
    assert sha(b).startswith('b3f5f3f5')
    return mod211.Mod211.parse(b)
