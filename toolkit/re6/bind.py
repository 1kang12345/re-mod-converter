"""Universal RE6 binding backend: target-skeleton-adaptive body binding with automatic
auxiliary bones + three-tier finger routing (body fingers / independent 17-bone hands /
wrist fold).

Everything is computed from the adaptive rig output and the target skeleton; no fixed
bone count, source bone index, character material hash or height table is hard-coded.
"""
from __future__ import annotations

import numpy as np

from ..common.io_utils import sha256_bytes
from .re6core import load_core

# RE6 engine schema (game-wide function id table, not character data)
RE6_BODY_FN = {
    "root": 0, "waist": 15, "spine_0": 1, "spine_1": 2, "neck": 3, "head": 4,
    "r_clavicle": 5, "r_humerus": 6, "r_forearm": 7, "r_wrist": 8, "r_tip": 9,
    "l_clavicle": 10, "l_humerus": 11, "l_forearm": 12, "l_wrist": 13, "l_tip": 14,
    "r_femur": 16, "r_tibia": 17, "r_ankle": 18, "r_ball": 19,
    "l_femur": 20, "l_tibia": 21, "l_ankle": 22, "l_ball": 23,
}
RE6_AUX_FN = dict(
    arm_twist_r=dict(shoulder=62, elbow=63, mid=70, forearm=71),
    arm_twist_l=dict(shoulder=64, elbow=65, mid=72, forearm=73),
    leg_twist_r=dict(hip=66, knee=68),
    leg_twist_l=dict(hip=67, knee=69),
    chest=dict(r_base=120, r_tip=121, l_base=122, l_tip=123),
    center_chain=(74, 75, 76),
    hair=dict(r_front=58, l_front=59, center_back=60, back_center=130,
              r_lower=131, r_upper=132, l_lower=133, l_upper=134),
)
HAND_FN_CHAINS = {
    "L": dict(root=13, thumb=(40, 41, 42), index=(43, 44, 45), middle=(46, 47, 48),
              ring=(50, 51, 52), pinky=(49, 53, 54, 55)),
    "R": dict(root=8, thumb=(24, 25, 26), index=(27, 28, 29), middle=(30, 31, 32),
              ring=(34, 35, 36), pinky=(33, 37, 38, 39)),
}
FINGER_FN_IDS = {fn for spec in HAND_FN_CHAINS.values() for key, fns in spec.items()
                 if key != "root" for fn in fns}
AUX_FN_IDS = ({spec["shoulder"] for spec in (RE6_AUX_FN["arm_twist_r"], RE6_AUX_FN["arm_twist_l"])} |
              {spec[k] for spec in (RE6_AUX_FN["arm_twist_r"], RE6_AUX_FN["arm_twist_l"])
               for k in ("elbow", "mid", "forearm")} |
              {spec[k] for spec in (RE6_AUX_FN["leg_twist_r"], RE6_AUX_FN["leg_twist_l"])
               for k in ("hip", "knee")} |
              set(RE6_AUX_FN["center_chain"]) |
              set(RE6_AUX_FN["chest"].values()) |
              set(RE6_AUX_FN["hair"].values()))


def _format_capacity(fmt, model_mod):
    fi = model_mod.V.FORMATS.get(fmt)
    if fi is None or fi.ids is None or fi.extra or fi.tan is None:
        return 0
    return int(fi.ids[2])


def _choose_donor_part(parts, preferred_material=None, model_mod=None):
    """Pick a visible, 4-influence part as mesh-attribute template (format/group/flags)."""
    def cap(p):
        return _format_capacity(p.fmt, model_mod) if p.fmt is not None else 0

    def ok(p):
        return (len(p.pos) > 0 and not p.is_shadow and (not p.meta.get("shadow_fmt"))
                and cap(p) >= 4)
    cands = [p for p in parts if ok(p)]
    if preferred_material is not None:
        pref = [p for p in cands if p.material == preferred_material]
        if pref:
            cands = pref
    if cands:
        return max(cands, key=lambda p: len(p.pos))
    # fallback: any non-shadow part with a 4-slot format, then any part
    cands = [p for p in parts if len(p.pos) > 0 and not p.is_shadow and cap(p) >= 4]
    if cands:
        return max(cands, key=lambda p: len(p.pos))
    return max(parts, key=lambda p: len(p.pos))


def _detect_active_material(doc, model_mod):
    """Fallback active-material detection from the target .mod weights (skin/head/hand mass)."""
    skin_fns = {3, 4, 8, 13} | FINGER_FN_IDS
    totals = {}; skin = {}
    for part in doc.parts:
        if part.ids is None or part.w is None:
            continue
        mi = doc.materials[part.material]
        fns = np.array([doc.bones[int(b)].fn_id for b in part.ids.ravel()]).reshape(part.ids.shape)
        w = np.asarray(part.w, dtype=np.float64)
        totals[mi] = totals.get(mi, 0.0) + float(w.sum())
        skin[mi] = skin.get(mi, 0.0) + float(w[np.isin(fns, list(skin_fns))].sum())
    if not totals:
        return doc.materials[0]
    return max(totals, key=lambda h: (skin.get(h, 0.0) / max(totals[h], 1e-9), totals[h]))


def _route_transfer(W, live, src_col, routes, byfn, cap=1.0):
    """Move weights from src_col to whichever route fn_ids exist in the target skeleton.

    routes: [(fn_id, fraction_array)]. Missing fn_ids are simply not allocated, so their
    fraction safely remains on the source bone ("allocate if present, fold otherwise").
    """
    avail = [(fn, np.asarray(f, dtype=np.float64)) for fn, f in routes if fn in byfn]
    if src_col is None or not avail:
        return dict(rows=0, moved_mass=0.0, used_fns=[])
    cols = [byfn[fn] for fn, _ in avail]
    fracs = [f for _, f in avail]
    log = _transfer(W, live, src_col, cols, fracs, cap=cap)
    log["used_fns"] = [fn for fn, _ in avail]
    return log


