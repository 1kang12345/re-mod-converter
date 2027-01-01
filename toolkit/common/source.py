"""Source model container, semantic bone-role resolution and texture helpers (plain Python)."""
from __future__ import annotations

import numpy as np
from pathlib import Path
from PIL import Image

from .io_utils import read_json, write_json


ROLE_FAMILIES = {
    "spine": ["hips", "waist", "spine_0", "spine_1", "neck", "neck_0", "head"],
    "arm": ["clavicle", "humerus", "radius", "forearm", "wrist", "hand"],
    "leg": ["femur", "thigh", "tibia", "calf", "ankle", "foot", "ball", "toe"],
}

FINGER_TOKENS = {
    "thumb": ["thumb", "親指", "亲指", "oyayubi", "big"],
    "index": ["index", "indexf", "人指", "人差指", "hitoyubi"],
    "middle": ["middle", "middlef", "中指", "nakayubi"],
    "ring": ["ring", "ringf", "薬指", "药指", "kusuriyubi"],
    "little": ["little", "pinky", "小指", "koyubi"],
}
TWIST_TOKENS = ["捩", "ねじり", "twist", "肩p", "肩c", "shoulderp", "shoulderc", "dummy", "先端ex", "キャンセル", "cancel"]


def name_has_finger_token(name: str):
    low = name.lower()
    for finger, toks in FINGER_TOKENS.items():
        if any(t in low for t in toks):
            return finger
    return None


def canonical_role(role):
    """Map backend-specific semantic role names onto one canonical vocabulary."""
    if role is None:
        return None
    r = role
    if r.startswith("l_hand_") or r.startswith("r_hand_"):
        return r
    if r in ("l_hand", "r_hand"):
        return r[0] + "_wrist"
    r = r.replace("l_arm_", "l_").replace("r_arm_", "r_")
    r = r.replace("l_leg_", "l_").replace("r_leg_", "r_")
    r = r.replace("_upperarm", "_humerus").replace("_radius", "_forearm").replace("_thigh", "_femur")
    r = r.replace("_calf", "_tibia").replace("_foot", "_ankle").replace("_toe", "_ball")
    if r == "waist":
        r = "hips"
    if r in ("neck_0", "neck_1"):
        r = "neck"
    return r


def is_finger_name(name: str) -> bool:
    return name_has_finger_token(name) is not None


