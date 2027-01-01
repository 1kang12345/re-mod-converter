"""Extract only the named ARC members from the final ZIP and exercise all three readers."""
from common import *
from PIL import Image
rb=Path('readback')
rb.mkdir(exist_ok=True)
with Path('reports/7z-test.log').open('wb') as log:
    subprocess.run([r'D:\tools\7zip\7z.exe','t',str(ZIP)],check=True,stdout=log)
with Path('reports/plugin.json').open('wb') as log:
    subprocess.run(['node',str(Path(__file__).resolve().parents[3]/'re6-mod-assistant'/'cli.mjs'),'verify','--game','re6','--target','leon','--pipeline','custom','--master',str(ORIG),'--candidate',str(ZIP.resolve()),'--json'],check=True,stdout=log)
print(read('reports/plugin.json')['status'])
with zipfile.ZipFile(ZIP) as z:
    expected={NAME+'/nativePC/arc/DX9/'+n for n in NAMES}|{NAME+'/Readme.txt',NAME+'/modinfo.ini'}
    assert z.testzip() is None and len(z.namelist())==len(expected)==20 and set(z.namelist())==expected
    for name in sorted(NAMES):
        path=rb/name
        path.write_bytes(z.read(NAME+'/nativePC/arc/DX9/'+name))
        runarc(rb,'unpack',name)
print('ARCtool readback: 18/18')
for zone,(stem,nb) in MODELS.items():
    source=rb/('uPl00Leon'+zone)/'data/chara/pl/pl0000/model'/(stem+'.mod')
    copy=Path('reports')/(zone+'.mod')
    shutil.copyfile(source,copy)
    exe=CODEX/'third_party/RevilToolset/revil_toolset.exe'
    with Path('reports',zone+'-revil.log').open('wb') as log:
        subprocess.run([str(exe),'mod_to_gltf',str(copy.resolve())],cwd=exe.parent,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=90)
    glb=copy.with_suffix('.glb').read_bytes()
    assert glb[:4]==b'glTF'
    g=json.loads(glb[20:20+int.from_bytes(glb[12:16],'little')])
    prims=g['meshes'][0]['primitives']
    counts=[g['accessors'][p['attributes']['POSITION']]['count'] for p in prims]
    triangles=sum(g['accessors'][p['indices']]['count'] for p in prims)//3
    print(zone,len(g['skins'][0]['joints']),counts,triangles)
    assert len(g['skins'][0]['joints'])==nb and counts==[51300,49242] and triangles==120524
    with Path('reports','roundtrip_'+zone+'.log').open('wb') as log:
        subprocess.run([r'D:\tools\blender\blender.exe','-b','--python-exit-code','1','-P','preview.py','--','--final',zone],check=True,stdout=log,stderr=subprocess.STDOUT,timeout=150)
    assert b'ROUNDTRIP OK' in Path('reports','roundtrip_'+zone+'.log').read_bytes()
    for name in ['front','back','pose','detail']:
        with Image.open('reports/stage_'+zone+'_'+name+'.png') as a,Image.open('reports/zip_'+zone+'_'+name+'.png') as b:
            assert np.array_equal(np.asarray(a),np.asarray(b)),name
    print('Blender reimport and pixels equal',zone)
