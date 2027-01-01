"""Blender script: generate base + LIL_TOON `.mdf2.32` material files from master MDF templates.

Usage: blender -b --python-exit-code 1 -P toolkit/re4r/bl_build_mdfs.py -- <prep_dir> <master_main> <master_addon> <out_dir> <template_info.json>
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\tools\blender\portable\scripts\addons")
from RE_Mesh_Editor.modules.mdf.file_re_mdf import readMDF, writeMDF, MDFFile

# Work around the RE Mesh Editor v0.66 writer bug: when an MDF has no GPBF entries,
# MDFFile.write seeks to each material's stale GPUBufferOffset before writing the string
# table. Setting GPUBufferOffset to the recalculated string-table start fixes the seek.
_orig_recalc = MDFFile.recalculateHashesAndOffsets
def _fixed_recalc(self, version):
    _orig_recalc(self, version)
    if self.materialList and all(len(m.gpbfBufferNameList) == 0 for m in self.materialList):
        string_start = min(m.matNameOffset for m in self.materialList)
        for m in self.materialList:
            m.GPUBufferOffset = string_start
MDFFile.recalculateHashesAndOffsets = _fixed_recalc

TEMPLATE_RELS = {
    "body": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32",
    "face": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mdf2.32",
    "hair": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mdf2.32",
}


def sha_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_mdf(template_path, template_material_index, specs, out_path, forbidden_tokens):
    tmpl = readMDF(str(template_path))
    base_mat = tmpl.materialList[template_material_index]
    out = MDFFile()
    out.fileVersion = tmpl.fileVersion
    out.Header = copy.deepcopy(tmpl.Header)
    out.materialList = []
    for spec in specs:
        m = copy.deepcopy(base_mat)
        m.materialName = spec["name"]
        tx = spec["tex_rel"]
        found_base = False
        for t in m.textureList:
            if t.textureType == "BaseDielectricMap":
                t.texturePath = tx; found_base = True
            elif t.textureType == "EmissiveMap":
                t.texturePath = tx
        assert found_base, spec
        assert all(tok not in (t.texturePath or "") for t in m.textureList for tok in forbidden_tokens), [t.texturePath for t in m.textureList]
        assert all(tok not in m.mmtrPath for tok in forbidden_tokens)
        out.materialList.append(m)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    writeMDF(out, str(out_path))
    chk = readMDF(str(out_path))
    assert len(chk.materialList) == len(specs), (len(chk.materialList), len(specs))
    for m, sp in zip(chk.materialList, specs):
        assert m.materialName == sp["name"], (m.materialName, sp["name"])
        assert all(tok not in m.mmtrPath for tok in forbidden_tokens)
        texd = {t.textureType: t.texturePath for t in m.textureList}
        assert texd["BaseDielectricMap"] == sp["tex_rel"], (m.materialName, texd["BaseDielectricMap"], sp["tex_rel"])
        if "EmissiveMap" in texd:
            assert texd["EmissiveMap"] == sp["tex_rel"]
        assert all(tok not in (v or "") for v in texd.values() for tok in forbidden_tokens)
    return out_path


def master_character_tokens(*roots):
    """Master-character asset folder names under `Character/ch/<name>/` (derived, never hard-coded)."""
    tokens = set()
    for root in roots:
        for p in Path(root).rglob("*"):
            if p.is_file() and "Character" in p.parts and "ch" in p.parts:
                i = p.parts.index("ch")
                if i + 1 < len(p.parts):
                    x = p.parts[i + 1]
                    if x not in tuple(f"cha{k}" for k in range(7)) and "." not in x:
                        tokens.add(x)
    return sorted(tokens)


def main(prep_dir, master_main, master_addon, out_dir, template_info_json):
    prep = Path(prep_dir); out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    meta = json.loads((prep / "prepared.json").read_text("utf-8"))
    tpl_info = json.loads(Path(template_info_json).read_text("utf-8"))
    templates = meta["kinds"]
    # face template material index: the template material matching the master's face-skin material name
    face_idx = len(tpl_info["mdfs"]["face"]) - 1
    fname = tpl_info.get("face_material_name")
    for rec in tpl_info["mdfs"]["face"]:
        if rec["name"] == fname:
            face_idx = rec["index"]
    idx_by_kind = {"body": 0, "face": face_idx, "hair": 0}
    # forbidden tokens = master character asset names (never leak master character names into outputs)
    forbidden = master_character_tokens(master_main, master_addon)
    report = {"mdfs": [], "template_material_index": idx_by_kind, "forbidden_tokens": forbidden}
    for mode, root in [("base", Path(master_main)), ("lil", Path(master_addon))]:
        for kind in ("body", "face", "hair"):
            specs = [dict(name=sp["name"], tex_rel=sp["tex_rel"]) for sp in templates[kind]["submeshes"]]
            outp = out_dir / f"{mode}_{kind}.mdf2.32"
            make_mdf(root / TEMPLATE_RELS[kind], idx_by_kind[kind], specs, outp, forbidden)
            report["mdfs"].append(dict(mode=mode, kind=kind, template=str(root / TEMPLATE_RELS[kind]),
                                       templateMaterialIndex=idx_by_kind[kind], materials=len(specs),
                                       output=str(outp), bytes=outp.stat().st_size, sha256=sha_file(outp)))
            print(f"[mdfs] {mode} {kind}: {len(specs)} materials, {outp.stat().st_size} bytes")
    (prep / "mdf_build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print("[mdfs] BUILD OK")


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    main(argv[0], argv[1], argv[2], argv[3], argv[4])
