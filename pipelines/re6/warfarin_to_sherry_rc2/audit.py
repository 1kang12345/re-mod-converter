"""Audit the final zip, including ARCtool readback, independent encoders and all original entries."""
from package import *
from PIL import Image
import codex_re6_tex_codec as cx
manifest=read('reports/manifest.json')
rb=Path('readback')
proof=dict(zip=ZIP.name,size=ZIP.stat().st_size,sha256=sha(ZIP.read_bytes()),archives=[],model=[],textures=[],bindings=[],support=[],hand_meshes=[])
assert len(manifest)==29
assert sha(MASTER.read_bytes())=='6a82bebbfe6d259c48a7b2f0ff140e7a6680066eb207b9c91e02347589e2c531'
assert sha((SRC/'Warfarin.pmx').read_bytes())=='8fa9dc2703a709adcc834b14b3a910b79cc502685671a64a64318de4c403bdc6'
ref=reference()
def examine(blob,file):
    m=mod211.Mod211.parse(blob)
    assert not validate.validate(m)
    assert m.boneCount==51 and ref.remap==m.remap
    assert np.array_equal(ref.lmat,m.lmat) and np.array_equal(ref.amat,m.amat)
    assert [x[:4] for x in m.bone_table()]==[x[:4] for x in ref.bone_table()]
    assert m.materials[3]==0x68b3d093 and len(m.meshes)==2
    info=[]
    for i,mesh in enumerate(m.meshes):
        assert mesh.material==3 and mesh.lod==255 and mesh.vertexCount<=65535
        t=m.mesh_indices(i)
        assert t.min()==0 and t.max()==mesh.vertexCount-1
        v=mod211.decode_vertices(m,i)
        assert all(np.isfinite(v[k]).all() for k in ['nrm','pos','tan','ids','w'])
        weights=v['w'];norms=np.linalg.norm(v['nrm'],axis=1)
        assert weights.min()>=-1e-7 and weights.max()<=1.000001 and np.allclose(weights.sum(1),1,atol=1e-6)
        assert v['ids'].min()>=0 and v['ids'].max()<51
        assert (weights>0).sum(1).max()<=4
        assert norms.min()>.98 and norms.max()<1.02
        assert v['uv'][0].min()>=0 and v['uv'][0].max()<=1
        k=mesh.vertexCount//2;l=len(t)//2
        assert (t[:l,::-1]+k==t[l:]).all() and np.array_equal(v['pos'][:k],v['pos'][k:])
        assert np.max(np.linalg.norm(v['nrm'][:k]+v['nrm'][k:],axis=1))<.02
        info.append(dict(vertices=mesh.vertexCount,triangles=len(t),max_weights=int((weights>0).sum(1).max()),unweighted=int((weights.sum(1)==0).sum()),max_normalization_error=float(abs(weights.sum(1)-1).max()),normal_range=[float(norms.min()),float(norms.max())]))
    proof['model'].append(dict(path=file,sha256=sha(blob),submeshes=info,skeleton=51,bind_matrices_match=True,remap_match=True))
