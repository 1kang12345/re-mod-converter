"""Closed-form 44 zero-weight guard-bone solver for RE4R skeletons.

Inserting a zero-weight guard bone ``G`` (identity rotation, unit scale, local translation ``t_G``)
between parent ``P`` and native child bone ``C`` (``P -> G -> C``) while restoring ``C``'s local
translation to vanilla Leon's ``t_C_native`` solves cross-proportion cutscene breakage:

    t_G = (p_C_target - p_P_world) @ R_P.T - t_C_native
    t_C = t_C_native

Because RE4R animations and cutscenes overwrite native child bone local translations (``t_C``),
storing per-character proportion deltas (torso, neck length, shoulder width, arm/finger lengths)
on the untouched guard bone ``G`` keeps the character's proportions intact without warping meshes
or brute-force parameter tables.

Matrix convention (matching RE Mesh Editor / RE Engine ``.mesh.221108797``):
    row-vector multiplication: ``worldMatrix = localMatrix @ parent.worldMatrix``
    translation stored in row 3: ``M[3, 0:3]``.
"""
from __future__ import annotations

import copy
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

# Complete 44-guard specification verified across all 7 Ryouka RE4R Leon packages:
# (parent_name, guard_name, child_name, native_child_local_translation_xyz)
GUARD_BONE_SPECS: Tuple[Tuple[str, str, str, Tuple[float, float, float]], ...] = (
    # ---- Torso / Hip / Neck / Shoulder (10 + 2 clavicles = 12)
    ("Hip", "Hip_endL", "L_Thigh", (0.088458, -0.075214, 0.006749)),
    ("Hip", "Hip_endR", "R_Thigh", (-0.088458, -0.075214, 0.006749)),
    ("Hip", "Hip_end", "Spine_0", (0.0, 0.0, 0.0)),
    ("Spine_0", "Spine_0_end", "Spine_1", (0.0, 0.161479, 0.0)),
    ("Spine_1", "Spine_1_end", "Spine_2", (0.0, 0.161446, 0.0)),
    ("Spine_2", "Spine_2_end", "Neck_0", (0.0, 0.161907, 0.000043)),
    ("Neck_0", "Neck_0_end", "Neck_1", (0.0, 0.083770, 0.0)),
    ("Neck_1", "Neck_1_end", "Head", (0.0, 0.084401, -0.000057)),
    ("Spine_2", "Spine_2_endL", "L_Shoulder", (0.036542, 0.138633, 0.055099)),
    ("L_Shoulder", "L_Shoulder_end", "L_UpperArm", (0.142313, 0.005605, -0.049242)),
    ("Spine_2", "Spine_2_endR", "R_Shoulder", (-0.036542, 0.138633, 0.055099)),
    ("R_Shoulder", "R_Shoulder_end", "R_UpperArm", (-0.142313, 0.005605, -0.049242)),
    # ---- Left hand palm / metacarpals (6) + interphalangeal (10) = 16
    ("L_Hand", "L_Hand_endT", "L_Thumb1", (0.018483, -0.012317, 0.022927)),
    ("L_Thumb1", "L_Thumb1_end", "L_Thumb2", (0.043558, -0.000030, 0.031244)),
    ("L_Thumb2", "L_Thumb2_end", "L_Thumb3", (0.029857, 0.0, 0.0)),
    ("L_Hand", "L_Hand_endI", "L_IndexF1", (0.088394, 0.002175, 0.031855)),
    ("L_IndexF1", "L_IndexF1_end", "L_IndexF2", (0.045433, 0.000001, 0.0)),
    ("L_IndexF2", "L_IndexF2_end", "L_IndexF3", (0.022428, 0.0, 0.0)),
    ("L_Hand", "L_Hand_endM", "L_MiddleF1", (0.086339, 0.004643, 0.006620)),
    ("L_MiddleF1", "L_MiddleF1_end", "L_MiddleF2", (0.051057, 0.0, 0.0)),
    ("L_MiddleF2", "L_MiddleF2_end", "L_MiddleF3", (0.028541, 0.000002, 0.0)),
    ("L_Hand", "L_Hand_endP", "L_Palm", (0.025835, -0.000613, -0.010993)),
    ("L_Palm", "L_Palm_endR", "L_RingF1", (0.057045, 0.0, 0.0)),
    ("L_RingF1", "L_RingF1_end", "L_RingF2", (0.045702, 0.0, 0.0)),
    ("L_RingF2", "L_RingF2_end", "L_RingF3", (0.028348, 0.0, 0.0)),
    ("L_Palm", "L_Palm_endP", "L_PinkyF1", (0.051620, -0.007387, -0.020246)),
    ("L_PinkyF1", "L_PinkyF1_end", "L_PinkyF2", (0.038934, 0.0, 0.0)),
    ("L_PinkyF2", "L_PinkyF2_end", "L_PinkyF3", (0.022259, 0.0, 0.0)),
    # ---- Right hand palm / metacarpals (6) + interphalangeal (10) = 16
    ("R_Hand", "R_Hand_endT", "R_Thumb1", (-0.018483, -0.012318, 0.022927)),
    ("R_Thumb1", "R_Thumb1_end", "R_Thumb2", (-0.043557, -0.000031, 0.031244)),
    ("R_Thumb2", "R_Thumb2_end", "R_Thumb3", (-0.029857, 0.0, 0.0)),
    ("R_Hand", "R_Hand_endI", "R_IndexF1", (-0.088394, 0.002173, 0.031855)),
    ("R_IndexF1", "R_IndexF1_end", "R_IndexF2", (-0.045433, 0.0, 0.0)),
    ("R_IndexF2", "R_IndexF2_end", "R_IndexF3", (-0.022428, -0.000001, 0.0)),
    ("R_Hand", "R_Hand_endM", "R_MiddleF1", (-0.086339, 0.004642, 0.006620)),
    ("R_MiddleF1", "R_MiddleF1_end", "R_MiddleF2", (-0.051057, 0.0, 0.0)),
    ("R_MiddleF2", "R_MiddleF2_end", "R_MiddleF3", (-0.028541, 0.0, 0.0)),
    ("R_Hand", "R_Hand_endP", "R_Palm", (-0.025835, -0.000615, -0.010994)),
    ("R_Palm", "R_Palm_endR", "R_RingF1", (-0.057046, -0.000001, 0.0)),
    ("R_RingF1", "R_RingF1_end", "R_RingF2", (-0.045702, -0.000001, 0.0)),
    ("R_RingF2", "R_RingF2_end", "R_RingF3", (-0.028348, -0.000001, 0.0)),
    ("R_Palm", "R_Palm_endP", "R_PinkyF1", (-0.051620, -0.007388, -0.020246)),
    ("R_PinkyF1", "R_PinkyF1_end", "R_PinkyF2", (-0.038933, 0.0, 0.0)),
    ("R_PinkyF2", "R_PinkyF2_end", "R_PinkyF3", (-0.022258, -0.000001, 0.0)),
)

