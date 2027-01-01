"""Use only the user's retail Leon ARC files and prior Warfarin data. Preserve order and class IDs."""
from common import *
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from collections import Counter
mesh_re=re.compile(r'(?:data/chara/pl/pl0000/model/pl00[01][0-3]|data/event/face/pl0000/cs_pl000[0-2])\.mod$',re.I)
tex_re=re.compile(r'data/chara/pl/pl0000/model/(?:pl0000_10hand|pl0010_24_hand|pl0010_75_hand_d1)_(bm|mm|nm)\.tex$',re.I)
zone_for={'MenuLeon.arc':'Usa','uPl00LeonUsa.arc':'Usa','uPl00LeonAsia.arc':'Asia'}
stage=Path('package')/NAME
dest=stage/'nativePC/arc/DX9'
baseline=read('reports/baseline.json')
def hide(b):
    # Keep every bone, vertex, morph index, material and face count. Suppress all original draw passes.
    src=mod211.Mod211.parse(b)
    assert src.serialize()==b
    for part in src.meshes:
        part.lodMask=0
        part.lod=0
    # Even if a cutscene forces visibility, these triangles have zero area.
    tri=src.faces.reshape(-1,3)
    tri[:,1:]=tri[:,0:1]
    return src.serialize()
@lru_cache(maxsize=None)
def flat(layout,fmt,w,h,mips,role):
    rgba=np.empty((h,w,4),np.uint8)
    rgba[:]=[255,128,255,128] if role=='nm' else [0,0,0,255]
    return bc.build_tex(rgba,layout,fmt,mips)
def texture(b,role):
    t=tex.parse(b)
    assert (t.fmt,t.layout)=={'bm':(20,'BC1'),'mm':(25,'BC1'),'nm':(31,'BC3')}[role]
    if role=='bm':
        candidate=tex.from_dds(b,(ROOT/'build/Warfarin_BM.dds').read_bytes())
        assert tex.to_dds(candidate)==tex.to_dds(ATLAS.read_bytes())
    else:
        candidate=tex.from_dds(b,tex.to_dds(flat(t.layout,t.fmt,t.width,t.height,t.mips,role)))
    return candidate
def rebuild(name):
    base=Path(name).stem
    parent=ROOT/'work'/base
    src=ORIG/name
    assert sha(src.read_bytes())==baseline[name]
    paths=(parent/(name+'.txt')).read_text('ascii').splitlines()
    before=list(entries(src))
    assert len(paths)==len(before)
    changed={}
    for i,(p,(key,old)) in enumerate(zip(paths,before)):
        file=parent/base/p
        path=file.relative_to(parent/base).as_posix().lower()
        match=tex_re.fullmatch(path)
        if not match and not mesh_re.fullmatch(path):
            assert old==sha(file.read_bytes())
            continue
        raw=getarc(src,file.name)
        assert sha(raw)==old and key[0].lower()==path.rsplit('.',1)[0]
        if match:
            kind=match[1].lower()
            payload=texture(raw,kind)
        elif file.name.lower() in ('pl0000.mod','pl0010.mod'):
            kind='body'
            expected,nb=MODELS[zone_for[name]]
            assert file.stem.lower()==expected and raw==refbytes(zone_for[name])
            payload=Path('build',expected+'.mod').read_bytes()
        else:
            kind='hide'
            payload=hide(raw)
        assert sha(payload)!=old
        file.write_bytes(payload)
        changed[path]=dict(kind=kind,hash=sha(payload),original=old)
    assert changed
    runarc(parent,'pack',name)
    shutil.copyfile(parent/name,dest/name)
    after=list(entries(dest/name))
    assert len(before)==len(after)
    for p,(k,h),(q,d) in zip(paths,before,after):
        rel=p.replace('\\','/').lower()
        assert k==q and d==(changed[rel]['hash'] if rel in changed else h),(name,k,q)
    return dict(local_game=baseline[name],candidate=sha((dest/name).read_bytes()),changed=changed,entries=len(before))
def main():
    dest.mkdir(exist_ok=True,parents=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        records=dict(zip(sorted(NAMES),pool.map(rebuild,sorted(NAMES))))
    report('manifest.json',records)
    print(Counter(x['kind'] for m in records.values() for x in m['changed'].values()))
    for k in ['modinfo.ini','Readme.txt']:shutil.copyfile(k,stage/k)
    with zipfile.ZipFile(ZIP,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for file in sorted(stage.rglob('*')):
            if file.is_file():z.write(file,file.relative_to(stage.parent).as_posix())
    print('archive',ZIP.stat().st_size,sha(ZIP.read_bytes()))
    print('manifest',sha(Path('reports/manifest.json').read_bytes()))
if __name__=='__main__':main()