class SourceData:
    """Loaded `source.npz` + `source.json` with semantic role resolution."""

    def __init__(self, source_dir, preset=None):
        d = Path(source_dir)
        self.dir = d
        npz = np.load(d / "source.npz")
        self.v = npz["v"].astype(np.float64).copy()
        self.n = npz["n"].astype(np.float64).copy()
        self.uv = npz["uv"].astype(np.float64).copy()
        self.faces = npz["faces"].astype(np.int64).copy()
        self.ids = npz["ids"].astype(np.int64).copy()
        self.weights = npz["weights"].astype(np.float64).copy()
        self.meta = read_json(d / "source.json")
        self.materials = self.meta["materials"]
        self.bones = self.meta["bones"]
        self.sp = np.array([b["p"] for b in self.bones], dtype=np.float64)
        self.preset = preset
        self.role_of_bone = None
        self.role_method = None
        if preset:
            self.set_preset(preset)
        self._texinfo = None
        self._material_stats = None

    # ------------------------------------------------------------------ roles
    def set_preset(self, preset):
        self.preset = preset
        direct = dict(preset.get("directMap", {}))
        fold = dict(preset.get("foldToAncestorMap", {}))
        named = dict(fold)
        named.update(direct)
        n = len(self.bones)
        roles = [None] * n
        method = [None] * n
        for i, b in enumerate(self.bones):
            if b["name"] in named:
                roles[i] = named[b["name"]]
                method[i] = "direct" if b["name"] in direct else "fold"
        for i in range(n):
            if roles[i] is not None:
                continue
            j = self.bones[i]["parent"]
            hops = 0
            while j >= 0 and roles[j] is None and hops < 64:
                j = self.bones[j]["parent"]
                hops += 1
            if j >= 0 and roles[j] is not None:
                roles[i] = roles[j]
                method[i] = "parent"
        self.role_of_bone = roles
        self.role_method = method

    def resolve_roles(self):
        roles = self.role_of_bone
        if roles is None:
            raise RuntimeError("no bone preset loaded")
        weighted = sorted(set(int(x) for x in self.ids[self.weights > 0].ravel()))
        unmapped = [i for i in weighted if roles[i] is None]
        return roles, unmapped

    def role_masses(self):
        """Return dict role -> per-vertex weight mass (N,), using resolved roles."""
        roles = self.role_of_bone
        out = {}
        n = len(self.v)
        for k in range(4):
            col_ids = self.ids[:, k]
            col_w = self.weights[:, k]
            for b in np.unique(col_ids[col_w > 0]):
                b = int(b)
                r = roles[b] if b < len(roles) else None
                if r is None:
                    r = "__unmapped__"
                if r not in out:
                    out[r] = np.zeros(n, dtype=np.float64)
                mask = (col_ids == b)
                out[r][mask] += col_w[mask]
        return out

    def material_vertices(self, mi):
        m = self.materials[mi]
        return np.unique(self.faces[m["start"]:m["end"]])

    def material_weights(self, mi, role_fn):
        """Per-vertex sum of weights on bones for which role_fn(role) is True."""
        m = self.materials[mi]
        ix = np.unique(self.faces[m["start"]:m["end"]])
        out = np.zeros(len(ix))
        ids = self.ids[ix]
        w = self.weights[ix]
        for k in range(4):
            for j, b in enumerate(ids[:, k]):
                if w[j, k] > 0 and role_fn(self.role_of_bone[int(b)]):
                    out[j] += w[j, k]
        return ix, out

    # ---------------------------------------------------------------- textures
    def texture_info(self):
        """Analyze each material's texture (alpha statistics) once."""
        if self._texinfo is not None:
            return self._texinfo
        info = []
        for m in self.materials:
            rec = dict(tex=m.get("tex"), abs=m.get("texture_abs"), rgba=False, has_alpha=False,
                       translucent=False, alpha_transparent_fraction=0.0, alpha_min=255, alpha_max=255,
                       opaque_bg=(255, 255, 255))
            p = m.get("texture_abs")
            if p and Path(p).is_file():
                with Image.open(p) as im:
                    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
                        a = np.asarray(im.convert("RGBA"))
                        rec["rgba"] = True
                        alpha = a[..., 3]
                        rec["alpha_min"] = int(alpha.min())
                        rec["alpha_max"] = int(alpha.max())
                        rec["alpha_transparent_fraction"] = float((alpha < 250).mean())
                        rec["has_alpha"] = bool(alpha.min() < 250)
                        rec["translucent"] = bool((alpha < 250).mean() > 0.01)
                        # heuristic background for opaque compositing: most common fully opaque colour,
                        # else mid-light neutral (clean cloth / line-art look).
                        opaque = a[alpha >= 250]
                        if len(opaque) > 0.05 * alpha.size:
                            # use median colour of opaque pixels
                            bg = np.median(opaque[:, :3], axis=0)
                            if bg.mean() < 90:      # dark opaque line art -> composite over light neutral
                                bg = np.array([245, 245, 245])
                            rec["opaque_bg"] = tuple(int(round(x)) for x in bg)
                        else:
                            rec["opaque_bg"] = (255, 255, 255)
            if float(m.get("alpha", 1.0)) < 0.999:
                rec["translucent"] = True
            info.append(rec)
        self._texinfo = info
        return info

    def material_stats(self):
        """Per-material hand/head weight fractions (computed once, backend agnostic)."""
        if self._material_stats is not None:
            return self._material_stats
        roles, _ = self.resolve_roles()
        canon = [canonical_role(r) for r in roles]

        def is_hand(r):
            return r in ("l_wrist", "r_wrist") or (r is not None and (r.startswith("l_hand_") or r.startswith("r_hand_")))

        stats = []
        for mi, m in enumerate(self.materials):
            f = self.faces[m["start"]:m["end"]]
            ix = np.unique(f)
            remap = np.full(len(self.v), -1, dtype=np.int64)
            remap[ix] = np.arange(len(ix))
            ids = self.ids[ix]; w = self.weights[ix]
            hw = np.zeros(len(ix)); headw = np.zeros(len(ix)); headneckw = np.zeros(len(ix))
            for k in range(4):
                for r in set(canon[b] for b, ww in zip(ids[:, k], w[:, k]) if ww > 0):
                    mask = np.array([canon[int(b)] == r and ww > 0 for b, ww in zip(ids[:, k], w[:, k])])
                    if is_hand(r):
                        hw[mask] += w[mask, k]
                    if r == "head":
                        headw[mask] += w[mask, k]
                    if r in ("head", "neck"):
                        headneckw[mask] += w[mask, k]
            hw = np.clip(hw, 0, 1); headw = np.clip(headw, 0, 1); headneckw = np.clip(headneckw, 0, 1)
            tri = remap[f]
            hand_tri_frac = float((hw[tri].mean(1) > 0.5).mean()) if len(tri) else 0.0
            head_tri_frac = float((headw[tri].mean(1) > 0.99).mean()) if len(tri) else 0.0
            head_neck_tri_frac = float((headneckw[tri].mean(1) > 0.98).mean()) if len(tri) else 0.0
            stats.append(dict(index=mi, name=m["name"], tris=int(m["end"] - m["start"]),
                              hand_frac=float(hw.mean()), hand_min=float(hw.min()), hand_tri_frac=hand_tri_frac,
                              head_frac=float(headw.mean()), head_min=float(headw.min()), head_tri_frac=head_tri_frac,
                              head_neck_frac=float(headneckw.mean()), head_neck_min=float(headneckw.min()),
                              head_neck_tri_frac=head_neck_tri_frac))
        self._material_stats = stats
        return stats


def load_source(source_dir, preset=None):
    return SourceData(source_dir, preset)
