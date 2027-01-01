import zipfile, struct
from pathlib import Path
mods=Path(r'D:\Games\生化危机mod\Games\RE4R\Mods')
for z in sorted(mods.glob('*.zip')):
    try:
        with zipfile.ZipFile(z) as f:
            names=[n for n in f.namelist() if '.tex.' in n.lower()]
            print(z.name,'entries',len(f.namelist()),'tex',len(names))
            seen=0
            for n in names:
                if seen>=4: break
                with f.open(n) as fh: b=fh.read(48)
                if len(b)>=32:
                    magic,ver,w,h,depth,ic,mhs,fmt,sw,cm=struct.unpack_from('<IIHHHBBiiI',b,0)
                    print('  ',n,'size',f.getinfo(n).file_size,'hdr',hex(magic),ver,'dim',w,h,'depth',depth,'ic',ic,'mhs',mhs,'fmt',fmt)
                    seen+=1
    except Exception as e:
        print(z.name,'ERR',e)
