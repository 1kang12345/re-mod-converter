"""RC assembly using ARCtool's ordered manifest. The only output root is this project."""
from common import *
import re,struct,subprocess,zipfile,shutil,zlib
from collections import Counter
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
prefix='data/chara/pl/pl0500/model/'
body={'uPl05SherryEurope':'pl0500.mod','uPl05SherryMonitor':'pl0510.mod','uPl05SherrySnow':'pl0540.mod','uPl05SherryAsia':'pl0520.mod','MenuJake':'pl0500.mod'}
variants={'pl0520_22_hand_bm.tex','pl0520_70_hand_d1_bm.tex','pl0520_75_hand_d2_bm.tex'}
def runarc(folder,action,filename):
    args=[str(ARC),'-RE6','-pc','-txt']
    if action=='pack':args+=['-v','7','-c',Path(filename).stem,filename+'.txt']
    else:args+=['-x',filename]
    res=subprocess.run(args,cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=100)
    (Path('reports')/(folder.name+'_'+filename+'.'+action+'.log')).write_bytes(res.stdout)
    marker=b'Used file order from text file.' if action=='pack' else b'Process complete'
    if res.returncode or marker not in res.stdout:
        print(res.stdout[-480:]);raise RuntimeError((args,res.returncode))
def contents(path):
    b=path.read_bytes()
    assert b[:6]==b'ARC\0\x07\0',path
    num=struct.unpack_from('<H',b,6)[0]
    for i in range(num):
        k,h,csize,flags,off=struct.unpack_from('<64sIIII',b,8+80*i)
        k=k.split(b'\0')[0].decode('ascii').replace('\\','/')
        data=b[off:off+csize]
        assert len(data)==csize
        try:data=zlib.decompress(data)
        except zlib.error:assert len(data)==(flags&0x1fffffff)
        assert len(data)==(flags&0x1fffffff)
        yield (k,h,flags>>29),sha(data)
@lru_cache(maxsize=4)
def original(i):
    return mrl.parse(getarc(STOCK/f'uPlTex0520_{i}.arc',f'pl0520_{i}.mrl'))
def active(mat):
    return next((x for x in mat.materials if x.name==0x68b3d093 and any(Path(t).name.lower()+'.tex' in variants for t in mrl.roles(mat,x).get('albedo',[]))),None)
def check_mrl(ma):
    hand=active(ma)
    assert hand
    role=mrl.roles(ma,hand)
    assert len(ma.materials) in [7,8] and len(ma.textures) in [25,26]
    assert role['normal'][0].lower().endswith('pl0520_22_hand_nm')
    return hand,Path(role['albedo'][0]).name.lower()+'.tex'
def prepare(folder):
    a=folder.stem
    paths=[folder/p for p in (folder.parent/(a+'.arc.txt')).read_text('ascii').splitlines()]
    assert len(paths)==len(list(folder.rglob('*.*')))
    assert all(p.is_file() for p in paths)
    atlas=[p for p in paths if p.name.lower() in variants]
    assert len(atlas)==1
    changes={}
    if a in body:
        p=folder/prefix/body[a]
        assert sha(p.read_bytes()) in [sha(REF.read_bytes()),sha(OUT.read_bytes())]
        changes[p]=OUT.read_bytes()
    p=atlas[0]
    assert sha(p.read_bytes())[:8] in ['14bdd746',sha(ATLAS.read_bytes())[:8]]
    changes[p]=ATLAS.read_bytes()
    num=0
    for p in paths:
        if p.suffix.lower()!='.mrl' or not re.fullmatch(r'pl05[0124]0(_[0-3])?\.mrl',p.name.lower()):continue
        data=p.read_bytes()
        ma=mrl.parse(data)
        if not ma.materials:
            assert a=='uPl05SherryAsia' and p.name=='pl0520.mrl'
            continue
        hand,base=check_mrl(ma)
        assert base==atlas[0].name.lower()
        variant=int(p.stem[-1]) if p.stem.startswith('pl0520_') else 0
        retail=original(variant)
        assert ma.textures==retail.textures and mrl.serialize(ma)==data
        other=active(retail)
        assert hand.commands==other.commands and hand.flags==other.flags
        # Only reset MAT3 constants. Leave all texture references, other materials and bindings in place.
        hand.block=other.block
        changed=mrl.serialize(ma)
        assert len(changed)==len(data)
        changes[p]=changed
        num+=1
    assert num>0 or a=='uPl05SherryAsia'
    return changes
