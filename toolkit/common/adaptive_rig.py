"""Size-adaptive universal rig & geometry alignment engine (zero character hard-coding).

Everything is derived from
  * the semantic bone map (``directMap`` / ``foldToAncestorMap``) exported by re6-mod-assistant,
  * measured 3D joint positions of the *source* skeleton,
  * target skeleton landmarks supplied by the backend (RE6 master .mod or RE4R master .mesh).

No bone index tables, no fixed height tables and no material names are hard-coded here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from .source import FINGER_TOKENS, TWIST_TOKENS, canonical_role, is_finger_name, name_has_finger_token


CANON_BODY_ROLES = ["root", "hips", "spine_0", "spine_1", "neck", "head",
                    "l_clavicle", "l_humerus", "l_forearm", "l_wrist",
                    "r_clavicle", "r_humerus", "r_forearm", "r_wrist",
                    "l_femur", "l_tibia", "l_ankle", "l_ball",
                    "r_femur", "r_tibia", "r_ankle", "r_ball"]
FINGERS = ("thumb", "index", "middle", "ring", "little")
HAND_CHAIN = ["humerus", "forearm", "wrist"]


def rotation_between(u, v):
    u = np.asarray(u, dtype=np.float64); v = np.asarray(v, dtype=np.float64)
    u = u / np.linalg.norm(u); v = v / np.linalg.norm(v)
    axis = np.cross(u, v); sn = np.linalg.norm(axis); cs = float(np.clip(u @ v, -1, 1))
    if sn < 1e-12:
        if cs > 0:
            return np.eye(3)
        t = np.array([1.0, 0, 0]) if abs(u[0]) < 0.9 else np.array([0, 1.0, 0])
        ax = np.cross(u, t); ax /= np.linalg.norm(ax)
        return rot_from_vec(ax, np.pi)
    return rot_from_vec(axis / sn, np.arctan2(sn, cs))


def rot_from_vec(axis, angle):
    axis = np.asarray(axis, dtype=np.float64)
    n = np.linalg.norm(axis)
    if n < 1e-12:
        return np.eye(3)
    x, y, z = axis / n
    c, s = np.cos(angle), np.sin(angle)
    C = 1.0 - c
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                     [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                     [z * x * C - y * s, z * y * C + x * s, c + z * z * C]], dtype=np.float64)


def _smoothstep(u):
    u = np.clip(u, 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)


def normalize_rows(a, eps=1e-12):
    a = np.asarray(a, dtype=np.float64)
    return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), eps)


# --------------------------------------------------------------------------- target
@dataclass
class TargetRig:
    """Target skeleton landmarks (canonical role -> 3D joint, target coordinate space)."""
    coords: Dict[str, np.ndarray]
    head_anchor: np.ndarray
    face_center: Optional[np.ndarray] = None
    ref_height: float = 0.0
    name: str = "target"
    ground_y: float = 0.0


def target_from_roles(mapping: Dict[str, np.ndarray], head_anchor=None, face_center=None, name="target",
                      ground_y=0.0):
    coords = {canonical_role(k): np.asarray(v, dtype=np.float64) for k, v in mapping.items()}
    if face_center is not None:
        fc = np.asarray(face_center, dtype=np.float64)
        anchor = fc if head_anchor is None else np.asarray(head_anchor, dtype=np.float64)
    else:
        anchor = np.asarray(head_anchor if head_anchor is not None else coords["head"], dtype=np.float64)
    return TargetRig(coords=coords, head_anchor=anchor,
                     face_center=None if face_center is None else np.asarray(face_center, dtype=np.float64),
                     ref_height=float(coords["head"][1]), name=name, ground_y=float(ground_y))


# --------------------------------------------------------------------------- rig
class AdaptiveRig:
    """Measures source joints and aligns arbitrary source geometry to a target skeleton."""

    def __init__(self, source, target: TargetRig, strategy: str = "fit_target",
                 face_materials=None, shoulder_blend: bool = True, head_scale="none"):
        if strategy not in ("fit_target", "preserve_proportion"):
            raise ValueError(f"unknown strategy {strategy!r}")
        self.source = source
        self.target = target
        self.strategy = strategy
        self.face_materials = list(face_materials or [])
        self.shoulder_blend = shoulder_blend
        self.head_scale_spec = head_scale
        if source.role_of_bone is None:
            raise RuntimeError("source has no bone preset")
        roles, unmapped = source.resolve_roles()
        if unmapped:
            raise RuntimeError(f"weighted source bones without semantic role: {unmapped[:12]}")
        self.raw_roles = roles
        self.masses = self._canonical_masses()
        self.landmarks = self._measure_landmarks()
        self.proportions = self._measure_proportions()

    # ------------------------------------------------------------------ masses
    def _canonical_masses(self):
        src = self.source
        n = len(src.v)
        masses = {}
        canon = [canonical_role(r) for r in self.raw_roles]
        for k in range(4):
            col = src.ids[:, k]
            wt = src.weights[:, k]
            for b in np.unique(col[wt > 0]):
                b = int(b)
                r = canon[b]
                if r is None:
                    raise RuntimeError(f"bone {b} has no canonical role")
                if r not in masses:
                    masses[r] = np.zeros(n, dtype=np.float64)
                m = (col == b)
                masses[r][m] += wt[m]
        return masses

    def mass_sum(self, predicate):
        out = np.zeros(len(self.source.v), dtype=np.float64)
        for r, a in self.masses.items():
            if predicate(r):
                out += a
        return out

    # --------------------------------------------------------------- landmarks
    def _candidates(self, canon_name, allow_fingers=False):
        out = []
        for i, b in enumerate(self.source.bones):
            if canonical_role(self.raw_roles[i]) != canon_name:
                continue
            if self.raw_roles[i] is None:
                continue
            nm = b["name"]
            if not allow_fingers and is_finger_name(nm):
                continue
            if canon_name.endswith(("_humerus", "_forearm", "_tibia", "_femur")):
                low = nm.lower()
                if any(t in low for t in ["捩", "ねじり", "twist", "肩p", "肩c", "shoulderp", "shoulderc"]):
                    continue
            if canon_name == "head":
                low = nm.lower()
                if any(t in nm or t in low for t in ("目", "眼", "eye", "hair", "髪", "发")):
                    continue
            direct = self.source.role_method[i] == "direct"
            out.append((i, float(b.get("mass", 0.0)), direct))
        # Prefer direct humanoid bones over folded secondary/physics child bones (e.g. hair_root > 頭 mass)
        direct_only = [t for t in out if t[2]]
        return direct_only if direct_only else out

    def _ancestor_path(self, i):
        path = []
        seen = set()
        while i >= 0 and i not in seen:
            seen.add(i)
            path.append(i)
            i = self.source.bones[i]["parent"]
        return path

    def _choose_limb_chain(self, side, keys):
        cands = [self._candidates(f"{side}_{k}") for k in keys]
        if any(not c for c in cands):
            missing = [f"{side}_{k}" for k, c in zip(keys, cands) if not c]
            raise RuntimeError(f"no source bone candidate for roles {missing}")
        best = None
        for i0, m0, d0 in cands[0]:
            a0 = set(self._ancestor_path(i0))
            for i1, m1, d1 in cands[1]:
                if i0 not in set(self._ancestor_path(i1)):
                    continue
                for i2, m2, d2 in cands[2]:
                    if i1 not in set(self._ancestor_path(i2)):
                        continue
                    if len(keys) == 4:
                        for i3, m3, d3 in cands[3]:
                            if i2 not in set(self._ancestor_path(i3)):
                                continue
                            score = (m0 + m1 + m2 + m3) + 1.0 * (d0 + d1 + d2 + d3)
                            if best is None or score > best[0]:
                                best = (score, [i0, i1, i2, i3])
                    else:
                        score = (m0 + m1 + m2) + 1.0 * (d0 + d1 + d2)
                        if best is None or score > best[0]:
                            best = (score, [i0, i1, i2])
        if best is None:
            raise RuntimeError(f"roles {keys} for side {side} do not form an ancestor chain")
        return best[1]

    def _measure_landmarks(self):
        src = self.source
        bones = src.bones
        idx = {}
        # spine: start at the highest-mass direct 'head' bone and walk to root.
        head_c = sorted(self._candidates("head"), key=lambda t: (-int(t[2]), -t[1]))
        if not head_c:
            raise RuntimeError("no source bone maps to role 'head'")
        head_i = head_c[0][0]
        idx["head"] = head_i
        path = self._ancestor_path(head_i)
        pos = {b: k for k, b in enumerate(path)}
        # nearest ancestor for each spine role
        for role, wanted in [("neck", "neck"), ("spine_1", "spine_1"), ("spine_0", "spine_0"), ("hips", "hips")]:
            cand = [c for c in self._candidates(wanted) if c[0] in pos]
            if not cand:
                raise RuntimeError(f"spine role {wanted} not found on the ancestor chain of 'head'")
            # nearest to head wins; tie -> higher mass/direct
            cand.sort(key=lambda t: (pos[t[0]], -t[1], -t[2]))
            idx[role] = cand[0][0]
        # limbs
        for side in ("l", "r"):
            arm = self._choose_limb_chain(side, ["clavicle", "humerus", "forearm", "wrist"])
            leg = self._choose_limb_chain(side, ["femur", "tibia", "ankle"])
            for k, i in zip(["clavicle", "humerus", "forearm", "wrist"], arm):
                idx[f"{side}_{k}"] = i
            for k, i in zip(["femur", "tibia", "ankle"], leg):
                idx[f"{side}_{k}"] = i
            # ball / toe: prefer role match, else farthest vertex-weighted foot bone is not needed
            ball_c = self._candidates(f"{side}_ball")
            if ball_c:
                ball_c.sort(key=lambda t: (-t[2], -t[1]))
                idx[f"{side}_ball"] = ball_c[0][0]
            else:
                idx[f"{side}_ball"] = idx[f"{side}_ankle"]
            # fingertip: distal finger bone (role-aware for RE4R, name-token aware for RE6)
            tip_pos = None
            mid_roles = [r for r in self.masses if r and r.startswith(f"{side}_hand_middle_")]
            if mid_roles:
                # highest index = distal phalanx
                r = sorted(mid_roles)[-1]
                fi = [i for i in range(len(bones)) if canonical_role(self.raw_roles[i]) == r and bones[i].get("mass", 0) > 0]
                if fi:
                    tip_pos = np.array(bones[max(fi, key=lambda i: bones[i].get("mass", 0))]["p"], dtype=float)
            if tip_pos is None:
                wrist_p = np.array(bones[idx[f"{side}_wrist"]]["p"], dtype=float)
                finger_bones = []
                for i, b in enumerate(bones):
                    if is_finger_name(b["name"]) and b.get("mass", 0) > 0:
                        r = canonical_role(self.raw_roles[i])
                        if r == f"{side}_wrist" or (r and r.startswith(f"{side}_hand_")):
                            finger_bones.append((float(np.linalg.norm(np.array(b["p"]) - wrist_p)), i))
                if finger_bones:
                    finger_bones.sort(reverse=True)
                    tip_pos = np.array(bones[finger_bones[0][1]]["p"], dtype=float)
            if tip_pos is None:
                w = np.array(bones[idx[f"{side}_wrist"]]["p"], dtype=float)
                tip_pos = w + (w - np.array(bones[idx[f"{side}_forearm"]]["p"], dtype=float)) * 0.5
            self._finger_tip = getattr(self, "_finger_tip", {})
            self._finger_tip[side] = tip_pos
            idx[f"{side}_tip"] = None
        self.bone_index = idx
        lm = {k: (np.array(bones[i]["p"], dtype=np.float64) if i is not None else None) for k, i in idx.items()}
        lm["l_tip"] = self._finger_tip["l"]
        lm["r_tip"] = self._finger_tip["r"]
        # per-finger joint positions & optional distal tip bones (used when target supplies 30 finger pivots)
        self.finger_landmarks = {}
        self.finger_tips = {}
        for side in ("l", "r"):
            fdict = {}
            for finger in FINGERS:
                jpos = {}
                jidx = {}
                for j in range(3):
                    role = f"{side}_hand_{finger}_{j}"
                    cands = [(i, float(bones[i].get("mass", 0.0)), src.role_method[i] == "direct")
                             for i in range(len(bones)) if canonical_role(self.raw_roles[i]) == role]
                    if not cands:
                        continue
                    # prefer direct-mapped joint bone over folded tip helpers
                    cands.sort(key=lambda t: (-int(t[2]), -t[1]))
                    bi = cands[0][0]
                    jidx[j] = bi
                    jpos[j] = np.array(bones[bi]["p"], dtype=np.float64)
                if len(jpos) == 3:
                    fdict[finger] = jpos
                    # check for explicit distal tip child bone (e.g. MMD '…先')
                    tip_cands = [i for i in range(len(bones))
                                 if bones[i]["parent"] == jidx[2]
                                 and float(np.linalg.norm(np.array(bones[i]["p"], dtype=np.float64) - jpos[2])) > 1e-4]
                    if tip_cands:
                        tip_cands.sort(key=lambda i: -float(bones[i].get("mass", 0.0)))
                        self.finger_tips[(side, finger)] = np.array(bones[tip_cands[0]]["p"], dtype=np.float64)
                    else:
                        self.finger_tips[(side, finger)] = jpos[2] + (jpos[2] - jpos[1]) * 0.75
            self.finger_landmarks[side] = fdict
        return lm

    def _measure_proportions(self):
        src = self.source
        L = self.landmarks
        top = float(src.v[:, 1].max())
        ground = float(src.v[:, 1].min())
        height = top - ground
        arm_up = {s: float(np.linalg.norm(L[f"{s}_forearm"] - L[f"{s}_humerus"])) for s in "lr"}
        arm_low = {s: float(np.linalg.norm(L[f"{s}_wrist"] - L[f"{s}_forearm"])) for s in "lr"}
        leg_up = {s: float(np.linalg.norm(L[f"{s}_tibia"] - L[f"{s}_femur"])) for s in "lr"}
        leg_low = {s: float(np.linalg.norm(L[f"{s}_ankle"] - L[f"{s}_tibia"])) for s in "lr"}
        drop = {}
        for s in "lr":
            v = L[f"{s}_forearm"] - L[f"{s}_humerus"]
            drop[s] = float(np.degrees(np.arctan2(-v[1], abs(v[0]))))
        avg_drop = 0.5 * (drop["l"] + drop["r"])
        pose = "T" if abs(avg_drop) < 12.0 else ("A" if avg_drop > 0 else "raised")
        return dict(
            total_height=height, ground=ground, top=top,
            head_y=float(L["head"][1]), hips_y=float(L["hips"][1]),
            shoulder_y=float(0.5 * (L["l_humerus"][1] + L["r_humerus"][1])),
            leg_length=float(0.5 * (L["l_femur"][1] + L["r_femur"][1]) - 0.5 * (L["l_ankle"][1] + L["r_ankle"][1])),
            torso_length=float(0.5 * (L["l_humerus"][1] + L["r_humerus"][1]) - 0.5 * (L["l_femur"][1] + L["r_femur"][1])),
            arm_upper=arm_up, arm_lower=arm_low, leg_upper=leg_up, leg_lower=leg_low,
            arm_drop_deg=drop, average_arm_drop_deg=avg_drop, pose=pose,
        )

    # ------------------------------------------------------------------ source head anchor & scale
    def _resolve_head_scale(self, s, head_mass):
        """Return isotropic head scale multiplier k_head.

        * 'none' / None: 1.0 (preserve raw source head-to-body ratio).
        * float (e.g. 0.86): explicit isotropic multiplier clamped to [0.65, 1.35].
        * 'auto': measure face/skull height vs target neck-to-ground height; if the source
          is a chibi/large-head anime sculpt (face_h / target_head_y > 0.140, matching RE4R
          Shu 0.138 / Tinsley 0.122 / Timeless 0.142), smoothly scale the head down
          isotropically into [0.80, 1.00]. Already realistic/8-head models stay at 1.00.
        """
        spec = self.head_scale_spec
        if spec is None or str(spec).lower() in ("none", "off", "raw"):
            return 1.0
        if str(spec).lower() != "auto":
            val = float(spec)
            if not (0.65 <= val <= 1.35):
                raise ValueError(f"head_scale must be in [0.65, 1.35], got {val}")
            return val
        if self.face_materials:
            ix = np.unique(np.concatenate([
                self.source.faces[self.source.materials[mi]["start"]:self.source.materials[mi]["end"]]
                for mi in self.face_materials
            ]))
            # Exclude lower-neck vertices below the neck joint so long-neck face shells measure true face height
            neck_y = float(self.landmarks["neck"][1])
            ix_head = ix[(head_mass[ix] >= 0.85) & (self.source.v[ix, 1] >= neck_y)]
            if len(ix_head) >= 20:
                ix = ix_head
        else:
            ix = np.where(head_mass > 0.9)[0]
        if len(ix) == 0:
            return 1.0
        face_h = float(self.source.v[ix, 1].max() - self.source.v[ix, 1].min()) * s
        tgt_span = max(float(self.target.coords["head"][1] - self.target.ground_y), 0.5)
        ratio = face_h / tgt_span
        max_ratio = 0.140
        if ratio <= max_ratio:
            return 1.0
        return float(np.clip(max_ratio / ratio, 0.80, 1.0))

    def source_head_anchor(self):
        """Match anchor semantics to the target: use face bbox centre only when the target
        also supplies a face_center (e.g. RE4R); otherwise align the head joint directly to
        the target head joint (e.g. RE6) so the head does not sink into the neck."""
        if self.target.face_center is not None and self.face_materials:
            ix = np.unique(np.concatenate([self.source.faces[self.source.materials[mi]["start"]:self.source.materials[mi]["end"]]
                                           for mi in self.face_materials]))
            return 0.5 * (self.source.v[ix].min(0) + self.source.v[ix].max(0))
        return self.landmarks["head"].copy()

    # ------------------------------------------------------------------ transform
    def _warp_fit_target(self, s):
        src = self.source; L = self.landmarks; T = self.target.coords
        v = src.v
        top = self.proportions["top"]; ground = self.proportions["ground"]
        keys = ["ball", "ankle", "tibia", "femur", "humerus", "neck", "head"]
        # source anchors: use average left/right heights for legs/shoulder
        sy = [ground]
        for k in keys:
            if k in ("ball", "ankle", "tibia", "femur"):
                sy.append(0.5 * (L[f"l_{k}"][1] + L[f"r_{k}"][1]))
            elif k == "humerus":
                sy.append(0.5 * (L["l_humerus"][1] + L["r_humerus"][1]))
            else:
                sy.append(L[k][1])
        anchors = np.array(sy + [top], dtype=np.float64)
        if not np.all(np.diff(anchors) > 1e-6):
            # collapse duplicate anchors (e.g. degenerate feet) to keep interpolation monotonic
            keep = [0]
            for i in range(1, len(anchors)):
                if anchors[i] > anchors[keep[-1]] + 1e-6:
                    keep.append(i)
            if keep[-1] != len(anchors) - 1:
                keep[-1] = len(anchors) - 1
            anchors = anchors[keep]
        else:
            keep = list(range(len(anchors)))
        def ty(k):
            if k in ("ball", "ankle", "tibia", "femur"):
                return 0.5 * (T[f"l_{k}"][1] + T[f"r_{k}"][1])
            if k == "humerus":
                return 0.5 * (T["l_humerus"][1] + T["r_humerus"][1])
            return T[k][1]
        heights_full = [float(self.target.ground_y)] + [ty(k) for k in keys] + [ty("head") + (top - L["head"][1]) * s]
        heights = np.array([heights_full[i] for i in keep], dtype=np.float64)
        if not np.all(np.diff(heights) > 0):
            raise RuntimeError(f"non-monotonic target anchors: {heights}")
        out = np.empty_like(v)
        out[:, 1] = np.interp(v[:, 1], anchors, heights)
        # depth offsets per anchor
        dvals = []
        for k in ["ball", "ankle", "tibia", "femur", "humerus", "neck", "head"]:
            if k in ("ball", "ankle", "tibia", "femur"):
                ls = 0.5 * (L[f"l_{k}"][2] + L[f"r_{k}"][2]); ts = 0.5 * (T[f"l_{k}"][2] + T[f"r_{k}"][2])
            elif k == "humerus":
                ls = 0.5 * (L["l_humerus"][2] + L["r_humerus"][2]); ts = 0.5 * (T["l_humerus"][2] + T["r_humerus"][2])
            else:
                ls = L[k][2]; ts = T[k][2]
            dvals.append(ts - ls * s)
        depth_full = [dvals[0]] + dvals + [dvals[-1]]
        depth = np.array([depth_full[i] for i in keep], dtype=np.float64)
        out[:, 2] = v[:, 2] * s + np.interp(v[:, 1], anchors, depth)

        # Anti-crush upper-chest / collarbone guard:
        # When humerus->neck compresses severely (< 0.72x of smooth femur->head torso scale), a naive
        # piecewise Y-warp crushes the collarbone into a flat shelf right under the chin and exaggerates
        # chest height & forward bust projection. Smooth the central torso linearly from femur->head and
        # match its Z aspect ratio isotropically, tapering smoothly back to exact shoulder height laterally.
        sy_f = 0.5 * (L["l_femur"][1] + L["r_femur"][1])
        sy_h = 0.5 * (L["l_humerus"][1] + L["r_humerus"][1])
        sy_n = float(L["neck"][1]); sy_hd = float(L["head"][1])
        ty_f = 0.5 * (T["l_femur"][1] + T["r_femur"][1])
        ty_h = 0.5 * (T["l_humerus"][1] + T["r_humerus"][1])
        ty_n = float(T["neck"][1]); ty_hd = float(T["head"][1])
        sh_x_src = abs(L["l_humerus"][0] - 0.5 * (L["l_humerus"][0] + L["r_humerus"][0]))
        if (sy_n - sy_h) > 1e-4 and (sy_hd - sy_f) > 1e-4:
            r_hn = (ty_n - ty_h) / ((sy_n - sy_h) * s)
            r_torso = (ty_hd - ty_f) / ((sy_hd - sy_f) * s)
            if r_hn < 0.72 * r_torso and r_torso < 1.05:
                in_torso = (v[:, 1] > sy_f) & (v[:, 1] < sy_hd)
                if np.any(in_torso):
                    u_t = np.clip((v[in_torso, 1] - sy_f) / (sy_hd - sy_f), 0.0, 1.0)
                    y_smooth = ty_f + u_t * (ty_hd - ty_f)
                    tz_f = 0.5 * (T["l_femur"][2] + T["r_femur"][2])
                    tz_hd = float(T["head"][2])
                    sz_f = 0.5 * (L["l_femur"][2] + L["r_femur"][2])
                    sz_hd = float(L["head"][2])
                    dz_smooth = (tz_f - sz_f * s) + u_t * ((tz_hd - sz_hd * s) - (tz_f - sz_f * s))
                    z_smooth = v[in_torso, 2] * s + dz_smooth
                    if r_torso < 0.98:
                        z_spine = tz_f + u_t * (tz_hd - tz_f)
                        taper_z = np.sin(np.pi * u_t)
                        k_z = 1.0 + (r_torso - 1.0) * taper_z
                        z_smooth = z_spine + (z_smooth - z_spine) * k_z
                    # Apply across central torso/chest/collarbone, tapering smoothly to 0 at shoulder pivots
                    lat = np.abs(v[in_torso, 0]) / max(sh_x_src, 1e-6)
                    cw = 1.0 - _smoothstep((lat - 0.60) / 0.40)
                    out[in_torso, 1] = out[in_torso, 1] + cw * (y_smooth - out[in_torso, 1])
                    out[in_torso, 2] = out[in_torso, 2] + cw * (z_smooth - out[in_torso, 2])
        # lateral offsets for legs: separate left/right anchors so asymmetric source legs land exactly on
        # the symmetric target leg joints (smooth blend across the centre line)
        dxl_vals = []; dxr_vals = []
        for k in ["ball", "ankle", "tibia", "femur"]:
            dxl_vals.append(T[f"l_{k}"][0] - L[f"l_{k}"][0] * s)
            dxr_vals.append(T[f"r_{k}"][0] - L[f"r_{k}"][0] * s)
        dxl_full = [dxl_vals[0], dxl_vals[0], dxl_vals[1], dxl_vals[2], dxl_vals[3], 0.0, 0.0, 0.0, 0.0]
        dxr_full = [dxr_vals[0], dxr_vals[0], dxr_vals[1], dxr_vals[2], dxr_vals[3], 0.0, 0.0, 0.0, 0.0]
        dxl = np.array([dxl_full[i] for i in keep], dtype=np.float64)
        dxr = np.array([dxr_full[i] for i in keep], dtype=np.float64)
        leg_x = max(0.5 * abs(L["l_femur"][0] - L["r_femur"][0]), 1e-6)
        side_w = np.clip(np.abs(v[:, 0]) / (0.2 * leg_x), 0.0, 1.0)
        out[:, 0] = v[:, 0] * s + np.where(v[:, 0] >= 0, np.interp(v[:, 1], anchors, dxl), np.interp(v[:, 1], anchors, dxr)) * side_w
        # shoulder widening band (between hip and shoulder; ratios measured from the reference rig)
        sh_x = abs(L["l_humerus"][0] - 0.5 * (L["l_humerus"][0] + L["r_humerus"][0]))
        tgt_sh_x = abs(T["l_humerus"][0] - 0.5 * (T["l_humerus"][0] + T["r_humerus"][0]))
        wide = tgt_sh_x - sh_x * s
        hip_y = 0.5 * (L["l_femur"][1] + L["r_femur"][1]); sh_y = 0.5 * (L["l_humerus"][1] + L["r_humerus"][1])
        span = max(sh_y - hip_y, 1e-6)
        b0, b1, b2, b3 = hip_y + 0.45 * span, hip_y + 0.76 * span, hip_y + 0.84 * span, hip_y + 0.94 * span
        arm_blend = np.interp(v[:, 1], [b0, b1, b2, b3], [0.0, 1.0, 1.0, 0.0])
        out[:, 0] += wide * np.clip(v[:, 0] / max(sh_x, 1e-6), -1.0, 1.0) * arm_blend
        return out

    def _base_uniform(self, s):
        src = self.source; L = self.landmarks; T = self.target.coords
        ground = self.proportions["ground"]
        out = src.v * s
        out[:, 1] -= ground * s
        out[:, 0] += T["hips"][0] - L["hips"][0] * s
        out[:, 2] += T["hips"][2] - L["hips"][2] * s
        return out

    def _segment(self, v, n, a, b, A, B, s, hand):
        r = b - a; u = r / np.linalg.norm(r)
        t = B - A; U = t / np.linalg.norm(t)
        R = rotation_between(u, U)
        if hand:
            out = ((v - b) * s) @ R.T + B
            nout = n @ R.T
        else:
            stretch = np.linalg.norm(t) / np.linalg.norm(r)
            M = R @ (s * np.eye(3) + (stretch - s) * np.outer(u, u))
            out = (v - a) @ M.T + A
            nout = normalize_rows(n @ np.linalg.inv(M).T)
        return out, nout

    def _frame_from_axes(self, primary, hint, fallback_hint):
        ux = primary / max(float(np.linalg.norm(primary)), 1e-12)
        uz_raw = hint - float(hint @ ux) * ux
        if float(np.linalg.norm(uz_raw)) < 1e-3:
            uz_raw = fallback_hint - float(fallback_hint @ ux) * ux
        if float(np.linalg.norm(uz_raw)) < 1e-6:
            alt = np.array([0.0, 1.0, 0.0]) if abs(ux[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
            uz_raw = alt - float(alt @ ux) * ux
        uz = uz_raw / float(np.linalg.norm(uz_raw))
        uy = np.cross(uz, ux)
        return ux, uy, uz

    def _align_hand_and_fingers(self, side, v, n, base, pos, normals, s):
        """Align palm and all 15 finger phalanges per side directly to target finger pivots.

        Prevents short-handed source models from placing finger vertices behind RE4R joint pivots
        (which causes fingers to curl backwards into crumpled claws when gripping weapons).
        Returns summary dict if finger alignment ran, or None if target/source lack finger pivots.
        """
        T = self.target.coords
        src_f = self.finger_landmarks.get(side, {})
        req_knuckles = ("index", "middle", "ring", "little")
        if not all(f in src_f and f"{side}_hand_{f}_0" in T for f in req_knuckles):
            return None
        c = self.landmarks[f"{side}_wrist"]
        C = T[f"{side}_wrist"]
        src_mcp = np.mean([src_f[f][0] for f in req_knuckles], axis=0)
        dst_mcp = np.mean([T[f"{side}_hand_{f}_0"] for f in req_knuckles], axis=0)
        src_span = src_f["index"][0] - src_f["little"][0]
        dst_span = T[f"{side}_hand_index_0"] - T[f"{side}_hand_little_0"]
        if float(np.linalg.norm(src_mcp - c)) < 1e-6 or float(np.linalg.norm(src_span)) < 1e-6:
            return None
        u_p = (src_mcp - c) / float(np.linalg.norm(src_mcp - c))
        U_p = (dst_mcp - C) / float(np.linalg.norm(dst_mcp - C))
        u_w_raw = src_span - float(src_span @ u_p) * u_p
        U_w_raw = dst_span - float(dst_span @ U_p) * U_p
        u_w = u_w_raw / max(float(np.linalg.norm(u_w_raw)), 1e-12)
        U_w = U_w_raw / max(float(np.linalg.norm(U_w_raw)), 1e-12)
        u_n = np.cross(u_p, u_w)
        U_n = np.cross(U_p, U_w)
        s_len = float(np.linalg.norm(dst_mcp - C) / np.linalg.norm(src_mcp - c))
        s_wid = float(np.linalg.norm(dst_span) / np.linalg.norm(src_span))
        s_thk = float(np.clip(0.5 * (s_len + s_wid), 0.75 * s, 1.55 * s))
        M_palm = np.column_stack([U_p * s_len, U_w * s_wid, U_n * s_thk]) @ np.column_stack([u_p, u_w, u_n]).T
        q_palm = (v - c) @ M_palm.T + C
        nq_palm = normalize_rows(n @ np.linalg.inv(M_palm).T)

        aligned_roles = set()
        phalanx_count = 0
        for finger in FINGERS:
            if finger not in src_f:
                continue
            for j in range(3):
                role = f"{side}_hand_{finger}_{j}"
                m_fj = self.masses.get(role)
                if m_fj is None or role not in T:
                    continue
                a = src_f[finger][j]
                A = T[role]
                if j < 2 and f"{side}_hand_{finger}_{j + 1}" in T:
                    b = src_f[finger][j + 1]
                    B = T[f"{side}_hand_{finger}_{j + 1}"]
                else:
                    b = self.finger_tips[(side, finger)]
                    prev_src = max(float(np.linalg.norm(a - src_f[finger][1])), 1e-6)
                    prev_dst_vec = A - T[f"{side}_hand_{finger}_{j - 1}"]
                    ratio = float(np.clip(np.linalg.norm(b - a) / prev_src, 0.55, 1.25))
                    B = A + prev_dst_vec * ratio
                src_seg = b - a
                dst_seg = B - A
                if float(np.linalg.norm(src_seg)) < 1e-6 or float(np.linalg.norm(dst_seg)) < 1e-6:
                    continue
                ux, uy, uz = self._frame_from_axes(src_seg, u_n, u_w)
                Ux, Uy, Uz = self._frame_from_axes(dst_seg, U_n, U_w)
                s_fj = float(np.linalg.norm(dst_seg) / np.linalg.norm(src_seg))
                M_fj = np.column_stack([Ux * s_fj, Uy * s_thk, Uz * s_thk]) @ np.column_stack([ux, uy, uz]).T
                q_fj = (v - a) @ M_fj.T + A
                nq_fj = normalize_rows(n @ np.linalg.inv(M_fj).T)
                pos += m_fj[:, None] * (q_fj - base)
                normals += m_fj[:, None] * (nq_fj - n)
                aligned_roles.add(role)
                phalanx_count += 1

        # Wrist + any unaligned hand roles receive the palm transform (exact partition of unity)
        m_rem = self.mass_sum(lambda r, side=side, done=aligned_roles:
                              (r == f"{side}_wrist" or r.startswith(f"{side}_hand_")) and r not in done)
        pos += m_rem[:, None] * (q_palm - base)
        normals += m_rem[:, None] * (nq_palm - n)
        return dict(side=side, phalanges=phalanx_count, palm_len_ratio=s_len / s,
                    palm_wid_ratio=s_wid / s, palm_thk_ratio=s_thk / s)

    def transform(self):
        src = self.source; v = src.v; n = src.n; L = self.landmarks; T = self.target.coords
        if self.strategy == "fit_target":
            s = float(T["l_humerus"][1] / L["l_humerus"][1])
            base = self._warp_fit_target(s)
        else:
            s = float(T["head"][1] / L["head"][1])
            base = self._base_uniform(s)
        pos = base.copy()
        normals = n.copy()
        hand_mass = np.zeros(len(v)); lower_mass = np.zeros(len(v)); upper_mass = np.zeros(len(v))
        arm_info = []
        finger_info = []
        for side in ("l", "r"):
            a, b, c = L[f"{side}_humerus"], L[f"{side}_forearm"], L[f"{side}_wrist"]
            A, B, C = T[f"{side}_humerus"], T[f"{side}_forearm"], T[f"{side}_wrist"]
            # wrist joint sits closer to the hand root in RE4R; use actual chain for rotation
            m_up = self.masses.get(f"{side}_humerus", np.zeros(len(v)))
            m_lo = self.masses.get(f"{side}_forearm", np.zeros(len(v)))
            m_hand = self.mass_sum(lambda r, side=side: r == f"{side}_wrist" or r.startswith(f"{side}_hand_"))
            for m, a0, b0, A0, B0, hand in [(m_up, a, b, A, B, False), (m_lo, b, c, B, C, False)]:
                q, nq = self._segment(v, n, a0, b0, A0, B0, s, hand)
                pos += m[:, None] * (q - base)
                normals += m[:, None] * (nq - n)
            fres = self._align_hand_and_fingers(side, v, n, base, pos, normals, s)
            if fres is None:
                q, nq = self._segment(v, n, b, c, B, C, s, True)
                pos += m_hand[:, None] * (q - base)
                normals += m_hand[:, None] * (nq - n)
            else:
                finger_info.append(fres)
            upper_mass += m_up; lower_mass += m_lo; hand_mass += m_hand
            arm_info.append(dict(side=side, src_joints=[a.tolist(), b.tolist(), c.tolist()],
                                 dst_joints=[A.tolist(), B.tolist(), C.tolist()],
                                 upper_stretch=float(np.linalg.norm(B - A) / np.linalg.norm(b - a)),
                                 lower_stretch=float(np.linalg.norm(C - B) / np.linalg.norm(c - b)),
                                 upper_mass=float(m_up.sum()), lower_mass=float(m_lo.sum()), hand_mass=float(m_hand.sum())))
        # ---- head: independent uniform rigid placement (never stretched -> no pointed face)
        head_mass = self.masses.get("head", np.zeros(len(v)))
        src_anchor = self.source_head_anchor()
        tgt_anchor = self.target.head_anchor
        k_head = self._resolve_head_scale(s, head_mass)
        s_head = s * k_head
        head_translation = tgt_anchor - s_head * src_anchor
        q_head = v * s_head + head_translation
        pos += head_mass[:, None] * (q_head - base)
        head_anchor_error = float(np.linalg.norm((src_anchor * s_head + head_translation) - tgt_anchor))
        # ---- automatic shoulder transition for spine-draped cloth ONLY (never clavicle/deltoid skin!)
        shoulder = dict(vertices=0, max_shift=0.0, radius=0.0)
        if self.shoulder_blend:
            clav_mass = (self.masses.get("l_clavicle", np.zeros(len(v)))
                         + self.masses.get("r_clavicle", np.zeros(len(v))))
            torso_mass = np.clip(1.0 - np.clip(upper_mass + lower_mass + hand_mass + clav_mass, 0.0, 1.0), 0.0, 1.0)
            for side in ("l", "r"):
                a, b = L[f"{side}_humerus"], L[f"{side}_forearm"]
                A, B = T[f"{side}_humerus"], T[f"{side}_forearm"]
                m_up = self.masses.get(f"{side}_humerus", np.zeros(len(v)))
                r_sh = 1.3 * float(np.linalg.norm(a - L["neck"]))
                near = np.linalg.norm(v - a, axis=1)
                mask = ((m_up > 0.05) & (lower_mass + hand_mass < 1e-6) & (torso_mass > 0.15)
                        & (clav_mass < 0.05) & (near < r_sh) & (v[:, 0] * a[0] > 0))
                ix = np.where(mask)[0]
                if len(ix) == 0:
                    continue
                u_hat = (b - a) / np.linalg.norm(b - a)
                U_hat = (B - A) / np.linalg.norm(B - A)
                back = rotation_between(U_hat, u_hat)
                t = ((v[ix] - a) @ u_hat) / np.linalg.norm(b - a)
                # Smooth blend envelope vanishes at both m_up=0 and torso_mass=0 so there is zero step/ridge
                w_env = np.clip(4.0 * m_up[ix] * torso_mass[ix], 0.0, 1.0)
                amount = (w_env * (1.0 - _smoothstep((near[ix] / r_sh - 0.4) / 0.6))
                          * _smoothstep((np.abs(v[ix, 0]) / max(abs(a[0]), 1e-6) - 0.3) / 0.6))
                delta = np.linalg.norm(B - A) - s * np.linalg.norm(b - a)
                relaxed = A + (v[ix] - a) * s + np.maximum(t - 0.22, 0)[:, None] * delta * u_hat
                mass = m_up[ix, None]
                mix = np.eye(3)[None, :, :] + mass[:, :, None] * (back - np.eye(3))
                rest = relaxed - A
                fit = A + np.linalg.solve(mix, rest[..., None])[..., 0]
                shift = amount[:, None] * (fit - pos[ix])
                # Never extrude shoulder vertices upward into spiky peaks above their smooth base position
                shift[:, 1] = np.minimum(shift[:, 1], 0.0)
                pos[ix] += shift
                shoulder["vertices"] += int((amount > 1e-4).sum())
                shoulder["max_shift"] = max(shoulder["max_shift"], float(np.linalg.norm(shift, axis=1).max()))
                shoulder["radius"] = max(shoulder["radius"], r_sh)
        normals = normalize_rows(normals)
        assert np.all(np.isfinite(pos)) and np.all(np.isfinite(normals))
        info = dict(
            strategy=self.strategy, scale=s,
            pose=self.proportions["pose"], average_arm_drop_deg=self.proportions["average_arm_drop_deg"],
            src_landmarks={k: (None if v is None else [float(x) for x in v]) for k, v in L.items()},
            dst_landmarks={k: [float(x) for x in v] for k, v in T.items()},
            head_anchor_src=[float(x) for x in src_anchor], head_anchor_dst=[float(x) for x in tgt_anchor],
            head_anchor_error=head_anchor_error, head_translation=[float(x) for x in head_translation],
            head_scale=float(k_head), head_effective_scale=float(s_head),
            arms=arm_info, fingers=finger_info, shoulder_blend=shoulder,
            bounds=[[float(x) for x in pos.min(0)], [float(x) for x in pos.max(0)]],
        )
        return RigResult(pos=pos, normals=normals, base=base, head_mass=head_mass, masses=self.masses,
                         upper_mass=upper_mass, lower_mass=lower_mass, hand_mass=hand_mass, info=info)


@dataclass
class RigResult:
    pos: np.ndarray
    normals: np.ndarray
    base: np.ndarray
    head_mass: np.ndarray
    masses: Dict[str, np.ndarray]
    upper_mass: np.ndarray
    lower_mass: np.ndarray
    hand_mass: np.ndarray
    info: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- part classification
HAIR_TOKENS = ["hair", "hat", "cap", "helmet", "hood", "beret", "bonnet", "发", "髮", "髪", "帽", "头饰", "头花", "头冠"]
FACE_TOKENS = ["face", "eye", "brow", "lash", "lip", "teeth", "tooth", "mouth", "tongue", "口腔", "眼", "眉", "睫", "唇", "牙", "齿", "舌", "脸", "顔", "鼻", "目"]
_SWAP_ALT_TOKENS = ("+", "_bq", "bq", "blush", "alt", "dark", "yandere", "shadow", "黑脸", "脸红")
_OVERLAY_DECAL_TOKENS = ("表情", "bq", "blush", "脸红", "黑脸", "decal", "overlay", "sweat", "汗", "泪", "tear", "emo mark", "emomark", "heart", "star", "cheek", "sticker")
_EYE_OVERLAY_TOKENS = ("highlight", "高光", "gloss", "shine", "eyelight", "sparkle")


def _name_matches(text, tokens):
    low = (text or "").lower()
    for t in tokens:
        if t in low:
            return True
    return False


def _swap_alt_penalty(m):
    """Higher score => more likely to be an alternate MMD expression/swap copy rather than the base mesh."""
    nm = (m.get("name") or "").lower()
    tx = (m.get("tex") or "").lower()
    score = 0
    if nm.endswith("+") or "+" in nm:
        score += 4
    for tok in _SWAP_ALT_TOKENS:
        if tok in nm:
            score += 2
        if tok in tx:
            score += 2
    if float(m.get("alpha", 1.0)) < 0.99:
        score += 3
    return score


def _sampled_uv_alpha_stats(source, mi):
    """Sample RGBA alpha at the actual UV coordinates used by material ``mi``."""
    m = source.materials[mi]
    ta = m.get("texture_abs")
    if not ta or not Path(ta).is_file():
        return 0.0, 0.0
    vids = source.material_vertices(mi)
    if len(vids) == 0:
        return 0.0, 0.0
    from PIL import Image
    with Image.open(ta) as im:
        if im.mode not in ("RGBA", "LA", "PA") and not (im.mode == "P" and "transparency" in im.info):
            return 0.0, 0.0
        arr = np.asarray(im.convert("RGBA"))
    H, W = arr.shape[:2]
    u = np.clip((source.uv[vids, 0] % 1.0) * (W - 1), 0, W - 1).astype(int)
    v = np.clip((source.uv[vids, 1] % 1.0) * (H - 1), 0, H - 1).astype(int)
    a = arr[v, u, 3]
    return float((a == 0).mean()), float((a < 250).mean())


def _detect_auto_skip_materials(source, head_mats, tex):
    """Identify hidden zero-alpha MMD variants, duplicate expression-swap meshes, and transparent head decals."""
    auto_skip = {}
    head_set = set(head_mats)
    model_h = float(source.v[:, 1].max() - source.v[:, 1].min()) if len(source.v) else 1.0
    tol = max(1e-4 * model_h, 1e-4)

    # 0) Zero-alpha hidden-by-default MMD morph variants (e.g. dress-, hairF+, alt color swaps)
    for mi, m in enumerate(source.materials):
        if float(m.get("alpha", 1.0)) <= 0.01:
            auto_skip[mi] = f"zero_alpha_hidden(alpha={float(m.get('alpha', 0.0)):.3f})"

    # 1) Coincident duplicate swap meshes (same vertex count + triangle count, identical positions)
    by_shape = {}
    for mi, m in enumerate(source.materials):
        if mi in auto_skip:
            continue
        n_tris = int(m["end"] - m["start"])
        if n_tris <= 0:
            continue
        vids = source.material_vertices(mi)
        by_shape.setdefault((len(vids), n_tris), []).append((mi, vids))
    for (_, _), group in by_shape.items():
        if len(group) < 2:
            continue
        # Compare pairs within same vertex/triangle signature
        checked = set()
        for idx_a in range(len(group)):
            mi_a, vids_a = group[idx_a]
            if mi_a in checked:
                continue
            pa = source.v[vids_a]
            pa_min, pa_max = pa.min(0), pa.max(0)
            cluster = [mi_a]
            for idx_b in range(idx_a + 1, len(group)):
                mi_b, vids_b = group[idx_b]
                if mi_b in checked:
                    continue
                pb = source.v[vids_b]
                if float(np.abs(pa_min - pb.min(0)).max()) > tol or float(np.abs(pa_max - pb.max(0)).max()) > tol:
                    continue
                # Sort vertices lexicographically so vertex-order permutations still match
                sa = pa[np.lexsort((pa[:, 2], pa[:, 1], pa[:, 0]))]
                sb = pb[np.lexsort((pb[:, 2], pb[:, 1], pb[:, 0]))]
                if float(np.linalg.norm(sa - sb, axis=1).max()) <= tol:
                    cluster.append(mi_b)
                    checked.add(mi_b)
            if len(cluster) >= 2:
                # Keep the material with lowest alt-swap penalty (tie-break: lower index)
                ranked = sorted(cluster, key=lambda mi: (_swap_alt_penalty(source.materials[mi]), mi))
                keeper = ranked[0]
                for dup_mi in ranked[1:]:
                    auto_skip[dup_mi] = f"coincident_duplicate_of:{source.materials[keeper]['name']}(mat_{keeper})"

    # 2) Transparent head expression decal overlays & opaque-incompatible eye-highlight quads
    for mi in head_mats:
        if mi in auto_skip:
            continue
        m = source.materials[mi]
        rec = tex[mi]
        nm = f"{m['name']} {m.get('tex') or ''}"
        vids = source.material_vertices(mi)
        if _name_matches(nm, _OVERLAY_DECAL_TOKENS):
            if rec.get("alpha_transparent_fraction", 0.0) >= 0.60 or len(vids) <= 32:
                auto_skip[mi] = f"expression_decal_overlay(n={len(vids)},alpha_trans={rec['alpha_transparent_fraction']:.2f})"
                continue
            fz, ft = _sampled_uv_alpha_stats(source, mi)
            if ft >= 0.60:
                auto_skip[mi] = f"expression_decal_overlay(uv_alpha_trans={ft:.2f})"
                continue
        if _name_matches(m["name"], _EYE_OVERLAY_TOKENS) and rec.get("has_alpha"):
            fz, ft = _sampled_uv_alpha_stats(source, mi)
            if fz >= 0.50 or ft >= 0.80:
                auto_skip[mi] = f"transparent_eye_overlay(uv_zero={fz:.2f},uv_trans={ft:.2f})"
    return auto_skip


def classify_parts(source):
    """Weight-first automatic part classification (no material names baked in).

    Returns dict with:
      hand_materials: {mi: radius}
      hand_tri_masks: {mi: bool array}  (per triangle within material)
      groups: {'body': [mi], 'face': [mi], 'hair': [mi]}
      candidates/head_materials/translucent/auto_skip
    """
    stats = source.material_stats()
    tex = source.texture_info()
    hand_materials = {}
    hand_tri_masks = {}
    for st in stats:
        mi = st["index"]
        if st["hand_frac"] >= 0.5 and st["hand_tri_frac"] >= 0.5:
            # Material-level split: a material whose vertices are predominantly hand+forearm
            # weighted is a hand piece; the whole piece moves to the independent 17-bone hand
            # so wrist cuffs stay attached with no seam.
            m = source.materials[mi]
            f = source.faces[m["start"]:m["end"]]
            mask = np.ones(len(f), dtype=bool)
            hand_tri_masks[mi] = mask
            hand_materials[mi] = st["hand_frac"]
    # RE4R three-way split: head-weighted (or head+neck-weighted face shell) -> face / hair, rest -> body
    head_mats = [
        st["index"] for st in stats
        if (st["head_frac"] >= 0.99 and st["head_tri_frac"] >= 0.99)
        or (st.get("head_neck_frac", st["head_frac"]) >= 0.98
            and st.get("head_neck_tri_frac", st["head_tri_frac"]) >= 0.98
            and st["head_frac"] >= 0.70)
    ]
    face, hair = [], []
    # head bbox from all head candidates to judge un-named leftovers geometrically
    if head_mats:
        hv = np.unique(np.concatenate([source.material_vertices(mi) for mi in head_mats]))
        hb_min = source.v[hv].min(0); hb_max = source.v[hv].max(0); hc = 0.5 * (hb_min + hb_max)
        hsize = np.maximum(hb_max - hb_min, 1e-6)
    for mi in head_mats:
        m = source.materials[mi]
        texname = m.get("tex") or ""
        nm = f"{m['name']} {texname}"
        if _name_matches(nm, HAIR_TOKENS) and not _name_matches(nm, ["eye", "brow", "lash", "lip", "teeth", "口腔"]):
            hair.append(mi)
        elif _name_matches(nm, FACE_TOKENS):
            face.append(mi)
        else:
            c = 0.5 * (source.v[source.material_vertices(mi)].min(0) + source.v[source.material_vertices(mi)].max(0))
            ny = (c[1] - hb_min[1]) / hsize[1]; nz = (c[2] - hc[2]) / hsize[2]
            # upper/back of the head -> hair, front/lower face -> face
            if ny > 0.62 or nz < -0.1:
                hair.append(mi)
            else:
                face.append(mi)
    groups = {"body": [st["index"] for st in stats if st["index"] not in head_mats],
              "face": face, "hair": hair}
    translucent = {}
    for mi, rec in enumerate(tex):
        if rec["translucent"]:
            translucent[mi] = dict(name=source.materials[mi]["name"], tex=rec["tex"],
                                   transparent_fraction=rec["alpha_transparent_fraction"],
                                   alpha_range=[rec["alpha_min"], rec["alpha_max"]])
    auto_skip = _detect_auto_skip_materials(source, head_mats, tex)
    return dict(hand_materials=hand_materials, hand_tri_masks=hand_tri_masks, groups=groups,
                head_materials=head_mats, translucent=translucent, auto_skip=auto_skip,
                material_stats=stats, texture_info=tex)


def texture_for_material(source, mi, strategy="opaque", bg=None, texinfo=None):
    """Return RGB uint8 image (H,W,3) or RGBA (H,W,4) for 'keep', or None for 'skip'."""
    m = source.materials[mi]
    rec = (texinfo or source.texture_info())[mi]
    p = m.get("texture_abs")
    if not p or not Path(p).is_file():
        col = [int(round(max(0.0, min(1.0, c)) * 255)) for c in m["diffuse"][:3]]
        arr = np.empty((8, 8, 3), dtype=np.uint8); arr[:] = col
        return arr
    from PIL import Image
    im = Image.open(p)
    if strategy == "skip":
        return None
    if strategy == "keep":
        return np.asarray(im.convert("RGBA"))
    # opaque (default): alpha-composite RGBA onto a background (default: material heuristic)
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        a = np.asarray(im.convert("RGBA")).astype(np.float32)
        alpha = a[..., 3:4] / 255.0
        bgc = np.array(bg if bg is not None else rec.get("opaque_bg", (255, 255, 255)), dtype=np.float32)
        comp = a[..., :3] * alpha + bgc * (1.0 - alpha)
        return np.clip(np.rint(comp), 0, 255).astype(np.uint8)
    return np.asarray(im.convert("RGB"))
