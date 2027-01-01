"""Create fallback + LILTOON MDFs, stage the Fluffy main/addon folder tree, and validate everything offline."""
import sys, os, json, hashlib, shutil, copy, traceback
from pathlib import Path
ROOT = Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules.mdf.file_re_mdf import readMDF, writeMDF, MDFFile

# Work around RE Mesh Editor v0.66 writer bug: when an MDF has no GPBF entries,
# MDFFile.write seeks to each material's stale GPUBufferOffset before writing the
# string table, placing strings at the old template offset. Setting GPUBufferOffset
# to the recalculated string-table start keeps the seek on the correct position.
_orig_recalc_hashes = MDFFile.recalculateHashesAndOffsets
def _fixed_recalc_hashes(self, version):
    _orig_recalc_hashes(self, version)
    if self.materialList and all(len(m.gpbfBufferNameList) == 0 for m in self.materialList):
        string_start = min(m.matNameOffset for m in self.materialList)
        for m in self.materialList:
            m.GPUBufferOffset = string_start
MDFFile.recalculateHashesAndOffsets = _fixed_recalc_hashes
sys.stdout.reconfigure(line_buffering=True)

SHU_REF = ROOT/'ref/shu/Shu-Arknights'
LIL_REF = ROOT/'ref/shu/Shu-Arknights (LILTOON)'
PKG = ROOT/'work/pkg'
MAIN_NAME = 'Warfarin_RE4R_Leon'
ADDON_NAME = 'Warfarin_RE4R_Leon (LILTOON)'
MAIN = PKG/MAIN_NAME
ADDON = PKG/ADDON_NAME
NATIVES = Path('natives/STM/_Chainsaw/Character/ch/cha0')
CHA000 = NATIVES/'cha000'
TEX_OUT = ROOT/'work/tex_out'
MESH_OUT = ROOT/'work/mesh_out'