def _source_finger_chains(source, canon_of):
    """Discover source finger chains per side using nearest wrist and outward hand axis."""
    from ..common.source import name_has_finger_token, canonical_role
    roles = [canonical_role(r) for r in canon_of]
    wrist = {}; forearm = {}
    for side in ("l", "r"):
        for role_name, store in ((f"{side}_wrist", wrist), (f"{side}_forearm", forearm)):
            cands = [i for i, r in enumerate(roles) if r == role_name]
            if cands:
                store[side] = max(cands, key=lambda i: float(source.bones[i].get("mass", 0.0)))
    out = {"l": {}, "r": {}}
    for i, b in enumerate(source.bones):
        tok = name_has_finger_token(b["name"])
        if tok is None or "l" not in wrist or "r" not in wrist:
            continue
        p = np.array(b["p"], dtype=np.float64)
        dl = float(np.linalg.norm(p - np.array(source.bones[wrist["l"]]["p"], dtype=float)))
        dr = float(np.linalg.norm(p - np.array(source.bones[wrist["r"]]["p"], dtype=float)))
        side = "l" if dl < dr else "r"
        out[side].setdefault(tok, []).append(i)
    chains = {}
    for side in ("l", "r"):
        w = np.array(source.bones[wrist[side]]["p"], dtype=np.float64)
        f = np.array(source.bones[forearm[side]]["p"], dtype=np.float64) if side in forearm else w
        axis = w - f
        n = np.linalg.norm(axis)
        axis = axis / n if n > 1e-9 else np.array([1.0 if side == "l" else -1.0, 0.0, 0.0])
        chains[side] = {}
        for tok, idxs in out[side].items():
            chains[side][tok] = sorted(idxs, key=lambda i: float((np.array(source.bones[i]["p"], dtype=float) - w) @ axis))
    return chains


def quantize_top4(W):
    """Keep top-4 weights and quantize exactly like the RE6 .mod vertex format expects."""
    W = np.maximum(W, 0.0)
    W = W / W.sum(1, keepdims=True)
    top = np.argsort(-W, axis=1, kind="stable")[:, :4]
    ws = np.take_along_axis(W, top, axis=1).copy()
    removed = 1.0 - ws.sum(1)
    ws /= ws.sum(1, keepdims=True)
    for k in [1, 2]:
        f = ws[:, k].astype(np.float16)
        ws[:, k] = np.where(f.astype(float) > ws[:, k], np.nextafter(f, np.float16(0)), f)
    rest = 1.0 - ws[:, 1:3].sum(1)
    four = ws[:, 3] > 0
    ws[:, 0] = np.floor((rest - ws[:, 3]) * 32767 + 1e-9) / 32767
    ws[four, 3] = rest[four] - ws[four, 0]
    ws[~four, 3] = 0
    assert ws.min() >= -1e-12 and np.max(np.abs(ws.sum(1) - 1.0)) < 0.00005
    return top, ws, removed


def _transfer(W, live, src_col, dst_cols, fracs, cap=0.85):
    fracs = [np.asarray(f, dtype=np.float64) for f in fracs]
    F = np.stack(fracs, axis=1)
    mask = live & (W[:, src_col] > 1e-9)
    F[~mask] = 0.0
    tot = F.sum(1)
    sc = np.where(tot > cap, cap / np.maximum(tot, 1e-12), 1.0)
    F *= sc[:, None]
    w0 = W[:, src_col].copy()
    moved = w0 * F.sum(1)
    W[:, src_col] -= moved
    for j, dc in enumerate(dst_cols):
        W[:, dc] += w0 * F[:, j]
    return dict(rows=int((mask & (tot > 0)).sum()), moved_mass=round(float(moved[live].sum()), 3))


def _ensure_fn(doc, fn):
    for b in doc.bones:
        if b.fn_id == fn:
            return b.index
    raise RuntimeError(f"master skeleton lacks auxiliary bone fn {fn}")


