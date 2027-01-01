"""Offline physics audit (run inside Blender) for a final RE4R candidate ZIP.

Unzips the candidate ZIP, reads the embedded mesh skeleton + skin weights through
RE Mesh Editor, parses the generated ``cha000_00.chain.53`` / ``cha000_20.chain.53``
with both our independent parser and the study's read-only ``analyze_re4r_mods.py``,
and verifies every chain/group/link/collision/weight invariant.

Usage:
  blender -b --python-exit-code 1 -P toolkit/re4r/bl_audit_physics.py -- <zip> <out_json> [analyze_script]
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from toolkit.re4r import chain_gen  # noqa: E402
from toolkit.re4r.slots import chain_rel, mesh_rel, resolve_slot  # noqa: E402
from bl_common import load_re_mesh_editor  # noqa: E402

DEFAULT_ANALYZE = Path(
    r"D:\Documents\re-mod-workspace\research\Ryouka_RE4R_Study\scripts\analyze_re4r_mods.py")
MAIN_PARENT_ALLOWED = {
    "Hip", "Spine_0", "Spine_1", "Spine_2", "Chest", "Neck_0", "Neck_1", "Head",
    "L_Shoulder", "L_UpperArm", "L_Forearm", "L_Hand", "R_Shoulder", "R_UpperArm",
    "R_Forearm", "R_Hand", "L_Thigh", "L_Shin", "L_Foot", "L_Toe", "R_Thigh",
    "R_Shin", "R_Foot", "R_Toe",
}


def load_analyze_script(path):
    spec = importlib.util.spec_from_file_location("analyze_re4r_mods_independent", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read_mesh(rem, path):
    rm = rem["readREMesh"](str(path), None)
    pm = rem["ParsedREMesh"](); pm.ParseREMesh(rm)
    sk = pm.skeleton
    bones = [b.boneName for b in sk.boneList]
    idx_name = {i: n for i, n in enumerate(bones)}
    parent = {}
    for b in sk.boneList:
        pi = b.parentIndex
        parent[b.boneName] = bones[pi] if 0 <= pi < len(bones) else None
    weighted_bones = list(sk.weightedBones)
    counts = {}
    wsum = {}
    max_infl = 0
    n_verts = 0
    for g in pm.mainMeshLODList[0].visconGroupList:
        for s in g.subMeshList:
            n_verts += len(s.weightIndicesList)
            for idx_row, w_row in zip(s.weightIndicesList, s.weightList):
                infl = 0
                for slot, w in zip(idx_row, w_row):
                    if w > 1e-6:
                        infl += 1
                        nm = weighted_bones[int(slot)]
                        counts[nm] = counts.get(nm, 0) + 1
                        wsum[nm] = wsum.get(nm, 0.0) + float(w)
                max_infl = max(max_infl, infl)
    return dict(bones=bones, parent=parent, weightedBones=weighted_bones,
                weightCounts=counts, weightSums=wsum, maxInfluences=max_infl,
                vertexCount=n_verts)


def main(zip_path, out_json, analyze_script=DEFAULT_ANALYZE):
    zip_path = Path(zip_path); out_json = Path(out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    unpack = out_json.parent / "audit_unpack"
    if unpack.exists():
        import shutil
        shutil.rmtree(unpack)
    unpack.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as z:
        assert z.testzip() is None, "zip CRC failure"
        z.extractall(unpack)
        names = [n for n in z.namelist() if not n.endswith("/")]
        tops = sorted({n.split("/")[0] for n in names})
        previews = {}
        for t in tops:
            p = unpack / t / "modinfo.ini"
            if p.is_file():
                txt = p.read_text("utf-8", "replace")
                previews[t] = dict(addon=("addonfor=" in txt), modinfo=txt,
                                   files=sum(1 for n in names if n.startswith(t + "/")))
        main_comp = next(t for t, v in previews.items() if not v["addon"])
        main_dir = unpack / main_comp
    assert zip_path.stat().st_size > 0
    A = load_analyze_script(analyze_script)
    rem = load_re_mesh_editor()

    slot = resolve_slot(None, unpack / main_comp, default="cha0")
    body_rel = mesh_rel(slot, "body")
    hair_rel = mesh_rel(slot, "hair")
    mesh_body_path = main_dir / body_rel
    mesh_hair_path = main_dir / hair_rel
    if not mesh_body_path.is_file():
        mesh_body_path = next((main_dir / body_rel).parent.glob(f"{Path(body_rel).stem.rsplit('_', 1)[0]}_00.mesh.*"))
    if not mesh_hair_path.is_file():
        mesh_hair_path = next((main_dir / hair_rel).parent.glob(f"{Path(hair_rel).stem.rsplit('_', 1)[0]}_20.mesh.*"))
    mesh = {"body": read_mesh(rem, mesh_body_path), "hair": read_mesh(rem, mesh_hair_path)}

    chain_dir = main_dir / Path(chain_rel(slot, "body")).parent
    chain_files = {"body": main_dir / chain_rel(slot, "body"), "hair": main_dir / chain_rel(slot, "hair")}
    report = dict(zip=str(zip_path), zipSha256=sha(zip_path.read_bytes()), mainComponent=main_comp, slot=slot,
                  components=sorted(tops), meshStats={k: dict(bones=len(v["bones"]),
                                                               weightedBones=len(v["weightedBones"]),
                                                               vertexCount=v["vertexCount"],
                                                               maxInfluences=v["maxInfluences"])
                                                      for k, v in mesh.items()},
                  chains={}, checks={}, ok=False)

    all_ok = True
    for tag, cf in chain_files.items():
        assert cf.is_file(), cf
        blob = cf.read_bytes()
        doc = chain_gen.parse_chain_bytes(blob)
        indep = A.parse_chain(blob)
        # cross-parser agreement (our parser vs independent study parser)
        cross = dict(
            header=all(doc["header"].get(k) == indep["header"].get(k) for k in indep["header"]),
            settings=len(doc["settings"]) == len(indep["settings"]),
            collisions=len(doc["collisions"]) == len(indep["collisions"]),
            groups=len(doc["groups"]) == len(indep["groups"]),
            links=len(doc["links"]) == len(indep["links"]),
            groupNames=[g["terminateNodeName"] for g in doc["groups"]] ==
                       [g["terminateNodeName"] for g in indep["groups"]],
            groupHashes=[g["terminateNodeNameHash"] for g in doc["groups"]] ==
                        [g["terminateNodeNameHash"] for g in indep["groups"]],
            linkHashes=[(l["hashA"], l["hashB"], l["nodeCount"]) for l in doc["links"]] ==
                       [(l["hashA"], l["hashB"], l["nodeCount"]) for l in indep["links"]],
        )
        assert all(cross.values()), ("parser cross-check failed", tag, cross)

        m = mesh[tag]
        bones_set = set(m["bones"])
        hmap = {A.re_name_hash(n): n for n in m["bones"]}
        # independent study parser analysis (walks parent chains from terminate node)
        ana = A.analyze_chain_file(cf, bones_set, m["parent"], {}, hmap)
        unresolved_groups = [g for g in ana["groups"] if not g["resolvedOk"]]
        bad_roots = []
        for g in ana["groups"]:
            rp = g["rootParentBone"]
            if rp not in MAIN_PARENT_ALLOWED:
                bad_roots.append((g["terminateNodeName"], rp))
            if not g["terminateNodeName"].endswith("_End"):
                bad_roots.append((g["terminateNodeName"], "missing_End_suffix"))
            chain = g["resolvedChainRootToTip"]
            if len(chain) != g["nodeCount"] or any(nm.endswith("_End") for nm in chain[:-1]):
                bad_roots.append((g["terminateNodeName"], "bad_chain_shape"))
        # collisions resolve to skeleton bones
        coll_unresolved = []
        for c in doc["collisions"]:
            jn = hmap.get(c["jointNameHash"]); pn = hmap.get(c["pairJointNameHash"])
            if not jn or not pn:
                coll_unresolved.append((c["index"], c["jointNameHash"], c["pairJointNameHash"]))
        # links resolve to groups and satisfy nodeCount <= min(groupA, groupB)
        group_by_hash = {g["terminateNodeNameHash"]: g for g in doc["groups"]}
        link_bad = []
        for l in doc["links"]:
            ga = group_by_hash.get(l["hashA"]); gb = group_by_hash.get(l["hashB"])
            if not ga or not gb or l["nodeCount"] > min(ga["nodeCount"], gb["nodeCount"]) \
                    or len(l["nodes"]) < l["nodeCount"]:
                link_bad.append(l["index"])
        # name hashes use our MMH3 wide implementation
        hash_bad = [g["terminateNodeName"] for g in doc["groups"]
                    if g["terminateNodeNameHash"] != chain_gen.hash_wide(g["terminateNodeName"])]
        # weights: non-End chain bones have non-empty skin weights; _End bones carry 0 weight
        non_end = []
        for g in doc["groups"]:
            chain = next(x for x in ana["groups"] if x["index"] == g["index"])["resolvedChainRootToTip"]
            non_end.extend(chain[:-1])
        non_end = sorted(set(non_end))
        end_bones = sorted({g["terminateNodeName"] for g in doc["groups"]})
        missing_weights = [n for n in non_end if m["weightCounts"].get(n, 0) == 0]
        end_with_weight = [n for n in end_bones if m["weightCounts"].get(n, 0) > 0]
        other_mesh = mesh["hair" if tag == "body" else "body"]
        end_with_weight_any = [n for n in end_bones if other_mesh["weightCounts"].get(n, 0) > 0]
        ok = (not unresolved_groups and not bad_roots and not coll_unresolved and not link_bad
              and not hash_bad and not missing_weights and not end_with_weight
              and not end_with_weight_any)
        all_ok = all_ok and ok
        report["chains"][tag] = dict(
            file=cf.name, sha256=sha(blob), bytes=len(blob),
            groups=len(doc["groups"]), settings=len(doc["settings"]),
            collisions=len(doc["collisions"]), links=len(doc["links"]),
            nodeCounts=[g["nodeCount"] for g in doc["groups"]],
            terminateNames=[g["terminateNodeName"] for g in doc["groups"]],
            settingGravities={str(s["id"]): [round(x, 4) for x in s["gravity"]] for s in doc["settings"]},
            crossParse=cross,
            unresolvedGroups=len(unresolved_groups), badRoots=bad_roots,
            unresolvedCollisions=len(coll_unresolved), badLinks=link_bad,
            hashMismatches=len(hash_bad),
            nonEndChainBones=len(non_end), endBones=len(end_bones),
            nonEndBonesWithWeights=len(non_end) - len(missing_weights),
            missingWeights=missing_weights,
            endBonesWithZeroWeight=len(end_bones) - len(end_with_weight) - len(end_with_weight_any),
            endBonesWithWeights=end_with_weight + end_with_weight_any,
            resolvedOk=ok,
        )
        print(f"[audit-physics] {tag}: groups={len(doc['groups'])} unresolved={len(unresolved_groups)} "
              f"badRoots={len(bad_roots)} collisions={len(doc['collisions'])} "
              f"unresolvedColl={len(coll_unresolved)} links={len(doc['links'])} badLinks={len(link_bad)} "
              f"nonEndWeighted={len(non_end) - len(missing_weights)}/{len(non_end)} "
              f"endZeroWeight={len(end_bones) - len(end_with_weight) - len(end_with_weight_any)}/{len(end_bones)}")

    # check synced chain copies (every non-primary _00/_20 chain must match canonical)
    sync_checks = {}
    body_bytes = chain_files["body"].read_bytes(); hair_bytes = chain_files["hair"].read_bytes()
    primary_b = chain_files["body"].name.lower()
    primary_h = chain_files["hair"].name.lower()
    for p in sorted(chain_dir.glob("*.chain.53")):
        nm = p.name.lower()
        if nm.endswith("_00.chain.53") and nm != primary_b:
            sync_checks[p.name] = p.read_bytes() == body_bytes
            all_ok = all_ok and sync_checks[p.name]
        if nm.endswith("_20.chain.53") and nm != primary_h:
            sync_checks[p.name] = p.read_bytes() == hair_bytes
            all_ok = all_ok and sync_checks[p.name]
    guard_checks = {}
    for t, info in previews.items():
        if "Cutscene" in t:
            for fn in ("Cutscene_Neck.lua", "Cutscene_Feet.lua"):
                p = unpack / t / "reframework/autorun" / fn
                guard_checks[f"{t}/{fn}"] = p.is_file() and p.stat().st_size > 1000
                all_ok = all_ok and guard_checks[f"{t}/{fn}"]
    report["checks"] = dict(syncChains=sync_checks, cutsceneGuard=guard_checks,
                            allChainsOk=all_ok,
                            zeroUnresolvedGroups=all(report["chains"][k]["unresolvedGroups"] == 0 for k in ("body", "hair")),
                            allCollisionsResolve=all(report["chains"][k]["unresolvedCollisions"] == 0 for k in ("body", "hair")))
    report["ok"] = bool(all_ok)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print("[audit-physics] OVERALL", "PASS" if all_ok else "FAIL", out_json)
    if not all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:]
    main(argv[0], argv[1], argv[2] if len(argv) > 2 else DEFAULT_ANALYZE)
