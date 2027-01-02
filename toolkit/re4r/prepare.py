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
from . import chain_gen as chain
from .cutscene_guard import compute_foot_sole_probes
from .guard_bones import plan_guard_bones
from .slots import chain_canonical, normalize_slot

FINGER_NAME = {"thumb": "Thumb", "index": "Index", "middle": "Middle", "ring": "Ring", "little": "Pinky"}
HIP_TORSO_TEMPLATES = {"Hip", "Spine_0", "Spine_1", "Spine_2", "Chest"}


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


def compute_target_hip_height(source, rig_result):
    """Effective target hip height (metres) used to scale the collider cage.

    Uses the rig's own uniform scale applied to the source hip landmark, so a taller
    character receives a proportionally larger cage (reference Tinsley hip = 1.1254 m).
    """
    info = rig_result.info or {}
    src_lm = info.get("src_landmarks") or {}
    hip_y = float((src_lm.get("hips") or [0.0, 0.0, 0.0])[1])
    scale = float(info.get("scale", 1.0))
    val = hip_y * scale
    if not math.isfinite(val) or val <= 0.2:
        val = chain.REFERENCE_HIP_HEIGHT
    return float(val)


def _template_parent_map(template_info, kinds=("body", "hair")):
    """Return {boneName: parentName} for template meshes (union of requested kinds)."""
    bones = {}
    for kind in kinds:
        bl = template_info["templates"][kind]["bones"]
        idx_name = {int(b["index"]): b["name"] for b in bl}
        for b in bl:
            bones[str(b["name"])] = idx_name.get(int(b["parent"]), None)
    return bones


