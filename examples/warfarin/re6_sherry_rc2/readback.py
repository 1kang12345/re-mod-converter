from package import *
import subprocess
def main():
    dest=Path('readback')
    dest.mkdir(exist_ok=True)
    with zipfile.ZipFile(ZIP) as z:
        assert len(z.namelist())==31
        for i in z.namelist():
            if i.endswith('.arc'):
                fn=dest/Path(i).name
                fn.write_bytes(z.read(i))
                runarc(dest,'extract',fn.name)
                assert len(Path(str(fn)+'.txt').read_text('ascii').splitlines())==len(list(contents(fn)))
    print('ARCtool readback of 29 archives',flush=True)
    for name in [OUT,Path('reports/from_zip.mod')]:
        if name!=OUT:
            shutil.copyfile(dest/'uPl05SherryEurope'/prefix/'pl0500.mod',name)
            assert name.read_bytes()==OUT.read_bytes()
        tool=CODEX/'third_party/RevilToolset/revil_toolset.exe'
        with Path('reports',name.stem+'-revil.log').open('wb') as log:
            subprocess.run([str(tool),'mod_to_gltf',str(name.resolve())],cwd=tool.parent,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=90)
    for opts,out in [([],'preview.log'),(['--','--final'],'roundtrip.log')]:
        with Path('reports',out).open('wb') as log:
            subprocess.run([r'D:\tools\blender\blender.exe','-b','--python-exit-code','1','-P','preview.py',*opts],check=True,stdout=log,stderr=subprocess.STDOUT,timeout=150)
        assert b'ROUNDTRIP OK' in Path('reports',out).read_bytes()
    print('Blender roundtrip and RevilToolset GLB readback',flush=True)
    with Path('reports/7z-test.log').open('wb') as dst:
        subprocess.run([r'D:\tools\7zip\7z.exe','t',str(ZIP)],check=True,stdout=dst)
    with Path('reports/verify.json').open('wb') as dst:
        subprocess.run(['node',str(Path(__file__).resolve().parents[3]/'re6-mod-assistant'/'cli.mjs'),'verify','--game','re6','--target','sherry','--master',str(MASTER),'--candidate',str(ZIP.resolve()),'--json'],check=True,stdout=dst)
    subprocess.run([sys.executable,'audit.py'],check=True)
    subprocess.run([sys.executable,'measure.py','--final'],check=True)
if __name__=='__main__':main()
