"""RE4R Fluffy package assembly (main mod + LIL_TOON addon) from the extracted master tree,
generated meshes / MDFs / BC7 textures, plus final ZIP audit."""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from ..common.io_utils import ensure_dir, read_json, sha256_bytes, sha256_file, write_json

TEMPLATE_REL = {
    "body": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00",
    "face": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10",
    "hair": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20",
}
MESH_SUFFIX = ".mesh.221108797"
MDF_SUFFIX = ".mdf2.32"


def find_master_components(master_root):
    """Return (main_name, main_dir, addon_name, addon_dir) from an extracted master zip."""
    root = Path(master_root)
    comps = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        ini = d / "modinfo.ini"
        if not ini.is_file():
            continue
        txt = ini.read_text("utf-8-sig", errors="replace")
        addon = any(l.strip().lower().startswith("addonfor=") for l in txt.splitlines())
        comps.append((d.name, d, addon))
    assert comps, f"no modinfo.ini components under {root}"
    main = next((c for c in comps if not c[2]), None)
    addon = next((c for c in comps if c[2]), None)
    assert main, "master has no main component"
    return main[0], main[1], (addon[0] if addon else None), (addon[1] if addon else None)


def master_character_tokens(main_dir):
    """Detect master-character texture folder names (e.g. 'Shu') from native paths."""
    tokens = set()
    for p in Path(main_dir).rglob("*"):
        if p.is_file() and "Character" in p.parts and "ch" in p.parts:
            i = p.parts.index("ch")
            if i + 1 < len(p.parts):
                x = p.parts[i + 1]
                if x not in ("cha0", "cha1", "cha2", "cha3", "cha4", "cha5", "cha6") and "." not in x:
                    tokens.add(x)
    return tokens


def classify_slot(slot, sub, base="cha0"):
    if sub == "00" and slot in (f"{base}00", f"{base}01", f"{base}02", f"{base}03"):
        return "body"
    if (slot == f"{base}00" and sub in ("10", "13")) or (slot == f"{base}05" and sub == "10"):
        return "face"
    if slot == f"{base}00" and sub == "20":
        return "hair"
    return None