def extract_physics_plan(source, rig_result, template_info, target_hip_height, prep_dir=None, parts=None,
                         slot="cha0"):
    """Automatically extract weighted non-humanoid PMX sub-bone trees into physics chains.

    * Branching trees are split into independent linear chains (every chain has one
      single-parent path and its own appended ``*_End`` bone).
    * Chains attached under Head -> hair mesh (``PH_20_hair_*``);
      attached under Hip/Spine_0/Spine_1/Spine_2/Chest -> skirt/cape (``PH_00_skirt_*`` /
      ``PH_00_cape_*``); other main bones -> ornament (``PH_00_orn_*``).
    * Writes the target slot's canonical chain files (e.g. ``cha000_00/20.chain.53`` or
      ``cha300_00/20.chain.53``) and validates them against the extended skeleton.
    """
    slot = normalize_slot(slot)
    chain_base = {tag: f"{chain_canonical(slot, tag)}" for tag in ("body", "hair")}
    nb = len(source.bones)
    tpl_names = set()
    for kind in ("body", "hair", "face"):
        for b in template_info["templates"][kind]["bones"]:
            tpl_names.add(b["name"])
    main_tmpl = [role_to_template(source.role_of_bone[i]) for i in range(nb)]
    is_main = [bool(source.role_method[i] == "direct" and main_tmpl[i] in tpl_names) for i in range(nb)]
    children = [[] for _ in range(nb)]
    for i, b in enumerate(source.bones):
        p = int(b["parent"])
        if 0 <= p < nb:
            children[p].append(i)
    for ch in children:
        ch.sort(key=lambda j: source.bones[j]["name"])

    # weighted mass per source bone (ignore face-rigid vertices: they stay 100% Head),
    # and track whether each bone's vertices live in the 'hair' mesh vs 'body' mesh.
    allowed_v = np.ones(len(source.v), dtype=bool)
    hair_v = np.zeros(len(source.v), dtype=bool)
    body_v = np.zeros(len(source.v), dtype=bool)
    face_set = set((parts or {}).get("groups", {}).get("face", []))
    hair_set = set((parts or {}).get("groups", {}).get("hair", []))
    body_set = set((parts or {}).get("groups", {}).get("body", []))
    if parts and (face_set or hair_set or body_set):
        allowed_v[:] = False
        for mi in range(len(source.materials)):
            m = source.materials[mi]
            f = source.faces[m["start"]:m["end"]]
            if not len(f):
                continue
            ix = f.ravel()
            if mi in hair_set:
                hair_v[ix] = True
                allowed_v[ix] = True
            elif mi in body_set:
                body_v[ix] = True
                allowed_v[ix] = True
            elif mi not in face_set:
                allowed_v[ix] = True
    bone_mass = np.zeros(nb, dtype=np.float64)
    bone_hair_mass = np.zeros(nb, dtype=np.float64)
    bone_body_mass = np.zeros(nb, dtype=np.float64)
    for k in range(4):
        ids_k = source.ids[:, k]; w_k = source.weights[:, k]
        m = (w_k > 0) & allowed_v
        if m.any():
            np.add.at(bone_mass, ids_k[m], w_k[m])
        mh = (w_k > 0) & hair_v
        if mh.any():
            np.add.at(bone_hair_mass, ids_k[mh], w_k[mh])
        mb = (w_k > 0) & body_v
        if mb.any():
            np.add.at(bone_body_mass, ids_k[mb], w_k[mb])

    _main_memo = {}

    def has_main(i, stack=None):
        if i in _main_memo:
            return _main_memo[i]
        if is_main[i]:
            _main_memo[i] = True
            return True
        stack = stack or set()
        if i in stack:
            return False
        stack.add(i)
        r = any(has_main(c, stack) for c in children[i])
        stack.discard(i)
        _main_memo[i] = r
        return r

    # Exclude rigid accessory root bones (hat/cap/crown/horn/glasses/headband/weapon/bag) from physics
    # simulation so rigid head/body gear stays firmly mounted to Head/Spine while its dangling child
    # ribbons/tassels still form valid physics chains.
    _RIGID_ACCESSORY_TOKENS = (
        "帽子", "hat", "cap", "helmet", "crown", "tiara", "glasses", "眼鏡", "眼镜",
        "horn", "角", "halo", "ハロー", "光环", "光環", "光輪", "wing", "翼", "羽", "翅",
        "headband", "hairpin", "发卡", "发箍", "headphone", "耳机",
        "mask", "面具", "weapon", "武器", "shield", "盾",
    )

    def _is_rigid_accessory_bone(i):
        nm = (source.bones[i]["name"] or "").strip()
        low = nm.lower()
        # Exclude container/group root bones (e.g. hair_root, houfa__root, yaoshi_root) so child chains
        # hang cleanly off Head/Spine/Hip instead of dangling the whole rigid hair cap or waist mount.
        if low.endswith("_root") or low.endswith("root") and low not in ("root",):
            return True
        # Only catch rigid mounts (not soft ribbon/strap/tassel children like '左帽带1_1' / '帽带2')
        if any(soft in nm or soft in low for soft in ("带", "帶", "绳", "繩", "结", "結", "ribbon", "strap", "tassel", "string", "chain", "飘")):
            return False
        if any(tok in nm or tok in low for tok in _RIGID_ACCESSORY_TOKENS):
            return True
        return False

    candidate = [
        bool((not is_main[i]) and (not has_main(i)) and (not _is_rigid_accessory_bone(i)) and bone_mass[i] > 1e-6)
        for i in range(nb)
    ]
    cand_set = {i for i in range(nb) if candidate[i]}

    # nearest candidate ancestor (skip unweighted helper nodes)
    cand_parent = {}
    for i in cand_set:
        p = int(source.bones[i]["parent"]); cp = None; guard = 0
        while 0 <= p < nb and guard < nb + 5:
            if p in cand_set:
                cp = p; break
            p = int(source.bones[p]["parent"]); guard += 1
        cand_parent[i] = cp
    cand_children = {i: [] for i in cand_set}
    roots = []
    for i in sorted(cand_set):
        cp = cand_parent[i]
        if cp is None:
            roots.append(i)
        else:
            cand_children[cp].append(i)
    for k in cand_children:
        cand_children[k].sort(key=lambda j: source.bones[j]["name"])

    _sub_memo = {}

    def sub_stats(i):
        if i in _sub_memo:
            return _sub_memo[i]
        m = float(bone_mass[i]); n = 1
        for c in cand_children.get(i, []):
            cm, cn = sub_stats(c); m += cm; n += cn
        _sub_memo[i] = (m, n)
        return m, n

    # decompose branching candidate trees into disjoint linear chains
    paths = []

    def emit_from(start):
        path = []
        cur = start
        while cur is not None:
            path.append(cur)
            ch = cand_children.get(cur, [])
            if not ch:
                cur = None
                break
            heavy = max(ch, key=lambda c: (sub_stats(c)[1], sub_stats(c)[0], source.bones[c]["name"]))
            for c in ch:
                if c != heavy:
                    emit_from(c)
            cur = heavy
        paths.append(path)

    for r in sorted(roots, key=lambda j: source.bones[j]["name"]):
        emit_from(r)

    # keep chains with >= 2 real simulated bones; single-bone leftovers fold to their parent chain
    kept_paths = [p for p in paths if len(p) >= 2]
    kept_bone_map = {}
    # (names assigned below after sorting/classification)
    def nearest_main(i):
        cur = int(source.bones[i]["parent"]); guard = 0
        while 0 <= cur < nb and guard < nb + 5:
            if is_main[cur] and main_tmpl[cur] in tpl_names:
                return cur, main_tmpl[cur]
            cur = int(source.bones[cur]["parent"]); guard += 1
        # fallback: any ancestor with a mappable template role
        cur = int(source.bones[i]["parent"]); guard = 0
        while 0 <= cur < nb and guard < nb + 5:
            tn = main_tmpl[cur]
            if tn in tpl_names:
                return cur, tn
            cur = int(source.bones[cur]["parent"]); guard += 1
        return None, None

    raw_chains = []
    for path in kept_paths:
        main_idx, tmpl = nearest_main(path[0])
        if tmpl is None:
            continue
        blob = " ".join(source.bones[i]["name"].lower() for i in path)
        h_mass = float(sum(bone_hair_mass[b] for b in path))
        b_mass = float(sum(bone_body_mass[b] for b in path))
        if tmpl == "Head":
            # Route Head-parented chains to whichever RE4R mesh actually owns their weighted vertices
            # (normally cha000_20 'hair', but some PMX models merge hair strands/ribbons into a body material).
            mesh = "body" if (b_mass > h_mass and b_mass > 1e-6) else "hair"
            kind = "hair"
        elif tmpl in HIP_TORSO_TEMPLATES:
            if any(tok in blob for tok in ("skirt", "dress", "裙", "スカート", "gown", "petticoat", "qun")):
                kind, mesh = "skirt", "body"
            else:
                kind, mesh = "cape", "body"
        else:
            kind, mesh = "ornament", "body"
        raw_chains.append(dict(path=path, main_idx=main_idx, root_parent=tmpl,
                               kind=kind, mesh=mesh, sort_name=source.bones[path[0]]["name"]))
    # deterministic ordering independent of shuffled PMX bone order
    raw_chains.sort(key=lambda c: ({"hair": 0, "skirt": 1, "cape": 2, "ornament": 3}[c["kind"]],
                                   c["sort_name"], len(c["path"])))
    # Enforce RE4R uint8 skinning & .chain.53 header budgets (<=255 weighted bones & <=255 chain groups per mesh):
    # Stage 1: If a mesh exceeds its physics bone budget, uniformly decimate overly-deep chains (e.g. 10-node
    # MMD skirt strips -> 5 nodes) BEFORE dropping any chains, so garment rings never split into animated vs
    # frozen adjacent panels. Dropped intermediate bones fold cleanly to their kept parent bone in the chain.
    # Stage 2: Only if still over budget after decimation, prune lowest-mass chains.
    MAX_PHYS_BONES_BY_MESH = {"body": 185, "hair": 220}
    MAX_CHAINS_BY_MESH = {"body": 120, "hair": 120}
    MAX_NODES_PER_CHAIN = 8  # Cap ultra-deep 40-50 node MMD hair/skirt strips to stable RE4R chain lengths
    for rc in raw_chains:
        rc["mass"] = float(sum(bone_mass[b] for b in rc["path"]))
    kept_raw_chains = []
    pruned_chain_count = 0
    decimated_chains = 0
    for rc in raw_chains:
        p = rc["path"]
        if len(p) > MAX_NODES_PER_CHAIN:
            idxs = sorted({int(round(k * (len(p) - 1) / (MAX_NODES_PER_CHAIN - 1))) for k in range(MAX_NODES_PER_CHAIN)})
            rc["path"] = [p[j] for j in idxs]
            decimated_chains += 1
    for mesh_tag in ("hair", "body"):
        mc = [rc for rc in raw_chains if rc["mesh"] == mesh_tag]
        bone_budget = MAX_PHYS_BONES_BY_MESH[mesh_tag]
        chain_budget = MAX_CHAINS_BY_MESH[mesh_tag]
        if sum(len(rc["path"]) for rc in mc) > bone_budget:
            for max_len in (6, 5, 4, 3):
                if sum(min(len(rc["path"]), max_len) for rc in mc) <= bone_budget or max_len == 3:
                    for rc in mc:
                        p = rc["path"]
                        if len(p) > max_len:
                            idxs = sorted({int(round(k * (len(p) - 1) / (max_len - 1))) for k in range(max_len)})
                            rc["path"] = [p[j] for j in idxs]
                            decimated_chains += 1
                    break
        if sum(len(rc["path"]) for rc in mc) <= bone_budget and len(mc) <= chain_budget:
            kept_raw_chains.extend(mc)
            continue
        ranked = sorted(mc, key=lambda c: (-c["mass"], -len(c["path"]), c["sort_name"]))
        used_b = 0
        chosen = []
        for rc in ranked:
            if len(chosen) >= chain_budget or used_b + len(rc["path"]) > bone_budget:
                pruned_chain_count += 1
                continue
            chosen.append(rc)
            used_b += len(rc["path"])
        chosen.sort(key=lambda c: ({"hair": 0, "skirt": 1, "cape": 2, "ornament": 3}[c["kind"]],
                                   c["sort_name"], len(c["path"])))
        kept_raw_chains.extend(chosen)
    if decimated_chains > 0 or pruned_chain_count > 0:
        print(f"[prepare] physics uint8 budget: decimated {decimated_chains} deep chains, "
              f"pruned {pruned_chain_count} low-mass chains (kept {len(kept_raw_chains)}/{len(raw_chains)})", flush=True)
    raw_chains = kept_raw_chains
    counters = {"hair": 0, "skirt": 0, "cape": 0, "ornament": 0}
    prefix_by_kind = {"hair": "PH_20_hair", "skirt": "PH_00_skirt",
                      "cape": "PH_00_cape", "ornament": "PH_00_orn"}

    # weighted vertex centroid of every candidate bone in converted coordinates
    cent_sum = {}
    cent_w = {}
    for k in range(4):
        ids_k = source.ids[:, k]; w_k = source.weights[:, k]
        for b in np.unique(ids_k[w_k > 0]):
            b = int(b)
            if b not in cand_set:
                continue
            m = (ids_k == b) & (w_k > 0)
            if b not in cent_sum:
                cent_sum[b] = np.zeros(3, dtype=np.float64); cent_w[b] = 0.0
            cent_sum[b] += (rig_result.pos[m] * w_k[m, None]).sum(0)
            cent_w[b] += float(w_k[m].sum())

    chains_meta = []
    bones_meta = []
    source_bone_to_name = {}
    for rc in raw_chains:
        path = rc["path"]; kind = rc["kind"]; mesh = rc["mesh"]
        idx = counters[kind]; counters[kind] += 1
        prefix = "PH_00_hair" if (kind == "hair" and mesh == "body") else prefix_by_kind[kind]
        cid = f"{kind}_{idx:02d}"
        names = [f"{prefix}_{idx:02d}_{j:02d}" for j in range(len(path))]
        end_name = f"{prefix}_{idx:02d}_End"
        pts = []
        for b in path:
            if b in cent_sum and cent_w[b] > 1e-9:
                p = cent_sum[b] / cent_w[b]
            else:
                p = np.asarray(source.bones[b]["p"], dtype=np.float64)
            pts.append([float(p[0]), float(p[1]), float(p[2])])
        # repair degenerate duplicate centroids using neighbour directions
        for j in range(1, len(pts)):
            d = np.array(pts[j]) - np.array(pts[j - 1])
            if float(np.linalg.norm(d)) < 1e-4:
                pts[j] = list(np.array(pts[j]) + np.array([0.0, -0.02 * (j + 1), 0.0]))
        seg_lens = [float(np.linalg.norm(np.array(pts[j + 1]) - np.array(pts[j]))) for j in range(len(pts) - 1)]
        mean_seg = float(np.mean(seg_lens)) if seg_lens else 0.04
        d_last = np.array(pts[-1]) - np.array(pts[-2]) if len(pts) >= 2 else np.array([0.0, -0.04, 0.0])
        dn = float(np.linalg.norm(d_last))
        u = d_last / dn if dn > 1e-9 else np.array([0.0, -1.0, 0.0])
        ext = max(0.02, min(0.08, 0.45 * mean_seg))
        end_pos = (np.array(pts[-1]) + u * ext).tolist()
        if kind == "hair":
            preset = chain.preset_for_hair_length(len(path))
        elif kind == "skirt":
            drop_y = float(pts[0][1] - end_pos[1])
            preset = chain.preset_for_skirt_drop(drop_y)
        elif kind == "cape":
            preset = "cape"
        else:
            preset = "ornament"
        root_parent = rc["root_parent"]
        # bones: root -> tip -> _End
        for j, (src_b, nm) in enumerate(zip(path, names)):
            parent = root_parent if j == 0 else names[j - 1]
            rec = dict(name=nm, parent=parent, pos=pts[j], kind=kind, mesh=mesh,
                       chain_id=cid, node_index=j, is_end=False, weighted=True,
                       source_bone=int(src_b), source_name=source.bones[src_b]["name"])
            bones_meta.append(rec)
            source_bone_to_name[src_b] = nm
        bones_meta.append(dict(name=end_name, parent=names[-1], pos=end_pos, kind=kind, mesh=mesh,
                               chain_id=cid, node_index=len(path), is_end=True, weighted=False,
                               source_bone=None, source_name=None))
        chains_meta.append(dict(
            chain_id=cid, kind=kind, preset=preset, mesh=mesh,
            file=f"{slot}00_20" if mesh == "hair" else f"{slot}00_00",
            root_parent=root_parent, end_name=end_name, end_pos=end_pos,
            bones=pts, source_bones=[dict(index=int(b), name=source.bones[b]["name"], new_name=nm)
                                     for b, nm in zip(path, names)],
            bone_names=names, root_pos=pts[0], nodeCount=len(pts) + 1,
            node_count=len(pts) + 1, end=dict(name=end_name, parent=names[-1], pos=end_pos),
            points=pts + [end_pos],
        ))

    # skipped single-bone candidates fold to nearest kept physical ancestor (if any)
    kept_set = set(source_bone_to_name)
    skipped_to_name = {}
    for b in sorted(cand_set - kept_set):
        cur = cand_parent.get(b); guard = 0; found = None
        while cur is not None and guard < nb + 5:
            if cur in source_bone_to_name:
                found = source_bone_to_name[cur]; break
            cur = cand_parent.get(cur); guard += 1
        skipped_to_name[b] = found

    target_hip = float(target_hip_height)
    collision_scale = chain.collider_scale_for_height(target_hip)
    hair_tpl_names = {b["name"] for b in template_info["templates"]["hair"]["bones"]}
    body_chains = [c for c in chains_meta if c["mesh"] == "body"]
    hair_chains = [c for c in chains_meta if c["mesh"] == "hair"]
    has_long_skirt = any(c["preset"] == "skirt_long" for c in body_chains)
    body_collider_tier = "long_skirt" if has_long_skirt else "layered"
    body_colliders = chain.build_body_colliders(target_hip, tier=body_collider_tier)
    hair_colliders = chain.build_hair_colliders(target_hip, available_bones=hair_tpl_names)

    # Long skirt panels move independently against the leg colliders.
    model_h = float(rig_result.pos[:, 1].max() - rig_result.pos[:, 1].min()) if len(rig_result.pos) else 1.75
    height_factor = max(0.6, model_h / chain.REFERENCE_CHARACTER_HEIGHT)
    gap_threshold = 0.45 * height_factor
    all_links = []
    link_groups = [("cape", [c for c in body_chains if c["kind"] == "cape"])]
    # Only link short skirt panels when there is no long skirt. Otherwise short
    # skirt-named chains are waist sashes/bows/tassels that should flutter independently.
    if not has_long_skirt:
        link_groups.append(("skirt", [c for c in body_chains if c["kind"] == "skirt"]))
    for link_kind, fam in link_groups:
        if len(fam) < 2:
            continue
        fam_input = [dict(end_name=c["end_name"], node_count=c["nodeCount"],
                          root_pos=c["root_pos"], end_pos=c["end_pos"])
                     for c in fam]
        links = chain.plan_links(fam_input, kind=link_kind, root_gap_threshold=gap_threshold)
        all_links.extend(links)
    if len(all_links) > 200:
        all_links = all_links[:200]

    body_doc = chain.build_chain_document(body_chains, body_colliders, links=all_links) if body_chains else None
    hair_doc = chain.build_chain_document(hair_chains, hair_colliders, links=[]) if hair_chains else None

    # validate each chain file strictly against ITS OWN mesh skeleton (body vs hair) + its own physics bones
    validations = {}
    for tag, doc in (("body", body_doc), ("hair", hair_doc)):
        if doc is None:
            continue
        skel = _template_parent_map(template_info, (tag,))
        main_names = set(skel)
        for b in bones_meta:
            if b["mesh"] == tag:
                skel[b["name"]] = b["parent"]
        rep = chain.resolve_chain_layout(doc, skel)
        # every root parent must be a legal main skeleton bone (not a physical/End bone)
        bad_roots = [g for g in rep["groups"]
                     if not g["resolvedOk"] or g["rootParentBone"] not in main_names
                     or str(g["rootParentBone"]).startswith("PH_")]
        rep["badRootParents"] = bad_roots
        rep["ok"] = bool(rep["unresolvedGroups"] == 0 and rep["unresolvedLinks"] == 0
                         and rep["unresolvedCollisions"] == 0 and not bad_roots)
        if not rep["ok"]:
            raise RuntimeError(f"generated {tag} chain doc failed self-validation: "
                               f"groups={rep['unresolvedGroups']} links={rep['unresolvedLinks']} "
                               f"collisions={rep['unresolvedCollisions']} badRoots={bad_roots[:3]}")
        validations[tag] = dict(ok=True, unresolvedGroups=rep["unresolvedGroups"],
                                unresolvedLinks=rep["unresolvedLinks"],
                                unresolvedCollisions=rep["unresolvedCollisions"],
                                groups=len(rep["groups"]), links=len(rep["links"]),
                                collisions=len(rep["collisions"]))
    files_meta = {}
    if prep_dir is not None:
        out_dir = ensure_dir(Path(prep_dir) / "chain_out")
        for tag, doc, fname in (("body", body_doc, f"{slot}00_00.chain.53"),
                                ("hair", hair_doc, f"{slot}00_20.chain.53")):
            if doc is None:
                continue
            p = out_dir / fname
            wr = chain.write_chain_file(p, doc)
            parsed = chain.parse_chain_file(p)
            if len(parsed["groups"]) != len(doc["groups"]) or len(parsed["links"]) != len(doc["links"]):
                raise RuntimeError("chain file re-parse count mismatch")
            files_meta[tag] = dict(file=fname, path=str(p), bytes=wr["bytes"], sha256=wr["sha256"],
                                   header={k: parsed["header"][k] for k in
                                           ("chainGroupCount", "chainSettingsCount",
                                            "chainModelCollisionCount", "chainLinkCount")},
                                   groups=len(parsed["groups"]), links=len(parsed["links"]),
                                   collisions=len(parsed["collisions"]))

    kind_counts = {k: sum(1 for c in chains_meta if c["kind"] == k) for k in ("skirt", "cape", "hair", "ornament")}
    plan = dict(
        enabled=True,
        target_hip_height=target_hip,
        collision_scale=collision_scale,
        min_collider_radius=chain.MIN_COLLIDER_RADIUS,
        root_gap_threshold=gap_threshold,
        counts=dict(chains=len(chains_meta), hair_chains=len(hair_chains),
                    body_chains=len(body_chains), links=len(all_links),
                    physics_bones=len(bones_meta),
                    weighted_physics_bones=sum(1 for b in bones_meta if b["weighted"]),
                    end_bones=sum(1 for b in bones_meta if b["is_end"]),
                    **kind_counts,
                    colliders_body=len(body_colliders), colliders_hair=len(hair_colliders)),
        chains=chains_meta,
        bones=bones_meta,
        links=[{k: v for k, v in l.items() if k not in ("nodes",)} | {"nodeCount": l["nodeCount"]}
               for l in all_links],
        files=files_meta,
        validation=validations,
        source_bone_to_name={str(k): v for k, v in source_bone_to_name.items()},
        skipped_bone_to_name={str(k): v for k, v in skipped_to_name.items() if v is not None},
    )
    return plan


