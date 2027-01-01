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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from toolkit.re4r.slots import mdf_rel, normalize_slot  # noqa: E402

TEMPLATE_RELS = {}


def sha_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# Timeless Nascence / Repi / Shinano / Chaos verified anti-dirty LIL shadow palette & anti-plastic locks
# (1,619/1,619 LIL/LIL2 instances share identical shadow triple, MatCap=0, Backlight=0, and 2-state RimColor).
LIL_SHADOW_PRESETS = {
    "pink": {
        "LIL_ShadowColor": [1.0, 0.9104, 0.9189, 1.0],
        "LIL_Shadow2ndColor": [0.9623, 0.9123, 0.9491, 1.0],
        "LIL_ShadowBorderColor": [1.0, 0.7882, 0.8542, 1.0],
    },
    "neutral": {
        "LIL_ShadowColor": [0.9, 0.9, 0.92, 1.0],
        "LIL_Shadow2ndColor": [0.84, 0.85, 0.9, 1.0],
        "LIL_ShadowBorderColor": [0.95, 0.95, 0.97, 1.0],
    },
}

LIL_RIM_FACE_OFF = [0.0, 0.0, 0.0, 0.0]
LIL_RIM_BODY_GRAY = [0.5849, 0.5849, 0.5849, 0.6]

LIL_ANTI_PLASTIC_LOCKS = {
    "LIL_MatCapColor": [0.0, 0.0, 0.0, 0.0],
    "LIL_BacklightColor": [0.0, 0.0, 0.0, 0.0],
    # lilToon2 optional scalar locks (applied only when present in template mmtr)
    "LIL_ApplySpecular": [0.0],
    "LIL_ApplyReflection": [0.0],
    "LIL_Metallic": [0.0],
    "LIL_Smoothness": [0.0],
    "LIL_MatCapMainStrength": [0.0],
}

_FACE_RIM_OFF_TOKENS = ("face", "neck", "ear", "sclera", "eyewhite", "head", "mouth", "teeth", "tongue", "眉", "唇", "齿", "脸", "颈")
_GLOW_EMISSIVE_TOKENS = ("halo", "光环", "光環", "光輪", "wings&halo", "emissive", "glow", "neon", "自发光")


def is_face_rim_off_material(kind: str, material_name: str) -> bool:
    """Ryouka 2-state RimColor rule: face/neck/ear/sclera = 0 (clean face), body/hair/cloth = gray."""
    if kind == "face":
        return True
    low = (material_name or "").lower()
    return any(tok in low for tok in _FACE_RIM_OFF_TOKENS)


def is_glow_emissive_material(material_name: str) -> bool:
    low = (material_name or "").lower()
    return any(tok in low for tok in _GLOW_EMISSIVE_TOKENS)


def apply_lil_invariants(props: dict, kind: str, material_name: str, shadow_preset: dict,
                         rim_mode: str = "two_state") -> dict:
    """Apply verified Ryouka LILTOON invariants to a material property dict in-place.

    Returns a compact summary of applied overrides.
    """
    applied = {}
    for pname, vals in shadow_preset.items():
        if pname in props:
            props[pname].propValue = list(vals)
            applied[pname] = list(vals)
        else:
            raise RuntimeError(f"LIL shadow property {pname} missing in template material")
    for pname, vals in LIL_ANTI_PLASTIC_LOCKS.items():
        if pname in props:
            cur = props[pname].propValue
            props[pname].propValue = list(vals) if isinstance(cur, (list, tuple)) else float(vals[0])
            applied[pname] = list(vals)
    if rim_mode == "two_state" and "LIL_RimColor" in props:
        rim_val = LIL_RIM_FACE_OFF if is_face_rim_off_material(kind, material_name) else LIL_RIM_BODY_GRAY
        props["LIL_RimColor"].propValue = list(rim_val)
        applied["LIL_RimColor"] = list(rim_val)
    if is_glow_emissive_material(material_name):
        if "LIL_Light" in props:
            props["LIL_Light"].propValue = [0.72, 1.15, 1.0, 1.0]
            applied["LIL_Light"] = [0.72, 1.15, 1.0, 1.0]
        if "LIL_RimColor" in props:
            props["LIL_RimColor"].propValue = [1.0, 0.90, 0.62, 0.85]
            applied["LIL_RimColor"] = [1.0, 0.90, 0.62, 0.85]
    return applied


def make_mdf(template_path, template_material_index, specs, out_path, forbidden_tokens,
             shadow_preset=None, kind="body", rim_mode="two_state"):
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
        if shadow_preset:
            props = m.getPropertyDict()
            apply_lil_invariants(props, kind=kind, material_name=spec["name"],
                                 shadow_preset=shadow_preset, rim_mode=rim_mode)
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


def main(prep_dir, master_main, master_addon, out_dir, template_info_json, liltoon_shadow="pink", slot=None):
    prep = Path(prep_dir); out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    slot = normalize_slot(slot or (json.loads(Path(template_info_json).read_text("utf-8")).get("slot")) or "cha0")
    template_rels = {kind: mdf_rel(slot, kind) for kind in ("body", "face", "hair")}
    if liltoon_shadow not in LIL_SHADOW_PRESETS:
        raise ValueError(f"unknown liltoon shadow preset {liltoon_shadow!r}")
    shadow_preset = LIL_SHADOW_PRESETS[liltoon_shadow]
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
    report = {"slot": slot, "mdfs": [], "template_material_index": idx_by_kind, "forbidden_tokens": forbidden,
              "liltoon_shadow_preset": liltoon_shadow, "liltoon_shadow_values": shadow_preset}
    for mode, root in [("base", Path(master_main)), ("lil", Path(master_addon))]:
        for kind in ("body", "face", "hair"):
            specs = [dict(name=sp["name"], tex_rel=sp["tex_rel"]) for sp in templates[kind]["submeshes"]]
            outp = out_dir / f"{mode}_{kind}.mdf2.32"
            make_mdf(root / template_rels[kind], idx_by_kind[kind], specs, outp, forbidden,
                     shadow_preset=shadow_preset if mode == "lil" else None,
                     kind=kind, rim_mode="two_state")
            report["mdfs"].append(dict(mode=mode, kind=kind, template=str(root / template_rels[kind]),
                                       templateMaterialIndex=idx_by_kind[kind], materials=len(specs),
                                       output=str(outp), bytes=outp.stat().st_size, sha256=sha_file(outp)))
            print(f"[mdfs] {mode} {kind}: {len(specs)} materials, {outp.stat().st_size} bytes")
    (prep / "mdf_build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print("[mdfs] BUILD OK")


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    main(argv[0], argv[1], argv[2], argv[3], argv[4],
         argv[5] if len(argv) > 5 else "pink", argv[6] if len(argv) > 6 else None)