GUARD_BONE_NAMES = frozenset(g for _, g, _, _ in GUARD_BONE_SPECS)


def solve_guard_local_translation(
    parent_world_pos: np.ndarray,
    parent_world_rot: np.ndarray,
    child_target_world_pos: np.ndarray,
    child_native_local_t: np.ndarray,
) -> np.ndarray:
    """Closed-form guard local translation ``t_G`` in row-vector convention.

    Row-vector kinematics:
        p_C_world = (t_C_native + t_G) @ R_P + p_P_world
    =>  t_G = (p_C_target - p_P_world) @ inv(R_P) - t_C_native
    """
    dp = np.asarray(child_target_world_pos, dtype=np.float64) - np.asarray(parent_world_pos, dtype=np.float64)
    rp = np.asarray(parent_world_rot, dtype=np.float64).reshape(3, 3)
    # Use inv(R_P) rather than R_P.T so any slight non-unit scale in a template parent is still exact.
    rp_inv = np.linalg.inv(rp)
    return dp @ rp_inv - np.asarray(child_native_local_t, dtype=np.float64)


def plan_guard_bones(
    template_bones: List[dict],
    target_world_positions: Optional[Dict[str, Iterable[float]]] = None,
    coincident_neck: bool = False,
) -> dict:
    """Build a serializable guard-bone plan for a body skeleton.

    Parameters
    ----------
    template_bones:
        ``template_info["templates"]["body"]["bones"]`` list of ``{index, name, parent, p}``.
    target_world_positions:
        Optional override map ``{boneName: [x, y, z]}`` for child world positions (e.g. from
        ``preserve_proportion``). Defaults to each bone's existing template world position so
        meshes already aligned to the template suffer zero bind-pose shift while gaining full
        cutscene local-translation protection.
    coincident_neck:
        If True, target ``Neck_1`` at ``Neck_0``'s world position (matching Ryouka's zero-length
        ``Neck_0_end = (0, -0.08377, 0)`` convention); otherwise keep the template's ``Neck_1``
        world position so existing neck-blended weights stay undisturbed.
    """
    by_name = {str(b["name"]): b for b in template_bones}
    idx_to_name = {int(b["index"]): str(b["name"]) for b in template_bones}
    overrides = {str(k): [float(x) for x in v] for k, v in (target_world_positions or {}).items()}

    entries = []
    skipped = []
    for parent_name, guard_name, child_name, native_t in GUARD_BONE_SPECS:
        if parent_name not in by_name or child_name not in by_name:
            skipped.append(dict(guard=guard_name, parent=parent_name, child=child_name, reason="missing_bone"))
            continue
        c_rec = by_name[child_name]
        cur_parent = idx_to_name.get(int(c_rec["parent"]))
        # Only wire when child is currently under parent_name or already under guard_name
        if cur_parent not in (parent_name, guard_name):
            skipped.append(dict(guard=guard_name, parent=parent_name, child=child_name,
                                reason=f"parent_mismatch:{cur_parent}"))
            continue
        if child_name in overrides:
            tgt = overrides[child_name]
        elif coincident_neck and child_name == "Neck_1" and "Neck_0" in by_name:
            tgt = overrides.get("Neck_0", [float(x) for x in by_name["Neck_0"]["p"]])
        else:
            tgt = [float(x) for x in c_rec["p"]]
        entries.append(dict(
            parent=parent_name,
            guard=guard_name,
            child=child_name,
            native_local_t=[float(x) for x in native_t],
            target_world_pos=[float(x) for x in tgt],
        ))

    return dict(
        enabled=len(entries) > 0,
        spec_total=len(GUARD_BONE_SPECS),
        planned_count=len(entries),
        skipped_count=len(skipped),
        coincident_neck=bool(coincident_neck),
        entries=entries,
        skipped=skipped,
    )