def _detect_source_eye_bones(source):
    """Identify source left/right eye bones by universal name tokens."""
    left, right = set(), set()
    for i, b in enumerate(source.bones):
        nm = (b.get("name") or "").strip()
        low = nm.lower()
        if any(tok in nm for tok in ("左目", "左眼")) or any(
            tok in low for tok in ("l_eye", "eye_l", "eye.l", "left_eye", "left eye", "eyel")
        ):
            left.add(i)
        elif any(tok in nm for tok in ("右目", "右眼")) or any(
            tok in low for tok in ("r_eye", "eye_r", "eye.r", "right_eye", "right eye", "eyer")
        ):
            right.add(i)
    return left, right


def _split_triangles_by_vertex_limit(faces, pos, max_verts=60000):
    """Split a triangle array into spatially coherent chunks each using <= max_verts unique vertices.

    Fast-path returns ``[faces]`` untouched when ``len(unique(faces)) <= 65535``.
    """
    faces = np.asarray(faces, dtype=np.int64)
    if len(faces) == 0 or len(np.unique(faces)) <= 65535:
        return [faces]
    # Spatially sort triangles by centroid (Y primary, X secondary, Z tertiary) for tight chunk AABBs
    cent = pos[faces].mean(axis=1)
    order = np.lexsort((cent[:, 2], cent[:, 0], cent[:, 1]))
    f_sorted = faces[order]
    chunks = []
    seen = set()
    cur = []
    for tri in f_sorted:
        a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
        add = (a not in seen) + (b not in seen) + (c not in seen)
        if cur and len(seen) + add > max_verts:
            chunks.append(np.asarray(cur, dtype=np.int64))
            seen = {a, b, c}
            cur = [tri]
        else:
            seen.add(a); seen.add(b); seen.add(c)
            cur.append(tri)
    if cur:
        chunks.append(np.asarray(cur, dtype=np.int64))
    return chunks