def sha_file(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def sha(b): return hashlib.sha256(b).hexdigest()

def make_mdf(template_path, template_material_index, specs, out_path):
    tmpl = readMDF(str(template_path))
    base_mat = tmpl.materialList[template_material_index]
    out = MDFFile()
    out.fileVersion = tmpl.fileVersion
    out.Header = copy.deepcopy(tmpl.Header)
    out.materialList = []
    for spec in specs:
        m = copy.deepcopy(base_mat)
        m.materialName = spec['name']
        tx = f"_Chainsaw/Character/ch/Warfarin/Warfarin_{spec['textureKey']}.tex"
        found_base = False
        for t in m.textureList:
            if t.textureType == 'BaseDielectricMap':
                t.texturePath = tx; found_base = True
            elif t.textureType == 'EmissiveMap':
                t.texturePath = tx
        assert found_base, spec
        assert all('Shu' not in (t.texturePath or '') for t in m.textureList), [t.texturePath for t in m.textureList]
        assert 'Shu' not in m.mmtrPath
        out.materialList.append(m)
    out.recalculateHashesAndOffsets(32) if False else None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    writeMDF(out, str(out_path))
    # read back and validate
    chk = readMDF(str(out_path))
    assert len(chk.materialList) == len(specs)
    for m, sp in zip(chk.materialList, specs):
        assert m.materialName == sp['name'], (m.materialName, sp['name'])
        assert 'Shu' not in m.mmtrPath
        texd = {t.textureType: t.texturePath for t in m.textureList}
        want = f"_Chainsaw/Character/ch/Warfarin/Warfarin_{sp['textureKey']}.tex"
        assert texd['BaseDielectricMap'] == want, (m.materialName, texd['BaseDielectricMap'], want)
        if 'EmissiveMap' in texd:
            assert texd['EmissiveMap'] == want
        assert all('Shu' not in (x or '') for x in texd.values())
    return out_path

def main():
    build = json.loads((ROOT/'meta/mesh_build_report.json').read_text('utf-8'))
    for d in (MAIN, ADDON):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    # helper map for classification
    body_mesh_stems = {'cha000_00','cha001_00','cha002_00','cha003_00'}
    face_mesh_stems = {'cha000_10','cha005_10_tu1'}
    hair_mesh_stems = {'cha000_20'}
    body_out = MESH_OUT/'cha000_00/cha000_00.mesh.221108797'
    face_out = MESH_OUT/'cha000_10/cha000_10.mesh.221108797'
    hair_out = MESH_OUT/'cha000_20/cha000_20.mesh.221108797'
    for p in (body_out,face_out,hair_out): assert p.is_file()

    def classify_mesh_dir(rel_native):
        parts = rel_native.parts
        # .../ch/cha0/<slot>/<sub>
        try:
            i = parts.index('cha0')
            return parts[i+1], parts[i+2]
        except Exception:
            return None, None

    manifest = {'files': [], 'mdf_generated': [], 'placeholder_copied': [], 'textures_copied': [], 'chains_omitted': [], 'skeleton_copied': []}
    def add_file(root_tag, root_dir, rel):
        f = root_dir/rel
        manifest['files'].append({'component':root_tag,'rel':rel.as_posix(),'size':f.stat().st_size,'sha256':sha_file(f)})

    # Generate the 6 MDF families from templates (base fallback and LIL)
    mdf_specs = {
        'body': build['materials']['body']['items'],
        'face': build['materials']['face']['items'],
        'hair': build['materials']['hair']['items'],
    }
    generated = {}
    tmp_dir = ROOT/'work/mdf_out'; tmp_dir.mkdir(parents=True,exist_ok=True)
    for mode, ref_root in [('base',SHU_REF),('lil',LIL_REF)]:
        for kind, tpl_rel, tpl_idx in [
            ('body','natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32',0),
            ('face','natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mdf2.32',3),
            ('hair','natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mdf2.32',0),
        ]:
            outp = tmp_dir/f'{mode}_{kind}.mdf2.32'
            make_mdf(ref_root/tpl_rel, tpl_idx, mdf_specs[kind], outp)
            generated[(mode,kind)] = outp
            rec = {'mode':mode,'kind':kind,'template':str(ref_root/tpl_rel),'templateMaterialIndex':tpl_idx,'materials':len(mdf_specs[kind]),
                   'output':str(outp),'bytes':outp.stat().st_size,'sha256':sha_file(outp)}
            manifest['mdf_generated'].append(rec)
            print('MDF',mode,kind,outp.stat().st_size,sha_file(outp)[:12])

    # Copy staged tree for each component, mirroring Shu paths but using our meshes/mdfs/textures
    for comp_name, ref_root, mode in [('main',SHU_REF,'base'),('addon',LIL_REF,'lil')]:
        comp_dir = MAIN if comp_name=='main' else ADDON
        for f in sorted(ref_root.rglob('*')):
            if not f.is_file(): continue
            rel = f.relative_to(ref_root)
            rel_posix = rel.as_posix()
            if rel.parts[0] == 'natives':
                # natives/STM/...
                after_stm = Path(*rel.parts[2:])
                if 'MasterMaterial' in rel.parts:
                    dst = comp_dir/rel
                    dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(f,dst); add_file(comp_name,comp_dir,rel); continue
                # reference texture dir (natives/STM/_Chainsaw/Character/ch/Shu/...)
                if len(after_stm.parts) >= 4 and after_stm.parts[3] == 'Shu':
                    continue
                slot, sub = classify_mesh_dir(after_stm)
                suffix_mesh = f.name.endswith('.mesh.221108797')
                suffix_mdf = '.mdf2.32' in f.name
                if '.chain.' in f.name:
                    manifest['chains_omitted'].append({'component':comp_name,'rel':rel_posix,'reference_sha256':sha_file(f)})
                    continue
                if f.name.endswith('.skeleton.5'):
                    dst = comp_dir/rel; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(f,dst); add_file(comp_name,comp_dir,rel)
                    manifest['skeleton_copied'].append({'component':comp_name,'rel':rel_posix,'source_sha256':sha_file(f)})
                    continue
                if suffix_mesh:
                    stem = f.name.split('.mesh.')[0]
                    if stem in body_mesh_stems: src = body_out
                    elif stem in face_mesh_stems: src = face_out
                    elif stem in hair_mesh_stems: src = hair_out
                    else: src = f
                    dst = comp_dir/rel; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(src,dst); add_file(comp_name,comp_dir,rel)
                    if src == f: manifest['placeholder_copied'].append({'component':comp_name,'rel':rel_posix,'kind':'mesh'})
                    continue
                if suffix_mdf:
                    if sub == '00' and slot in ('cha000','cha001','cha002','cha003'):
                        src = generated[(mode,'body')]
                    elif (slot=='cha000' and sub in ('10','13')) or (slot=='cha005' and sub=='10'):
                        src = generated[(mode,'face')]
                    elif slot=='cha000' and sub=='20':
                        src = generated[(mode,'hair')]
                    else:
                        src = f
                    dst = comp_dir/rel; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(src,dst); add_file(comp_name,comp_dir,rel)
                    if src == f: manifest['placeholder_copied'].append({'component':comp_name,'rel':rel_posix,'kind':'mdf'})
                    continue
                # any other native reference file -> not expected
                raise RuntimeError(f'unclassified reference native file: {rel_posix}')
            elif rel.parts[0] == 'reframework':
                dst = comp_dir/rel; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(f,dst); add_file(comp_name,comp_dir,rel)
            elif rel.name in ('modinfo.ini','Shu.png'):
                continue
            else:
                # ignore unknown reference metadata
                continue

    # Our textures in main component only
    tex_rel_dir = Path('natives/STM/_Chainsaw/Character/ch/Warfarin')
    tdir = MAIN/tex_rel_dir
    tdir.mkdir(parents=True, exist_ok=True)
    tex_manifest = json.loads((ROOT/'meta/texture_conversion.json').read_text('utf-8'))
    for t in tex_manifest:
        src = TEX_OUT/t['tex']; dst = tdir/t['tex']; shutil.copyfile(src,dst)
        assert sha_file(dst)==t['tex_sha256']
        manifest['textures_copied'].append({'rel':(tex_rel_dir/t['tex']).as_posix(),'bytes':dst.stat().st_size,'sha256':t['tex_sha256']})

    # modinfo files (screenshot preview copied later; name can be added before zip)
    (MAIN/'modinfo.ini').write_text('\n'.join([
        'name=Warfarin_RE4R_Leon',
        'version=0.1-RC1',
        'description=Replace Leon (cha0) with Warfarin from Arknights. Static body/face/hair prototype; LILTOON addon optional.',
        'screenshot=preview.png',
        'author=Local candidate build',
        'category=character',
        '',
    ]), encoding='utf-8')
    (ADDON/'modinfo.ini').write_text('\n'.join([
        'name=Warfarin_RE4R_Leon (LILTOON)',
        'version=0.1-RC1',
        'description=Anime LILTOON material override for Warfarin_RE4R_Leon. Requires REFramework and the main mod.',
        'screenshot=preview.png',
        'author=Local candidate build',
        'category=character',
        'addonfor=Warfarin_RE4R_Leon',
        '',
    ]), encoding='utf-8')
    # Record metadata files
    for comp_name, comp_dir in [('main',MAIN),('addon',ADDON)]:
        for nm in ('modinfo.ini',):
            add_file(comp_name,comp_dir,Path(nm))
    # Validate: no Shu visual leftovers; every generated/reference MDF has no Shu refs
    for comp_name, comp_dir in [('main',MAIN),('addon',ADDON)]:
        ny = comp_dir/NATIVES
        for mf_path in sorted(ny.rglob('*.mdf2.32')):
            mf = readMDF(str(mf_path))
            for m in mf.materialList:
                assert 'Shu' not in m.mmtrPath, (mf_path,m.mmtrPath)
                for t in m.textureList:
                    assert 'Shu' not in (t.texturePath or ''), (mf_path,t.texturePath)
        # ensure no reference Shu textures exist
        assert not any('Shu' in p.name for p in (comp_dir/'natives').rglob('*') if p.is_file())
    # verify every MDF texture path that points into Warfarin dir resolves in MAIN
    unresolved = []
    for comp_name, comp_dir in [('main',MAIN),('addon',ADDON)]:
        for mf_path in sorted((comp_dir/'natives/STM').rglob('*.mdf2.32')):
            mf = readMDF(str(mf_path))
            for m in mf.materialList:
                for t in m.textureList:
                    tp = (t.texturePath or '').replace('\\\\','/').replace('\\','/')
                    if tp.lower().startswith('_chainsaw/character/ch/warfarin/'):
                        disk = MAIN/'natives/STM'/Path(tp).with_suffix('.143221013')
                        # Path.with_suffix drops only .tex -> append version instead carefully
                        disk = MAIN/'natives/STM'/Path(tp + '.143221013')
                        if not disk.is_file(): unresolved.append((comp_name,mf_path.name,tp))
    assert not unresolved, unresolved[:5]
    manifest['chains_omitted_count'] = len(manifest['chains_omitted'])
    # dedupe file entries before writing manifest
    (ROOT/'meta/package_stage_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf-8')
    print('STAGED main files',sum(1 for x in manifest['files'] if x['component']=='main'),'addon files',sum(1 for x in manifest['files'] if x['component']=='addon'))
    print('textures',len(manifest['textures_copied']),'placeholders',len(manifest['placeholder_copied']),'chains omitted',manifest['chains_omitted_count'])
    print('STAGE OK')

if __name__=='__main__':
    main()
