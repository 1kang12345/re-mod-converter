import zipfile, hashlib, json, re, os
from pathlib import Path
from collections import Counter, defaultdict
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
ZIP=ROOT/'dist/Warfarin_RE4R_Leon_v0.1_RC1.zip'
INSTALLED=Path(r'D:\Games\生化危机mod\Games\RE4R\installed.ini')
MODS_DIR=Path(r'D:\Games\生化危机mod\Games\RE4R\Mods')
GAME_DIR=Path(r'D:\Steam\steamapps\common\RESIDENT EVIL 4  BIOHAZARD RE4')
def sha(b): return hashlib.sha256(b).hexdigest()
def parse_ini(p):
    secs=[]; cur=None
    for line in p.read_text('utf-8-sig',errors='replace').splitlines():
        s=line.strip()
        if s.startswith('[') and s.endswith(']'):
            cur={'name':s[1:-1],'files':[]}; secs.append(cur)
        elif s.lower().startswith('file=') and cur is not None:
            cur['files'].append(s[5:].strip().replace('\\','/').lower())
    return secs
out={'zip':str(ZIP),'sha256':sha(ZIP.read_bytes()),'bytes':ZIP.stat().st_size}
with zipfile.ZipFile(ZIP) as z:
    assert z.testzip() is None
    infos=z.infolist(); names=[i.filename for i in infos if not i.is_dir()]
    tops=Counter(n.split('/')[0] for n in names)
    out['fileCount']=len(names); out['topDirs']=dict(tops)
    assert set(tops)=={'Warfarin_RE4R_Leon','Warfarin_RE4R_Leon (LILTOON)'}
    assert not any('Shu' in n for n in names), [n for n in names if 'Shu' in n][:5]
    assert not any('.chain' in n.lower() for n in names)
    assert not any(n.lower().endswith(('.dll','.exe')) for n in names)
    out['extCounts']=dict(Counter(''.join(Path(n).suffixes) for n in names))
    # runtime files per modinfo components
    runtime=[]; component_runtime=defaultdict(list); meta={}
    for n in names:
        p=Path(n); rel=p.parts[1:]
        if rel[0] in ('modinfo.ini','Readme.txt') or rel[0].lower().endswith(('.png','.jpg')):
            continue
        runtime.append(n); component_runtime[p.parts[0]].append('/'.join(rel).lower())
    out['runtimeCount']=len(runtime); out['componentRuntimeCounts']={k:len(v) for k,v in component_runtime.items()}
    # MDF validation from archive bytes: count references and ensure WAVARIN paths exist
    mdf_count=0; missing_tex_refs=set(); lil_refs=0; fallback_refs=0
    norm_names={n.lower() for n in names}
    for n in names:
        if not n.lower().endswith('.mdf2.32'): continue
        mdf_count+=1
        b=z.read(n)
        txt=b.decode('utf-16le','ignore')
        is_lil='LIL_Toon_RE4.mmtr' in txt
        if is_lil: lil_refs+=1
        else: fallback_refs+=1
        if n.startswith('Warfarin_RE4R_Leon (LILTOON)'):
            # placeholder MDFs inside the addon may legitimately be generic; only our 46/48 variant MDFs should use LIL
            pass
        for mm in re.finditer(r'_Chainsaw/Character/ch/Warfarin/Warfarin_[A-Za-z0-9]+\.tex',txt):
            want='warfarin_re4r_leon/natives/stm/'+mm.group(0).lower()+'.143221013'
            if want not in norm_names: missing_tex_refs.add(mm.group(0))
    out['mdfCount']=mdf_count; out['mdfLilCount']=lil_refs; out['mdfFallbackCount']=fallback_refs
    out['missingTextureRefs']=sorted(missing_tex_refs)
    assert not missing_tex_refs
    # required main files hash vs stage source before zip
    for rel in ['Warfarin_RE4R_Leon/natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797',
                'Warfarin_RE4R_Leon/natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32',
                'Warfarin_RE4R_Leon (LILTOON)/natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32',
                'Warfarin_RE4R_Leon (LILTOON)/natives/STM/_Chainsaw/MasterMaterial/Dimcirui/LIL_Toon_RE4.mmtr.221007879',
                'Warfarin_RE4R_Leon (LILTOON)/reframework/autorun/lil_toon_light_re4.lua']:
        assert rel in names
        stage=ROOT/'work/pkg'/rel
        assert sha(z.read(rel))==sha(stage.read_bytes())
        out.setdefault('keyFiles',[]).append({'rel':rel,'bytes':z.getinfo(rel).file_size,'sha256':sha(z.read(rel))})
    # modinfo sanity
    out['modinfo']={t:z.read(t+'/modinfo.ini').decode('utf-8') for t in set(tops)}
    assert 'addonfor=Warfarin_RE4R_Leon' in out['modinfo']['Warfarin_RE4R_Leon (LILTOON)']
# conflicts versus live installed.ini (read-only)
secs=parse_ini(INSTALLED)
rt_lower={n.split('/',1)[1].lower() for n in runtime}
conf={}
for s in secs:
    ov=set(s['files']) & rt_lower
    if ov: conf[s['name']]=len(ov)
out['installedIniSections']=[s['name'] for s in secs]
out['installedIniMtime']=INSTALLED.stat().st_mtime
out['conflictsComputed']=conf
out['modsDirFiles']=sorted(x.name for x in MODS_DIR.iterdir())
assert 'Warfarin_RE4R_Leon_v0.1_RC1.zip' not in out['modsDirFiles']
# every archived file must be byte-identical to the staged installed bytes
stage=ROOT/'work/pkg'
with zipfile.ZipFile(ZIP) as z2:
    bad=[n for n in names if z2.read(n)!=(stage/n).read_bytes()]
assert not bad, bad[:5]
out['allArchiveFilesMatchStage']=True
assert set(conf)=={'Shu-Arknights','Shu-Arknights (LILTOON)'}, conf
assert conf['Shu-Arknights']==63 and conf['Shu-Arknights (LILTOON)']==65, conf
# reference/source protection hashes
out['sourcePmxSha256']=sha(Path(r'D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx').read_bytes())
assert out['sourcePmxSha256']=='8fa9dc2703a709adcc834b14b3a910b79cc502685671a64a64318de4c403bdc6'
out['shuZipSha256']=sha(Path(r'D:\Games\生化危机mod\Games\RE4R\Mods\Shu-Arknights_v1.0.zip').read_bytes())
assert out['shuZipSha256']=='c52581ed18bb803c95c9e83f203efb70fdb89a7df3230f9b4250c5af6d87dc6a'.upper() or out['shuZipSha256']=='c52581ed18bb803c95c9e83f203efb70fdb89a7df3230f9b4250c5af6d87dc6a'
out['gameDirExists']=GAME_DIR.is_dir()
(ROOT/'meta/final_zip_audit.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),'utf-8')
print('FINAL ZIP AUDIT OK',json.dumps({k:out[k] for k in ['sha256','bytes','fileCount','topDirs','runtimeCount','extCounts','mdfCount','mdfLilCount','mdfFallbackCount','conflictsComputed','installedIniSections','modsDirFiles']},ensure_ascii=False))