_FACE_DETAIL_ONLY_TOKENS = ("lash", "睫毛", "睫", "teeth", "tooth", "牙", "齿", "tongue", "舌", "口腔", "mouth", "brow", "眉", "eye", "瞳", "眼")


def _select_primary_face(source, pos, face_mats_active):
    """Select the main face-skin material geometrically (largest 3D Y-span & area, avoiding tiny detail parts)."""
    if not face_mats_active:
        return None
    scored = []
    for mi in face_mats_active:
        m = source.materials[mi]
        f = source.faces[m["start"]:m["end"]]
        if len(f) == 0:
            continue
        vids = np.unique(f)
        p = pos[vids]
        span = p.max(0) - p.min(0)
        y_span = float(span[1])
        vol_proxy = float(max(span[0], 1e-4) * max(span[1], 1e-4) * max(span[2], 1e-4))
        nm = (m.get("name") or "").lower()
        tex_nm = (m.get("tex") or "").lower()
        is_detail_name = any(tok in nm for tok in _FACE_DETAIL_ONLY_TOKENS) and not ("face" in nm or "脸" in nm or "顔" in nm)
        # A real full face shell has y_span >= 0.08m and many triangles even if misnamed (e.g. '眼白' with face.png)
        is_large_shell = (y_span >= 0.08 and len(vids) >= 600)
        is_face_tex = any(tok in tex_nm for tok in ("face", "head", "脸", "顔"))
        tier = 2 if (is_large_shell and not is_detail_name) else (1 if is_large_shell else (0 if is_detail_name else 1))
        scored.append((tier, int(is_face_tex), y_span, len(vids), vol_proxy, mi))
    if not scored:
        return face_mats_active[0]
    scored.sort(reverse=True)
    return int(scored[0][-1])


