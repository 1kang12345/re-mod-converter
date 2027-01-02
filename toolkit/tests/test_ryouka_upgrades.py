"""Unit tests for the Ryouka reverse-engineered RE4R universal upgrades:
- Closed-form 44 zero-weight guard-bone solver & skeleton invariants
- Mesh-measured 8-point foot sole probes + Cutscene Guard Lua generation
- LILTOON 2-state RimColor & anti-plastic locks
- Chain physics T0 / calm / wing / chest / drape presets, tiered colliders, open-path cape links
"""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from toolkit.re4r import chain_gen, cutscene_guard, guard_bones


class _Mat:
    def __init__(self, arr):
        self.matrix = np.asarray(arr, dtype=np.float64).tolist()


class _Bone:
    def __init__(self, name, idx, parent_idx, local_mat):
        self.boneName = name
        self.boneIndex = idx
        self.parentIndex = parent_idx
        self.nextChildIndex = -1
        self.nextSiblingIndex = -1
        self.symmetryBoneIndex = idx
        self.useSecondaryWeight = 0
        self.boundingBox = None
        self.localMatrix = _Mat(local_mat)
        self.worldMatrix = _Mat(np.eye(4))
        self.inverseMatrix = _Mat(np.eye(4))


def _make_rot_z(deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    m = np.eye(4, dtype=np.float64)
    m[0, 0] = c; m[0, 1] = -s
    m[1, 0] = s; m[1, 1] = c
    return m


def _build_synthetic_re4r_skeleton():
    """Build a synthetic RE4R skeleton containing every bone referenced by GUARD_BONE_SPECS
    (with arbitrary rotated shoulders/hands and non-vanilla per-character bone lengths)."""
    # Base chain: Null_Offset -> root -> Hip, then add every parent/child from GUARD_BONE_SPECS
    # plus intermediate non-guarded bones (L/R_UpperArm -> L/R_Forearm -> L/R_Hand).
    bones = []
    idx = {}

    def add(name, parent, local_t, rot_deg=0.0):
        m = _make_rot_z(rot_deg)
        m[3, 0:3] = local_t
        pi = idx[parent] if parent is not None else -1
        b = _Bone(name, len(bones), pi, m)
        idx[name] = len(bones)
        bones.append(b)

    add("Null_Offset", None, [0.0, 0.0, 0.0])
    add("root", "Null_Offset", [0.0, 0.0, 0.0])
    add("Hip", "root", [0.0, 1.05, 0.0])
    add("L_Thigh", "Hip", [0.095, -0.060, 0.005])
    add("R_Thigh", "Hip", [-0.095, -0.060, 0.005])
    add("Spine_0", "Hip", [0.0, 0.01, 0.0])
    add("Spine_1", "Spine_0", [0.0, 0.13, 0.0])
    add("Spine_2", "Spine_1", [0.0, 0.14, 0.0])
    add("Neck_0", "Spine_2", [0.0, 0.15, 0.0])
    add("Neck_1", "Neck_0", [0.0, 0.03, 0.0])
    add("Head", "Neck_1", [0.0, 0.06, 0.0])

    for side, sgn in (("L", 1.0), ("R", -1.0)):
        add(f"{side}_Shoulder", "Spine_2", [sgn * 0.03, 0.12, 0.04], rot_deg=sgn * 12.0)
        add(f"{side}_UpperArm", f"{side}_Shoulder", [sgn * 0.11, 0.0, -0.02], rot_deg=sgn * -8.0)
        add(f"{side}_Forearm", f"{side}_UpperArm", [sgn * 0.24, 0.0, 0.0])
        add(f"{side}_Hand", f"{side}_Forearm", [sgn * 0.23, 0.0, 0.0], rot_deg=sgn * 5.0)
        add(f"{side}_Thumb1", f"{side}_Hand", [sgn * 0.015, -0.010, 0.020])
        add(f"{side}_Thumb2", f"{side}_Thumb1", [sgn * 0.035, 0.0, 0.025])
        add(f"{side}_Thumb3", f"{side}_Thumb2", [sgn * 0.024, 0.0, 0.0])
        add(f"{side}_IndexF1", f"{side}_Hand", [sgn * 0.072, 0.002, 0.026])
        add(f"{side}_IndexF2", f"{side}_IndexF1", [sgn * 0.036, 0.0, 0.0])
        add(f"{side}_IndexF3", f"{side}_IndexF2", [sgn * 0.018, 0.0, 0.0])
        add(f"{side}_MiddleF1", f"{side}_Hand", [sgn * 0.074, 0.004, 0.005])
        add(f"{side}_MiddleF2", f"{side}_MiddleF1", [sgn * 0.040, 0.0, 0.0])
        add(f"{side}_MiddleF3", f"{side}_MiddleF2", [sgn * 0.022, 0.0, 0.0])
        add(f"{side}_Palm", f"{side}_Hand", [sgn * 0.020, 0.0, -0.008])
        add(f"{side}_RingF1", f"{side}_Palm", [sgn * 0.048, 0.0, 0.0])
        add(f"{side}_RingF2", f"{side}_RingF1", [sgn * 0.036, 0.0, 0.0])
        add(f"{side}_RingF3", f"{side}_RingF2", [sgn * 0.022, 0.0, 0.0])
        add(f"{side}_PinkyF1", f"{side}_Palm", [sgn * 0.042, -0.006, -0.016])
        add(f"{side}_PinkyF2", f"{side}_PinkyF1", [sgn * 0.030, 0.0, 0.0])
        add(f"{side}_PinkyF3", f"{side}_PinkyF2", [sgn * 0.018, 0.0, 0.0])

    guard_bones._recompute_world_and_inverse(bones)
    guard_bones._rebuild_hierarchy_links(bones)
    skel = SimpleNamespace(boneList=bones, weightedBones=[b.boneName for b in bones if b.boneName not in ("Null_Offset", "root")])
    tmpl_list = [
        dict(index=b.boneIndex, name=b.boneName, parent=b.parentIndex,
             p=np.asarray(b.worldMatrix.matrix, dtype=np.float64)[3, 0:3].tolist())
        for b in bones
    ]
    return skel, tmpl_list


class TestGuardBones(unittest.TestCase):
    def test_44_guards_exact_closed_form_and_invariants(self):
        self.assertEqual(len(guard_bones.GUARD_BONE_SPECS), 44)
        skel, tmpl = _build_synthetic_re4r_skeleton()
        orig_world = {
            b.boneName: np.asarray(b.worldMatrix.matrix, dtype=np.float64)[3, 0:3].copy()
            for b in skel.boneList
        }
        plan = guard_bones.plan_guard_bones(tmpl, target_world_positions=None, coincident_neck=False)
        self.assertTrue(plan["enabled"])
        self.assertEqual(plan["planned_count"], 44)
        self.assertEqual(plan["skipped_count"], 0)

        stats = guard_bones.apply_guard_bones(skel, plan)
        self.assertEqual(stats["applied"], 44)
        self.assertEqual(stats["inserted"], 44)
        self.assertEqual(stats["updated"], 0)
        self.assertLess(stats["max_guard_rot_err"], 1e-12)
        self.assertLess(stats["max_child_local_err"], 1e-12)
        self.assertLess(stats["max_child_pos_err"], 1e-10)

        # Single root & 0 duplicates & all original bone world positions preserved
        roots = [b.boneName for b in skel.boneList if b.parentIndex == -1]
        self.assertEqual(roots, ["Null_Offset"])
        names = [b.boneName for b in skel.boneList]
        self.assertEqual(len(names), len(set(names)))
        by_name = {b.boneName: b for b in skel.boneList}
        for nm, pos in orig_world.items():
            got = np.asarray(by_name[nm].worldMatrix.matrix, dtype=np.float64)[3, 0:3]
            self.assertLess(float(np.linalg.norm(got - pos)), 1e-10, nm)

        # Idempotent re-apply (updates existing 44 guards instead of duplicating)
        tmpl2 = [
            dict(index=b.boneIndex, name=b.boneName, parent=b.parentIndex,
                 p=np.asarray(b.worldMatrix.matrix, dtype=np.float64)[3, 0:3].tolist())
            for b in skel.boneList
        ]
        plan2 = guard_bones.plan_guard_bones(tmpl2, coincident_neck=True)
        stats2 = guard_bones.apply_guard_bones(skel, plan2)
        self.assertEqual(stats2["inserted"], 0)
        self.assertEqual(stats2["updated"], 44)
        # With coincident_neck=True, Neck_1 coincides with Neck_0 and Neck_0_end == (0, -0.08377, 0)
        n0_w = np.asarray(by_name["Neck_0"].worldMatrix.matrix, dtype=np.float64)[3, 0:3]
        n1_w = np.asarray(by_name["Neck_1"].worldMatrix.matrix, dtype=np.float64)[3, 0:3]
        self.assertLess(float(np.linalg.norm(n1_w - n0_w)), 1e-10)
        g_neck0 = np.asarray(by_name["Neck_0_end"].localMatrix.matrix, dtype=np.float64)[3, 0:3]
        self.assertAlmostEqual(float(g_neck0[1]), -0.083770, places=6)


class TestCutsceneGuardProbes(unittest.TestCase):
    def test_auto_8_point_sole_probes_and_lua_injection(self):
        # Synthetic high-heel shoe vertices: L/R_Foot at y=0.12, heel down to y=0.00, toe at y=0.04, sole at y=0.00
        tmpl_bones = [
            {"name": "L_Foot", "p": [0.10, 0.12, 0.00]},
            {"name": "L_Toe", "p": [0.10, 0.04, 0.11]},
            {"name": "R_Foot", "p": [-0.10, 0.12, 0.00]},
            {"name": "R_Toe", "p": [-0.10, 0.04, 0.11]},
        ]
        bone_names = ["L_Foot", "L_Toe", "R_Foot", "R_Toe"]
        verts = np.array([
            [0.10, 0.00, -0.05], [0.10, 0.002, 0.02], [0.10, 0.09, 0.00],  # L_Foot
            [0.10, 0.00, 0.12],  [0.10, 0.001, 0.19],                      # L_Toe
            [-0.10, 0.00, -0.05], [-0.10, 0.002, 0.02],                    # R_Foot
            [-0.10, 0.00, 0.12],  [-0.10, 0.001, 0.19],                    # R_Toe
        ], dtype=np.float64)
        W = np.zeros((len(verts), 4), dtype=np.float64)
        W[0:3, 0] = 1.0; W[3:5, 1] = 1.0; W[5:7, 2] = 1.0; W[7:9, 3] = 1.0

        res = cutscene_guard.compute_foot_sole_probes(verts, W, bone_names, tmpl_bones)
        self.assertEqual(res["measured_sides"], 2)
        lf = res["probes"]["L"]["foot"]
        self.assertAlmostEqual(lf[0][1], -0.12, places=4)
        self.assertAlmostEqual(lf[0][2], -0.05, places=4)
        self.assertAlmostEqual(lf[1][2], 0.02, places=4)

        with tempfile.TemporaryDirectory() as td:
            info = cutscene_guard.write_cutscene_guard_addon(
                td, "TestChar", "1.0", "UnitTest", b"PNG",
                height_scale=0.95, sole_probes=res, lock_per_cutscene=True,
            )
            self.assertTrue(info["has_measured_probes"])
            self.assertTrue(info["lock_per_cutscene"])
            feet_lua = (Path(td) / "reframework" / "autorun" / "Cutscene_Feet.lua").read_text("utf-8")
            self.assertIn("lockPerCutscene = true", feet_lua)
            self.assertIn("-0.12000", feet_lua)
            self.assertIn("enableFootLift = true", feet_lua)
            self.assertIn("enableNeck = false", feet_lua)


class TestLiltoonInvariants(unittest.TestCase):
    def test_two_state_rim_and_anti_plastic_locks(self):
        # Test pure logic without needing Blender's RE_Mesh_Editor import by checking helpers via exec/import
        import importlib.util
        import types, sys

        # Provide minimal stub for RE_Mesh_Editor.modules.mdf.file_re_mdf if running outside Blender
        fake_mdf = types.ModuleType("RE_Mesh_Editor.modules.mdf.file_re_mdf")
        class _DummyMDF:
            def recalculateHashesAndOffsets(self, v): pass
        fake_mdf.readMDF = lambda p: None
        fake_mdf.writeMDF = lambda o, p: None
        fake_mdf.MDFFile = _DummyMDF
        saved = {}
        for mod_name in ("RE_Mesh_Editor", "RE_Mesh_Editor.modules", "RE_Mesh_Editor.modules.mdf",
                         "RE_Mesh_Editor.modules.mdf.file_re_mdf"):
            saved[mod_name] = sys.modules.get(mod_name)
            sys.modules[mod_name] = fake_mdf if mod_name.endswith("file_re_mdf") else types.ModuleType(mod_name)
        try:
            spec = importlib.util.spec_from_file_location(
                "bl_build_mdfs_test",
                Path(__file__).resolve().parents[1] / "re4r" / "bl_build_mdfs.py",
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

        def make_props():
            return {
                "LIL_ShadowColor": SimpleNamespace(propValue=[0, 0, 0, 1]),
                "LIL_Shadow2ndColor": SimpleNamespace(propValue=[0, 0, 0, 1]),
                "LIL_ShadowBorderColor": SimpleNamespace(propValue=[0, 0, 0, 1]),
                "LIL_RimColor": SimpleNamespace(propValue=[1, 1, 1, 1]),
                "LIL_MatCapColor": SimpleNamespace(propValue=[1, 1, 1, 1]),
                "LIL_BacklightColor": SimpleNamespace(propValue=[1, 1, 1, 1]),
                "LIL_ApplySpecular": SimpleNamespace(propValue=[1.0]),
            }

        pf = make_props()
        mod.apply_lil_invariants(pf, kind="face", material_name="Face_Main",
                                 shadow_preset=mod.LIL_SHADOW_PRESETS["pink"])
        self.assertEqual(pf["LIL_RimColor"].propValue, [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(pf["LIL_MatCapColor"].propValue, [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(pf["LIL_BacklightColor"].propValue, [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(pf["LIL_ApplySpecular"].propValue, [0.0])

        pb = make_props()
        mod.apply_lil_invariants(pb, kind="body", material_name="Jacket_Cloth",
                                 shadow_preset=mod.LIL_SHADOW_PRESETS["pink"])
        self.assertEqual(pb["LIL_RimColor"].propValue, [0.5849, 0.5849, 0.5849, 0.6])
        self.assertEqual(pb["LIL_ShadowColor"].propValue, [1.0, 0.9104, 0.9189, 1.0])


class TestChainUpgrades(unittest.TestCase):
    def test_tiered_colliders_new_presets_and_open_cape_links(self):
        c_layered = chain_gen.build_body_colliders(1.1254, tier="layered")
        c_minimal = chain_gen.build_body_colliders(1.1254, tier="minimal")
        self.assertEqual(len(c_layered), 18)
        self.assertEqual(len(c_minimal), 6)
        self.assertTrue(all(c["collisionFilterFlags"] == -1 for c in c_minimal))

        # Check all new Ryouka presets serialize & roundtrip cleanly
        for pname in ("default_lean", "default_calm", "wing", "chest", "drape"):
            self.assertIn(pname, chain_gen.PRESETS)
            doc = chain_gen.build_chain_document(
                [dict(end_name=f"PH_{pname}_End", preset=pname,
                      bones=[[0.0, 1.0 - 0.05 * i, 0.0] for i in range(4)],
                      end_pos=[0.0, 0.78, 0.0])],
                c_minimal,
            )
            blob = chain_gen.write_chain_bytes(doc)
            parsed = chain_gen.parse_chain_bytes(blob)
            self.assertEqual(len(parsed["groups"]), 1)
            if pname == "drape":
                gcoefs = [n["gravityCoef"] for n in parsed["groups"][0]["nodes"]]
                self.assertLess(gcoefs[0], 0.35)
                self.assertGreater(gcoefs[-1], 0.95)
            if pname == "default_calm":
                self.assertEqual(parsed["settings"][0]["envWindEffectCoef"], 0.0)
                self.assertEqual(parsed["groups"][0]["nodes"][0]["windCoef"], 0.0)

        # Front-open cape/coat (even with 8 panels around circle) defaults to open row (7 links, NOT 8 closed ring)
        ring_chains = [
            dict(end_name=f"PH_coat_{i}_End", nodes=[0, 1, 2],
                 root_pos=[0.2 * math.sin(2 * math.pi * i / 8), 0.9, 0.2 * math.cos(2 * math.pi * i / 8)])
            for i in range(8)
        ]
        cape_links = chain_gen.plan_links(ring_chains, kind="cape")
        skirt_links = chain_gen.plan_links(ring_chains, kind="skirt")
        self.assertEqual(len(cape_links), 7)
        self.assertEqual(len(skirt_links), 8)

    def test_long_skirt_export_uses_leg_colliders_without_tethering_panels(self):
        def panel(name, x, drop, preset):
            return dict(end_name=name, preset=preset, node_count=5,
                        bones=[[x, 1 - drop * i / 4, 0.15] for i in range(4)],
                        root_pos=[x, 1, 0.15], end_pos=[x, 1 - drop, 0.15])

        self.assertEqual(chain_gen.preset_for_skirt_drop(0.20), "skirt")
        self.assertEqual(chain_gen.preset_for_skirt_drop(0.45), "skirt_long")
        panels = [panel("SkirtL_End", -0.12, 0.8, "skirt_long"),
                  panel("SkirtR_End", 0.12, 0.8, "skirt_long")]
        cape = [panel("CapeL_End", -0.12, 0.32, "cape"),
                panel("CapeR_End", 0.12, 0.32, "cape")]
        links = chain_gen.plan_links(panels, kind="skirt") + chain_gen.plan_links(cape, kind="cape")
        self.assertEqual(len(links), 2)
        colliders = chain_gen.build_body_colliders(1.0, tier="long_skirt")
        doc = chain_gen.build_chain_document(panels + cape, colliders, links=links)
        parsed = chain_gen.parse_chain_bytes(chain_gen.write_chain_bytes(doc))

        expected = [("L_Thigh", "L_Shin"), ("R_Thigh", "R_Shin"),
                    ("L_Shin", "L_Foot"), ("R_Shin", "R_Foot"),
                    ("L_Foot", "L_Toe"), ("R_Foot", "R_Toe"),
                    ("L_Thigh", "R_Thigh")]
        pairs = {(c["jointNameHash"], c["pairJointNameHash"]) for c in parsed["collisions"]}
        for a, b in expected:
            self.assertIn((chain_gen.hash_wide(a), chain_gen.hash_wide(b)), pairs)

        self.assertEqual(len(parsed["groups"]), 4)
        for group in parsed["groups"][:2]:
            self.assertTrue(group["attrFlags"] & 0x20)
            for node in group["nodes"]:
                self.assertEqual(node["collisionShape"], chain_gen.SHAPE_SPHERE)
                self.assertLessEqual(math.degrees(node["angleLimitRad"]), 30.001)
                mask = group["collisionFilterFlags"] & node["collisionFilterFlags"]
                self.assertTrue(all(mask & c["collisionFilterFlags"] for c in parsed["collisions"]))
        self.assertEqual(len(parsed["links"]), 1)
        self.assertEqual(parsed["links"][0]["hashA"], links[1]["hashA"])
        self.assertEqual(parsed["links"][0]["hashB"], links[1]["hashB"])


class TestUniversalHardening(unittest.TestCase):
    def test_split_triangles_over_65535_verts(self):
        from toolkit.re4r.prepare import _split_triangles_by_vertex_limit
        # Build 70,000 unique vertices across 35,000 disjoint/strip triangles
        n_verts = 70000
        rng = np.random.default_rng(7)
        pos = np.column_stack([rng.uniform(-0.3, 0.3, n_verts),
                               np.linspace(0.0, 1.7, n_verts),
                               rng.uniform(-0.2, 0.2, n_verts)])
        # Triangles covering all 70,000 unique vertices
        tris = np.arange(n_verts - (n_verts % 3), dtype=np.int64).reshape(-1, 3)
        chunks = _split_triangles_by_vertex_limit(tris, pos, max_verts=30000)
        self.assertGreaterEqual(len(chunks), 3)
        total_tris = sum(len(c) for c in chunks)
        self.assertEqual(total_tris, len(tris))
        for c in chunks:
            self.assertLessEqual(len(np.unique(c)), 30000)

    def test_auto_skip_coincident_swap_and_decal_overlay(self):
        from toolkit.common.adaptive_rig import _detect_auto_skip_materials
        # 2 coincident face meshes: mat 0 = 'face+' (Head_BQ.png), mat 1 = 'face' (Head.png),
        # plus mat 2 = '表情' (BQ.png, 85% transparent)
        pts = np.array([[0.0, 1.5, 0.1], [0.1, 1.5, 0.1], [0.0, 1.6, 0.1], [0.1, 1.6, 0.1]], dtype=np.float64)
        v = np.vstack([pts, pts, pts + [0.0, 0.0, 0.01]])
        faces = np.array([[0, 1, 2], [1, 3, 2],
                          [4, 5, 6], [5, 7, 6],
                          [8, 9, 10]], dtype=np.int64)
        mats = [
            {"name": "face+", "tex": "Head_BQ.png", "alpha": 1.0, "start": 0, "end": 2},
            {"name": "face", "tex": "Head.png", "alpha": 1.0, "start": 2, "end": 4},
            {"name": "表情", "tex": "BQ.png", "alpha": 1.0, "start": 4, "end": 5},
        ]
        tex = [
            {"alpha_transparent_fraction": 0.0},
            {"alpha_transparent_fraction": 0.0},
            {"alpha_transparent_fraction": 0.85},
        ]
        src = SimpleNamespace(
            v=v, faces=faces, materials=mats,
            material_vertices=lambda mi: np.unique(faces[mats[mi]["start"]:mats[mi]["end"]]),
        )
        skipped = _detect_auto_skip_materials(src, [0, 1, 2], tex)
        self.assertIn(0, skipped)      # face+ skipped in favor of face
        self.assertNotIn(1, skipped)   # base face kept
        self.assertIn(2, skipped)      # transparent 表情 decal skipped

    def test_foot_sole_probes_rejects_high_stray_cloth_outliers(self):
        tmpl_bones = [
            {"name": "L_Foot", "p": [0.10, 0.12, 0.00]},
            {"name": "L_Toe", "p": [0.10, 0.04, 0.11]},
            {"name": "R_Foot", "p": [-0.10, 0.12, 0.00]},
            {"name": "R_Toe", "p": [-0.10, 0.04, 0.11]},
        ]
        bone_names = ["L_Foot", "L_Toe", "R_Foot", "R_Toe"]
        # L_Toe only has a stray ribbon vertex at hip height (y=0.72 -> +0.68m above L_Toe!)
        verts = np.array([
            [0.10, 0.00, -0.05], [0.10, 0.002, 0.02],  # L_Foot valid
            [0.05, 0.72, 0.22],                         # L_Toe stray ribbon outlier!
            [-0.10, 0.00, -0.05], [-0.10, 0.002, 0.02], # R_Foot valid
            [-0.10, 0.00, 0.12], [-0.10, 0.001, 0.19],  # R_Toe valid
        ], dtype=np.float64)
        W = np.zeros((len(verts), 4), dtype=np.float64)
        W[0:2, 0] = 1.0; W[2:3, 1] = 1.0; W[3:5, 2] = 1.0; W[5:7, 3] = 1.0
        res = cutscene_guard.compute_foot_sole_probes(verts, W, bone_names, tmpl_bones)
        # L_Toe must fall back to safe default (negative Y below toe bone, NOT +0.68!)
        self.assertLess(res["probes"]["L"]["toe"][0][1], 0.0)
        self.assertEqual(res["measured_sides"], 1)  # R measured cleanly, L toe fell back safely

    def test_auto_skip_zero_alpha_hidden_and_small_emo_decals(self):
        from toolkit.common.adaptive_rig import _detect_auto_skip_materials
        pts = np.array([[0.0, 1.5, 0.1], [0.1, 1.5, 0.1], [0.0, 1.6, 0.1]], dtype=np.float64)
        v = np.vstack([pts, pts, pts])
        faces = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]], dtype=np.int64)
        mats = [
            {"name": "hairF+", "tex": "hairF.png", "alpha": 0.0, "start": 0, "end": 1},
            {"name": "Emo mark-blush", "tex": "Ex_facenew.png", "alpha": 1.0, "start": 1, "end": 2},
            {"name": "faceA", "tex": "Ex_facenew.png", "alpha": 1.0, "start": 2, "end": 3},
        ]
        tex = [
            {"alpha_transparent_fraction": 0.0, "has_alpha": False},
            {"alpha_transparent_fraction": 0.19, "has_alpha": True},
            {"alpha_transparent_fraction": 0.19, "has_alpha": True},
        ]
        src = SimpleNamespace(
            v=v, faces=faces, materials=mats, uv=np.zeros((len(v), 2)),
            material_vertices=lambda mi: np.unique(faces[mats[mi]["start"]:mats[mi]["end"]]),
        )
        skipped = _detect_auto_skip_materials(src, [1, 2], tex)
        self.assertIn(0, skipped)      # alpha=0 hidden variant skipped
        self.assertIn(1, skipped)      # tiny Emo mark decal skipped
        self.assertNotIn(2, skipped)   # base faceA kept

    def test_direct_head_landmark_beats_heavier_folded_hair_root(self):
        from toolkit.common.adaptive_rig import AdaptiveRig
        # Minimal stub calling _candidates directly on synthetic bones where folded hair_root has higher mass than direct 頭
        stub = SimpleNamespace(
            source=SimpleNamespace(
                bones=[
                    {"index": 0, "name": "頭", "mass": 4300.0},
                    {"index": 1, "name": "hair_root", "mass": 5800.0},
                    {"index": 2, "name": "左目", "mass": 200.0},
                ],
                role_method=["direct", "fold", "direct"],
            ),
            raw_roles=["head", "head", "head"],
        )
        cands = AdaptiveRig._candidates(stub, "head")
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0][0], 0)  # Must pick real direct '頭', never hair_root or eye!


if __name__ == "__main__":
    unittest.main()
