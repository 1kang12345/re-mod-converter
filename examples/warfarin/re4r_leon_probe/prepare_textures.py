import json, shutil, hashlib
from pathlib import Path
from PIL import Image
ROOT=Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
SRC=Path(r'D:\re6test\warfarin\extracted\Warfarin')
pmx=json.loads((ROOT/'meta/pmx_node_clean.json').read_text('utf-8'))
out=ROOT/'work/tex_png'; out.mkdir(parents=True,exist_ok=True)
ascii_names=['FirstAidKit','Flw','MedicineBottle','Fabric','Metal','Jacket','Skin','Gloves','Bow','Cloak','Dress','Eye','Hair','Hat','Face','Brow','Lip','Teeth','Shoe','Sleeve']
assert len(pmx['textures'])==len(ascii_names)==20
manifest=[]
for i,(t,an) in enumerate(zip(pmx['textures'],ascii_names)):
    rel=t.replace('\\','/')
    src=SRC/rel
    assert src.is_file(), src
    dst=out/(an+'.png')
    shutil.copyfile(src,dst)
    h=hashlib.sha256(src.read_bytes()).hexdigest()
    assert hashlib.sha256(dst.read_bytes()).hexdigest()==h
    with Image.open(src) as im:
        im.verify()
    with Image.open(src) as im:
        size=list(im.size); mode=im.mode
    manifest.append({'sourceIndex':i,'source':rel,'ascii':an,'png':dst.name,'size':size,'mode':mode,'sha256':h})
solid=out/'SolidGray.png'
Image.new('RGBA',(64,64),(204,204,204,255)).save(solid)
manifest.append({'sourceIndex':None,'source':'(generated)','ascii':'SolidGray','png':solid.name,'size':[64,64],'mode':'RGBA','sha256':hashlib.sha256(solid.read_bytes()).hexdigest()})
(ROOT/'meta/texture_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf-8')
print('prepared',len(manifest),'PNG inputs')
for m in manifest: print(m['ascii'],m['size'],m['mode'],m['source'])