def stage_package(prep_dir, master_root, pkg_root, name, addon_name=None, version="0.2-RC2",
                  description=None, author="Universal toolkit", preview_png=None, master_main_dir=None,
                  master_addon_dir=None, slot="cha0"):
    prep = Path(prep_dir); pkg_root = ensure_dir(pkg_root)
    if master_main_dir is not None:
        master_main = Path(master_main_dir); master_name = master_main.name
        master_addon = Path(master_addon_dir) if master_addon_dir is not None else None
        master_addon_name = master_addon.name if master_addon else None
    else:
        master_name, master_main, master_addon_name, master_addon = find_master_components(master_root)
    meta = read_json(prep / "prepared.json")
    prefix = meta["prefix"]
    addon_name = addon_name or f"{name} (LILTOON)"
    tokens = sorted(master_character_tokens(master_main))
    main_dir = pkg_root / name; addon_dir = pkg_root / addon_name
    for d in (main_dir, addon_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    gen = {
        "mesh": {k: prep / "mesh_out" / f"cha000_{c}" / f"cha000_{c}{MESH_SUFFIX}" for k, c in
                 (("body", "00"), ("face", "10"), ("hair", "20"))},
        "mdf": {("base", k): prep / "mdf_out" / f"base_{k}{MDF_SUFFIX}" for k in ("body", "face", "hair")},
    }
    for k in ("body", "face", "hair"):
        gen["mdf"][("lil", k)] = prep / "mdf_out" / f"lil_{k}{MDF_SUFFIX}"
        assert gen["mesh"][k].is_file(), gen["mesh"][k]
        assert gen["mdf"][("base", k)].is_file() and gen["mdf"][("lil", k)].is_file()
    manifest = dict(files=[], generated=[], placeholders=[], textures=[], chains_omitted=[], skeletons=[],
                    master=master_name, master_addon=master_addon_name, prefix=prefix)

    def add_file(comp, base, rel):
        f = base / rel
        manifest["files"].append(dict(component=comp, rel=rel.as_posix(), size=f.stat().st_size, sha256=sha_file(f)))

    def sha_file(p):
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    def copy_master_tree(comp, src_root, dst_root, mode):
        for f in sorted(p for p in Path(src_root).rglob("*") if p.is_file()):
            rel = f.relative_to(src_root)
            if rel.parts[0] != "natives":
                if rel.parts[0] == "reframework":
                    dst = dst_root / rel; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(f, dst); add_file(comp, dst_root, rel)
                continue  # modinfo / preview png / readme handled separately
            if "MasterMaterial" in rel.parts:
                dst = dst_root / rel; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(f, dst); add_file(comp, dst_root, rel); continue
            after = Path(*rel.parts[2:])
            if after.parts[0] == "_Chainsaw" and len(after.parts) > 3 and after.parts[2] == "ch" and after.parts[3] not in [f"cha{i}" for i in range(7)]:
                continue  # master character texture dir
            # slot/sub classification: .../ch/cha0/<slot>/<sub>/<file>
            parts = after.parts
            try:
                ci = parts.index("ch")
                slot_dir, sub = parts[ci + 2], parts[ci + 3]
            except Exception:
                slot_dir = sub = None
            name_l = f.name.lower()
            if ".chain." in name_l:
                manifest["chains_omitted"].append(dict(component=comp, rel=rel.as_posix(), sha256=sha_file(f)))
                continue
            if ".skeleton." in name_l:
                dst = dst_root / rel; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(f, dst); add_file(comp, dst_root, rel)
                manifest["skeletons"].append(dict(component=comp, rel=rel.as_posix(), sha256=sha_file(f)))
                continue
            kind = classify_slot(slot_dir, sub, slot) if slot_dir else None
            if ".mesh." in name_l:
                if kind:
                    dst = dst_root / rel; dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(gen["mesh"][kind], dst); add_file(comp, dst_root, rel)
                    manifest["generated"].append(dict(component=comp, rel=rel.as_posix(), kind=kind, type="mesh", sha256=sha_file(dst)))
                else:
                    dst = dst_root / rel; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(f, dst); add_file(comp, dst_root, rel)
                    manifest["placeholders"].append(dict(component=comp, rel=rel.as_posix(), kind="mesh"))
                continue
            if ".mdf2." in name_l:
                if kind:
                    dst = dst_root / rel; dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(gen["mdf"][(mode, kind)], dst); add_file(comp, dst_root, rel)
                    manifest["generated"].append(dict(component=comp, rel=rel.as_posix(), kind=kind, type="mdf", mode=mode, sha256=sha_file(dst)))
                else:
                    dst = dst_root / rel; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(f, dst); add_file(comp, dst_root, rel)
                    manifest["placeholders"].append(dict(component=comp, rel=rel.as_posix(), kind="mdf"))
                continue
            raise RuntimeError(f"unclassified master native file: {rel.as_posix()}")

    copy_master_tree("main", master_main, main_dir, "base")
    if master_addon is not None:
        copy_master_tree("addon", master_addon, addon_dir, "lil")
    # generated textures into main component
    tex_root_rel = Path("natives/STM") / meta["tex_rel_dir"]
    tdir = main_dir / tex_root_rel; tdir.mkdir(parents=True, exist_ok=True)
    for t in read_json(prep / "texture_conversion.json"):
        src = prep / "tex_out" / t["tex"]; dst = tdir / t["tex"]; shutil.copyfile(src, dst)
        assert sha_file(dst) == t["tex_sha256"]
        manifest["textures"].append(dict(rel=(tex_root_rel / t["tex"]).as_posix(), bytes=dst.stat().st_size, sha256=t["tex_sha256"], key=t["key"]))
    # preview + modinfo
    if preview_png is None:
        buf = io.BytesIO(); Image.new("RGB", (256, 256), (44, 50, 62)).save(buf, "PNG"); preview_bytes = buf.getvalue()
    else:
        preview_bytes = Path(preview_png).read_bytes() if isinstance(preview_png, (str, Path)) else bytes(preview_png)
    for comp, d, is_addon in [("main", main_dir, False), ("addon", addon_dir, True)]:
        (d / "preview.png").write_bytes(preview_bytes)
        add_file(comp, d, Path("preview.png"))
    desc = description or f"Replace Leon (cha0) with {meta.get('model_name') or prefix}. Static body/face/hair; optional LILTOON addon."
    (main_dir / "modinfo.ini").write_text("\n".join([
        f"name={name}", f"version={version}", f"description={desc}",
        "screenshot=preview.png", f"author={author}", "category=character", ""]), encoding="utf-8")
    (addon_dir / "modinfo.ini").write_text("\n".join([
        f"name={addon_name}", f"version={version}",
        f"description=Anime LILTOON material override for {name}. Requires REFramework and the main mod.",
        "screenshot=preview.png", f"author={author}", "category=character", f"addonfor={name}", ""]), encoding="utf-8")
    for comp, d in [("main", main_dir), ("addon", addon_dir)]:
        add_file(comp, d, Path("modinfo.ini"))
    # validation: master-character leftovers & unresolved texture refs
    bad = []
    for comp, d in [("main", main_dir), ("addon", addon_dir)]:
        for p in d.rglob("*"):
            if not p.is_file():
                continue
            for tok in tokens:
                if tok in p.relative_to(d).as_posix():
                    bad.append((comp, p.name, tok))
        for mf in (d / "natives/STM").rglob("*.mdf2.32") if (d / "natives/STM").exists() else []:
            b = mf.read_bytes()
            txt = b.decode("utf-16le", "ignore")
            for tok in tokens:
                if tok in txt:
                    bad.append((comp, mf.name, tok))
    assert not bad, bad[:6]
    unresolved = []
    pat = re.compile(r"_Chainsaw/Character/ch/" + re.escape(prefix) + r"/[A-Za-z0-9_]+\.tex")
    for comp, d in [("main", main_dir), ("addon", addon_dir)]:
        for mf in (d / "natives/STM").rglob("*.mdf2.32"):
            txt = mf.read_bytes().decode("utf-16le", "ignore")
            for mm in pat.finditer(txt):
                disk = main_dir / "natives/STM" / (mm.group(0) + ".143221013")
                if not disk.is_file():
                    unresolved.append((comp, mf.name, mm.group(0)))
    assert not unresolved, unresolved[:6]
    manifest["chains_omitted_count"] = len(manifest["chains_omitted"])
    manifest.update(component_dirs=dict(main=name, addon=addon_name), master_tokens=tokens)
    write_json(prep / "package_stage_manifest.json", manifest)
    print(f"[package] staged main={sum(1 for x in manifest['files'] if x['component']=='main')} addon="
          f"{sum(1 for x in manifest['files'] if x['component']=='addon')} textures={len(manifest['textures'])} "
          f"placeholders={len(manifest['placeholders'])}")
    return manifest


def zip_package(pkg_root, name, addon_name, zip_path):
    pkg_root = Path(pkg_root); zip_path = Path(zip_path); zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for top in (name, addon_name):
            d = pkg_root / top
            for p in sorted(d.rglob("*")):
                if p.is_file():
                    z.write(p, f"{top}/{p.relative_to(d).as_posix()}")
    return zip_path


def audit_zip(zip_path, pkg_root, name, addon_name, prep_dir=None, installed_ini=None, prefix=None):
    zip_path = Path(zip_path); pkg_root = Path(pkg_root)
    meta = read_json(Path(prep_dir) / "prepared.json") if prep_dir else None
    prefix = prefix or (meta["prefix"] if meta else None)
    tokens = (meta or {}).get("_master_tokens") or []
    def sha(b):
        return hashlib.sha256(b).hexdigest()
    out = {"zip": str(zip_path), "sha256": sha256_file(zip_path), "bytes": zip_path.stat().st_size}
    with zipfile.ZipFile(zip_path) as z:
        assert z.testzip() is None
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        tops = Counter(n.split("/")[0] for n in names)
        out["fileCount"] = len(names); out["topDirs"] = dict(tops)
        assert set(tops) == {name, addon_name}, tops
        if tokens:
            assert not any(tok in n for n in names for tok in tokens), [n for n in names if any(tok in n for tok in tokens)][:5]
        assert not any(".chain" in n.lower() for n in names)
        assert not any(n.lower().endswith((".dll", ".exe")) for n in names)
        out["extCounts"] = dict(Counter("".join(Path(n).suffixes) for n in names))
        runtime = []; comp_runtime = defaultdict(list)
        for n in names:
            p = Path(n); rel = p.parts[1:]
            if rel[0] in ("modinfo.ini", "preview.png") or rel[0].lower().endswith((".png", ".jpg", ".txt")):
                continue
            runtime.append(n); comp_runtime[p.parts[0]].append("/".join(rel).lower())
        out["runtimeCount"] = len(runtime); out["componentRuntimeCounts"] = {k: len(v) for k, v in comp_runtime.items()}
        mdf_count = 0; missing = set(); lil_refs = 0; fallback = 0; tex_refs = set()
        norm = {n.lower() for n in names}
        pat = re.compile(r"_Chainsaw/Character/ch/" + re.escape(prefix or "") + r"/[A-Za-z0-9_]+\.tex")
        for n in names:
            if not n.lower().endswith(".mdf2.32"):
                continue
            mdf_count += 1
            txt = z.read(n).decode("utf-16le", "ignore")
            if "LIL_Toon_RE4.mmtr" in txt: lil_refs += 1
            else: fallback += 1
            for mm in pat.finditer(txt):
                tex_refs.add(mm.group(0))
                want = f"{name.lower()}/natives/stm/{mm.group(0).lower()}.143221013"
                if want not in norm:
                    missing.add(mm.group(0))
        out.update(mdfCount=mdf_count, mdfLilCount=lil_refs, mdfFallbackCount=fallback,
                   missingTextureRefs=sorted(missing), uniqueTextureRefs=len(tex_refs))
        assert not missing, sorted(missing)[:6]
        out["modinfo"] = {t: z.read(t + "/modinfo.ini").decode("utf-8") for t in set(tops)}
        assert f"addonfor={name}" in out["modinfo"][addon_name]
        # every archived file byte-identical to staged files
        bad = [n for n in names if z.read(n) != (pkg_root / n).read_bytes()]
        assert not bad, bad[:5]
        out["allArchiveFilesMatchStage"] = True
    if installed_ini and Path(installed_ini).is_file():
        secs = []; cur = None
        for line in Path(installed_ini).read_text("utf-8-sig", errors="replace").splitlines():
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                cur = {"name": s[1:-1], "files": []}; secs.append(cur)
            elif s.lower().startswith("file=") and cur is not None:
                cur["files"].append(s[5:].strip().replace("\\", "/").lower())
        rt = {n.split("/", 1)[1].lower() for n in runtime}
        conf = {sec["name"]: len(set(sec["files"]) & rt) for sec in secs if set(sec["files"]) & rt}
        out["installedIniSections"] = [s["name"] for s in secs]
        out["conflictsComputed"] = conf
    if prep_dir:
        prep = Path(prep_dir)
        for f in ("mesh_build_report.json", "texture_conversion.json", "uv_regression.json"):
            if (prep / f).is_file():
                out[f.replace(".json", "")] = read_json(prep / f)
    write_json(Path(prep_dir) / "final_zip_audit.json" if prep_dir else zip_path.with_suffix(".audit.json"), out)
    print(f"[audit] OK {zip_path.name} {out['bytes']} bytes, {out['fileCount']} files, mdf={out['mdfCount']} "
          f"(lil={out['mdfLilCount']}), runtime={out['runtimeCount']}")
    return out