def prepare_re4r(prep_dir, source, rig_result, parts, template_info, prefix, strategies,
                 bg_overrides=None, face_smooth_blend=0.80, model_name=None, physics="auto", slot="cha0",
                 guard_bones="auto"):
    prep = ensure_dir(Path(prep_dir).resolve())
    slot = normalize_slot(slot)
    tex_png = ensure_dir(prep / "tex_png")
    templates = template_info["templates"]
    body_tpl = templates["body"]
    tpl_bones = {b["name"]: b["index"] for b in body_tpl["bones"]}
    pos = rig_result.pos
    normals = rig_result.normals

    # ---- optional automatic physics extraction (.chain.53 + embedded physics bones)
    physics_plan = None
    if physics == "auto":
        target_hip = compute_target_hip_height(source, rig_result)
        physics_plan = extract_physics_plan(source, rig_result, template_info, target_hip, prep_dir=prep,
                                            parts=parts, slot=slot)
    elif physics != "off":
        raise ValueError(f"unknown physics mode {physics!r}")

    # ---- source bone -> template bone name
    bone_to_name = {}
    unmapped = []
    for i, raw in enumerate(source.role_of_bone):
        tn = role_to_template(raw) if raw is not None else None
        if tn is not None and tn in tpl_bones:
            bone_to_name[i] = tn
        elif source.bones[i].get("mass", 0) > 0:
            unmapped.append((i, source.bones[i]["name"], raw))
    # override with kept physics chains and fold skipped single-bone leftovers onto their ancestor
    if physics_plan:
        for k, nm in physics_plan["source_bone_to_name"].items():
            bone_to_name[int(k)] = nm
        for k, nm in physics_plan["skipped_bone_to_name"].items():
            bone_to_name[int(k)] = nm
    unmapped = [u for u in unmapped if u[0] not in bone_to_name]
    if unmapped:
        raise RuntimeError(f"weighted source bones without RE4R template bone: {unmapped[:6]}")
    weighted_bones = sorted(set(int(x) for x in source.ids[source.weights > 0].ravel()))
    missing = [i for i in weighted_bones if i not in bone_to_name]
    if missing:
        raise RuntimeError(f"unmapped weighted source bones: {missing[:8]}")
    name_list, W = target_weights(source, tpl_bones, bone_to_name)
    physics_name_set = set(physics_plan["source_bone_to_name"].values()) if physics_plan else set()
    physics_cols = [k for k, nm in enumerate(name_list) if nm in physics_name_set]

    # ---- texture keys and PNG generation (deduplicate shared source image + strategy + bg)
    texinfo = source.texture_info()
    used_keys = set()
    seen_tex_sig = {}
    tex_records = []
    key_of = {}
    for mi, m in enumerate(source.materials):
        strat = strategies.get(mi, "opaque")
        if strat == "skip":
            key_of[mi] = None
            continue
        has_tex = bool(m.get("texture_abs") and Path(m["texture_abs"]).is_file())
        if has_tex:
            bg_val = (bg_overrides or {}).get(mi)
            sig = (str(Path(m["texture_abs"]).resolve()).lower(),
                   "keep" if strat == "keep" else "opaque",
                   tuple(bg_val) if bg_val is not None else None)
            if sig in seen_tex_sig:
                key_of[mi] = seen_tex_sig[sig]
                continue
            base_key = (sanitize_key(Path(m["tex"]).stem) or sanitize_key(m["name"]) or f"Mat{mi}")[:16]
            key = base_key
            if key in used_keys:
                suffix = 2
                while f"{base_key}{suffix}" in used_keys:
                    suffix += 1
                key = f"{base_key}{suffix}"
            used_keys.add(key)
            seen_tex_sig[sig] = key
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
    face_mats_all = [mi for mi in groups["face"] if key_of.get(mi) is not None]
    primary_face = _select_primary_face(source, pos, face_mats_all)
    # Include secondary face-skin splits (e.g. faceA + faceB sharing the same face texture) in normal smoothing
    face_skin_mats = set()
    if primary_face is not None:
        face_skin_mats.add(primary_face)
        pf_key = key_of.get(primary_face)
        for mi in face_mats_all:
            if mi == primary_face or key_of.get(mi) != pf_key:
                continue
            nm = (source.materials[mi].get("name") or "").lower()
            if any(tok in nm for tok in _FACE_DETAIL_ONLY_TOKENS) and not ("face" in nm or "脸" in nm or "顔" in nm):
                continue
            face_skin_mats.add(mi)
    # anime face normal smoothing (generic: ellipsoidal face normals + smooth cylindrical neck normals)
    smooth_normals = normals.copy()
    face_stats = None
    face_tpl_pos = {b["name"]: np.asarray(b["p"], dtype=np.float64) for b in templates["face"]["bones"]}
    head_y = float(face_tpl_pos["Head"][1]) if "Head" in face_tpl_pos else float(pos[:, 1].max() - 0.2)
    neck1_y = float(face_tpl_pos["Neck_1"][1]) if "Neck_1" in face_tpl_pos else head_y - 0.032
    neck0_y = float(face_tpl_pos["Neck_0"][1]) if "Neck_0" in face_tpl_pos else head_y - 0.054
    neck_top_y = 0.5 * (head_y + neck1_y)
    if face_skin_mats:
        fv = np.unique(np.concatenate([
            source.faces[source.materials[mi]["start"]:source.materials[mi]["end"]].ravel()
            for mi in sorted(face_skin_mats)
        ]))
        fp = pos[fv]
        # compute face-head centre using vertices above the neck band so the chin isn't dragged down
        upper_mask = fp[:, 1] >= neck_top_y
        fcenter = (fp[upper_mask].mean(0) if upper_mask.any() else fp.mean(0)).copy()
        height = float(pos[:, 1].max() - pos[:, 1].min())
        fcenter[2] -= 0.025 * height          # behind the nose bridge for clean anime cel shadow sweep
        fcenter[1] -= 0.008 * height          # slight downward offset keeps cheeks/chin gently forward-lit
        radial = fp - fcenter
        radial[:, 1] *= 0.72                  # mild oblate ellipsoid softens downward overhead-light shadow
        radial = radial / np.maximum(np.linalg.norm(radial, axis=1, keepdims=True), 1e-12)
        # neck cylinder region: smooth horizontal radial normals eliminate vertical low-poly stripes
        neck_blend = np.clip((neck_top_y + 0.015 - fp[:, 1]) / 0.030, 0.0, 1.0)
        if np.any(neck_blend > 0):
            neck_pts = fp[fp[:, 1] < neck_top_y + 0.015]
            ncx = float(neck_pts[:, 0].mean()) if len(neck_pts) else 0.0
            ncz = float(neck_pts[:, 2].mean()) if len(neck_pts) else float(fcenter[2])
            cyl = np.column_stack([fp[:, 0] - ncx, np.full(len(fp), 0.05), fp[:, 2] - ncz])
            cyl = cyl / np.maximum(np.linalg.norm(cyl, axis=1, keepdims=True), 1e-12)
            target_n = (1.0 - neck_blend[:, None]) * radial + neck_blend[:, None] * cyl
            target_n = target_n / np.maximum(np.linalg.norm(target_n, axis=1, keepdims=True), 1e-12)
        else:
            target_n = radial
        sm = (1.0 - face_smooth_blend) * normals[fv] + face_smooth_blend * target_n
        sm = sm / np.maximum(np.linalg.norm(sm, axis=1, keepdims=True), 1e-12)
        smooth_normals[fv] = sm
        ang = np.degrees(np.arccos(np.clip((normals[fv] * sm).sum(1), -1, 1)))
        face_stats = dict(material=int(primary_face), name=source.materials[primary_face]["name"],
                          smoothed_materials=[int(x) for x in sorted(face_skin_mats)],
                          blend=face_smooth_blend, center=fcenter.tolist(),
                          mean_deg=float(ang.mean()), max_deg=float(ang.max()), vertices=int(len(fv)))

    # detect eye bones & available face-template eye/neck targets for lively face/neck rigging
    src_l_eye, src_r_eye = _detect_source_eye_bones(source)
    face_tpl_names = set(face_tpl_pos)
    tpl_l_eye = "L_Eye" if "L_Eye" in face_tpl_names else ("L_EyeIris" if "L_EyeIris" in face_tpl_names else None)
    tpl_r_eye = "R_Eye" if "R_Eye" in face_tpl_names else ("R_EyeIris" if "R_EyeIris" in face_tpl_names else None)
    has_neck_bones = ("Neck_1" in face_tpl_names) and ("Neck_0" in face_tpl_names)

    arrays = {}
    out = {"prefix": prefix, "slot": slot, "model_name": model_name or source.meta.get("name", ""),
           "tex_rel_dir": f"_Chainsaw/Character/ch/{prefix}",
           "face_primary_material": int(primary_face) if primary_face is not None else None,
           "face_normal_smoothing": face_stats, "textures": tex_records, "kinds": {}}
    uv_regression = None
    for kind in ("body", "face", "hair"):
        mat_ids = [mi for mi in groups[kind] if key_of.get(mi) is not None]
        out["kinds"][kind] = {"template_mesh": templates[kind]["file"], "materials": [], "submeshes": []}
        used_mat_names = set()
        out_i = 0
        for mi in mat_ids:
            m = source.materials[mi]
            f_all = source.faces[m["start"]:m["end"]]
            if len(f_all) == 0:
                continue
            chunks = _split_triangles_by_vertex_limit(f_all, pos, max_verts=60000)
            if len(chunks) > 1:
                print(f"[prepare] auto-split >65k material {m['name']!r} ({len(np.unique(f_all))} verts) "
                      f"into {len(chunks)} chunks", flush=True)
            for ci, f in enumerate(chunks):
                vids = np.unique(f)
                k = len(vids)
                if k > 65535:
                    raise RuntimeError(f"material {m['name']} chunk {ci} still has {k} unique vertices (>65535)")
                base_sub_name = f"{m['name']}_p{ci}" if len(chunks) > 1 else m["name"]
                sub_name = base_sub_name
                if sub_name in used_mat_names:
                    dup_i = 2
                    while f"{base_sub_name}_{dup_i}" in used_mat_names:
                        dup_i += 1
                    sub_name = f"{base_sub_name}_{dup_i}"
                used_mat_names.add(sub_name)
                inv = np.full(len(source.v), -1, dtype=np.int64); inv[vids] = np.arange(k)
                fl = inv[f].astype(np.int64)
                P = pos[vids].astype(np.float32)
                Nn = (smooth_normals if mi in face_skin_mats else normals)[vids].astype(np.float32)
                UV = source.uv[vids].astype(np.float32)
                use_skin_weights = (kind == "body")
                if kind == "hair" and physics_plan and physics_cols:
                    if float(W[np.ix_(vids, physics_cols)].sum(1).max()) > 1e-6:
                        use_skin_weights = True
                if use_skin_weights:
                    W_use = W
                    allowed_bones = {b["name"] for b in templates[kind]["bones"]}
                    if physics_plan:
                        allowed_bones |= {b["name"] for b in physics_plan["bones"] if b["mesh"] == kind}
                    bad_cols = [c for c, nm in enumerate(name_list) if nm not in allowed_bones]
                    if bad_cols and float(W[np.ix_(vids, bad_cols)].sum()) > 0:
                        # Fold cross-mesh physics bones (e.g. a hat-accessory vertex in body referencing a
                        # PH_20_hair_* bone) back onto that chain's root_parent (Head) or Head fallback.
                        phys_root = {}
                        if physics_plan:
                            for ch in physics_plan["chains"]:
                                for bn in ch["bone_names"]:
                                    phys_root[bn] = ch["root_parent"]
                        head_col = name_list.index("Head")
                        name_to_col_local = {nm: c for c, nm in enumerate(name_list)}
                        W_use = W.copy()
                        for c in bad_cols:
                            col_w = W_use[vids, c]
                            if not np.any(col_w > 0):
                                continue
                            fb_name = phys_root.get(name_list[c], "Head")
                            fb_col = name_to_col_local.get(fb_name, head_col)
                            if name_list[fb_col] not in allowed_bones:
                                fb_col = head_col
                            W_use[vids, fb_col] += col_w
                            W_use[vids, c] = 0.0
                    wid, ww = top4_rows(W_use, vids)
                    used_cols = sorted(set(int(x) for x in wid[ww > 0].ravel()))
                    colmap = np.zeros(len(name_list), dtype=np.int32)
                    for j, c in enumerate(used_cols):
                        colmap[c] = j
                    wid_l = colmap[wid].astype(np.int32)
                    wid_l[ww <= 0] = 0
                    ww_l = ww.astype(np.float32)
                    wnames = [name_list[c] for c in used_cols]
                else:
                    # face (and hair without physics bones): Head (+ natural source Neck/upper-chest) + live eye tracking + smooth neck bend
                    hm = rig_result.head_mass[vids]
                    neck_m = rig_result.masses.get("neck", np.zeros(len(source.v), dtype=np.float64))[vids]
                    chest_m = rig_result.masses.get("spine_1", np.zeros(len(source.v), dtype=np.float64))[vids]
                    hn = np.clip(hm + neck_m, 0.0, 1.0)
                    hnc = np.clip(hm + neck_m + chest_m, 0.0, 1.0)
                    if float(hn.mean()) < 0.85 or float(hnc.min()) < 0.90:
                        raise RuntimeError(f"{kind} material {m['name']} is not head/neck-weighted "
                                           f"(mean head+neck {hn.mean():.4f}, min head+neck+chest {hnc.min():.4f})")
                    wid_l = np.zeros((k, 4), dtype=np.int32)
                    ww_l = np.zeros((k, 4), dtype=np.float32); ww_l[:, 0] = 1.0
                    wnames = ["Head"]
                    if kind == "face":
                        # 1) Live eye-bone tracking (blend 0.65 Eye + 0.35 Head so flat anime irises never clip sockets)
                        if tpl_l_eye and tpl_r_eye and (src_l_eye or src_r_eye):
                            l_w = np.zeros(k, dtype=np.float64)
                            r_w = np.zeros(k, dtype=np.float64)
                            for slot_k in range(4):
                                ids_k = source.ids[vids, slot_k]; ws_k = source.weights[vids, slot_k]
                                for bi in src_l_eye:
                                    l_w += np.where(ids_k == bi, ws_k, 0.0)
                                for bi in src_r_eye:
                                    r_w += np.where(ids_k == bi, ws_k, 0.0)
                            if float(l_w.max()) > 0.2 or float(r_w.max()) > 0.2:
                                eye_gain = 0.65
                                l_col = len(wnames); wnames.append(tpl_l_eye)
                                r_col = len(wnames); wnames.append(tpl_r_eye)
                                for vi in range(k):
                                    le = float(l_w[vi]) * eye_gain
                                    re_ = float(r_w[vi]) * eye_gain
                                    tot = le + re_
                                    if tot > 1e-4:
                                        if tot > eye_gain:
                                            le *= eye_gain / tot; re_ *= eye_gain / tot; tot = eye_gain
                                        ww_l[vi, 0] = float(1.0 - tot)
                                        slot_i = 1
                                        if le > 1e-4:
                                            wid_l[vi, slot_i] = l_col; ww_l[vi, slot_i] = float(le); slot_i += 1
                                        if re_ > 1e-4:
                                            wid_l[vi, slot_i] = r_col; ww_l[vi, slot_i] = float(re_)
                        # 2) Smooth neck bend below jawline on primary face mesh (Head -> Neck_1 -> Neck_0 [-> Spine_2])
                        if has_neck_bones and (mi == primary_face or float(neck_m.max()) > 1e-3 or float(chest_m.max()) > 1e-3):
                            has_src_neck = (float(neck_m.max()) > 0.05) or (float(chest_m.max()) > 1e-3)
                            if has_src_neck:
                                # Trust the MMD author's painted neck weights so chin/jawline vertices stay 100% Head
                                t_neck = np.zeros(k, dtype=np.float64)
                            else:
                                # Only synthesize neck bend on rigid-Head models, strictly inside the rear/lower neck cylinder
                                y_span = max(neck1_y - neck0_y, 0.015)
                                head_z = float(face_tpl_pos["Head"][2]) if "Head" in face_tpl_pos else 0.0
                                in_neck_cyl = P[:, 2].astype(np.float64) < (head_z + 0.030)
                                t_neck = np.where(
                                    in_neck_cyl,
                                    np.clip((neck1_y + 0.004 - P[:, 1].astype(np.float64)) / y_span, 0.0, 1.0),
                                    0.0,
                                )
                            if np.any(t_neck > 1e-3) or has_src_neck:
                                n1_col = len(wnames); wnames.append("Neck_1")
                                n0_col = len(wnames); wnames.append("Neck_0")
                                has_sp2 = ("Spine_2" in face_tpl_names) and (float(chest_m.max()) > 1e-3)
                                sp2_col = (len(wnames), wnames.append("Spine_2"))[0] if has_sp2 else None
                                for vi in range(k):
                                    tv = float(t_neck[vi]) if mi == primary_face else 0.0
                                    sn = float(neck_m[vi])
                                    sc = float(chest_m[vi])
                                    if tv <= 1e-3 and sn <= 1e-3 and sc <= 1e-3:
                                        continue
                                    # Combine source neck/collar weights (if authored) with smooth neck cylinder bend
                                    w_sp2 = sc if (has_sp2 and sc > 1e-5) else 0.0
                                    w_n0 = max(0.40 * tv, 0.55 * sn + (0.0 if has_sp2 else sc))
                                    w_n1 = max(0.45 * tv, 0.45 * sn)
                                    tot_n = w_n0 + w_n1 + w_sp2
                                    if tot_n > 0.98:
                                        scale_n = 0.98 / tot_n
                                        w_n0 *= scale_n; w_n1 *= scale_n; w_sp2 *= scale_n
                                    w_hd = max(0.0, 1.0 - w_n1 - w_n0 - w_sp2)
                                    s_tot = w_hd + w_n1 + w_n0 + w_sp2
                                    wid_l[vi, 0] = 0; ww_l[vi, 0] = float(w_hd / s_tot)
                                    wid_l[vi, 1] = n1_col; ww_l[vi, 1] = float(w_n1 / s_tot)
                                    wid_l[vi, 2] = n0_col; ww_l[vi, 2] = float(w_n0 / s_tot)
                                    if has_sp2 and w_sp2 > 1e-5:
                                        wid_l[vi, 3] = sp2_col; ww_l[vi, 3] = float(w_sp2 / s_tot)
                                    else:
                                        wid_l[vi, 3] = 0; ww_l[vi, 3] = 0.0
                    row_s = ww_l.sum(axis=1, keepdims=True)
                    ww_l = (ww_l / np.maximum(row_s, 1e-12)).astype(np.float32)
                key = f"{kind}_{out_i}"
                arrays[key + "_P"] = P; arrays[key + "_N"] = Nn; arrays[key + "_UV"] = UV
                arrays[key + "_F"] = fl.astype(np.int32)
                arrays[key + "_WID"] = wid_l; arrays[key + "_WW"] = ww_l
                sub = dict(array_key=key, source_index=int(mi), name=sub_name, texture_key=key_of[mi],
                           tex_rel=f"_Chainsaw/Character/ch/{prefix}/{prefix}_{key_of[mi]}.tex",
                           vertices=int(k), triangles=int(len(fl)), weighted_names=wnames,
                           bounds=[P.min(0).tolist(), P.max(0).tolist()],
                           face_normals_smoothed=bool(mi in face_skin_mats))
                out["kinds"][kind]["materials"].append(sub_name)
                out["kinds"][kind]["submeshes"].append(sub)
                out_i += 1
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
        dark_frac = float(dark.mean()) if len(dark) else 0.0
        uv_regression = dict(material=int(primary_face), name=source.materials[primary_face]["name"],
                             loops=int(len(vids)), texture_png=rec["png"],
                             dark_loops_correct=int(dark.sum()), dark_loops_high_fraction=frac_high(dark),
                             dark_loops_flipped=int(dark_flip.sum()), dark_loops_flipped_high_fraction=frac_high(dark_flip),
                             dark_fraction=dark_frac,
                             convention="uv_pmx_v_down; mesh internal uv=[u,1-v]; file v=v_pmx")
        if dark.sum() > 0 and dark_frac < 0.65:
            # Flag a true V-flip (dark facial features erroneously pushed onto the crown > 85% Y)
            if uv_regression["dark_loops_high_fraction"] >= 0.05 and (
                uv_regression["dark_loops_high_fraction"] > uv_regression["dark_loops_flipped_high_fraction"] - 0.01
            ):
                assert uv_regression["dark_loops_high_fraction"] < 0.05, (
                    "UV regression: dark face texture features land on the crown", uv_regression)
    out["uv_regression"] = uv_regression
    write_json(prep / "uv_regression.json", uv_regression)
    out["weights"] = dict(target_bone_names=name_list, source_bones_mapped=len(bone_to_name),
                          weighted_source_bones=len(weighted_bones))
    # ---- closed-form 44 zero-weight guard-bone plan
    # In 'auto' mode, only inject *_end guard bones when the master body skeleton already uses *_end
    # guard bones (matching its cha000.skeleton.5). Injecting *_end bones into cha000_00.mesh while
    # inheriting a guardless master cha000.skeleton.5 (e.g. Shu) causes a hierarchy mismatch in-game.
    master_has_guard_bones = any(
        str(b.get("name", "")).endswith(("_end", "_endL", "_endR"))
        for b in body_tpl["bones"]
    )
    if guard_bones == "on" or (guard_bones == "auto" and master_has_guard_bones):
        gplan = plan_guard_bones(body_tpl["bones"], target_world_positions=None, coincident_neck=False)
        out["guard_bones"] = gplan
        if gplan["enabled"]:
            print(f"[prepare] guard bones: planned={gplan['planned_count']}/{gplan['spec_total']} "
                  f"(skipped={gplan['skipped_count']})", flush=True)
    elif guard_bones in ("off", "auto"):
        out["guard_bones"] = dict(enabled=False, planned_count=0, entries=[],
                                  reason="master_skeleton_has_no_guard_bones" if guard_bones == "auto" else "disabled")
        if guard_bones == "auto":
            print("[prepare] guard bones: auto-skipped (master cha000.skeleton.5 has no *_end guard bones)", flush=True)
    else:
        raise ValueError(f"unknown guard_bones mode {guard_bones!r}")
    # ---- automatic 8-point foot sole probes for Cutscene_Feet.lua (measured from converted mesh)
    out["foot_sole_probes"] = compute_foot_sole_probes(pos, W, name_list, body_tpl["bones"])
    if physics_plan is not None:
        # Mark a physics bone as weighted=True only if it actually survived into its own mesh's submeshes
        # (a chain node whose vertices were all in another mesh or pruned by top-4 truncation stays kinematic).
        actual_weighted = {}
        for k_mesh in ("body", "hair"):
            s_wn = set()
            for sp in out["kinds"][k_mesh]["submeshes"]:
                s_wn.update(sp["weighted_names"])
            actual_weighted[k_mesh] = s_wn
        for pb in physics_plan["bones"]:
            if not pb.get("is_end"):
                pb["weighted"] = bool(pb["name"] in actual_weighted.get(pb.get("mesh", "body"), set()))
        physics_plan["counts"]["weighted_physics_bones"] = sum(1 for b in physics_plan["bones"] if b["weighted"])
        slim = {k: v for k, v in physics_plan.items() if k not in ("source_bone_to_name", "skipped_bone_to_name")}
        out["physics"] = slim
        print(f"[prepare] physics auto: chains={slim['counts']['chains']} "
              f"(hair={slim['counts']['hair_chains']} body={slim['counts']['body_chains']}) "
              f"bones={slim['counts']['physics_bones']} links={slim['counts']['links']} "
              f"collider_scale={slim['collision_scale']:.4f} hip={slim['target_hip_height']:.4f}m", flush=True)
    else:
        out["physics"] = dict(enabled=False, counts=dict(chains=0, physics_bones=0, links=0))
    out["bounds"] = [pos.min(0).tolist(), pos.max(0).tolist()]
    write_json(prep / "prepared.json", out)
    return out