def _rebuild_hierarchy_links(bone_list) -> None:
    """Recompute nextChildIndex and nextSiblingIndex consistently for the full skeleton."""
    children_by_parent: Dict[int, List[int]] = {}
    for idx, b in enumerate(bone_list):
        b.boneIndex = idx
        children_by_parent.setdefault(int(b.parentIndex), []).append(idx)
    for b in bone_list:
        b.nextChildIndex = -1
        b.nextSiblingIndex = -1
    for parent_idx, kids in children_by_parent.items():
        if parent_idx >= 0:
            bone_list[parent_idx].nextChildIndex = kids[0]
        for a, nxt in zip(kids, kids[1:]):
            bone_list[a].nextSiblingIndex = nxt


def _topological_order(bone_list) -> List[int]:
    """Return bone indices ordered parent-before-child."""
    n = len(bone_list)
    children: Dict[int, List[int]] = {}
    roots = []
    for i, b in enumerate(bone_list):
        p = int(b.parentIndex)
        if p < 0 or p >= n:
            roots.append(i)
        else:
            children.setdefault(p, []).append(i)
    order: List[int] = []
    stack = list(reversed(roots))
    visited = set()
    while stack:
        cur = stack.pop()
        if cur in visited:
            continue
        visited.add(cur)
        order.append(cur)
        for ch in reversed(children.get(cur, [])):
            stack.append(ch)
    if len(order) != n:
        raise RuntimeError(f"skeleton cycle detected: visited {len(order)}/{n} bones")
    return order


def _recompute_world_and_inverse(bone_list) -> None:
    """Propagate ``worldMatrix = localMatrix @ parent.worldMatrix`` and ``inverseMatrix``."""
    order = _topological_order(bone_list)
    world_mats: Dict[int, np.ndarray] = {}
    for idx in order:
        b = bone_list[idx]
        loc = np.asarray(b.localMatrix.matrix, dtype=np.float64).reshape(4, 4)
        p = int(b.parentIndex)
        if p < 0:
            w = loc.copy()
        else:
            w = loc @ world_mats[p]
        inv = np.linalg.inv(w)
        world_mats[idx] = w
        b.worldMatrix.matrix = w.tolist()
        b.inverseMatrix.matrix = inv.tolist()


