"""Blender script: extract RE4R template info (skeleton joints, face bbox centre, material names)
from the extracted master tree.

Usage: blender -b --python-exit-code 1 -P toolkit/re4r/bl_extract.py -- <master_main_dir> <out_json>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bl_common import load_re_mesh_editor

TEMPLATE_RELS = {
    "body": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797",
    "face": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mesh.221108797",
    "hair": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mesh.221108797",
}
TEMPLATE_MDFS = {
    "body": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mdf2.32",
    "face": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/10/cha000_10.mdf2.32",
    "hair": "natives/STM/_Chainsaw/Character/ch/cha0/cha000/20/cha000_20.mdf2.32",
}


def main(main_dir, out_json):
    rem = load_re_mesh_editor()
    main_dir = Path(main_dir)
    out = {"templates": {}, "mdfs": {}}
    for kind, rel in TEMPLATE_RELS.items():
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
    for kind, rel in TEMPLATE_MDFS.items():
        mdf = rem["readMDF"](str(main_dir / rel))
        out["mdfs"][kind] = [dict(index=i, name=m.materialName, mmtr=m.mmtrPath,
                                  textures=[(t.textureType, t.texturePath) for t in m.textureList][:4])
                             for i, m in enumerate(mdf.materialList)]
    Path(out_json).write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")
    print("[extract] wrote", out_json, "face_center", out["face_center"], "face_mat", out["face_material_name"])


def rels_for_slot(slot):
    return ({kind: f"natives/STM/_Chainsaw/Character/ch/{slot}/{slot}00/{sub}/{slot}00_{sub}.mesh.221108797"
             for kind, sub in (("body", "00"), ("face", "10"), ("hair", "20"))},
            {kind: f"natives/STM/_Chainsaw/Character/ch/{slot}/{slot}00/{sub}/{slot}00_{sub}.mdf2.32"
             for kind, sub in (("body", "00"), ("face", "10"), ("hair", "20"))})


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    template_rels, template_mdfs = rels_for_slot(argv[2] if len(argv) > 2 else "cha0")
    TEMPLATE_RELS = template_rels
    TEMPLATE_MDFS = template_mdfs
    main(argv[0], argv[1])
