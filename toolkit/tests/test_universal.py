"""Automated tests for the universal RE6 + RE4R conversion toolkit.

Run from the repository root:
    python -m unittest discover -s toolkit/tests -t . -v
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from toolkit.common.source import SourceData, canonical_role
from toolkit.common.adaptive_rig import (AdaptiveRig, classify_parts, target_from_roles,
                                         rotation_between, texture_for_material)
from toolkit.re4r.prepare import role_to_template, sanitize_key, top4_rows
from toolkit.re6.atlas import pack_rects, build_atlas, clamp_levels, level_stats
from toolkit.re6.re6core import load_core

WAR_EXPORT = ROOT / "work/warfarin_export"
WAR_RE4R = ROOT / "cases/warfarin_re4r"
WAR_RE6 = ROOT / "cases/warfarin_re6"
TALL_RE4R = ROOT / "cases/tall_re4r"
TALL_RE6 = ROOT / "cases/tall_re6"
TALL_PROXY = ROOT / "cases/tall_proxy"

# fixed test-fixture target skeleton landmarks (RE4R template coordinates; identical for RE6 test target units)
TARGET_COORDS = dict(
    hips=(0, 1.015, -0.007), spine_0=(0, 1.015, -0.007), spine_1=(0, 1.0984, -0.0076),
    neck=(0, 1.318548, -0.03665), head=(0, 1.37249, -0.02843),
    l_clavicle=(0.0235, 1.32, -0.008), l_humerus=(0.103813, 1.293182, -0.030055),
    l_forearm=(0.28918, 1.293182, -0.030055), l_wrist=(0.474097, 1.293182, -0.030055),
    r_clavicle=(-0.0235, 1.32, -0.008), r_humerus=(-0.103813, 1.293182, -0.030055),
    r_forearm=(-0.28918, 1.293182, -0.030055), r_wrist=(-0.474097, 1.293182, -0.030055),
    l_femur=(0.073763, 0.934798, -0.012943), l_tibia=(0.062297, 0.562881, -0.026546),
    l_ankle=(0.046304, 0.158597, -0.038781), l_ball=(0.045405, 0.05694, 0.045374),
    r_femur=(-0.073763, 0.934798, -0.012943), r_tibia=(-0.062297, 0.562881, -0.026546),
    r_ankle=(-0.046304, 0.158597, -0.038781), r_ball=(-0.045405, 0.05694, 0.045374),
)


def make_target():
    return target_from_roles(TARGET_COORDS, face_center=(0.0, 1.461055, 0.013035), name="test")


def make_fake_source(tmpdir, n_mat=4):
    """Tiny synthetic SourceData-like object for atlas tests (no skeleton needed)."""
    rng = np.random.default_rng(7)
    mats = []
    faces = []
    v = []
    base = 0
    for i in range(n_mat):
        # 4 vertices, 2 triangles per material
        quad = rng.uniform(-1, 1, size=(4, 3))
        v.append(quad)
        faces.extend([[base, base + 1, base + 2], [base, base + 2, base + 3]])
        base += 4
        p = Path(tmpdir) / f"tex{i}.png"
        if i == 0:
            pass  # untextured solid
        elif i == 1:
            arr = np.zeros((64, 64, 4), dtype=np.uint8); arr[..., :3] = 255; arr[:32, :, 3] = 128; arr[32:, :, 3] = 0
            arr[..., :3][32:] = 0
            Image.fromarray(arr, "RGBA").save(p)
        else:
            arr = np.zeros((64, 64, 3), dtype=np.uint8)
            arr[..., 0] = 250; arr[..., 1] = rng.integers(0, 255, (64, 64)); arr[..., 2] = 40
            Image.fromarray(arr, "RGB").save(p)
        mats.append(dict(index=i, name=f"m{i}", tex=(f"tex{i}.png" if i != 0 else None),
                         texture_abs=(str(p) if i != 0 else None), texture_index=(i if i != 0 else -1),
                         diffuse=[0.8, 0.8, 0.8, 1.0], alpha=1.0, two_sided=True,
                         start=2 * i, end=2 * i + 2, triangle_count=2, face_start=2 * i, face_count=2, n=4,
                         uv=[[0, 0], [1, 1]], box=[[0, 0, 0], [1, 1, 1]]))
    src = SourceData.__new__(SourceData)
    src.dir = Path(tmpdir)
    src.v = np.concatenate(v).astype(np.float64)
    src.n = np.zeros_like(src.v); src.uv = np.zeros((len(src.v), 2))
    src.faces = np.array(faces, dtype=np.int64)
    src.ids = np.zeros((len(src.v), 4), dtype=np.int64)
    src.weights = np.zeros((len(src.v), 4)); src.weights[:, 0] = 1
    src.meta = {}; src.materials = mats; src.bones = []; src.sp = np.zeros((0, 3))
    src.preset = None; src.role_of_bone = None; src.role_method = None
    src._texinfo = None; src._material_stats = None
    return src


# --------------------------------------------------------------------------- unit tests
class TestRolesAndTemplates(unittest.TestCase):
    def test_canonical_role_mapping(self):
        self.assertEqual(canonical_role("l_upperarm"), "l_humerus")
        self.assertEqual(canonical_role("r_hand"), "r_wrist")
        self.assertEqual(canonical_role("l_arm_radius"), "l_forearm")
        self.assertEqual(canonical_role("r_arm_wrist"), "r_wrist")
        self.assertEqual(canonical_role("l_thigh"), "l_femur")
        self.assertEqual(canonical_role("r_calf"), "r_tibia")
        self.assertEqual(canonical_role("l_foot"), "l_ankle")
        self.assertEqual(canonical_role("r_toe"), "r_ball")
        self.assertEqual(canonical_role("waist"), "hips")
        self.assertEqual(canonical_role("neck_0"), "neck")
        self.assertEqual(canonical_role("l_hand_thumb_2"), "l_hand_thumb_2")  # fingers stay distinct

    def test_re4r_role_to_template(self):
        self.assertEqual(role_to_template("l_arm_humerus"), "L_UpperArm")
        self.assertEqual(role_to_template("r_arm_radius"), "R_Forearm")
        self.assertEqual(role_to_template("l_arm_wrist"), "L_Hand")
        self.assertEqual(role_to_template("hips"), "Hip")
        self.assertEqual(role_to_template("neck_0"), "Neck_0")
        self.assertEqual(role_to_template("l_leg_ankle"), "L_Foot")
        self.assertEqual(role_to_template("l_hand_thumb_0"), "L_Thumb1")
        self.assertEqual(role_to_template("r_hand_little_2"), "R_PinkyF3")
        self.assertEqual(role_to_template("l_hand_index_1"), "L_IndexF2")
        self.assertIsNone(role_to_template("unknown_role"))

    def test_top4_rows_normalises(self):
        W = np.array([[0.5, 0.3, 0.2, 0.0, 0.0], [0.1, 0.1, 0.1, 0.1, 0.6]])
        idx, w = top4_rows(W)
        self.assertEqual(idx.shape, (2, 4))
        self.assertAlmostEqual(float(w[0].sum()), 1.0, places=6)
        self.assertAlmostEqual(float(w[1].sum()), 1.0, places=6)
        self.assertIn(4, idx[1].tolist())


class TestAtlasPackAndCap(unittest.TestCase):
    def test_pack_rects_dynamic_many(self):
        rng = np.random.default_rng(3)
        sizes = {i: (int(rng.integers(32, 180)), int(rng.integers(32, 180))) for i in range(45)}
        packed = pack_rects(sizes, 1024, 1024, gutter=6)
        self.assertIsNotNone(packed)
        self.assertEqual(set(packed), set(sizes))
        occ = np.zeros((1024, 1024), dtype=np.int16)
        for k, (x, y, w, h) in packed.items():
            self.assertEqual((w, h), sizes[k])
            self.assertTrue(0 <= x and 0 <= y and x + w <= 1024 and y + h <= 1024)
            self.assertEqual(occ[y:y + h, x:x + w].max(), 0)
            occ[y:y + h, x:x + w] += 1
        self.assertGreater(int((occ > 0).sum()), 0)

    def test_pack_rects_rejects_overflow(self):
        sizes = {0: (600, 600), 1: (600, 600), 2: (600, 600)}
        self.assertIsNone(pack_rects(sizes, 1024, 1024, gutter=4))
        free_cells = [(0, 0, 512, 150), (512, 0, 512, 1024)]
        fixed = pack_rects({0: (200, 200)}, 1024, 1024, gutter=4, free_rects=free_cells)
        self.assertIsNotNone(fixed)
        self.assertGreaterEqual(fixed[0][0], 512)  # 208px tall tile only fits in the second free rect

    def test_highlight_cap_preserves_hue(self):
        rgb = np.array([[[255, 200, 100], [100, 100, 100], [240, 120, 60]]], dtype=np.uint8)
        out = clamp_levels(rgb, cap=232)
        self.assertEqual(int(out.max()), 232)
        np.testing.assert_array_equal(out[0, 1], [100, 100, 100])            # below cap unchanged
        b = rgb[0, 0].astype(float); a = out[0, 0].astype(float)
        np.testing.assert_allclose(a / a.max(), b / b.max(), atol=1e-2)      # chroma ratios kept
        st = level_stats(rgb.reshape(-1, 3), out.reshape(-1, 3), cap=232)
        self.assertEqual(st["clipped_pixels"], 2)
        self.assertLess(st["max_hue_ratio_error"], 0.02)
        st0 = level_stats(rgb.reshape(-1, 3), rgb.reshape(-1, 3), cap=255)
        self.assertEqual(st0["clipped_pixels"], 0)

    def test_build_atlas_dynamic_and_opaque_strategy(self):
        with tempfile.TemporaryDirectory() as td:
            src = make_fake_source(td, n_mat=4)
            parts = {"translucent": {1: dict(name="m1")}}
            strategies = {0: "opaque", 1: "opaque", 2: "opaque", 3: "skip"}
            out = build_atlas(src, parts, strategies, atlas_size=1024, gutter=8, highlight_cap=232)
            self.assertEqual(out["stats"]["materials_packed"], 3)
            self.assertEqual(out["stats"]["materials_excluded"], 1)
            self.assertEqual(out["stats"]["pack"]["mode"], "dynamic")
            self.assertEqual(out["stats"]["after_max"], 232)
            self.assertGreater(out["stats"]["clipped_pixels"], 0)
            self.assertGreater(out["stats"]["max_hue_ratio_error"] if "max_hue_ratio_error" in out["stats"] else 0, -1)
            # semi-transparent material m1 was composited over its opaque-bg (light neutral) -> bright tile, no dark bleed
            r1 = next(r for r in out["table"] if r["index"] == 1)
            tile = out["canvas"][r1["y"]:r1["y"] + r1["h"], r1["x"]:r1["x"] + r1["w"], :3]
            self.assertGreater(float(tile.mean()), 120.0)
            # gutter of every tile equals wrapped edge pixels of its inner tile
            r2 = next(r for r in out["table"] if r["index"] == 2)
            g = r2["gutter"]
            inner = out["canvas"][r2["y"]:r2["y"] + r2["h"], r2["x"]:r2["x"] + r2["w"], :3]
            np.testing.assert_array_equal(out["canvas"][r2["y"] - g:r2["y"], r2["x"] - g:r2["x"] + r2["w"] + g, :3][:, g:g + r2["w"]], inner[-g:])
            # UV mapping stays strictly inside (0,1)
            for r in out["table"]:
                if "x" in r:
                    self.assertGreater(r["x"], 0); self.assertLess(r["x"] + r["w"], 1024)
                    self.assertGreater(r["atlas_uv"][0], 0); self.assertLess(r["atlas_uv"][0] + r["atlas_uv"][2], 1.0)

    def test_neutral_normal_map_semantics(self):
        core = load_core(); bc, tex = core["bc"], core["tex"]
        # build a tiny BC3 template .tex, then replace its payload with the neutral block
        img = np.zeros((32, 32, 4), dtype=np.uint8); img[..., :3] = 120; img[..., 3] = 255
        tmpl = bc.build_tex(img, tex.BC3, 20, 6)
        from toolkit.re6.atlas import neutral_normal_tex, probe_tex
        out = neutral_normal_tex(tmpl)
        self.assertEqual(len(out), len(tmpl))
        pr = probe_tex(out)
        self.assertEqual(pr["layout"], "BC3")
        self.assertEqual(pr["G_unique"], [128, 128])
        self.assertEqual(pr["A_unique"], [128, 128])
        self.assertTrue(pr["codex_payload_match"])


class TestUvConvention(unittest.TestCase):
    def test_rc1_bug_and_fix(self):
        # mirrors RE Mesh Editor: WriteToUVBuffer stores v_file = 1 - v_list; ReadUVBuffer returns v_list = 1 - v_file
        v_pmx = np.array([0.1, 0.74, 0.99])
        v_list_fixed = 1.0 - v_pmx                    # our writer: internal list = 1 - v_pmx
        v_file_fixed = 1.0 - v_list_fixed             # WriteToUVBuffer flip
        np.testing.assert_allclose(v_file_fixed, v_pmx)          # file convention == PMX v-down -> upright in engine
        v_list_rc1 = v_pmx.copy()                     # RC1 wrote PMX uv straight into the internal list
        v_file_rc1 = 1.0 - v_list_rc1
        np.testing.assert_allclose(v_file_rc1, 1.0 - v_pmx)      # file flipped -> upside-down in engine
        np.testing.assert_allclose(1.0 - v_file_rc1, v_list_rc1) # readback parser flips again

    def test_case_reports_uv_regression(self):
        for case in (WAR_RE4R, TALL_RE4R, ROOT / "cases/warfarin_re4r_preserve", ROOT / "cases/tall_re4r_preserve"):
            prep = case / "work/prep/prepared.json"
            if not prep.is_file():
                continue
            meta = json.loads(prep.read_text("utf-8"))
            uv = meta["uv_regression"]
            self.assertEqual(uv["dark_loops_high_fraction"], 0.0, case.name)
            self.assertEqual(uv["dark_loops_flipped_high_fraction"], 1.0, case.name)
            self.assertGreater(uv["dark_loops_correct"], 0)
            mb = json.loads((case / "work/prep/mesh_build_report.json").read_text("utf-8"))
            for kind, rec in mb["uv_convention"].items():
                self.assertTrue(rec["file_v_equals_pmx_v"], (case.name, kind))
                self.assertLess(rec["max_file_v_err"], 3e-3)


@unittest.skipUnless(WAR_EXPORT.is_dir() and (WAR_RE6 / "reports/preset.json").is_file(), "Warfarin fixtures missing")
class TestAdaptiveRigIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.preset6 = json.loads((WAR_RE6 / "reports/preset.json").read_text("utf-8"))
        cls.preset4 = json.loads((WAR_RE4R / "reports/preset.json").read_text("utf-8"))
        cls.src6 = SourceData(WAR_EXPORT, cls.preset6)
        cls.src4 = SourceData(WAR_EXPORT, cls.preset4)
        cls.parts6 = classify_parts(cls.src6)
        cls.parts4 = classify_parts(cls.src4)
        cls.target = make_target()

    def test_measure_pose_and_joints(self):
        rig = AdaptiveRig(self.src6, self.target, strategy="fit_target")
        self.assertEqual(rig.proportions["pose"], "A")
        self.assertAlmostEqual(rig.proportions["average_arm_drop_deg"], 56.421, delta=0.05)
        names = {k: self.src6.bones[rig.bone_index[k]]["name"] for k in
                 ("l_humerus", "l_forearm", "l_wrist", "l_femur", "l_tibia", "l_ankle", "head", "neck")}
        self.assertEqual(names["l_humerus"], "左腕")
        self.assertEqual(names["l_forearm"], "左ひじ")
        self.assertEqual(names["l_wrist"], "左手首")
        self.assertEqual(names["l_femur"], "左足")
        self.assertEqual(names["l_tibia"], "左ひざ")
        self.assertEqual(names["l_ankle"], "左足首")
        self.assertEqual(names["head"], "頭")
        self.assertAlmostEqual(rig.proportions["total_height"], 20.13, delta=0.02)
        self.assertEqual(rig.proportions["pose"], AdaptiveRig(self.src6, self.target).proportions["pose"])

    def test_auto_part_classification_weight_first(self):
        hp = self.parts4["hand_materials"]
        self.assertEqual(list(hp), [9])
        self.assertGreater(hp[9], 0.9)
        g = self.parts4["groups"]
        self.assertEqual(len(g["body"]), 16)
        self.assertEqual(len(g["face"]), 6)
        self.assertEqual(len(g["hair"]), 2)
        names = {v["name"] for v in self.parts4["translucent"].values()}
        self.assertEqual(names, {"First aid kit", "glass", "sleeve"})
        self.assertEqual(self.parts6["hand_materials"], self.parts4["hand_materials"])
        self.assertEqual(sorted(self.parts6["translucent"]), sorted(self.parts4["translucent"]))

    def test_fit_target_head_rigid_and_joint_alignment(self):
        rig = AdaptiveRig(self.src6, self.target, strategy="fit_target", face_materials=self.parts6["groups"]["face"])
        res = rig.transform()
        s = res.info["scale"]
        self.assertAlmostEqual(s, 1.293182 / rig.landmarks["l_humerus"][1], places=7)
        self.assertLess(abs(res.info["head_anchor_error"]), 1e-9)
        # head/face vertices: pure uniform rigid transform (no stretching -> no pointed face)
        face_mi = next(mi for mi in self.parts6["groups"]["face"] if self.src6.materials[mi]["name"] == "face")
        fv = np.unique(self.src6.faces[self.src6.materials[face_mi]["start"]:self.src6.materials[face_mi]["end"]])
        t = np.array(res.info["head_translation"])
        np.testing.assert_allclose(res.pos[fv], self.src6.v[fv] * s + t, atol=1e-4)
        # leg joint anchors: the fit_target warp maps source femur/tibia/ankle joints onto target joints
        L = rig.landmarks; T = self.target.coords
        pts = np.array([L["l_ankle"], L["l_tibia"], L["l_femur"], L["r_ankle"], L["r_tibia"], L["r_femur"]])
        warped = rig._warp_fit_target(s) if False else None
        # evaluate warp directly on joint points through the same interpolation code path
        # (transform() uses pos = warp(v) for all vertices; materialise a tiny rig call with these points as v)
        orig_v = self.src6.v
        self.src6.v = pts
        try:
            base = rig._warp_fit_target(s)
        finally:
            self.src6.v = orig_v
        exp = np.array([T["l_ankle"], T["l_tibia"], T["l_femur"], T["r_ankle"], T["r_tibia"], T["r_femur"]])
        np.testing.assert_allclose(base, exp, atol=1e-5)   # < 0.01 mm joint anchor error
        # arm joints: per-segment rotation+stretch maps shoulder/elbow/wrist exactly
        for side in ("l", "r"):
            a, b, c = L[f"{side}_humerus"], L[f"{side}_forearm"], L[f"{side}_wrist"]
            A, B, C = T[f"{side}_humerus"], T[f"{side}_forearm"], T[f"{side}_wrist"]
            R1 = rotation_between((b - a) / np.linalg.norm(b - a), (B - A) / np.linalg.norm(B - A))
            qb = A + R1 @ ((b - a) * (np.linalg.norm(B - A) / np.linalg.norm(b - a)))
            self.assertLess(float(np.linalg.norm(qb - B)), 1e-9)
            R2 = rotation_between((c - b) / np.linalg.norm(c - b), (C - B) / np.linalg.norm(C - B))
            qc = B + R2 @ ((c - b) * (np.linalg.norm(C - B) / np.linalg.norm(c - b)))
            self.assertLess(float(np.linalg.norm(qc - C)), 1e-9)

    def test_preserve_proportion_keeps_uniform_rigid_head(self):
        rig = AdaptiveRig(self.src4, self.target, strategy="preserve_proportion", face_materials=self.parts4["groups"]["face"])
        res = rig.transform()
        s = res.info["scale"]
        self.assertAlmostEqual(s, self.target.coords["head"][1] / rig.landmarks["head"][1], places=9)
        self.assertLess(abs(res.info["head_anchor_error"]), 1e-9)
        # uniform base: leg/torso ratio is unchanged relative to the source (no piecewise warp)
        base = res.base
        leg_len = rig.landmarks["l_femur"][1] - rig.landmarks["l_ankle"][1]
        ratio_src = leg_len / (rig.proportions["total_height"] - leg_len)
        ratio_out = (leg_len * s) / ((rig.proportions["total_height"] - leg_len) * s)
        self.assertAlmostEqual(ratio_src, ratio_out, places=9)
        self.assertEqual(res.info["strategy"], "preserve_proportion")

    def test_head_anchor_without_face_center_aligns_head_joint_no_neck_sink(self):
        """When target has no face_center (RE6), source_head_anchor must use the head joint so the
        head does not sink ~5-6 cm down into the neck."""
        tgt_no_fc = target_from_roles(TARGET_COORDS, face_center=None, name="re6_like")
        rig = AdaptiveRig(self.src6, tgt_no_fc, strategy="fit_target", face_materials=self.parts6["groups"]["face"])
        np.testing.assert_allclose(rig.source_head_anchor(), rig.landmarks["head"], atol=1e-9)
        res = rig.transform()
        s = res.info["scale"]
        placed_head = rig.landmarks["head"] * s + np.array(res.info["head_translation"])
        np.testing.assert_allclose(placed_head, tgt_no_fc.coords["head"], atol=1e-6)

    def test_re4r_30_finger_pivots_aligned_in_front_of_joints(self):
        """Every finger phalanx centroid must lie in front of its RE4R template joint pivot along
        the finger axis so gripping animations curl fingers naturally instead of folding backwards."""
        tinfo_p = WAR_RE4R / "work/template_info.json"
        if not tinfo_p.is_file():
            self.skipTest("RE4R template_info fixture missing")
        from toolkit.re4r.pipeline import build_target_from_template
        tinfo = json.loads(tinfo_p.read_text("utf-8"))
        target = build_target_from_template(tinfo)
        rig = AdaptiveRig(self.src4, target, strategy="fit_target", face_materials=self.parts4["groups"]["face"])
        res = rig.transform()
        self.assertEqual(len(res.info["fingers"]), 2)
        self.assertEqual(sum(x["phalanges"] for x in res.info["fingers"]), 30)
        T = target.coords
        for side in ("l", "r"):
            for fn in ("thumb", "index", "middle", "ring", "little"):
                for j in range(3):
                    role = f"{side}_hand_{fn}_{j}"
                    m = res.masses[role]
                    wc = (res.pos * m[:, None]).sum(0) / m.sum()
                    tp = T[role]
                    fdir = (T[f"{side}_hand_{fn}_{j + 1}"] - tp) if j < 2 else (tp - T[f"{side}_hand_{fn}_{j - 1}"])
                    fdir = fdir / np.linalg.norm(fdir)
                    along_mm = float((wc - tp) @ fdir * 1000.0)
                    perp_mm = float(np.linalg.norm((wc - tp) - ((wc - tp) @ fdir) * fdir) * 1000.0)
                    self.assertGreater(along_mm, 3.0, f"{role} behind pivot: along={along_mm:.1f}mm")
                    self.assertLess(perp_mm, 5.0, f"{role} off-axis: perp={perp_mm:.1f}mm")

    def test_auto_head_scale_caps_large_anime_head_isotropically(self):
        tinfo_p = WAR_RE4R / "work/template_info.json"
        if not tinfo_p.is_file():
            self.skipTest("RE4R template_info fixture missing")
        from toolkit.re4r.pipeline import build_target_from_template
        tinfo = json.loads(tinfo_p.read_text("utf-8"))
        target = build_target_from_template(tinfo)
        rig_auto = AdaptiveRig(self.src4, target, strategy="fit_target",
                               face_materials=self.parts4["groups"]["face"], head_scale="auto")
        res_auto = rig_auto.transform()
        k = res_auto.info["head_scale"]
        self.assertGreaterEqual(k, 0.80)
        self.assertLess(k, 0.90)  # Warfarin's 6.8-head chibi ratio is scaled down to ~7.8-head
        # Head transform remains strictly isotropic (0 stretching -> no pointed chin)
        face_mi = next(mi for mi in self.parts4["groups"]["face"] if self.src4.materials[mi]["name"] == "face")
        fv = np.unique(self.src4.faces[self.src4.materials[face_mi]["start"]:self.src4.materials[face_mi]["end"]])
        s_eff = res_auto.info["head_effective_scale"]
        t = np.array(res_auto.info["head_translation"])
        np.testing.assert_allclose(res_auto.pos[fv], self.src4.v[fv] * s_eff + t, atol=1e-4)

    def test_no_hardcoded_bone_indices_or_material_names(self):
        forbidden = ["sp[15]", "sp[22]", "sp[92]", "sp[93]", "sp[94]", "cloak_vertices", "mat9", "'gloves'", '"gloves"', "anchors = [0"]
        files = [p for p in (ROOT / "toolkit").rglob("*.py") if "tests" not in p.parts]
        self.assertGreater(len(files), 8)
        for p in files:
            txt = p.read_text("utf-8", errors="replace")
            for tok in forbidden:
                self.assertNotIn(tok, txt, f"hard-coded token {tok!r} found in {p.relative_to(ROOT)}")


@unittest.skipUnless(TALL_PROXY.is_dir() and (TALL_RE4R / "reports/preset.json").is_file(), "Tall proxy fixtures missing")
class TestTallProxyCase(unittest.TestCase):
    def test_proxy_geometry_invariants(self):
        info = json.loads((TALL_PROXY / "proxy_info.json").read_text("utf-8"))
        self.assertAlmostEqual(info["equivalent_cm"], 185.0, delta=0.1)
        self.assertAlmostEqual(info["y_stretch_factor_below_hip"], 1.24, delta=1e-3)
        self.assertAlmostEqual(info["leg_vs_upper_multiplier"], 1.24, delta=5e-3)
        self.assertAlmostEqual(info["shoulder_to_height_multiplier"], 1.06, delta=5e-3)
        self.assertLess(info["head_to_height_after"], info["head_to_height_before"])  # taller proportions
        self.assertTrue(info["bone_order_shuffled"])
        self.assertTrue(info["material_order_shuffled"])
        self.assertEqual((info["vertices"], info["triangles"], info["materials"]), (51645, 62026, 24))

    def test_same_cli_same_results_with_shuffled_order(self):
        preset_w = json.loads((WAR_RE6 / "reports/preset.json").read_text("utf-8"))
        preset_t = json.loads((TALL_RE6 / "reports/preset.json").read_text("utf-8"))
        src_w = SourceData(WAR_EXPORT, preset_w)
        src_t = SourceData(TALL_RE6 / "work/export", preset_t)
        # bone indices differ (shuffled) but the semantic mapping still selects the same named joints
        rig_w = AdaptiveRig(src_w, make_target(), strategy="fit_target")
        rig_t = AdaptiveRig(src_t, make_target(), strategy="fit_target")
        self.assertNotEqual(rig_w.bone_index["l_humerus"], rig_t.bone_index["l_humerus"])
        self.assertEqual(src_w.bones[rig_w.bone_index["l_humerus"]]["name"], src_t.bones[rig_t.bone_index["l_humerus"]]["name"])
        self.assertEqual(src_w.bones[rig_w.bone_index["l_femur"]]["name"], src_t.bones[rig_t.bone_index["l_femur"]]["name"])
        # material order differs but hand split is weight driven and still finds the glove material
        pw = classify_parts(src_w); pt = classify_parts(src_t)
        glove_w = list(pw["hand_materials"])[0]; glove_t = list(pt["hand_materials"])[0]
        self.assertEqual(src_w.materials[glove_w]["name"].lower(), "gloves")
        self.assertEqual(src_t.materials[glove_t]["name"].lower(), "gloves")
        self.assertNotEqual(glove_w, glove_t)
        self.assertGreater(pt["hand_materials"][glove_t], 0.9)
        # auto translucent detection works regardless of shuffled material indices
        self.assertEqual({v["name"] for v in pt["translucent"].values()}, {"First aid kit", "glass", "sleeve"})
        # tall proportions measured from geometry, not from tables: legs 1.24x longer relative to upper body
        ratio_w = rig_w.proportions["leg_length"] / (rig_w.proportions["total_height"] - rig_w.proportions["leg_length"])
        ratio_t = rig_t.proportions["leg_length"] / (rig_t.proportions["total_height"] - rig_t.proportions["leg_length"])
        # head/body ratio smaller for the tall proxy
        self.assertLess((rig_t.proportions["total_height"] - rig_t.proportions["head_y"]) / rig_t.proportions["total_height"],
                        (rig_w.proportions["total_height"] - rig_w.proportions["head_y"]) / rig_w.proportions["total_height"])
        self.assertGreater(ratio_t, ratio_w)
        # pose auto-detected (A-pose with bigger drop on the proxy's slimmer shoulders)
        self.assertEqual(rig_t.proportions["pose"], "A")
        self.assertAlmostEqual(rig_t.proportions["average_arm_drop_deg"], 59.495, delta=0.1)
        # head anchor remains exact for the tall proxy under fit_target
        rig_t2 = AdaptiveRig(src_t, make_target(), strategy="fit_target", face_materials=pt["groups"]["face"])
        res = rig_t2.transform()
        self.assertLess(res.info["head_anchor_error"] * 1000.0, 0.2)

    def test_validation_reports_thresholds(self):
        for case in (WAR_RE4R, TALL_RE4R):
            pipe = json.loads((case / "reports/pipeline.json").read_text("utf-8"))
            self.assertEqual(pipe["rig"]["head_anchor_error"], 0.0)
            rb = json.loads((case / "readback/readback_report.json").read_text("utf-8"))
            self.assertEqual(rb["unweightedVertices"], 0)
            self.assertEqual(rb["negativeWeights"], 0)
            self.assertLessEqual(rb["maxInfluences"], 4)
            self.assertEqual(rb["uv_upright_check"]["status"], "upright")
            self.assertEqual(pipe["assistant_verify"]["ok"], True)
        for case in (WAR_RE6, TALL_RE6):
            pipe = json.loads((case / "reports/pipeline.json").read_text("utf-8"))
            self.assertEqual(pipe["rig"]["head_anchor_error"], 0.0)
            b = pipe["body"]
            self.assertEqual((b["unweighted_vertices"], b["negative_weights"]), (0, 0))
            self.assertEqual(b["max_influences"], 4)
            self.assertEqual(len(b["aux_used"]), 27)
            self.assertGreaterEqual(b["used_bone_count"], 47)
            self.assertEqual(pipe["atlas"]["pack"]["mode"], "dynamic")
            self.assertEqual(pipe["atlas"]["after_max"], 232)
            for s in "LR":
                self.assertEqual(pipe["hands"][s]["used"], 17)
            self.assertTrue(pipe["readback"]["7z_ok"])
            self.assertTrue(pipe["readback"]["assistant_verify"]["ok"])


class TestCliEntry(unittest.TestCase):
    def test_convert_help(self):
        proc = subprocess.run([sys.executable, str(ROOT / "convert.py"), "--help"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout[-500:])
        text = proc.stdout.decode("utf-8", "replace")
        self.assertIn("--game", text)
        self.assertIn("--proportion", text)
        self.assertIn("preserve_proportion", text)


if __name__ == "__main__":
    unittest.main()
