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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bl_common import load_re_mesh_editor

MESH_VER = 221108797
KIND_DIRS = {"body": "cha000_00", "face": "cha000_10", "hair": "cha000_20"}


def normalize_rows(a, eps=1e-12):
    n = np.linalg.norm(a, axis=1, keepdims=True)
    return a / np.maximum(n, eps)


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


def main(prep_dir, out_root):
    rem = load_re_mesh_editor()
    prep = Path(prep_dir); out_root = Path(out_root)
    meta = json.loads((prep / "prepared.json").read_text("utf-8"))
    arr = np.load(prep / "arrays.npz")
    report = {"meshes": {}, "uv_convention": {}, "max_vertex_count": 0}
    for kind in ("body", "face", "hair"):
        info = meta["kinds"][kind]
        rm = rem["readREMesh"](info["template_mesh"], None)
        pm = rem["ParsedREMesh"](); pm.ParseREMesh(rm)
        tmpl_skel = copy.deepcopy(pm.skeleton)
        tname_to_idx = {b.boneName: b.boneIndex for b in tmpl_skel.boneList}
        sub_specs = info["submeshes"]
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
        outdir = out_root / KIND_DIRS[kind]; outdir.mkdir(parents=True, exist_ok=True)
        outp = outdir / f"{KIND_DIRS[kind]}.mesh.{MESH_VER}"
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
    (prep / "mesh_build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print("[meshes] BUILD OK", out_root)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    main(argv[0], argv[1])