def apply_guard_bones(skel, guard_plan: dict) -> dict:
    """Insert or update zero-weight guard bones in a ParsedREMesh skeleton in-place.

    Works on both real ``RE_Mesh_Editor`` ``ParsedREMesh.skeleton`` objects and lightweight
    mock skeletons used in unit tests (requiring ``boneList`` items with ``boneName``,
    ``boneIndex``, ``parentIndex``, ``nextChildIndex``, ``nextSiblingIndex``,
    ``symmetryBoneIndex``, ``useSecondaryWeight``, ``boundingBox``, and
    ``localMatrix.matrix`` / ``worldMatrix.matrix`` / ``inverseMatrix.matrix``).
    """
    if not guard_plan or not guard_plan.get("enabled"):
        return dict(applied=0, inserted=0, updated=0, max_child_pos_err=0.0, max_child_local_err=0.0)

    bl = skel.boneList
    name_to_idx = {b.boneName: i for i, b in enumerate(bl)}
    template_bone = copy.deepcopy(bl[0])

    # Snapshot original world transforms before any edit
    _recompute_world_and_inverse(bl)

    inserted = 0
    updated = 0
    applied_entries = []

    for ent in guard_plan["entries"]:
        pname = ent["parent"]
        gname = ent["guard"]
        cname = ent["child"]
        if pname not in name_to_idx or cname not in name_to_idx:
            continue
        p_idx = name_to_idx[pname]
        c_idx = name_to_idx[cname]
        parent_b = bl[p_idx]
        child_b = bl[c_idx]

        # Re-read current parent world matrix (updated as ancestor guards are inserted!)
        pw = np.asarray(parent_b.worldMatrix.matrix, dtype=np.float64).reshape(4, 4)
        p_world_pos = pw[3, 0:3]
        p_world_rot = pw[0:3, 0:3]
        native_t = np.asarray(ent["native_local_t"], dtype=np.float64)
        target_p = np.asarray(ent["target_world_pos"], dtype=np.float64)

        t_g = solve_guard_local_translation(p_world_pos, p_world_rot, target_p, native_t)

        g_local = np.eye(4, dtype=np.float64)
        g_local[3, 0:3] = t_g

        if gname in name_to_idx:
            g_idx = name_to_idx[gname]
            guard_b = bl[g_idx]
            guard_b.parentIndex = p_idx
            guard_b.localMatrix.matrix = g_local.tolist()
            guard_b.boundingBox = None
            guard_b.useSecondaryWeight = 0
            updated += 1
        else:
            guard_b = copy.deepcopy(template_bone)
            g_idx = len(bl)
            guard_b.boneName = gname
            guard_b.boneIndex = g_idx
            guard_b.parentIndex = p_idx
            guard_b.nextChildIndex = -1
            guard_b.nextSiblingIndex = -1
            guard_b.symmetryBoneIndex = g_idx
            guard_b.useSecondaryWeight = 0
            guard_b.boundingBox = None
            guard_b.localMatrix.matrix = g_local.tolist()
            bl.append(guard_b)
            name_to_idx[gname] = g_idx
            inserted += 1

        # Rewire child under guard and restore child local translation to native_t (keep child local rotation!)
        c_local = np.asarray(child_b.localMatrix.matrix, dtype=np.float64).reshape(4, 4)
        c_local[3, 0:3] = native_t
        child_b.parentIndex = g_idx
        child_b.localMatrix.matrix = c_local.tolist()

        # Immediately propagate world matrices so downstream guards (e.g. Spine_0_end -> Spine_1_end) see exact parent world!
        _recompute_world_and_inverse(bl)
        applied_entries.append((gname, cname, native_t, target_p, t_g))

    _rebuild_hierarchy_links(bl)
    _recompute_world_and_inverse(bl)

    # Strict self-verification
    max_pos_err = 0.0
    max_loc_err = 0.0
    max_rot_err = 0.0
    weighted_set = set(getattr(skel, "weightedBones", None) or [])
    for gname, cname, native_t, target_p, _ in applied_entries:
        gb = bl[name_to_idx[gname]]
        cb = bl[name_to_idx[cname]]
        assert gname not in weighted_set, f"guard bone {gname} must stay 0-weight"
        gl = np.asarray(gb.localMatrix.matrix, dtype=np.float64).reshape(4, 4)
        cl = np.asarray(cb.localMatrix.matrix, dtype=np.float64).reshape(4, 4)
        cw = np.asarray(cb.worldMatrix.matrix, dtype=np.float64).reshape(4, 4)
        max_rot_err = max(max_rot_err, float(np.max(np.abs(gl[0:3, 0:3] - np.eye(3)))))
        max_loc_err = max(max_loc_err, float(np.linalg.norm(cl[3, 0:3] - native_t)))
        max_pos_err = max(max_pos_err, float(np.linalg.norm(cw[3, 0:3] - target_p)))

    assert max_rot_err < 1e-6, f"guard bone non-identity rotation: {max_rot_err}"
    assert max_loc_err < 1e-5, f"guarded child local_t mismatch: {max_loc_err}"
    assert max_pos_err < 1e-4, f"guarded child world pos mismatch: {max_pos_err}"

    return dict(
        applied=len(applied_entries),
        inserted=inserted,
        updated=updated,
        max_guard_rot_err=max_rot_err,
        max_child_local_err=max_loc_err,
        max_child_pos_err=max_pos_err,
        guard_names=[x[0] for x in applied_entries],
    )
