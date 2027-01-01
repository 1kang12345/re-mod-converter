"""Check the actual archives read from the ZIP or deployed game. Never writes to the game."""
from package import *
import codex_re6_tex_codec as code_x
from deploy_rc1 import ZIP_HASH,MANIFEST_HASH
from collections import Counter
live='--live' in sys.argv
folder=GAME if live else Path('readback')
assert sha(ZIP.read_bytes())==ZIP_HASH and sha(Path('reports/manifest.json').read_bytes())==MANIFEST_HASH
records=read('reports/manifest.json')
plugin=read('reports/plugin.json')
assert plugin['passed'] and plugin['target']=='leon'
assert set(records)==NAMES==set(baseline)
proof=dict(sha256=ZIP_HASH,bytes=ZIP.stat().st_size,mode='game' if live else 'zip',plugin=plugin['counts'],
    archives=[],bodies=[],material_checks=[],hidden=[],textures=[],inherited_issues=[],sherry=0)
zones_seen=[]
def audit_body(file,b,old):
    zone=zone_for[file]
    stem,nb=MODELS[zone]
    stats=read('reports/'+zone+'_geometry.json')
    result=read('reports/blender_'+zone+'.json')
    assert sha(b)==stats['sha256']==result['mod_sha256'] and not result['warnings']
    assert result['bones']==nb and result['custom_normals']
    m=mod211.Mod211.parse(b)
    orig=mod211.Mod211.parse(old)
    assert m.boneCount==orig.boneCount==nb and len(m.meshes)==2
    assert m.materials==orig.materials and m.remap==orig.remap
    assert np.array_equal(m.amat,orig.amat) and np.array_equal(m.lmat,orig.lmat)
    assert [q[:4] for q in m.bone_table()]==[q[:4] for q in orig.bone_table()]
    assert not validate.validate(m)
    sub=[]
    for i,mesh in enumerate(m.meshes):
        assert m.materials[mesh.material]==0x68b3d093 and (mesh.flags&4095)==0
        assert mesh.lod==255 and mesh.lodMask==0xfdf7 and mesh.vertexCount<=65535
        t=m.mesh_indices(i)
        assert t.min()==0 and t.max()==mesh.vertexCount-1
        v=mod211.decode_vertices(m,i)
        assert all(np.isfinite(v[k]).all() for k in ['nrm','pos','tan','ids','w'])
        weights=v['w'];norms=np.linalg.norm(v['nrm'],axis=1)
        assert weights.min()>=0 and weights.max()<=1 and np.allclose(weights.sum(1),1,atol=1e-6)
        assert v['ids'].min()>=0 and v['ids'].max()<nb and (weights>0).sum(1).max()<=4
        assert norms.min()>.98 and norms.max()<1.02
        assert v['uv'][0].min()>=0 and v['uv'][0].max()<=1
        k=mesh.vertexCount//2;l=len(t)//2
        assert (t[:l,::-1]+k==t[l:]).all() and np.array_equal(v['pos'][:k],v['pos'][k:])
        assert np.max(np.linalg.norm(v['nrm'][:k]+v['nrm'][k:],axis=1))<.02
        sub.append(dict(vertices=mesh.vertexCount,triangles=len(t),max_weights=int((weights>0).sum(1).max()),
          unweighted=int((weights.sum(1)==0).sum()),negative_weights=int((weights<0).sum()),max_normalization_error=float(abs(weights.sum(1)-1).max())))
    assert sum(q['triangles'] for q in sub)==120524 and sum(q['vertices'] for q in sub)==100542
    proof['bodies'].append(dict(archive=file,zone=zone,bones=nb,original_rig=True,sha256=sha(b),submeshes=sub))
    zones_seen.append(zone)
def audit_hidden(file,path,b,old):
    prev=mod211.Mod211.parse(old)
    m=mod211.Mod211.parse(b)
    assert m.bones==prev.bones and m.vertices==prev.vertices and m.remap==prev.remap
    assert np.array_equal(m.amat,prev.amat) and np.array_equal(m.lmat,prev.lmat)
    assert len(m.meshes)==len(prev.meshes) and m.faces.size==prev.faces.size
    assert all(p.lod==p.lodMask==0 for p in m.meshes)
    tri=m.faces.reshape(-1,3)
    assert np.all(tri==tri[:,0:1])
    errors=validate.validate(m)
    assert errors==validate.validate(prev)
    if errors:
        assert path.endswith('/cs_pl0000.mod')
        proof['inherited_issues'].append([file,path,errors])
    proof['hidden'].append(dict(archive=file,model=path,parts=len(m.meshes),draw_passes=0,nondegenerate_triangles=0))
