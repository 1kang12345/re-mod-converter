from common import *
from PIL import Image
import codex_re6_tex_codec as cx
from io import BytesIO
materials=read('reports/source.json')['materials']
names=['First aid kit','FF • flw','glass','Medicine bottle','Fabric','Metal','Jacket','skin','shorts','gloves','bow','cloak','dress','目','hair','FF • hat','face','眉','眼眶','唇','齿','neck','shoe','sleeve']
assert [x['name'] for x in materials]==names
skip={2:'透明玻璃罩，采样 alpha 75/255，避免变成不透明白片'}
# Grid units are 512 texels. Repeated edges fill the gutters for bilinear filtering.
slots={14:(0,0,4),11:(4,0,4),16:(0,4,3),17:(3,4,1),19:(3,5,1),10:(3,6,1),
       3:(0,7,1),5:(1,7,1),18:(2,7,1),20:(3,7,1),7:(4,4,2),6:(6,4,2),
       0:(4,6,1),1:(5,6,1),4:(6,6,1),9:(7,6,1),12:(4,7,1),13:(5,7,1),15:(6,7,1),22:(7,7,1)}
# Three materials have no PMX texture index. Preserve their original diffuse value.
alias={8:18,21:18,23:20}
# Cuff texels are white in every visible area. MAT3 has no blend support;
# store the three ruffles as opaque cloth using the already-white tile.
sleeve=np.asarray(Image.open(SRC/'textures'/materials[23]['tex']).convert('RGBA'))
assert np.all(sleeve[sleeve[:,:,3]>0,:3]==255)
assert Image.open(SRC/'textures'/materials[20]['tex']).convert('RGB').getextrema()==((255,255),)*3
assert set(slots)|set(skip)|set(alias)==set(range(24))
img=np.full((4096,4096,4),255,np.uint8)
occ=np.zeros((8,8),bool)
for i,(x,y,s) in slots.items():
    assert not occ[y:y+s,x:x+s].any()
    occ[y:y+s,x:x+s]=True
    m=materials[i]
    if m['tex'] is None: src=Image.new('RGB',(8,8),tuple(round(c*255) for c in m['diffuse'][:3]))
    else: src=Image.open(SRC/'textures'/m['tex']).convert('RGB')
    a=np.asarray(src.resize((s*512-24,)*2,Image.Resampling.LANCZOS))
    img[y*512:(y+s)*512,x*512:(x+s)*512,:3]=np.pad(a,((12,12),(12,12),(0,0)),mode='wrap')
assert occ.all()
table=[]
for i,m in enumerate(materials):
    rec=dict(index=i,source=m['name'],texture=m['tex'],triangles=m['end']-m['start'])
    if i in skip:rec['excluded']=skip[i]
    else:
        x,y,s=slots[alias.get(i,i)]
        rec.update(x=x*512+12,y=y*512+12,w=s*512-24)
        if i==23:rec.update(approximation='white opaque fabric in MAT3; original PMX uses partial alpha')
        if not m['tex']:rec['diffuse']=m['diffuse']
    table.append(rec)
report('materials.json',table)
Image.fromarray(img).save('build/atlas.png')
old=next(REF.parent.glob('*22_hand_BM.tex')).read_bytes()
new=bc.build_tex(img,tex.BC1,20,13)
t=tex.parse(new)
assert (t.width,t.height,t.mips,t.layout)==(4096,4096,13,'BC1') and len(new)==len(old)
dds=tex.to_dds(new)
Path('build/Warfarin_BM.dds').write_bytes(dds)
new=tex.from_dds(old,dds)
ATLAS.write_bytes(new)
print('Atlas',len(new),sha(new),'header same',old[:68]==new[:68])
_,parsed=cx.parse_texture_file(new)
ind=cx.convert_to_dds(parsed)
print('Code X DDS',len(ind),len(dds),ind[84:88])
assert ind[128:]==dds[128:] and ind[84:88]==b'DXT1'
print('DDS payload matched')
