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
from . import chain_gen
from .cutscene_guard import write_cutscene_guard_addon
from .slots import (SLOT_BY_TARGET, chain_canonical, chain_rel, classify_slot as _classify_slot,
                    mesh_rel, normalize_slot, resolve_slot, slot_base)

MESH_SUFFIX = ".mesh.221108797"
MDF_SUFFIX = ".mdf2.32"


def _chain_out_name(slot, kind):
    return chain_canonical(slot, kind) + ".chain.53"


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


def classify_slot(slot_dir, sub, slot="cha0"):
    """Classify a master native path; ``slot`` is the target chaN slot."""
    return _classify_slot(slot_dir, sub, slot)


def stage_package(prep_dir, master_root, pkg_root, name, addon_name=None, version="0.2-RC2",
                  description=None, author="Universal toolkit", preview_png=None, master_main_dir=None,
                  master_addon_dir=None, slot="cha0", cutscene_guard=False):
    prep = Path(prep_dir); pkg_root = ensure_dir(pkg_root)
    if master_main_dir is not None:
        master_main = Path(master_main_dir); master_name = master_main.name
        master_addon = Path(master_addon_dir) if master_addon_dir is not None else None
        master_addon_name = master_addon.name if master_addon else None
    else:
        master_name, master_main, master_addon_name, master_addon = find_master_components(master_root)
    meta = read_json(prep / "prepared.json")
    prefix = meta["prefix"]
    slot = normalize_slot(slot or meta.get("slot") or "cha0")
    addon_name = addon_name or f"{name} (LILTOON)"
    tokens = sorted(master_character_tokens(master_main))
    main_dir = pkg_root / name; addon_dir = pkg_root / addon_name
    for d in (main_dir, addon_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    sb = slot_base(slot)
    gen = {
        "mesh": {k: prep / "mesh_out" / f"{sb}_{c}" / f"{sb}_{c}{MESH_SUFFIX}" for k, c in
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
            kind = _classify_slot(slot_dir, sub, slot) if slot_dir else None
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

    # ---- generated .chain.53 files (body/hair physics + slot sync copies)
    physics_meta = meta.get("physics") or {}
    physics_on = bool(physics_meta.get("enabled"))
    manifest["chains_generated"] = []
    if physics_on:
        chain_out = prep / "chain_out"
        base_rel = Path("natives/STM/_Chainsaw/Character/ch") / slot
        primary_body_name = _chain_out_name(slot, "body")
        primary_hair_name = _chain_out_name(slot, "hair")
        body_src = chain_out / primary_body_name
        hair_src = chain_out / primary_hair_name
        # backward compatibility with older prepared trees using canonical cha000_* names
        if not body_src.is_file() and (chain_out / "cha000_00.chain.53").is_file():
            body_src = chain_out / "cha000_00.chain.53"
        if not hair_src.is_file() and (chain_out / "cha000_20.chain.53").is_file():
            hair_src = chain_out / "cha000_20.chain.53"

        def put_chain(src, rel, role):
            dst = main_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            blob = dst.read_bytes()
            doc = chain_gen.parse_chain_bytes(blob)
            add_file("main", main_dir, rel)
            manifest["generated"].append(dict(component="main", rel=rel.as_posix(), kind="chain",
                                              role=role, sha256=sha_file(dst),
                                              groups=len(doc["groups"]), links=len(doc["links"]),
                                              collisions=len(doc["collisions"])))
            manifest["chains_generated"].append(dict(component="main", rel=rel.as_posix(), role=role,
                                                     sha256=sha_file(dst), bytes=dst.stat().st_size))

        # Discover every sync chain file that exists in the master for this slot; the
        # packer regenerates the same relative paths instead of hard-coding a slot list.
        sync_rels = []
        for root in (master_main, master_addon):
            if root is None or not Path(root).is_dir():
                continue
            for p in Path(root).rglob("*.chain.53"):
                rel = p.relative_to(root)
                if f"ch/{slot}/" not in rel.as_posix() and "ch\\" + slot + "\\" not in str(rel):
                    continue
                if rel not in sync_rels:
                    sync_rels.append(rel)

        if body_src.is_file():
            put_chain(body_src, Path(chain_rel(slot, "body")), "body")
            for rel in sorted(sync_rels, key=lambda p: p.as_posix()):
                nm = rel.name.lower()
                if nm.endswith("_00.chain.53") and nm != primary_body_name.lower():
                    put_chain(body_src, rel, f"body_sync_{rel.stem}")
        if hair_src.is_file():
            put_chain(hair_src, Path(chain_rel(slot, "hair")), "hair")
            for rel in sorted(sync_rels, key=lambda p: p.as_posix()):
                nm = rel.name.lower()
                if nm.endswith("_20.chain.53") and nm != primary_hair_name.lower():
                    put_chain(hair_src, rel, f"hair_sync_{rel.stem}")
        # ensure canonical body/hair exist
        if not (main_dir / chain_rel(slot, "body")).is_file():
            raise RuntimeError("physics enabled but generated body chain file is missing")
        if not (main_dir / chain_rel(slot, "hair")).is_file():
            raise RuntimeError("physics enabled but generated hair chain file is missing")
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
    desc = description or f"Replace {slot} with {meta.get('model_name') or prefix}. Static body/face/hair; optional LILTOON addon."
    (main_dir / "modinfo.ini").write_text("\n".join([
        f"name={name}", f"version={version}", f"description={desc}",
        "screenshot=preview.png", f"author={author}", "category=character", ""]), encoding="utf-8")
    (addon_dir / "modinfo.ini").write_text("\n".join([
        f"name={addon_name}", f"version={version}",
        f"description=Anime LILTOON material override for {name}. Requires REFramework and the main mod.",
        "screenshot=preview.png", f"author={author}", "category=character", f"addonfor={name}", ""]), encoding="utf-8")
    for comp, d in [("main", main_dir), ("addon", addon_dir)]:
        add_file(comp, d, Path("modinfo.ini"))
    # optional cutscene-guard addon (generic Cutscene_Neck / Cutscene_Feet Lua)
    guard_name = None
    guard_dir = None
    if cutscene_guard:
        guard_name = f"{name} (Cutscene Guard)"
        guard_dir = pkg_root / guard_name
        if guard_dir.exists():
            shutil.rmtree(guard_dir)
        scale = float(physics_meta.get("collision_scale", 1.0)) if physics_on else 1.0
        ginfo = write_cutscene_guard_addon(guard_dir, name, version, author, preview_bytes,
                                           physics_plan=physics_meta, height_scale=scale,
                                           sole_probes=meta.get("foot_sole_probes"),
                                           lock_per_cutscene=True)
        for rel in ginfo["files"]:
            add_file("guard", guard_dir, Path(rel))
        manifest["cutscene_guard"] = dict(component=guard_name, files=ginfo["files"],
                                          has_measured_probes=ginfo.get("has_measured_probes", False),
                                          lock_per_cutscene=ginfo.get("lock_per_cutscene", True))
    # validation: master-character leftovers & unresolved texture refs
    comp_dirs = [("main", main_dir), ("addon", addon_dir)]
    if guard_dir is not None:
        comp_dirs.append(("guard", guard_dir))
    bad = []
    for comp, d in comp_dirs:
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
    manifest["chains_generated_count"] = len(manifest.get("chains_generated", []))
    comp_dirs_out = dict(main=name, addon=addon_name)
    if guard_name:
        comp_dirs_out["guard"] = guard_name
    manifest.update(component_dirs=comp_dirs_out, master_tokens=tokens)
    write_json(prep / "package_stage_manifest.json", manifest)
    print(f"[package] staged main={sum(1 for x in manifest['files'] if x['component']=='main')} addon="
          f"{sum(1 for x in manifest['files'] if x['component']=='addon')} "
          f"guard={sum(1 for x in manifest['files'] if x['component']=='guard')} "
          f"textures={len(manifest['textures'])} chains={len(manifest.get('chains_generated', []))} "
          f"placeholders={len(manifest['placeholders'])}")
    return manifest


def zip_package(pkg_root, name, addon_name, zip_path, extra_components=()):
    pkg_root = Path(pkg_root); zip_path = Path(zip_path); zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    tops = [name, addon_name] + [c for c in extra_components if c]
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for top in tops:
            d = pkg_root / top
            assert d.is_dir(), d
            for p in sorted(d.rglob("*")):
                if p.is_file():
                    z.write(p, f"{top}/{p.relative_to(d).as_posix()}")
    return zip_path


def audit_zip(zip_path, pkg_root, name, addon_name, prep_dir=None, installed_ini=None, prefix=None,
              extra_addons=(), slot="cha0"):
    zip_path = Path(zip_path); pkg_root = Path(pkg_root)
    meta = read_json(Path(prep_dir) / "prepared.json") if prep_dir else None
    prefix = prefix or (meta["prefix"] if meta else None)
    slot = normalize_slot(slot or (meta.get("slot") if meta else None) or "cha0")
    tokens = (meta or {}).get("_master_tokens") or []
    extra_addons = [x for x in extra_addons if x]
    physics_on = bool(meta and (meta.get("physics") or {}).get("enabled"))
    def sha(b):
        return hashlib.sha256(b).hexdigest()
    out = {"zip": str(zip_path), "sha256": sha256_file(zip_path), "bytes": zip_path.stat().st_size}
    with zipfile.ZipFile(zip_path) as z:
        assert z.testzip() is None
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        tops = Counter(n.split("/")[0] for n in names)
        out["fileCount"] = len(names); out["topDirs"] = dict(tops)
        assert set(tops) == {name, addon_name, *extra_addons}, tops
        if tokens:
            assert not any(tok in n for n in names for tok in tokens), [n for n in names if any(tok in n for tok in tokens)][:5]
        chain_names = sorted(n for n in names if ".chain." in n.lower())
        out["chainFiles"] = chain_names
        if physics_on:
            want_body_rel = chain_rel(slot, "body")
            want_hair_rel = chain_rel(slot, "hair")
            want_body = f"{name}/{want_body_rel}"
            want_hair = f"{name}/{want_hair_rel}"
            assert want_body in names, want_body
            assert want_hair in names, want_hair
            body_blob = z.read(want_body); hair_blob = z.read(want_hair)
            primary_b = Path(want_body_rel).name.lower()
            primary_h = Path(want_hair_rel).name.lower()
            chain_summary = {}
            for rel in chain_names:
                if not rel.startswith(name + "/"):
                    continue
                blob = z.read(rel)
                doc = chain_gen.parse_chain_bytes(blob)
                hd = doc["header"]
                assert hd["chainGroupCount"] == len(doc["groups"])
                assert hd["chainSettingsCount"] == len(doc["settings"])
                assert hd["chainModelCollisionCount"] == len(doc["collisions"])
                assert hd["chainLinkCount"] == len(doc["links"])
                chain_summary[rel.split("/", 1)[1]] = dict(
                    sha256=sha(blob), bytes=len(blob), groups=len(doc["groups"]),
                    settings=len(doc["settings"]), collisions=len(doc["collisions"]),
                    links=len(doc["links"]))
                # every slot sync copy must be byte-identical to its canonical file
                base = Path(rel).name.lower()
                if base.endswith("_00.chain.53") and base != primary_b:
                    assert blob == body_blob, f"body slot sync mismatch: {rel}"
                if base.endswith("_20.chain.53") and base != primary_h:
                    assert blob == hair_blob, f"hair slot sync mismatch: {rel}"
            out["chainSummary"] = chain_summary
            for extra in extra_addons:
                hashes = [z.read(f"{extra}/reframework/autorun/Cutscene_Neck.lua"),
                          z.read(f"{extra}/reframework/autorun/Cutscene_Feet.lua")]
                assert all(len(h) > 1000 for h in hashes)
        else:
            assert not chain_names, chain_names[:4]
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
        for extra in extra_addons:
            assert f"addonfor={name}" in out["modinfo"][extra], extra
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
