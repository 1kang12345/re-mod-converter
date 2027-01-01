"""System-Python preparation for the RE4R backend: maps source weights to target template bone
names, builds the three submesh groups (body/face/hair) from automatic part classification,
generates texture PNGs (with translucent strategies) and runs the UV-convention regression check.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np
from PIL import Image

from ..common.adaptive_rig import texture_for_material
from ..common.io_utils import ensure_dir, read_json, write_json
from ..common.source import canonical_role

FINGER_NAME = {"thumb": "Thumb", "index": "Index", "middle": "Middle", "ring": "Ring", "little": "Pinky"}


def role_to_template(raw_role):
    """Map a RE4R assistant role name to the RE4R template skeleton bone name."""
    r = raw_role
    if r in ("hips", "waist"):
        return "Hip"
    if r == "spine_0":
        return "Spine_0"
    if r == "spine_1":
        return "Spine_1"
    if r in ("neck_0", "neck", "neck_1"):
        return "Neck_0"
    if r == "head":
        return "Head"
    m = re.match(r"^([lr])_(arm|leg)_(clavicle|humerus|radius|wrist|femur|tibia|ankle|ball)$", r or "")
    if m:
        side = m.group(1).upper()
        part = {"clavicle": "Shoulder", "humerus": "UpperArm", "radius": "Forearm", "wrist": "Hand",
                "femur": "Thigh", "tibia": "Shin", "ankle": "Foot", "ball": "Toe"}[m.group(3)]
        return f"{side}_{part}"
    m = re.match(r"^([lr])_hand_(thumb|index|middle|ring|little)_(\d)$", r or "")
    if m:
        if m.group(2) == "thumb":
            return f"{m.group(1).upper()}_Thumb{int(m.group(3)) + 1}"
        return f"{m.group(1).upper()}_{FINGER_NAME[m.group(2)]}F{int(m.group(3)) + 1}"
    if r == "root":
        return "root"
    return None


def sanitize_key(s):
    out = "".join(ch for ch in (s or "") if ch.isalnum() and ord(ch) < 128)
    return out


def target_weights(source, template_bones, bone_to_name):
    """Aggregate source per-vertex weights onto template bone names (top-4, normalized)."""
    n = len(source.v)
    names = set()
    for i in range(len(source.bones)):
        if bone_to_name.get(i):
            names.add(bone_to_name[i])
    name_list = sorted(names, key=lambda nm: template_bones.get(nm, 10 ** 9))
    name_to_col = {nm: k for k, nm in enumerate(name_list)}
    W = np.zeros((n, len(name_list)), dtype=np.float64)
    for k in range(4):
        col_ids = source.ids[:, k]; col_w = source.weights[:, k]
        for b in np.unique(col_ids[col_w > 0]):
            b = int(b); nm = bone_to_name.get(b)
            if nm is None:
                raise RuntimeError(f"weighted source bone {b} ({source.bones[b]['name']}) has no RE4R template role")
            mask = col_ids == b
            W[mask, name_to_col[nm]] += col_w[mask]
    assert np.allclose(W.sum(1), 1.0, atol=1e-8), float(np.abs(W.sum(1) - 1).max())
    return name_list, W


def top4_rows(W, idx=None):
    sub = W if idx is None else W[idx]
    order = np.argsort(-sub, axis=1, kind="stable")[:, :4]
    ws = np.take_along_axis(sub, order, axis=1)
    ws = ws / ws.sum(1, keepdims=True)
    ws[ws < 1e-7] = 0.0
    ws = ws / ws.sum(1, keepdims=True)
    return order.astype(np.int64), ws


def prepare_re4r(prep_dir, source, rig_result, parts, template_info, prefix, strategies,
                 bg_overrides=None, face_smooth_blend=0.35, model_name=None):
    prep = ensure_dir(prep_dir)
    tex_png = ensure_dir(prep / "tex_png")
    templates = template_info["templates"]
    body_tpl = templates["body"]
    tpl_bones = {b["name"]: b["index"] for b in body_tpl["bones"]}
    pos = rig_result.pos
    normals = rig_result.normals

    # ---- source bone -> template bone name
    bone_to_name = {}
    unmapped = []
    for i, raw in enumerate(source.role_of_bone):
        tn = role_to_template(raw) if raw is not None else None
        if tn is not None and tn in tpl_bones:
            bone_to_name[i] = tn
        elif source.bones[i].get("mass", 0) > 0:
            unmapped.append((i, source.bones[i]["name"], raw))
    if unmapped:
        raise RuntimeError(f"weighted source bones without RE4R template bone: {unmapped[:6]}")
    weighted_bones = sorted(set(int(x) for x in source.ids[source.weights > 0].ravel()))
    missing = [i for i in weighted_bones if i not in bone_to_name]
    if missing:
        raise RuntimeError(f"unmapped weighted source bones: {missing[:8]}")
    name_list, W = target_weights(source, tpl_bones, bone_to_name)

    # ---- texture keys and PNG generation
    texinfo = source.texture_info()
    used_keys = set()
    tex_records = []
    key_of = {}
    for mi, m in enumerate(source.materials):
        strat = strategies.get(mi, "opaque")
        if strat == "skip":
            key_of[mi] = None
            continue
        has_tex = bool(m.get("texture_abs") and Path(m["texture_abs"]).is_file())
        if has_tex:
            base_key = sanitize_key(m["name"]) or sanitize_key(Path(m["tex"]).stem) or f"Mat{mi}"
            key = base_key
            if key in used_keys:
                suffix = 2
                while f"{base_key}{suffix}" in used_keys:
                    suffix += 1
                key = f"{base_key}{suffix}"
            used_keys.add(key)
        else:
            col = [int(round(max(0.0, min(1.0, c)) * 255)) for c in m["diffuse"][:3]]
            base_key = f"Solid{col[0]:02X}{col[1]:02X}{col[2]:02X}"
            key = base_key          # untextured materials with the same diffuse share one solid tile
            if key in used_keys:
                key_of[mi] = key
                continue
            used_keys.add(key)
        key_of[mi] = key
        img = texture_for_material(source, mi, "keep" if strat == "keep" else "opaque",
                                   bg=(bg_overrides or {}).get(mi), texinfo=texinfo)
        if img is None:
            raise RuntimeError(f"texture generation returned None for material {mi}")
        png_path = tex_png / f"{key}.png"
        if img.shape[2] == 4:
            Image.fromarray(img, "RGBA").save(png_path)
        else:
            Image.fromarray(img[:, :, :3], "RGB").save(png_path)
        tex_records.append(dict(key=key, material=mi, material_name=m["name"], strategy=strat,
                                png=str(png_path), width=int(img.shape[1]), height=int(img.shape[0]),
                                mode="RGBA" if img.shape[2] == 4 else "RGB",
                                tex_name=f"{prefix}_{key}.tex",
                                tex_rel=f"_Chainsaw/Character/ch/{prefix}/{prefix}_{key}.tex",
                                source_texture=m.get("tex")))
    # de-duplicate texture records by key (solid colors shared between materials keep one file)
    uniq = {}
    for r in tex_records:
        uniq.setdefault(r["key"], r)
    tex_records = list(uniq.values())

    # ---- geometry groups
    groups = parts["groups"]
    face_mats_all = groups["face"]
    primary_face = max(face_mats_all, key=lambda mi: int(source.materials[mi]["end"] - source.materials[mi]["start"])) if face_mats_all else None
    # anime face normal smoothing (generic: primary face-skin material only)
    smooth_normals = normals.copy()
    face_stats = None
    if primary_face is not None:
        fv = np.unique(source.faces[source.materials[primary_face]["start"]:source.materials[primary_face]["end"]])
        fcenter = pos[fv].mean(0).copy()
        height = float(pos[:, 1].max() - pos[:, 1].min())
        fcenter[2] -= 0.017 * height          # point slightly behind the face centroid
        radial = pos[fv] - fcenter
        radial = radial / np.maximum(np.linalg.norm(radial, axis=1, keepdims=True), 1e-12)
        sm = (1 - face_smooth_blend) * normals[fv] + face_smooth_blend * radial
        sm = sm / np.maximum(np.linalg.norm(sm, axis=1, keepdims=True), 1e-12)
        smooth_normals[fv] = sm
        ang = np.degrees(np.arccos(np.clip((normals[fv] * sm).sum(1), -1, 1)))
        face_stats = dict(material=int(primary_face), name=source.materials[primary_face]["name"],
                          blend=face_smooth_blend, center=fcenter.tolist(),
                          mean_deg=float(ang.mean()), max_deg=float(ang.max()), vertices=int(len(fv)))

    arrays = {}
    out = {"prefix": prefix, "model_name": model_name or source.meta.get("name", ""),
           "tex_rel_dir": f"_Chainsaw/Character/ch/{prefix}",
           "face_primary_material": int(primary_face) if primary_face is not None else None,
           "face_normal_smoothing": face_stats, "textures": tex_records, "kinds": {}}
    uv_regression = None
    for kind in ("body", "face", "hair"):
        mat_ids = [mi for mi in groups[kind] if key_of.get(mi) is not None]
        out["kinds"][kind] = {"template_mesh": templates[kind]["file"], "materials": [], "submeshes": []}
        for out_i, mi in enumerate(mat_ids):
            m = source.materials[mi]
            f = source.faces[m["start"]:m["end"]]
            vids = np.unique(f)
            k = len(vids)
            if k > 65535:
                raise RuntimeError(f"material {m['name']} has {k} unique vertices (>65535)")
            inv = np.full(len(source.v), -1, dtype=np.int64); inv[vids] = np.arange(k)
            fl = inv[f].astype(np.int64)
            P = pos[vids].astype(np.float32)
            Nn = (smooth_normals if mi == primary_face else normals)[vids].astype(np.float32)
            UV = source.uv[vids].astype(np.float32)
            if kind == "body":
                wid, ww = top4_rows(W, vids)
                used_cols = sorted(set(int(x) for x in wid[ww > 0].ravel()))
                colmap = np.zeros(len(name_list), dtype=np.int32)
                for j, c in enumerate(used_cols):
                    colmap[c] = j
                wid_l = colmap[wid].astype(np.int32)
                wid_l[ww <= 0] = 0
                ww_l = ww.astype(np.float32)
                wnames = [name_list[c] for c in used_cols]
            else:
                # face / hair: rigid to Head (assert every vertex is fully head-weighted)
                hm = rig_result.head_mass[vids]
                if float(hm.min()) < 0.99:
                    raise RuntimeError(f"{kind} material {m['name']} is not 100% head-weighted (min {hm.min():.4f})")
                wid_l = np.zeros((k, 4), dtype=np.int32)
                ww_l = np.zeros((k, 4), dtype=np.float32); ww_l[:, 0] = 1.0
                wnames = ["Head"]
            key = f"{kind}_{out_i}"
            arrays[key + "_P"] = P; arrays[key + "_N"] = Nn; arrays[key + "_UV"] = UV
            arrays[key + "_F"] = fl.astype(np.int32)
            arrays[key + "_WID"] = wid_l; arrays[key + "_WW"] = ww_l
            sub = dict(array_key=key, source_index=int(mi), name=m["name"], texture_key=key_of[mi],
                       tex_rel=f"_Chainsaw/Character/ch/{prefix}/{prefix}_{key_of[mi]}.tex",
                       vertices=int(k), triangles=int(len(fl)), weighted_names=wnames,
                       bounds=[P.min(0).tolist(), P.max(0).tolist()],
                       face_normals_smoothed=bool(mi == primary_face))
            out["kinds"][kind]["materials"].append(m["name"])
            out["kinds"][kind]["submeshes"].append(sub)
    np.savez(prep / "arrays.npz", **arrays)
    # ---- UV regression check on the primary face material (using its generated PNG, v-down)
    if primary_face is not None:
        key = key_of[primary_face]
        rec = next(r for r in tex_records if r["key"] == key)
        im = np.asarray(Image.open(rec["png"]).convert("RGB"))
        H, Wd = im.shape[:2]
        f = source.faces[source.materials[primary_face]["start"]:source.materials[primary_face]["end"]]
        vids = np.unique(f)
        uv = source.uv[vids]
        p = pos[vids]
        y0, y1 = float(p[:, 1].min()), float(p[:, 1].max())
        hh = max(y1 - y0, 1e-6)
        def sample(uv_test):
            u = np.clip((uv_test[:, 0] % 1.0) * (Wd - 1), 0, Wd - 1).astype(int)
            v = np.clip((uv_test[:, 1] % 1.0) * (H - 1), 0, H - 1).astype(int)
            rgb = im[v, u].astype(int)
            return rgb.sum(1) < 250
        dark = sample(uv)
        dark_flip = sample(np.c_[uv[:, 0], 1 - uv[:, 1]])
        def frac_high(mask):
            return float(((p[mask, 1] - y0) / hh > 0.85).mean()) if mask.any() else 0.0
        uv_regression = dict(material=int(primary_face), name=source.materials[primary_face]["name"],
                             loops=int(len(vids)), texture_png=rec["png"],
                             dark_loops_correct=int(dark.sum()), dark_loops_high_fraction=frac_high(dark),
                             dark_loops_flipped=int(dark_flip.sum()), dark_loops_flipped_high_fraction=frac_high(dark_flip),
                             convention="uv_pmx_v_down; mesh internal uv=[u,1-v]; file v=v_pmx")
        if dark.sum() > 0:
            assert uv_regression["dark_loops_high_fraction"] < 0.05, ("UV regression: dark face texture features land on the crown", uv_regression)
    out["uv_regression"] = uv_regression
    write_json(prep / "uv_regression.json", uv_regression)
    out["weights"] = dict(target_bone_names=name_list, source_bones_mapped=len(bone_to_name),
                          weighted_source_bones=len(weighted_bones))
    out["bounds"] = [pos.min(0).tolist(), pos.max(0).tolist()]
    write_json(prep / "prepared.json", out)
    return out