def compare(ref,new,allowed):
    table1=list(contents(ref));table2=list(contents(new))
    assert len(table1)==len(table2)
    delta={}
    for (key,d1),(key2,d2) in zip(table1,table2):
        assert key==key2,(ref,key,key2)
        if d1!=d2:
            path=key[0].lower()+'.'+arc.EXT_OF_HASH[key[1]]
            assert path in allowed and allowed[path]==d2,(ref.name,path)
            delta[path]=d2
    assert delta==allowed,(ref.name,set(allowed)-set(delta))
    return len(table1)
def pack():
    assert sha(MASTER.read_bytes())=='6a82bebbfe6d259c48a7b2f0ff140e7a6680066eb207b9c91e02347589e2c531'
    originals=sorted((BASE/'master').glob('*.arc'))
    baseline=read(BASE/'backup_before_RC1/manifest.json')
    assert len(baseline)==29 and all(sha((STOCK/n).read_bytes())==r['local_game'] for n,r in baseline.items())
    assert len(originals)==29
    with zipfile.ZipFile(MASTER) as z:
        for x in z.namelist():
            if x.endswith('.arc'):assert z.read(x)==(BASE/'master'/Path(x).name).read_bytes()
    stage=Path('package')/NAME
    dx=stage/'nativePC/arc/DX9'
    dx.mkdir(parents=True,exist_ok=True)
    logs={}
    plans={}
    for a in originals:
        assert (GAME/a.name).is_file()
        if 'Head' in a.name or 'Hand' in a.name:continue
        folder=Path('work')/a.stem
        if not folder.is_dir():
            shutil.copyfile(a,folder.with_suffix('.arc'))
            runarc(folder.parent,'extract',a.name)
        # Refresh only the staged source before a rebuild. Never use a previous
        # candidate as the model reference, even when its geometry matches.
        if a.stem in body:
            original_mod=getarc(a,body[a.stem])
            assert original_mod==REF.read_bytes()
            (folder/prefix/body[a.stem]).write_bytes(original_mod)
        plans[a.name]=prepare(folder)
    assert len(plans)==13
    def rebuild(a):
        dest=dx/a.name
        allowed={}
        if a.name not in plans:shutil.copyfile(a,dest)
        else:
            root=Path('work')/a.stem
            for file,data in plans[a.name].items():
                file.write_bytes(data)
                allowed[file.relative_to(root).as_posix().lower()]=sha(data)
            sandbox=Path('repack')/a.stem
            sandbox.mkdir(exist_ok=True,parents=True)
            packed=sandbox/a.name
            prior=root.with_suffix('.arc')
            if not packed.is_file() and sha(prior.read_bytes())!=sha(a.read_bytes()):
                shutil.copyfile(prior,packed)
            good=False
            if packed.is_file():
                try:
                    compare(a,packed,allowed)
                    good=True
                except (AssertionError,KeyError,ValueError,struct.error):pass
            if not good:
                shutil.copytree(root,sandbox/a.stem,dirs_exist_ok=True)
                shutil.copyfile(Path('work')/(a.name+'.txt'),sandbox/(a.name+'.txt'))
                runarc(sandbox,'pack',a.name)
            shutil.copyfile(packed,dest)
        count=compare(a,dest,allowed)
        print(a.name,count,len(allowed),flush=True)
        logs[a.name]=dict(entries=count,changed=allowed,master=sha(a.read_bytes()),candidate=sha(dest.read_bytes()),local_game=sha((GAME/a.name).read_bytes()))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(rebuild,originals))
    report('manifest.json',dict(sorted(logs.items())))
    shutil.copyfile('modinfo.ini',stage/'modinfo.ini')
    shutil.copyfile('Readme.txt',stage/'Readme.txt')
    with zipfile.ZipFile(ZIP,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(stage.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(stage.parent).as_posix())
    print(ZIP,ZIP.stat().st_size,sha(ZIP.read_bytes()))
if __name__=='__main__':pack()
