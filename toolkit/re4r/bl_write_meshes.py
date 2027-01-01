"""Blender script: write RE4R `.mesh.221108797` files from prepared geometry and run a
file-level UV-convention regression check.

UV convention fix (root cause of RC1 upside-down textures):
  * PMX (and the RE Engine .mesh file) store V with 0 at the TOP of the texture.
  * RE Mesh Editor's ParsedREMesh.uvList is in Blender (bottom-left origin) convention:
    ReadUVBuffer does v_list = 1 - v_file and WriteToUVBuffer does v_file = 1 - v_list.
  * Therefore the writer MUST receive [u, 1 - v_pmx] so the file gets back v_pmx.
    Writing v_pmx directly (RC1 prototype) stored 1 - v_pmx in the file -> flipped in engine.

Usage: blender -b --python-exit-code 1 -P toolkit/re4r/bl_write_meshes.py -- <prep_dir> <mesh_out_dir>
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
from bl_common import load_re_mesh_editor
from toolkit.re4r.slots import KIND_SUB, normalize_slot

MESH_VER = 221108797
KIND_DIRS = {}


def normalize_rows(a, eps=1e-12):
    n = np.linalg.norm(a, axis=1, keepdims=True)
    return a / np.maximum(n, eps)


# ------------------------------------------------------------------ skeleton extension helpers
def _skel_index_maps(skel):
    name_to_index = {b.boneName: i for i, b in enumerate(skel.boneList)}
    parent_by_name = {}
    for b in skel.boneList:
        pi = b.parentIndex
        parent_by_name[b.boneName] = skel.boneList[pi].boneName if 0 <= pi < len(skel.boneList) else None
    return name_to_index, parent_by_name


def _union_with_other_skeleton(skel, other_skel):
    """Append bones of ``other_skel`` missing from ``skel`` (for hair needing full body cage joints)."""
    existing = {b.boneName for b in skel.boneList}
    other_by_index = {i: b.boneName for i, b in enumerate(other_skel.boneList)}
    added_old = []
    for i, ob in enumerate(other_skel.boneList):
        if ob.boneName in existing:
            continue
        nb = copy.deepcopy(ob)
        nb.boneIndex = len(skel.boneList)
        skel.boneList.append(nb)
        existing.add(nb.boneName)
        added_old.append((i, ob.boneName))
    if not added_old:
        return
    name_to_index = {b.boneName: i for i, b in enumerate(skel.boneList)}
    for i, name in added_old:
        nb = skel.boneList[name_to_index[name]]
        old_pi = other_skel.boneList[i].parentIndex
        pname = other_by_index.get(old_pi)
        nb.parentIndex = name_to_index.get(pname, -1) if pname is not None else -1
        nb.nextSiblingIndex = -1
        nb.nextChildIndex = -1
        nb.symmetryBoneIndex = name_to_index[name]


def _add_physics_bones(skel, physics_bones):
    """Append generated physics bones (root -> tip -> _End) with RE-style matrices and hierarchy."""
    if not physics_bones:
        return {}
    name_to_index = {b.boneName: i for i, b in enumerate(skel.boneList)}
    template_bone = copy.deepcopy(skel.boneList[0])
    world_by_name = {}
    for b in skel.boneList:
        try:
            world_by_name[b.boneName] = np.asarray(b.worldMatrix.matrix, dtype=np.float64).reshape(4, 4)
        except Exception:
            world_by_name[b.boneName] = np.eye(4)
    added = {}
    children_of = {}
    appended = []
    for pb in physics_bones:
        nm = pb["name"]; parent = pb["parent"]
        if nm in name_to_index:
            continue  # never duplicate an existing skeleton bone
        if parent not in name_to_index:
            raise RuntimeError(f"physics bone {nm}: parent {parent} not in skeleton")
        nb = copy.deepcopy(template_bone)
        nb.boneName = nm
        idx = len(skel.boneList)
        nb.boneIndex = idx
        nb.parentIndex = name_to_index[parent]
        nb.nextSiblingIndex = -1
        nb.nextChildIndex = -1
        nb.symmetryBoneIndex = idx
        nb.useSecondaryWeight = 0
        nb.boundingBox = None
        pos = [float(x) for x in pb["pos"]]
        w = np.eye(4, dtype=np.float64)
        w[3, 0:3] = pos
        pw = world_by_name.get(parent)
        if pw is None:
            pw = np.eye(4, dtype=np.float64)
        l = w @ np.linalg.inv(pw)
        inv = np.linalg.inv(w)
        nb.worldMatrix.matrix = w.tolist()
        nb.localMatrix.matrix = l.tolist()
        nb.inverseMatrix.matrix = inv.tolist()
        world_by_name[nm] = w
        skel.boneList.append(nb)
        name_to_index[nm] = idx
        added[nm] = idx
        appended.append(nm)
        children_of.setdefault(parent, []).append(nm)
    # self-consistent first-child / next-sibling links among appended new bones
    sibling_of = {}
    for parent, kids in children_of.items():
        for a, b in zip(kids, kids[1:]):
            sibling_of[a] = b
    for nm in appended:
        idx = name_to_index[nm]
        kids = children_of.get(nm, [])
        skel.boneList[idx].nextChildIndex = name_to_index[kids[0]] if kids else -1
        skel.boneList[idx].nextSiblingIndex = name_to_index[sibling_of[nm]] if nm in sibling_of else -1
    return added


def compute_tangents_i8(P, N, UV, F):
    """Tangent xyz (i8) + sign for every vertex, computed from the FILE-convention UV (v-down)."""
    V = len(P)
    T = np.zeros((V, 3), np.float64); B = np.zeros((V, 3), np.float64)
    p0, p1, p2 = P[F[:, 0]], P[F[:, 1]], P[F[:, 2]]
    e1 = p1 - p0; e2 = p2 - p0
    d1 = UV[F[:, 1]] - UV[F[:, 0]]; d2 = UV[F[:, 2]] - UV[F[:, 0]]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    inv = np.where(np.abs(det) > 1e-20, 1.0 / np.where(np.abs(det) > 1e-20, det, 1.0), 0.0)
    triT = (e1 * d2[:, 1, None] - e2 * d1[:, 1, None]) * inv[:, None]
    triB = (e2 * d1[:, 0, None] - e1 * d2[:, 0, None]) * inv[:, None]
    for k in range(3):
        np.add.at(T, F[:, k], triT); np.add.at(B, F[:, k], triB)
    t = T - N * (N * T).sum(1, keepdims=True)
    tn = np.linalg.norm(t, axis=1)
    bad = tn < 1e-10
    if bad.any():
        ref = np.tile(np.array([1.0, 0.0, 0.0]), (int(bad.sum()), 1))
        ref[np.abs(N[bad, 0]) > 0.9] = [0.0, 1.0, 0.0]
        alt = normalize_rows(np.cross(N[bad], ref))
        t[bad] = alt; tn[bad] = 1.0
    t = t / tn[:, None]
    b = B - N * (N * B).sum(1, keepdims=True)
    sign = np.where((np.cross(N, t) * b).sum(1) < 0, -1.0, 1.0)
    sign = np.where(np.linalg.norm(b, axis=1) < 1e-10, 1.0, sign)
    tq = (np.floor(t * 1.001 * 127.0).astype(np.int64) & 0xFF).astype(np.uint8).view(np.int8)
    sq = (np.floor(sign * 127.0).astype(np.int64) & 0xFF).astype(np.uint8).view(np.int8)
    return np.concatenate([tq, sq[:, None]], axis=1).astype(np.int8), float(np.mean(sign > 0))


def main(prep_dir, out_root, slot=None):
    rem = load_re_mesh_editor()
    prep = Path(prep_dir); out_root = Path(out_root)
    meta = json.loads((prep / "prepared.json").read_text("utf-8"))
    slot = normalize_slot(slot or meta.get("slot") or "cha0")
    sb = f"{slot}00"
    kind_dirs = {k: f"{sb}_{sub}" for k, sub in KIND_SUB.items()}
    arr = np.load(prep / "arrays.npz")
    report = {"meshes": {}, "uv_convention": {}, "max_vertex_count": 0,
              "physics": {"enabled": bool(meta.get("physics", {}).get("enabled")),
                          "newBones": 0, "kinds": {}}}
    phys_meta = meta.get("physics") or {}
    phys_bones = phys_meta.get("bones", []) if phys_meta.get("enabled") else []
    for kind in ("body", "face", "hair"):
        info = meta["kinds"][kind]
        rm = rem["readREMesh"](info["template_mesh"], None)
        pm = rem["ParsedREMesh"](); pm.ParseREMesh(rm)
        tmpl_skel = copy.deepcopy(pm.skeleton)
        skeleton_before = len(tmpl_skel.boneList)
        added_union = 0
        added_physics = {}
        if kind in ("body", "hair") and phys_bones:
            if kind == "hair":
                body_tmpl_path = meta["kinds"]["body"]["template_mesh"]
                rm_b = rem["readREMesh"](body_tmpl_path, None)
                pm_b = rem["ParsedREMesh"](); pm_b.ParseREMesh(rm_b)
                _union_with_other_skeleton(tmpl_skel, pm_b.skeleton)
                added_union = len(tmpl_skel.boneList) - skeleton_before
            added_physics = _add_physics_bones(tmpl_skel, phys_bones)
            report["physics"]["kinds"][kind] = dict(before=skeleton_before, unionAdded=added_union,
                                                    physicsAdded=len(added_physics),
                                                    after=len(tmpl_skel.boneList))
        tname_to_idx = {b.boneName: b.boneIndex for b in tmpl_skel.boneList}
        sub_specs = info["submeshes"]
        missing_names = sorted({nm for sp in sub_specs for nm in sp["weighted_names"]
                                if nm not in tname_to_idx})
        if missing_names:
            raise RuntimeError(f"{kind}: weighted bones missing from embedded skeleton: {missing_names[:6]}")
        weighted_names = sorted({nm for sp in sub_specs for nm in sp["weighted_names"]},
                                key=lambda nm: tname_to_idx[nm])
        remap_slot = {nm: i for i, nm in enumerate(weighted_names)}
        tmpl_skel.weightedBones = weighted_names
        bone_bboxes = {nm: [np.array([1e18] * 3), np.array([-1e18] * 3)] for nm in weighted_names}
        submeshes = []
        mesh_stats = {}
        internal_uvs = {}
        for out_i, sp in enumerate(sub_specs):
            k_ = sp["array_key"]
            P = arr[k_ + "_P"].astype(np.float64)
            Nn = arr[k_ + "_N"].astype(np.float64)
            UV = arr[k_ + "_UV"].astype(np.float64)          # PMX convention (v-down) == file convention
            F = arr[k_ + "_F"].astype(np.int64)
            WID = arr[k_ + "_WID"].astype(np.int64)
            WW = arr[k_ + "_WW"].astype(np.float64)
            k = len(P)
            report["max_vertex_count"] = max(report["max_vertex_count"], k)
            assert k <= 65535
            tang_i8, pos_ratio = compute_tangents_i8(P, Nn, UV, F)
            sub = rem["SubMesh"]()
            sub.vertexPosList = P.tolist()
            sub.normalList = np.clip(Nn, -1, 1).tolist()
            sub.tangentList = tang_i8.tolist()
            # FIX: internal uvList uses Blender convention -> [u, 1 - v_pmx]; WriteToUVBuffer flips it back.
            uv_internal = np.c_[UV[:, 0], 1.0 - UV[:, 1]]
            internal_uvs[out_i] = uv_internal
            sub.uvList = uv_internal.tolist()
            sub.uv2List = []
            wi = np.zeros((k, 8), dtype=np.uint8); ww = np.zeros((k, 8), dtype=np.float64)
            for s_i in range(4):
                mask = WW[:, s_i] > 0
                if not mask.any():
                    continue
                slots = np.array([remap_slot[sp["weighted_names"][int(c)]] for c in WID[mask, s_i]], dtype=np.int64)
                wi[mask, s_i] = slots
                ww[mask, s_i] = WW[mask, s_i]
            assert np.all(ww[:, :4].sum(1) > 0.999999) and np.all(ww[:, :4].sum(1) < 1.000001)
            assert ww.min() >= 0 and ww.max() <= 1.0
            sub.weightIndicesList = wi; sub.weightList = ww
            sub.extraWeightIndicesList = []; sub.extraWeightList = []
            sub.secondaryWeightIndicesList = []; sub.secondaryWeightList = []
            sub.colorList = []; sub.blendShapeList = []
            sub.faceList = F.tolist()
            sub.materialIndex = out_i; sub.subMeshIndex = out_i; sub.meshVertexOffset = 0
            sub.isReusedMesh = False; sub.linkedSubMesh = None
            for li in range(k):
                for s_i in range(4):
                    if WW[li, s_i] > 0:
                        nm = sp["weighted_names"][int(WID[li, s_i])]
                        bmin, bmax = bone_bboxes[nm]
                        bmin[:] = np.minimum(bmin, P[li]); bmax[:] = np.maximum(bmax, P[li])
            submeshes.append(sub)
            mesh_stats[sp["name"]] = dict(materialIndex=sp["source_index"], name=sp["name"], textureKey=sp["texture_key"],
                                          textureRel=sp["tex_rel"], vertices=int(k), triangles=int(len(F)),
                                          maxWeightSlot=4, tangentPositiveRatio=pos_ratio,
                                          bounds=[P.min(0).tolist(), P.max(0).tolist()],
                                          faceNormalsSmoothed=bool(sp["face_normals_smoothed"]))
        for nm in weighted_names:
            pbone = next(b for b in tmpl_skel.boneList if b.boneName == nm)
            bb = pbone.boundingBox or rem["AABB"]()
            bmin, bmax = bone_bboxes[nm]
            if not np.all(np.isfinite(bmin)):
                bmin, bmax = np.zeros(3), np.zeros(3)
            bb.min.x, bb.min.y, bb.min.z = [float(x) for x in bmin]
            bb.max.x, bb.max.y, bb.max.z = [float(x) for x in bmax]
            pbone.boundingBox = bb
        pm.skeleton = tmpl_skel
        pm.materialNameList = list(info["materials"])
        pm.shadowMeshLinkedLODList = []
        pm.bufferHasUV2 = False; pm.bufferHasColor = False; pm.bufferHasIntFaces = False
        pm.bufferHasExtraWeight = False; pm.bufferHasSecondaryWeight = False
        pm.bufferHasPosition = True; pm.bufferHasNorTan = True; pm.bufferHasUV = True; pm.bufferHasWeight = True
        lod = rem["LODLevel"](); lod.lodDistance = 0.0
        vg = rem["VisconGroup"](); vg.visconGroupNum = 0; vg.subMeshList = submeshes
        lod.visconGroupList = [vg]; pm.mainMeshLODList = [lod]
        all_P = np.concatenate([np.array(s.vertexPosList) for s in submeshes], axis=0)
        bb = rem["AABB"]()
        bb.min.x, bb.min.y, bb.min.z = [float(x) for x in all_P.min(0)]
        bb.max.x, bb.max.y, bb.max.z = [float(x) for x in all_P.max(0)]
        pm.boundingBox = bb
        sp_ = rem["Sphere"](); c = (all_P.min(0) + all_P.max(0)) * 0.5
        sp_.x, sp_.y, sp_.z, sp_.r = float(c[0]), float(c[1]), float(c[2]), float(np.max(np.linalg.norm(all_P - c, axis=1)))
        pm.boundingSphere = sp_
        out_mesh = rem["ParsedREMeshToREMesh"](pm, MESH_VER)
        outdir = out_root / kind_dirs[kind]; outdir.mkdir(parents=True, exist_ok=True)
        outp = outdir / f"{kind_dirs[kind]}.mesh.{MESH_VER}"
        rem["writeREMesh"](out_mesh, str(outp))
        blob = outp.read_bytes()
        # ---------------- file-level UV regression check
        rm2 = rem["readREMesh"](str(outp), None)
        pm2 = rem["ParsedREMesh"](); pm2.ParseREMesh(rm2)
        subs2 = [s for g in pm2.mainMeshLODList[0].visconGroupList for s in g.subMeshList]
        assert len(subs2) == len(sub_specs) and pm2.materialNameList == list(info["materials"])
        max_err = 0.0; max_file_err = 0.0
        for out_i, s2 in enumerate(subs2):
            uv_rb = np.array(s2.uvList, dtype=np.float64)
            exp_internal = internal_uvs[out_i]
            max_err = max(max_err, float(np.abs(uv_rb - exp_internal).max()))
            v_file_rb = 1.0 - uv_rb[:, 1]
            max_file_err = max(max_file_err, float(np.abs(v_file_rb - arr[sub_specs[out_i]["array_key"] + "_UV"][:, 1]).max()))
        assert max_err < 3e-3 and max_file_err < 3e-3, (kind, max_err, max_file_err)
        report["uv_convention"][kind] = dict(file_v_equals_pmx_v=True, max_internal_uv_err=max_err,
                                              max_file_v_err=max_file_err, submeshes=len(subs2))
        report["meshes"][kind] = dict(file=str(outp), bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(),
                                      materialCount=len(info["materials"]),
                                      vertices=int(sum(x["vertices"] for x in mesh_stats.values())),
                                      triangles=int(sum(x["triangles"] for x in mesh_stats.values())),
                                      weightedBones=weighted_names, submeshes=mesh_stats)
        print(f"[meshes] {kind}: {len(blob)} bytes, materials={len(info['materials'])}, "
              f"verts={report['meshes'][kind]['vertices']}, tris={report['meshes'][kind]['triangles']}, "
              f"uv err={max_err:.2e}")
    report["physics"]["newBones"] = len(phys_bones)
    (prep / "mesh_build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print("[meshes] BUILD OK", out_root)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    main(argv[0], argv[1], argv[2] if len(argv) > 2 else None)
