"""Blender script: extract RE4R template info (skeleton joints, face bbox centre, material names)
from the extracted master tree.

Usage: blender -b --python-exit-code 1 -P toolkit/re4r/bl_extract.py -- <master_main_dir> <out_json>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
from bl_common import load_re_mesh_editor
from toolkit.re4r.slots import mdf_rel, mesh_rel, normalize_slot

TEMPLATE_RELS = {}
TEMPLATE_MDFS = {}


def main(main_dir, out_json, slot="cha0"):
    rem = load_re_mesh_editor()
    main_dir = Path(main_dir)
    slot = normalize_slot(slot or "cha0")
    template_rels = {kind: mesh_rel(slot, kind) for kind in ("body", "face", "hair")}
    template_mdfs = {kind: mdf_rel(slot, kind) for kind in ("body", "face", "hair")}
    out = {"templates": {}, "mdfs": {}, "slot": slot}
    for kind, rel in template_rels.items():
        rm = rem["readREMesh"](str(main_dir / rel), None)
        pm = rem["ParsedREMesh"](); pm.ParseREMesh(rm)
        sk = pm.skeleton
        bones = []
        for b in sk.boneList:
            m = np.asarray(b.worldMatrix.matrix, dtype=np.float64)
            if m.ndim == 1:
                m = m.reshape(4, 4)
            bones.append(dict(index=int(b.boneIndex), name=b.boneName, parent=int(b.parentIndex),
                              p=m[3, :3].copy().round(6).tolist()))
        mats = []
        for g in pm.mainMeshLODList[0].visconGroupList:
            for s in g.subMeshList:
                P = np.array(s.vertexPosList, dtype=np.float64)
                mats.append(dict(materialIndex=int(s.materialIndex), name=pm.materialNameList[s.materialIndex],
                                 verts=int(len(P)), tris=int(len(s.faceList)),
                                 bbox=[P.min(0).round(5).tolist(), P.max(0).round(5).tolist()]))
        rec = dict(file=str(main_dir / rel), bones=bones, bonesCount=len(bones),
                   materialNames=list(pm.materialNameList), submeshes=mats)
        out["templates"][kind] = rec
        print(f"[extract] {kind}: bones={len(bones)} materials={len(pm.materialNameList)} submeshes={len(mats)}")
    # face template bbox: largest submesh of the face mesh (the face skin)
    fm = out["templates"]["face"]["submeshes"]
    big = max(fm, key=lambda m: m["verts"])
    bmin, bmax = np.array(big["bbox"][0]), np.array(big["bbox"][1])
    out["face_center"] = (0.5 * (bmin + bmax)).tolist()
    out["face_bbox"] = [bmin.tolist(), bmax.tolist()]
    out["face_material_name"] = big["name"]
    # MDF template materials (for choosing face template slot etc.)
    for kind, rel in template_mdfs.items():
        mdf = rem["readMDF"](str(main_dir / rel))
        out["mdfs"][kind] = [dict(index=i, name=m.materialName, mmtr=m.mmtrPath,
                                  textures=[(t.textureType, t.texturePath) for t in m.textureList][:4])
                             for i, m in enumerate(mdf.materialList)]
    Path(out_json).write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")
    print("[extract] wrote", out_json, "face_center", out["face_center"], "face_mat", out["face_material_name"])


def rels_for_slot(slot):
    slot = normalize_slot(slot)
    return ({kind: mesh_rel(slot, kind) for kind in ("body", "face", "hair")},
            {kind: mdf_rel(slot, kind) for kind in ("body", "face", "hair")})


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    slot = argv[2] if len(argv) > 2 else "cha0"
    TEMPLATE_RELS, TEMPLATE_MDFS = rels_for_slot(slot)
    main(argv[0], argv[1], slot)