expected={NAME+'/nativePC/arc/DX9/'+k for k in manifest}|{NAME+'/modinfo.ini',NAME+'/Readme.txt'}
with zipfile.ZipFile(ZIP) as z:
    assert z.testzip() is None and len(z.namelist())==31 and set(z.namelist())==expected
    for name,line in manifest.items():
        a=rb/name;stem=a.stem
        assert z.read(NAME+'/nativePC/arc/DX9/'+name)==a.read_bytes()
        assert sha(a.read_bytes())==line['candidate'] and sha((GAME/name).read_bytes())==line['local_game']
        old=BASE/'master'/name
        count=compare(old,a,line['changed'])
        assert count==line['entries']
        listing=Path(str(a)+'.txt').read_text('ascii').splitlines()
        assert len(listing)==count and len({p.lower() for p in listing})==count
        unpacked=rb/stem
        for ((virtual,cls,flag),digest),relative in zip(contents(a),listing):
            p=unpacked/relative
            assert p.is_file() and sha(p.read_bytes())==digest,(name,relative)
        proof['archives'].append(dict(file=name,entries=count,changed=len(line['changed']),order_types_and_flags_match=True,all_entry_hashes_verified=True))
        if 'Hand' in name or 'Head' in name:
            assert a.read_bytes()==old.read_bytes()
            proof['support'].append(name)
            if 'Hand' in name:
                file=next(unpacked.rglob('*.mod'))
                h=mod211.Mod211.parse(file.read_bytes())
                proof['hand_meshes'].append(dict(file=name,lods=[q.lod for q in h.meshes],triangles=int(h.faces.size//3)))
            continue
        if stem in body:
            fn=body[stem]
            b=getarc(a,fn)
            assert b==OUT.read_bytes()
            examine(b,name+'/'+fn)
        if stem=='MenuJake':
            assert getarc(a,'pl0400.mod')==getarc(old,'pl0400.mod')==getarc(GAME/name,'pl0400.mod')
            proof['jake_body_matches_game']=True
        folder=unpacked/prefix
        file=next(q for q in folder.glob('*.tex') if q.name.lower() in variants)
        blob=file.read_bytes()
        t=tex.parse(blob)
        assert blob==ATLAS.read_bytes() and (t.width,t.height,t.mips,t.layout)==(4096,4096,13,tex.BC1)
        _,parsed=cx.parse_texture_file(blob)
        dds=cx.convert_to_dds(parsed)
        assert dds[84:88]==b'DXT1' and dds[128:]==Path('build/Warfarin_BM.dds').read_bytes()[128:]
        proof['textures'].append(dict(arc=name,texture=file.name,sha256=sha(blob),dimensions=[4096,4096],format='DXT1',mips=13,code_x_payload_match=True))
        used=0
        for p in folder.glob('*.mrl'):
            if not re.fullmatch(r'pl05[0124]0(_[0-3])?\.mrl',p.name.lower()):continue
            ma=mrl.parse(p.read_bytes())
            if not ma.materials:
                assert stem=='uPl05SherryAsia' and p.name=='pl0520.mrl'
                continue
            hand,bm=check_mrl(ma)
            idx=int(p.stem[-1]) if p.stem.startswith('pl0520_') else 0
            retail=original(idx)
            assert hand.block==active(retail).block and ma.textures==retail.textures
            assert bm==file.name.lower()
            for k in ['albedo','normal','mask']:
                path=Path(mrl.roles(ma,hand)[k][0]+'.tex')
                assert (unpacked/path).is_file(),(p,path)
            proof['bindings'].append(dict(archive=name,mrl=p.name,materials=len(ma.materials),slots=len(ma.textures),diffuse=bm,mat3_matches_original_slot=True))
            used+=1
        assert used or stem=='uPl05SherryAsia'
assert [len(proof[k]) for k in ['model','support','textures','bindings']]==[5,16,13,20]
assert len(set(r['sha256'] for r in proof['model']))==1
assert any(r['mrl']=='pl0520_0.mrl' and r['archive']=='uPlTex0520_0.arc' for r in proof['bindings'])
assert len(proof['hand_meshes'])==8
proof['asia_material_source']='uPlTex0520_0..3 (pl0520.mrl is empty as in reference)'
proof['entries']=sum(x['entries'] for x in proof['archives'])
proof['changed']=sum(x['changed'] for x in proof['archives'])
assert proof['entries']==1286 and proof['changed']==38
proof['unchanged_game_archives']=len(manifest)
prev=read(BASE/'reports/manifest.json')
changed_rc1=[name for name in sorted(manifest) if prev[name]['candidate']!=manifest[name]['candidate']]
proof['changed_from_rc1']=changed_rc1
for name in changed_rc1:
    parent=BASE/'readback'/name
    assert sha(parent.read_bytes())==prev[name]['candidate']
    expected_delta={prefix+body[Path(name).stem]:sha(OUT.read_bytes())}
    compare(parent,rb/name,expected_delta)
assert len(changed_rc1)==5
bl=read('reports/blender.json')
assert bl['mod_sha256']==sha(OUT.read_bytes()) and bl['custom_normals'] and bl['bones']==51 and not bl['warnings']
proof['blender_import']=bl
assert Path('reports/from_zip.mod').read_bytes()==OUT.read_bytes()
glb=Path('reports/from_zip.glb').read_bytes()
assert glb[:4]==b'glTF'
g=json.loads(glb[20:20+int.from_bytes(glb[12:16],'little')])
prims=g['meshes'][0]['primitives']
counts=[g['accessors'][p['attributes']['POSITION']]['count'] for p in prims]
faces=sum(g['accessors'][p['indices']]['count'] for p in prims)//3
assert len(g['skins'][0]['joints'])==51 and counts==[51300,51870] and faces==123980
proof['revil_glb']=dict(bones=51,vertices=counts,triangles=faces)
for name in ['front','back','pose','detail']:
    with Image.open('reports/stage_'+name+'.png') as a,Image.open('reports/zip_'+name+'.png') as b:
        assert np.array_equal(np.asarray(a),np.asarray(b))
proof['render_pixels_equal']=['front','back','pose','detail']
res=json.loads(Path('reports/verify.json').read_text('utf-8-sig'))
assert res['passed'] and res['target']=='sherry'
proof['mod_assistant']=res['status']
proof['limitations']=['RC2 not installed or tested in game','Separate hand models preserved per master. In-game visibility unknown.','No staff, physics, facial morphs or independent finger animation','Omitted transparent glass and kept cuff geometry as opaque cloth']
report('audit.json',proof)
Path(str(ZIP)+'.sha256').write_text(proof['sha256']+'  '+ZIP.name+'\n','ascii')
print(proof['sha256'],proof['entries'],proof['changed'],proof['model'][0],proof['mod_assistant'])