def audit_texture(file,path,b,old,role):
    t=tex.parse(b)
    source=tex.parse(old)
    assert source.fmt==t.fmt and source.layout==t.layout
    assert t.layout=={'bm':'BC1','nm':'BC3','mm':'BC1'}[role]
    if role=='bm':
        assert (t.width,t.height,t.mips)==(4096,4096,13)
        _,parsed=code_x.parse_texture_file(b)
        dds=code_x.convert_to_dds(parsed)
        assert dds[84:88]==b'DXT1' and dds[128:]==Path('build/Warfarin_BM.dds').read_bytes()[128:]
    proof['textures'].append(dict(archive=file,texture=path,role=role,format=t.layout,width=t.width,height=t.height,mips=t.mips,hash=sha(b)))
with zipfile.ZipFile(ZIP) as z:
    assert z.testzip() is None and len(z.namelist())==20
    for name in sorted(NAMES):
        orig=ORIG/name
        src=folder/name
        assert z.read(NAME+'/nativePC/arc/DX9/'+name)==src.read_bytes()
        item=records[name]
        assert sha(orig.read_bytes())==baseline[name]==item['local_game']
        assert sha(src.read_bytes())==item['candidate']
        if live:assert (Path('backup_before_RC1/nativePC/arc/DX9')/name).read_bytes()==orig.read_bytes()
        before=list(entries(orig));after=list(entries(src))
        paths=Path('readback',name+'.txt').read_text('ascii').splitlines()
        assert len(before)==len(after)==len(paths)==item['entries']
        changed={}
        for (key,h),(key2,d),p in zip(before,after,paths):
            assert key==key2
            target=Path('readback',src.stem,p)
            assert sha(target.read_bytes())==d
            if h==d:continue
            path=p.replace('\\','/').lower()
            entry=item['changed'][path];kind=entry['kind']
            assert h==entry['original'] and d==entry['hash']
            assert key[0].lower()==path.rsplit('.',1)[0]
            payload=getarc(src,Path(p).name)
            old=getarc(orig,Path(p).name)
            assert sha(payload)==d and sha(old)==h
            if kind=='body':audit_body(name,payload,old)
            elif kind=='hide':
                assert mesh_re.fullmatch(path)
                audit_hidden(name,path,payload,old)
            else:
                assert tex_re.fullmatch(path)[1]==kind
                audit_texture(name,path,payload,old,kind)
            changed[path]=entry
        assert changed==item['changed']
        if name.startswith('uPlTex'):
            mrlfile='pl'+src.stem[6:]+'.mrl'
            ma=mrl.parse(getarc(src,mrlfile))
            skin=next(x for x in ma.materials if x.name==0x68b3d093)
            roles=mrl.roles(ma,skin)
            bindings={}
            for role,kind in [('albedo','bm'),('normal','nm'),('mask','mm')]:
                key=roles[role][0].replace('\\','/').lower()+'.tex'
                assert changed[key]['kind']==kind
                bindings[role]=key
            proof['material_checks'].append(dict(archive=name,mrl=mrlfile,bindings=bindings))
        proof['archives'].append(dict(name=name,entries=len(after),changed=len(changed),sha256=item['candidate']))
assert Counter(zones_seen)=={'Usa':2,'Asia':1}
assert len(proof['material_checks'])==7 and len(proof['hidden'])==17
assert Counter(x['role'] for x in proof['textures'])=={'bm':10,'nm':10,'mm':10}
assert len({x['hash'] for x in proof['textures'] if x['role']=='bm'})==1
for name,x in read(PREV/'reports/manifest.json').items():
    assert name not in NAMES and sha((GAME/name).read_bytes())==x['candidate']
    proof['sherry']+=1
proof['entries']=sum(x['entries'] for x in proof['archives'])
proof['changed']=sum(x['changed'] for x in proof['archives'])
proof['gameplay']='unverified'
report('installed_audit.json' if live else 'offline_audit.json',proof)
Path(str(ZIP)+'.sha256').write_text(ZIP_HASH+'  '+ZIP.name+'\n','ascii')
print('mode',proof['mode'],'entries',proof['entries'],'changed',proof['changed'],'verified',len(proof['archives']))
print('Body models',zones_seen,'suppressed',len(proof['hidden']),'material tables',len(proof['material_checks']),'Sherry OK',proof['sherry'])
print('Masked retail models with pre-existing diagnostics',proof['inherited_issues'])