def build_body(source, rig_result, target, master_mod_blob, atlas, parts, aux=True,
               clothes_normals=False, active_mat_hash=None, hand_mode=None):
    """Bake unified geometry + weights into any target RE6 body skeleton `.mod`."""
    core = load_core()
    mod211, model, validate = core["mod211"], core["model"], core["validate"]
    ref = mod211.Mod211.parse(master_mod_blob)
    doc = model.from_mod(ref)
    nb = len(doc.bones)
    tb = model.bind_positions(doc.bones)
    byfn = {b.fn_id: b.index for b in doc.bones}
    missing_core = [fn for fn in RE6_BODY_FN.values() if fn not in byfn]
    if missing_core:
        raise RuntimeError(f"target body skeleton lacks core body fn ids {missing_core}")
    dst = {k: byfn[fn] for k, fn in RE6_BODY_FN.items()}
    if active_mat_hash is None:
        active_mat_hash = _detect_active_material(doc, model)
    mat_hash = int(active_mat_hash)
    if mat_hash not in doc.materials:
        raise RuntimeError(f"target body material {mat_hash:#x} not present in master mod materials")
    has_target_fingers = len(set(byfn) & FINGER_FN_IDS) >= 8
    mode = hand_mode or ("body_fingers" if has_target_fingers else "wrist_fold")
    if mode == "body_fingers" and not has_target_fingers:
        raise RuntimeError("hand_mode=body_fingers requested but target body has no finger fn ids")

    # ---- vertex weights: source bone -> canonical role -> target fn column
    src = source
    v = src.v
    N = len(v)
    from ..common.source import canonical_role
    canon_of = [canonical_role(r) for r in src.role_of_bone]

    def fn_col_for_canon(cr):
        if cr is None:
            return -1
        if cr in ("l_wrist", "r_wrist") or cr.startswith(("l_hand_", "r_hand_")):
            key = "l_wrist" if cr.startswith("l_") else "r_wrist"
            return dst[key]
        return dst.get(cr, -1)

    lookup = np.array([fn_col_for_canon(cr) for cr in canon_of], dtype=int)
    finger_route = {}
    if mode == "body_fingers":
        chains = _source_finger_chains(src, canon_of)
        for side in ("l", "r"):
            side_key = side.upper()
            spec = HAND_FN_CHAINS[side_key]
            for tok in ("thumb", "index", "middle", "ring", "pinky"):
                src_chain = chains.get(side, {}).get("little" if tok == "pinky" else tok, [])
                fns = [fn for fn in spec[tok] if fn in byfn]
                if not src_chain or not fns:
                    continue
                if tok == "pinky" and len(fns) >= 4:
                    # 4-bone pinky chain: s0->fn1, s1->fn2, s2->fn3, tip->fn3
                    mapping = [fns[1], fns[2], fns[3], fns[3]]
                else:
                    mapping = [fns[0], fns[1], fns[2]] if len(fns) >= 3 else fns
                for j, sb in enumerate(src_chain):
                    fn = mapping[min(j, len(mapping) - 1)]
                    lookup[sb] = byfn[fn]
                    finger_route[int(sb)] = dict(fn_id=int(fn), side=side, finger=tok)
    # propagate ancestor columns down the hierarchy (folded/dummy bones)
    for _ in range(64):
        changed = False
        for i in range(len(src.bones)):
            if lookup[i] < 0 and src.bones[i]["parent"] >= 0 and lookup[src.bones[i]["parent"]] >= 0:
                lookup[i] = lookup[src.bones[i]["parent"]]
                changed = True
        if not changed:
            break
    weighted_bones = sorted(set(int(x) for x in src.ids[src.weights > 0].ravel()))
    unmapped = [i for i in weighted_bones if lookup[i] < 0]
    if unmapped:
        raise RuntimeError(f"unmapped weighted bones: {unmapped[:10]}")
    W = np.zeros((N, nb), dtype=np.float64)
    np.add.at(W, (np.repeat(np.arange(N)[:, None], 4, axis=1), lookup[src.ids]), src.weights)
    assert np.allclose(W.sum(1), 1.0, atol=1e-8), float(np.abs(W.sum(1) - 1).max())

    # ---- atlas UVs + live vertex mask
    pos = rig_result.pos.copy()
    normals = rig_result.normals.copy()
    uv = src.uv.copy()
    size = atlas["atlas_size"]
    live = np.zeros(N, dtype=bool)
    active_mats = []
    assigned = np.zeros(N, dtype=bool)
    for rec in atlas["table"]:
        if "x" not in rec:
            continue
        mi = rec["index"]
        ix = np.unique(src.faces[src.materials[mi]["start"]:src.materials[mi]["end"]])
        uv[ix] = (uv[ix] * [rec["w"], rec["h"]] + [rec["x"], rec["y"]]) / float(size)
        assert uv[ix].min() > 0 and uv[ix].max() < 1, (rec["source"], uv[ix].min(), uv[ix].max())
        live[ix] = True
        active_mats.append(mi)
    assert uv[live].min() > 0 and uv[live].max() < 1

    # ---- auxiliary bones (generic distributions expressed in target skeleton proportions)
    aux_log = {}
    if aux:
        for side in ("r", "l"):
            upper = dst[f"{side}_humerus"]; lower = dst[f"{side}_forearm"]; palm = dst[f"{side}_wrist"]
            S, E, Wp = tb[[upper, lower, palm]]
            tU = ((pos - S) @ (E - S)) / np.dot(E - S, E - S)
            tF = ((pos - E) @ (Wp - E)) / np.dot(Wp - E, Wp - E)
            spec = RE6_AUX_FN[f"arm_twist_{side}"]
            f_mid = .32 * np.exp(-.5 * ((tU - .48) / .20) ** 2)
            f_sh = .15 * np.exp(-.5 * ((tU - .05) / .16) ** 2)
            f_el = .15 * np.exp(-.5 * ((tU - .95) / .16) ** 2)
            r1 = _route_transfer(W, live, upper, [(spec["mid"], f_mid), (spec["shoulder"], f_sh),
                                                  (spec["elbow"], f_el)], byfn, cap=.85)
            f_ftw = .40 * np.exp(-.5 * ((tF - .60) / .26) ** 2)
            r2 = _route_transfer(W, live, lower, [(spec["forearm"], f_ftw)], byfn, cap=.85)
            aux_log[f"arm_twist_{side}"] = dict(upper=r1, forearm=r2)
        for side in ("r", "l"):
            thigh = dst[f"{side}_femur"]; calf = dst[f"{side}_tibia"]; foot = dst[f"{side}_ankle"]
            H, K, A = tb[[thigh, calf, foot]]
            tL = ((pos - H) @ (K - H)) / np.dot(K - H, K - H)
            spec = RE6_AUX_FN[f"leg_twist_{side}"]
            fH = .25 * np.exp(-.5 * ((tL - .08) / .24) ** 2)
            fK = .23 * np.exp(-.5 * ((tL - .92) / .20) ** 2)
            aux_log[f"leg_twist_{side}"] = _route_transfer(W, live, thigh, [(spec["hip"], fH), (spec["knee"], fK)], byfn, cap=.85)
        # ---- chest extents & front center chain (expressed as ratios of target torso span)
        sp1 = dst["spine_1"]; neck_col = dst["neck"]
        P1 = tb[sp1]; NK = tb[neck_col]
        span = float(NK[1] - P1[1])
        sh_x = float(0.5 * (abs(tb[dst["l_humerus"]][0] - P1[0]) + abs(tb[dst["r_humerus"]][0] - P1[0])))
        xs, ys, zs = pos[:, 0], pos[:, 1], pos[:, 2]
        chest_sel = live & (W[:, sp1] > 0.5) & (np.abs(xs) < sh_x * 1.6) & (ys > P1[1]) & (ys < NK[1])
        z_front = float(np.percentile(zs[chest_sel], 97)) if chest_sel.any() else float(P1[2] + 6.5)
        depth_front = max(z_front - P1[2], 1e-3)
        unit = 0.18 * span                       # 4 cm / 22 cm reference unit -> scaled with torso
        y0 = P1[1] + 0.18 * span
        x0 = 0.43 * sh_x
        base_y = np.clip((ys - (P1[1] - 10.0 / 22.0 * span)) / unit, 0, 1) * np.clip(((P1[1] + 21.0 / 22.0 * span) - ys) / unit, 0, 1)
        base_z = np.clip((zs - (P1[2] + 1.5 / 7.0 * depth_front)) / (5.0 / 7.0 * depth_front), 0, 1)
        sig_x, sig_y = 4.0 / 13.5 * sh_x, 9.0 / 22.0 * span
        gR = np.exp(-.5 * ((xs + x0) / sig_x) ** 2 - .5 * ((ys - y0) / sig_y) ** 2) * base_z * base_y
        gL = np.exp(-.5 * ((xs - x0) / sig_x) ** 2 - .5 * ((ys - y0) / sig_y) ** 2) * base_z * base_y
        fR = .42 * gR; fL = .42 * gL
        tot = fR + fL
        sc = np.where(tot > .72, .72 / np.maximum(tot, 1e-12), 1.0)
        fR *= sc; fL *= sc
        fR[~live] = 0; fL[~live] = 0
        wS = W[:, sp1].copy()
        a = np.clip((zs - (P1[2] + 6.0 / 7.0 * depth_front)) / (5.5 / 7.0 * depth_front), 0, 1)
        cs = RE6_AUX_FN["chest"]
        chest_logs = []
        for frac, cb, ct in [(fR, cs["r_base"], cs["r_tip"]), (fL, cs["l_base"], cs["l_tip"])]:
            chest_logs.append(_route_transfer(W, live, sp1, [(cb, frac * (1 - a)), (ct, frac * a)], byfn, cap=1.0))
        aux_log["chest"] = dict(rows=int(((fR + fL) > 0).sum()),
                                moved_mass=round(float(sum(r.get("moved_mass", 0.0) for r in chest_logs)), 3),
                                sides=chest_logs)
        # front center chain
        zc = P1[2] + 0.42 * depth_front
        gch = (np.exp(-.5 * (xs / (3.2 / 13.5 * sh_x)) ** 2 - .5 * ((zs - zc) / (4.5 / 7.0 * depth_front)) ** 2)
               * np.clip((ys - (P1[1] + 11.0 / 22.0 * span)) / (3.0 / 22.0 * span), 0, 1)
               * np.clip(((P1[1] + 27.0 / 22.0 * span) - ys) / (3.0 / 22.0 * span), 0, 1))
        fch = .55 * gch; fch[~live] = 0
        w74 = np.clip((ys - (P1[1] + 17.8 / 22.0 * span)) / (2.8 / 22.0 * span), 0, 1)
        w76 = np.clip(((P1[1] + 17.2 / 22.0 * span) - ys) / (2.8 / 22.0 * span), 0, 1)
        w75 = np.clip(1.0 - w74 - w76, 0, 1)
        aux_log["center_chain"] = _route_transfer(
            W, live, sp1, [(fn, fch * ww) for fn, ww in zip(RE6_AUX_FN["center_chain"], [w74, w75, w76])],
            byfn, cap=1.0)
        aux_log["center_chain"]["rows"] = int(((fch > 0) & live).sum())
        # ---- hair chains in the normalized head/hair frame
        head_col = dst["head"]
        wH = W[:, head_col].copy()
        hair_mask = np.zeros(N, dtype=bool)
        for mi in parts["groups"]["hair"]:
            hair_mask[np.unique(src.faces[src.materials[mi]["start"]:src.materials[mi]["end"]])] = True
        hair_mask &= live
        if hair_mask.any():
            hv = pos[hair_mask]
            hc = 0.5 * (hv.min(0) + hv.max(0))
            he = np.maximum(0.5 * (hv.max(0) - hv.min(0)), 1e-6)
        else:
            hc = tb[head_col] + np.array([0, 10.0, 0]); he = np.array([7.0, 12.0, 7.0])
        X = (xs - hc[0]) / he[0]; Y = (ys - hc[1]) / he[1]; Z = (zs - hc[2]) / he[2]
        ax = np.abs(X)
        front_top_g = np.exp(-.5 * ((Z - 0.35) / 0.45) ** 2) * np.clip((Y - 0.25) / 0.35, 0, 1)
        front_mask = (Z > -0.05) & (Y > 0.35) & (hair_mask)
        core = np.clip((front_top_g - .50) / .35, 0, 1) * front_mask
        f58 = np.maximum(.32 * front_top_g, core) * (front_mask & (X < 0))
        f59 = np.maximum(.32 * front_top_g, core) * (front_mask & (X > 0))
        f60 = .28 * np.exp(-.5 * (X / 0.4) ** 2) * np.clip((0.1 - Z) / 0.4, 0, 1) * np.clip((Y + 0.3) / 0.5, 0, 1) * hair_mask
        back_ok = hair_mask & (Z < 0.05) & (ax > 0.2)
        side_shape = np.exp(-.5 * ((ax - 0.65) / 0.4) ** 2) * np.clip((0.1 - Z) / 0.3, 0, 1)
        f130 = .30 * np.exp(-.5 * (X / 0.25) ** 2) * np.exp(-.5 * ((Y - 0.1) / 0.4) ** 2) * np.clip(-Z / 0.3, 0, 1) * hair_mask
        f132 = .34 * side_shape * np.clip((Y - 0.05) / 0.2, 0, 1) * np.clip((1.1 - Y) / 0.2, 0, 1) * back_ok * (X < 0)
        f134 = .34 * side_shape * np.clip((Y - 0.05) / 0.2, 0, 1) * np.clip((1.1 - Y) / 0.2, 0, 1) * back_ok * (X > 0)
        f131 = .34 * side_shape * np.clip((0.25 - Y) / 0.3, 0, 1) * np.clip((Y + 1.15) / 0.4, 0, 1) * back_ok * (X < 0)
        f133 = .34 * side_shape * np.clip((0.25 - Y) / 0.3, 0, 1) * np.clip((Y + 1.15) / 0.4, 0, 1) * back_ok * (X > 0)
        over = core > .95
        for arr in (f60, f130, f131, f132, f133, f134):
            arr[over] = 0.0
        hspec = RE6_AUX_FN["hair"]
        moves = [(hspec["r_front"], f58), (hspec["l_front"], f59), (hspec["center_back"], f60),
                 (hspec["back_center"], f130), (hspec["r_lower"], f131), (hspec["r_upper"], f132),
                 (hspec["l_lower"], f133), (hspec["l_upper"], f134)]
        moves = [(fn, f) for fn, f in moves if fn in byfn]
        if moves:
            Fh = np.stack([f for _, f in moves], axis=1)
            toth = Fh.sum(1)
            limit = np.where(core > .55, 1.0, .75)
            sch = np.where(toth > limit, limit / np.maximum(toth, 1e-12), 1.0)
            Fh *= sch[:, None]
            W[:, head_col] -= wH * Fh.sum(1)
            for j, (fn, _) in enumerate(moves):
                W[:, byfn[fn]] += wH * Fh[:, j]
            aux_log["hair"] = dict(rows=int((toth > 0).sum()),
                                   moved_mass=round(float((wH * Fh.sum(1))[live].sum()), 3),
                                   bones=[fn for fn, _ in moves],
                                   folded_absent=[fn for fn in RE6_AUX_FN["hair"].values() if fn not in byfn])
        else:
            aux_log["hair"] = dict(rows=0, moved_mass=0.0, bones=[], folded_absent=list(RE6_AUX_FN["hair"].values()))
    # ---- finalize weights
    W = np.maximum(W, 0.0)
    W[~live] = 0.0
    live_sum = W[live].sum(1)
    assert np.allclose(live_sum, 1.0, atol=1e-6), (float(live_sum.min()), float(live_sum.max()))
    Wl = W[live] / W[live].sum(1, keepdims=True)
    top, ws, removed = quantize_top4(Wl)
    print(f"[re6.bind] top-4 weight loss max {removed.max():.4f} mean {removed.mean():.5f}; live verts {int(live.sum())}/{N}")

    # ---- mesh attribute donor, then repack submeshes dynamically
    mat_idx = next(i for i, h in enumerate(doc.materials) if h == mat_hash)
    cand_parts = [p for p in doc.parts if p.material == mat_idx]
    assert cand_parts, f"master has no geometry using active material {mat_hash:#x}"
    tmpl = _choose_donor_part(doc.parts, preferred_material=mat_idx, model_mod=model)
    out_fmt = model.choose_format(True, 4, 1, False, False)
    # partition materials into submeshes with 2 * unique verts <= 65535
    groups = []
    order = sorted(active_mats, key=lambda mi: -len(np.unique(src.faces[src.materials[mi]["start"]:src.materials[mi]["end"]])))
    for mi in order:
        a, b = src.materials[mi]["start"], src.materials[mi]["end"]
        placed = False
        for g in groups:
            f_union = [src.faces[src.materials[x]["start"]:src.materials[x]["end"]] for x in g + [mi]]
            uvx = np.unique(np.concatenate(f_union))
            if len(uvx) <= 32767:
                g.append(mi); placed = True; break
        if not placed:
            assert len(np.unique(src.faces[a:b])) <= 32767, f"material {source.materials[mi]['name']} exceeds 32767 unique vertices"
            groups.append([mi])
    live_idx = np.where(live)[0]
    live_remap = np.full(N, -1, dtype=np.int64)
    live_remap[live_idx] = np.arange(len(live_idx))
    ws_full = np.zeros((N, 4)); top_full = np.zeros((N, 4), dtype=np.int64)
    ws_full[live] = ws; top_full[live] = top
    parts_out = []
    part_stats = []
    for gi, g in enumerate(groups):
        f_all = np.concatenate([src.faces[src.materials[mi]["start"]:src.materials[mi]["end"]] for mi in g])
        ix = np.unique(f_all)
        k = len(ix)
        assert 0 < 2 * k <= 65535, (k, [src.materials[mi]["name"] for mi in g])
        inv = np.full(N, -1, dtype=np.int64); inv[ix] = np.arange(k)
        f = inv[f_all]
        tri = np.vstack([f, f[:, ::-1] + k])
        both = lambda a: np.concatenate([a[ix], a[ix]])
        tang, sign = model.compute_tangents(pos[ix], normals[ix], uv[ix], f)
        part = model.Part(
            name=f"Model_{gi}", pos=both(pos), faces=tri,
            nrm=np.vstack([normals[ix], -normals[ix]]), tan=np.vstack([tang, tang]), tsign=np.r_[sign, -sign],
            uvs=[both(uv)], ids=np.vstack([top_full[ix], top_full[ix]]),
            w=np.vstack([ws_full[ix], ws_full[ix]]), fmt=out_fmt, group=tmpl.group, material=mat_idx,
            lod=255, lod_mask=0xfdf7, unk3=3, wd_infl=4)
        parts_out.append(part)
        part_stats.append(dict(vertices=int(k), encoded_vertices=int(2 * k), faces=int(len(tri)),
                               materials=[source.materials[mi]["name"] for mi in g],
                               bounds=[pos[ix].min(0).tolist(), pos[ix].max(0).tolist()]))
    doc.groups = {}
    doc.parts = parts_out
    for b in doc.bones:
        b.radius = None
    packed = model.to_mod(doc)
    blob = packed.serialize()
    chk = mod211.Mod211.parse(blob)
    errors = validate.validate(chk)
    assert not errors, errors[:5]
    assert chk.boneCount == nb and np.array_equal(ref.lmat, chk.lmat) and np.array_equal(ref.amat, chk.amat)
    assert ref.remap == chk.remap
    assert all(m.material == mat_idx for m in chk.meshes)
    used_cols = np.zeros(nb, int); mass_cols = np.zeros(nb)
    for i in range(len(chk.meshes)):
        d = mod211.decode_vertices(chk, i)
        dw = d["w"]
        assert dw.min() >= 0 and dw.max() <= 1 and np.max(np.abs(dw.sum(1) - 1)) < 1e-6, (dw.min(), dw.max())
        assert d["ids"].min() >= 0 and d["ids"].max() < nb
        for k in range(4):
            sel = dw[:, k] > 1e-4
            np.add.at(used_cols, d["ids"][sel, k], 1)
            np.add.at(mass_cols, d["ids"][sel, k], dw[sel, k])
    used_bones = [dict(index=i, fn_id=chk.bone_table()[i][0], name=doc.bones[i].name,
                       vertices=int(used_cols[i]), weight_mass=round(float(mass_cols[i]), 3)) for i in range(nb)]
    aux_used = {r["fn_id"]: r["vertices"] for r in used_bones if r["fn_id"] in AUX_FN_IDS}
    report = dict(
        sha256=sha256_bytes(blob), bytes=len(blob), bones=nb, meshes=len(chk.meshes),
        active_mat_hash=mat_hash, hand_mode=mode,
        vertices=sum(p["vertices"] for p in part_stats), triangles=int(chk.faces.size // 3),
        parts=part_stats, used_bone_count=int(sum(1 for r in used_bones if r["vertices"] > 0)),
        used_bones=used_bones, aux_used=aux_used, aux_log=aux_log,
        aux_available=sorted(fn for fn in AUX_FN_IDS if fn in byfn),
        aux_folded=sorted(fn for fn in AUX_FN_IDS if fn not in byfn),
        finger_route_bones=sorted(finger_route.values(), key=lambda r: r["fn_id"]),
        weight_loss_max=float(removed.max()), weight_loss_mean=float(removed.mean()),
        bounds=[pos[live].min(0).tolist(), pos[live].max(0).tolist()],
        live_vertices=int(live.sum()), source_vertices=int(N),
        max_influences=4, unweighted_vertices=0, negative_weights=0,
        weight_sum_min=float(ws.sum(1).min()), weight_sum_max=float(ws.sum(1).max()),
    )
    return blob, report


# --------------------------------------------------------------------------- hands
def _finger_chains(source, side, wrist_src, hand_axis_src):
    """Discover finger chains generically: group finger-token bones by finger, sort along the hand."""
    from ..common.source import name_has_finger_token
    groups = {}
    for i, b in enumerate(source.bones):
        tok = name_has_finger_token(b["name"])
        if tok is None:
            continue
        # side: source x sign of the bone position relative to the wrist; fall back to the side prefix
        if b["name"].lower().startswith(("l", "左")) and side == "r":
            continue
        if b["name"].lower().startswith(("r", "右")) and side == "l":
            continue
        p = np.array(b["p"], dtype=np.float64)
        if (p[0] - wrist_src[0]) * (wrist_src[0]) < 0 and abs(p[0] - wrist_src[0]) > 1e-6:
            # bone on the other side of the body centre-line
            continue
        groups.setdefault(tok, []).append(i)
    out = {}
    for tok, idxs in groups.items():
        idxs = sorted(idxs, key=lambda i: float((np.array(source.bones[i]["p"]) - wrist_src) @ hand_axis_src))
        out[tok] = idxs
    return out


def build_hands(source, rig, rig_result, target, parts, hand_templates, hand_atlas_size=1024, gutter=12,
                highlight_cap=232, bg_overrides=None):
    """Split hand-weighted triangles into two independent 17-bone hand `.mod`s.

    hand_templates: {'L': {'mod_blob': bytes, 'arc': name, 'mod': rel}, 'R': {...}}
    Returns dict with mod blobs, atlas/neutral-NM builders, reports.
    """
    core = load_core()
    mod211, model, validate, tex_mod = core["mod211"], core["model"], core["validate"], core["tex"]
    from .atlas import build_atlas, build_bc1_tex, neutral_normal_tex, choose_tile_layout
    from .bind import HAND_FN_CHAINS  # self reference for clarity

    src = source
    v = src.v
    result = {}
    for side in ("L", "R"):
        s = side.lower()
        sign = 1 if side == "L" else -1
        hand_mats = list(parts["hand_materials"].keys())
        if not hand_mats:
            raise RuntimeError("no hand material detected by weights")
        tri_side = {}
        for mi in hand_mats:
            m = src.materials[mi]
            f = src.faces[m["start"]:m["end"]]
            mask = parts["hand_tri_masks"][mi] & ((v[f].mean(1)[:, 0] * sign) > 0)
            tri_side[mi] = f[mask]
        f_side = np.concatenate([t for t in tri_side.values() if len(t)])
        gix = np.unique(f_side)
        remap = np.full(len(v), -1, dtype=int); remap[gix] = np.arange(len(gix))
        f = remap[f_side]
        # hand-local frame: rigid rotation from source forearm->wrist to target forearm->wrist, uniform scale
        a, b, c_src = rig.landmarks[f"{s}_humerus"], rig.landmarks[f"{s}_forearm"], rig.landmarks[f"{s}_wrist"]
        A, B, C_tgt = target.coords[f"{s}_humerus"], target.coords[f"{s}_forearm"], target.coords[f"{s}_wrist"]
        scale = float(rig_result.info["scale"])
        from ..common.adaptive_rig import rotation_between, normalize_rows
        u = (c_src - b) / np.linalg.norm(c_src - b)
        U = (C_tgt - B) / np.linalg.norm(C_tgt - B)
        R = rotation_between(u, U)
        M = R * scale

        def loc(q):
            return (np.asarray(q, dtype=np.float64) - c_src) @ M.T

        gp = loc(v[gix])
        gn = normalize_rows(src.n[gix] @ R.T)
        geo = np.cross(gp[f[:, 1]] - gp[f[:, 0]], gp[f[:, 2]] - gp[f[:, 0]])
        # ensure geometric winding agrees with rotated source normals
        if float((geo * gn[f].mean(1)).sum(1).mean()) < 0:
            f = f[:, ::-1]
            geo = -geo
        # discover source finger chains
        hand_axis = (c_src - b) / np.linalg.norm(c_src - b)
        chains = _finger_chains(src, s, c_src, hand_axis)
        fn = HAND_FN_CHAINS[side]
        template_blob = hand_templates[side]["mod_blob"]
        tm = mod211.Mod211.parse(template_blob)
        tdoc = model.from_mod(tm)
        t_byfn = {bb.fn_id: bb.index for bb in tdoc.bones}
        assert len(tdoc.bones) == 17
        orig_mats = list(tdoc.materials)
        chosen_hash = hand_templates[side].get("material_hash")
        if chosen_hash not in orig_mats:
            by_use = {h: 0 for h in orig_mats}
            for p in tdoc.parts:
                if not p.is_shadow:
                    by_use[orig_mats[p.material]] += len(p.pos)
            chosen_hash = max(orig_mats, key=lambda h: (by_use.get(h, 0), h))
        chosen_idx = orig_mats.index(chosen_hash)
        donor_parts = [p for p in tdoc.parts if p.material == chosen_idx]
        tp = _choose_donor_part(donor_parts or tdoc.parts,
                                preferred_material=(chosen_idx if donor_parts else None), model_mod=model)
        out_fmt = model.choose_format(True, 4, 1, False, False)
        joints = {fn["root"]: np.zeros(3)}
        tips = {}
        simple = {}       # source bone -> list of (fn, fraction)
        pinky_src = chains.get("little", [])
        if not pinky_src:
            pinky_src = chains.get("pinky", [])
        pinky_scale = 1.0
        if pinky_src:
            tip_b = pinky_src[-1]
            pinky_scale = float(np.linalg.norm(loc(src.bones[tip_b]["p"]))) / 12.0 if np.linalg.norm(loc(src.bones[tip_b]["p"])) > 1e-6 else 1.0
        for fname, fns in (("thumb", fn["thumb"]), ("index", fn["index"]), ("middle", fn["middle"]), ("ring", fn["ring"]), ("pinky", fn["pinky"])):
            src_chain = chains.get("little" if fname == "pinky" else fname, [])
            if fname == "pinky" and src_chain:
                p = [loc(src.bones[i]["p"]) for i in src_chain]
                while len(p) < 4:
                    p.append(p[-1] + (p[-1] - p[-2]) if len(p) > 1 else np.zeros(3))
                joints[fns[0]] = p[0] * 0.30
                joints[fns[1]] = p[0]
                joints[fns[2]] = p[1]
                joints[fns[3]] = p[2]
                tips[fname] = p[3] if len(src_chain) >= 4 else p[-1]
                if len(src_chain) >= 2:
                    s0, s1, s2 = src_chain[0], src_chain[1], src_chain[2] if len(src_chain) > 2 else src_chain[1]
                    s3 = src_chain[3] if len(src_chain) > 3 else s2
                    simple[s1] = [(fns[2], 1.0)]
                    simple[s2] = [(fns[3], 1.0)]
                    simple[s3] = [(fns[3], 1.0)]
                    simple[s0] = [("__pinky_split__", 1.0)]
                elif len(src_chain) == 1:
                    simple[src_chain[0]] = [("__pinky_split__", 1.0)]
                    tips[fname] = p[0]
            else:
                p = [loc(src.bones[i]["p"]) for i in src_chain] if src_chain else []
                while len(p) < 3:
                    p.append((p[-1] if p else np.zeros(3)) + np.array([1.0, 0, 0]))
                joints[fns[0]] = p[0]; joints[fns[1]] = p[1]; joints[fns[2]] = p[2]
                tips[fname] = p[3] if len(p) >= 4 else p[2] + (p[2] - p[1]) * 0.8
                if src_chain:
                    simple[src_chain[0]] = [(fns[0], 1.0)]
                    if len(src_chain) > 1:
                        simple[src_chain[1]] = [(fns[1], 1.0)]
                    for sb in src_chain[2:]:
                        simple[sb] = [(fns[2], 1.0)]
        assert set(joints) == {bb.fn_id for bb in tdoc.bones}
        # weights: map every source bone appearing on this hand
        W17 = np.zeros((len(gix), 17))
        col = {bb.fn_id: t_byfn[bb.fn_id] for bb in tdoc.bones}
        ids = src.ids[gix]; w = src.weights[gix]
        # hand-local axial coordinate for pinky metacarpal gradient
        xp = gp[:, 0] * sign
        hand_len = float(np.linalg.norm(tips.get("middle", np.array([13.0, 0, 0])) - joints[fn["middle"][0]])) or 13.0
        # reference pinky gradient in cm of hand-local space (template hand is ~13cm long)
        f_p1 = 0.65 * np.clip((5.0 * pinky_scale - xp) / (3.5 * pinky_scale), 0, 1)
        unmapped_hand = set()
        for k in range(4):
            for j in range(len(gix)):
                wt = w[j, k]
                if wt <= 0:
                    continue
                sb = int(ids[j, k])
                if sb in simple:
                    for target_name, frac in simple[sb]:
                        if target_name == "__pinky_split__":
                            W17[j, col[fn["pinky"][0]]] += wt * f_p1[j]
                            W17[j, col[fn["pinky"][1]]] += wt * (1 - f_p1[j])
                        else:
                            W17[j, col[target_name]] += wt * frac
                else:
                    # wrist / palm / thumb-base / forearm twist -> root bone
                    W17[j, col[fn["root"]]] += wt
        assert np.allclose(W17.sum(1), 1.0), (side, np.abs(W17.sum(1) - 1).max())
        top, ws, removed = quantize_top4(W17)
        # hand atlas: pack only the hand materials
        hr = getattr(rig, "_hand_atlas_cache", None)
        if hr is None:
            hstrat = {i: ("skip" if i not in hand_mats else "opaque") for i in range(len(src.materials))}
            hr = build_atlas(src, parts=None, strategies=hstrat, atlas_size=hand_atlas_size, gutter=gutter,
                             highlight_cap=highlight_cap, bg_overrides=bg_overrides)
            rig._hand_atlas_cache = hr
        htab = {r["index"]: r for r in hr["table"] if "x" in r}
        # remap hand UVs into the hand atlas (per material tile)
        uv_h = np.zeros_like(gp[:, :2])
        for mi in hand_mats:
            rec = htab[mi]
            ixm = np.unique(src.faces[src.materials[mi]["start"]:src.materials[mi]["end"]])
            sel = np.isin(gix, ixm)
            uv_h[sel] = (src.uv[gix[sel]] * [rec["w"], rec["h"]] + [rec["x"], rec["y"]]) / float(hand_atlas_size)
        assert uv_h.min() > 0 and uv_h.max() < 1, (side, uv_h.min(), uv_h.max())
        tang, tsign = model.compute_tangents(gp, gn, uv_h, f)
        k = len(gix)
        both = lambda arr: np.concatenate([arr, arr])
        tri = np.vstack([f, f[:, ::-1] + k])

        # replace template skeleton with the measured hand joints (same 17 fn hierarchy)
        world = {}
        for bb in tdoc.bones:
            wpos = joints[bb.fn_id]
            if bb.parent == 255:
                delta = wpos
                assert np.linalg.norm(wpos) < 1e-9
            else:
                delta = wpos - world[bb.parent]
            L = np.eye(4); L[3, :3] = delta
            bb.local = L.astype(np.float64)
            bb.length = float(np.linalg.norm(delta))
            bb.radius = None
            world[bb.index] = wpos
        part = model.Part(
            name=f"Hand_{side}", pos=both(gp), faces=tri,
            nrm=np.vstack([gn, -gn]), tan=np.vstack([tang, tang]), tsign=np.r_[tsign, -tsign],
            uvs=[both(uv_h)], ids=np.vstack([top, top]), w=np.vstack([ws, ws]),
            fmt=out_fmt, group=tp.group, material=0, lod=tp.lod, lod_mask=tp.lod_mask,
            unk3=tp.unk3, wd_infl=4, wd_flags=tp.wd_flags, wd_hi=tp.wd_hi)
        tdoc.materials = [chosen_hash]
        tdoc.parts = [part]
        tdoc.groups = {}
        packed = model.to_mod(tdoc)
        blob = packed.serialize()
        chk = mod211.Mod211.parse(blob)
        errors = validate.validate(chk)
        assert not errors, errors[:5]
        assert chk.boneCount == 17 and len(chk.meshes) == 1
        assert chk.materials == [chosen_hash] and all(m.material == 0 for m in chk.meshes)
        dec = mod211.decode_vertices(chk, 0)
        dw, did = dec["w"], dec["ids"]
        assert dw.min() >= -1e-7 and dw.max() <= 1.000001 and np.allclose(dw.sum(1), 1, atol=1e-6)
        assert did.min() >= 0 and did.max() < 17 and (dw > 0).sum(1).max() <= 4
        assert np.isfinite(dec["pos"]).all()
        bone_stats = []
        for bb in tdoc.bones:
            mask = (did == bb.index) & (dw > 1e-4)
            bone_stats.append(dict(index=bb.index, fn_id=bb.fn_id, name=bb.name, parent=bb.parent,
                                   vertices=int(mask.sum()), weight_mass=round(float(dw[mask].sum()), 3),
                                   local_pos=[round(float(x), 4) for x in joints[bb.fn_id]]))
        used = sum(1 for r in bone_stats if r["vertices"] > 0)
        assert used == 17, (side, used, bone_stats)
        result[side] = dict(
            mod_blob=blob, sha256=sha256_bytes(blob), bytes=len(blob), fn_order=[b.fn_id for b in tdoc.bones],
            material_hash=int(chosen_hash),
            bm_name=hand_templates[side].get("bm_name"),
            nm_name=hand_templates[side].get("nm_name"),
            joints={str(k): v.tolist() for k, v in joints.items()},
            tip_joints={k: [float(x) for x in v] for k, v in tips.items()},
            bone_stats=bone_stats, used=used, vertices=int(len(dec["w"])), triangles=int(chk.faces.size // 3),
            source_vertices=int(k), source_triangles=int(len(f)),
            max_influences=int((dw > 0).sum(1).max()), min_weight_sum=float(dw.sum(1).min()),
            max_weight_sum=float(dw.sum(1).max()), atlas=hr,
        )
    return result
