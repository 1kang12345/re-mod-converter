"""Automated tests for the target-character-agnostic RE6 / RE4R upgrades.

Run from the repository root:
    python -m unittest discover -s toolkit/tests -t . -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from toolkit.common.adaptive_rig import AdaptiveRig, classify_parts
from toolkit.common.source import SourceData
from toolkit.re4r import slots as RS
from toolkit.re6 import bind as B
from toolkit.re6 import master as M
from toolkit.re6.atlas import build_atlas
from toolkit.re6.package import MasterPackage
from toolkit.re6.pipeline import target_from_master_body
from toolkit.re6.re6core import load_core

LEON_BASE = Path(os.environ.get("RE6_LEON_BASE", str(ROOT.parent / "projects/Warfarin_RE6_Leon/backup_before_RC1/nativePC/arc/DX9")))
SHERRY_MASTER = Path(os.environ.get("RE6_SHERRY_MASTER", str(Path.home() / "RE6ModAssistant/examples/新收集/希丽雅替换雪莉 (1).zip")))
STOCK = Path(os.environ.get("RE6_STOCK_DX9", r"D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9"))
WAR_EXPORT = ROOT / "work/warfarin_export"
WAR_PRESET = ROOT / "cases/warfarin_re6/reports/preset.json"


class TestRe4rSlotGeneralization(unittest.TestCase):
    def test_slot_path_functions_all_roles(self):
        expected = {"leon": "cha0", "ashley": "cha1", "luis": "cha2", "ada": "cha3",
                    "krauser": "cha4", "hunk": "cha5", "wesker": "cha6"}
        for target, slot in expected.items():
            self.assertEqual(RS.resolve_slot(target), slot)
            sb = f"{slot}00"
            self.assertEqual(RS.mesh_rel(slot, "body"),
                             f"natives/STM/_Chainsaw/Character/ch/{slot}/{sb}/00/{sb}_00.mesh.221108797")
            self.assertEqual(RS.mdf_rel(slot, "face"),
                             f"natives/STM/_Chainsaw/Character/ch/{slot}/{sb}/10/{sb}_10.mdf2.32")
            self.assertEqual(RS.chain_rel(slot, "hair"),
                             f"natives/STM/_Chainsaw/Character/ch/{slot}/{sb}_20.chain.53")
        self.assertEqual(RS.normalize_slot("cha3"), "cha3")
        self.assertEqual(RS.normalize_slot("cha300"), "cha3")
        self.assertEqual(RS.normalize_slot("阿什莉"), "cha1")
        self.assertEqual(RS.chain_canonical("cha3", "body"), "cha300_00")
        self.assertEqual(RS.chain_canonical("cha1", "hair"), "cha100_20")

    def test_classify_slot_per_character(self):
        self.assertEqual(RS.classify_slot("cha300", "00", "cha3"), "body")
        self.assertEqual(RS.classify_slot("cha300", "10", "cha3"), "face")
        self.assertEqual(RS.classify_slot("cha300", "20", "cha3"), "hair")
        self.assertEqual(RS.classify_slot("cha305", "10", "cha3"), "face")
        self.assertEqual(RS.classify_slot("cha100", "00", "cha1"), "body")
        self.assertIsNone(RS.classify_slot("cha000", "20", "cha3"))

    def test_resolve_slot_from_master_tree_and_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = root / "natives/STM/_Chainsaw/Character/ch/cha3/cha300/00"
            d.mkdir(parents=True)
            (d / "cha300_00.mesh.221108797").write_bytes(b"mesh")
            self.assertEqual(RS.resolve_slot("ada", root), "cha3")
            self.assertEqual(RS.resolve_slot("cha3", root), "cha3")
            self.assertEqual(RS.resolve_slot(None, root), "cha3")
            with self.assertRaises(RuntimeError):
                RS.resolve_slot("leon", root)
            self.assertEqual(RS.resolve_slot(None, None, default="cha0"), "cha0")


class TestRe6RoutingHelpers(unittest.TestCase):
    def test_three_tier_finger_routing_decision(self):
        # body skeleton with finger fn ids wins even when separate hand templates exist
        body_finger_fns = list(range(24)) + list(range(24, 32))
        self.assertEqual(M.choose_finger_routing(body_finger_fns, True), "body_fingers")
        # classic 51-bone body has no finger fn ids -> independent 17-bone hands
        ada51 = list(range(24)) + [58, 59, 60, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73,
                                   74, 75, 76, 120, 121, 122, 123, 130, 131, 132, 133, 134]
        self.assertEqual(M.choose_finger_routing(ada51, True), "separate_17bone_hands")
        # no finger fns in body and no hand template -> wrist fold
        self.assertEqual(M.choose_finger_routing(ada51, False), "wrist_fold")
        # body fingers tier ignores hand availability
        self.assertEqual(M.choose_finger_routing(body_finger_fns, False), "body_fingers")

    def test_auxiliary_transfer_present_absent_fold_safe(self):
        W = np.zeros((3, 4), dtype=np.float64)
        W[:, 0] = 1.0
        live = np.ones(3, dtype=bool)
        byfn = {10: 1}  # only 'mid' exists; shoulder(11)/elbow(12) absent
        frac = np.array([0.4, 0.3, 0.2])
        log = B._route_transfer(W, live, 0,
                                [(11, frac * 0.2), (10, frac * 0.5), (12, frac * 0.3)],
                                byfn, cap=1.0)
        self.assertEqual(log["used_fns"], [10])
        self.assertTrue(np.allclose(W.sum(1), 1.0))
        self.assertGreater(W[0, 1], 0)
        self.assertAlmostEqual(float(W[0, 1]), 0.5 * frac[0], places=9)  # missing fractions stay on source
        self.assertAlmostEqual(float(W[0, 0]), 1.0 - 0.5 * frac[0], places=9)
        # no matching bone at all: weights unchanged and still normalized
        W2 = W.copy()
        log2 = B._route_transfer(W2, live, 0, [(50, frac), (51, frac)], byfn, cap=1.0)
        self.assertEqual(log2["moved_mass"], 0.0)
        np.testing.assert_allclose(W2, W)


@unittest.skipUnless(LEON_BASE.is_dir(), "Leon retail backup baseline missing")
class TestRe6LeonRetailDiscoveryAndPackaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls.td.name)
        cls.arcs = M.extract_master_arcs(LEON_BASE, cls.tmp / "master_arcs", target="leon")
        cls.disc = M.discover_target_package(cls.arcs, "leon")

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_leon_retail_extract_18_arcs_and_multi_skeleton_grouping(self):
        self.assertEqual(len(self.arcs), 18)
        self.assertIn("MenuLeon.arc", self.arcs)
        self.assertIn("uPl00LeonUsa.arc", self.arcs)
        self.assertIn("uPl00LeonAsia.arc", self.arcs)
        groups = self.disc["groups"]
        self.assertEqual(sorted(g["bone_count"] for g in groups), [45, 54])
        by_bones = {g["bone_count"]: g for g in groups}
        # distinct signatures, each with its own fn set and active material discovered from MRLs
        self.assertNotEqual(by_bones[54]["signature"], by_bones[45]["signature"])
        for g in groups:
            self.assertEqual(g["hand_mode"], "separate_17bone_hands")
            mod = load_core()["mod211"].Mod211.parse(g["representative"]["blob"])
            self.assertIn(g["active_mat_hash"], mod.materials)
            self.assertTrue(g["body_albedo_names"] and g["body_normal_names"])
        usa = by_bones[54]
        asia = by_bones[45]
        self.assertEqual({m["arc"] for m in usa["members"]}, {"MenuLeon.arc", "uPl00LeonUsa.arc"})
        self.assertEqual({m["arc"] for m in asia["members"]}, {"uPl00LeonAsia.arc"})
        self.assertIn("pl0000_10hand_bm.tex", usa["body_albedo_names"])
        self.assertIn("pl0010_24_hand_bm.tex", asia["body_albedo_names"])
        # independent hand ARCs are correctly mapped to their own skeleton group
        self.assertEqual(usa["hand_arcs"]["L"], ["uPl00HandLeftLeonUsa.arc"])
        self.assertEqual(asia["hand_arcs"]["L"], ["uPl00HandLeftLeonAsia.arc"])
        # h5-retail Note: fn id 24..55 (fingers) are absent from both body skeletons
        finger_ids = {fn for spec in B.HAND_FN_CHAINS.values() for k, fns in spec.items()
                      if k != "root" for fn in fns}
        for bn in (54, 45):
            self.assertFalse(set(by_bones[bn]["fn_ids"]) & finger_ids)

    def test_retail_baseline_plan_hides_supports_adds_missing_hand_textures(self):
        pkg = MasterPackage(self.arcs, self.tmp / "arcwork", stock_arc_dir=str(LEON_BASE),
                            discovery=self.disc, target="leon", stock_hide=True)
        groups_out = []
        for i, g in enumerate(self.disc["groups"]):
            hands = None
            if g["hand_mode"] == "separate_17bone_hands":
                hands = {s: dict(mod_blob=f"HAND-{i}-{s}".encode(), material_hash=g["active_mat_hash"],
                                 bm_name=g["hand_templates"][s]["bm_name"],
                                 nm_name=g["hand_templates"][s]["nm_name"]) for s in ("L", "R")}
            groups_out.append(dict(signature=g["signature"], body_mod=f"BODY-{i}".encode(),
                                   body_tex=f"BTEX-{i}".encode(), hands=hands))
        outputs = dict(groups=groups_out, body_tex=b"BTEX", neutral_nm=b"NTEX",
                       hand_tex_bm=b"HBMTEX", hand_tex_nm=b"HNMTEX")
        plans = pkg.plan_changes(outputs)
        by_bones = {g["bone_count"]: g for g in self.disc["groups"]}
        # each body arc gets its own skeleton-group mod; menu also gets its target body
        def planned(arc, rel):
            target = rel.lower()
            for p, data in plans[arc].items():
                if pkg._rel_key(p) == target:
                    return data
            return None
        self.assertEqual(planned("uPl00LeonUsa.arc", "data/chara/pl/pl0000/model/pl0000.mod"),
                         f"BODY-{self.disc['groups'].index(by_bones[54])}".encode())
        self.assertEqual(planned("uPl00LeonAsia.arc", "data/chara/pl/pl0000/model/pl0010.mod"),
                         f"BODY-{self.disc['groups'].index(by_bones[45])}".encode())
        self.assertEqual(planned("MenuLeon.arc", "data/chara/pl/pl0000/model/pl0000.mod"),
                         f"BODY-{self.disc['groups'].index(by_bones[54])}".encode())
        # retail head/cutscene support is hidden (all draw passes 0, degenerate triangles)
        head_hidden = planned("uPl00HeadLeonUsa.arc", "data/chara/pl/pl0000/model/pl0003.mod")
        self.assertIsNotNone(head_hidden)
        hm = load_core()["mod211"].Mod211.parse(head_hidden)
        self.assertTrue(hm.meshes and all(m.lod == 0 and m.lodMask == 0 for m in hm.meshes))
        tri = hm.faces.reshape(-1, 3)
        self.assertTrue(np.all(tri[:, 1:] == tri[:, 0:1]))
        # menu face/hand supports are hidden too, but the menu body stays generated
        menu_face = planned("MenuLeon.arc", "data/event/face/pl0000/cs_pl0000.mod")
        self.assertIsNotNone(menu_face)
        self.assertTrue(all(m.lodMask == 0 for m in load_core()["mod211"].Mod211.parse(menu_face).meshes))
        # every non-hand support mod is hidden
        hand_arcs = set(self.disc["hand_arcs"]["L"]) | set(self.disc["hand_arcs"]["R"])
        support_mods = self.disc["support_mods"]
        # support_mods includes hand arcs after the generalization
        hidden_count = 0
        for rec in support_mods:
            if rec["arc"] in hand_arcs:
                continue
            data = planned(rec["arc"], rec["mod_name"])
            self.assertIsNotNone(data, rec)
            m = load_core()["mod211"].Mod211.parse(data)
            self.assertTrue(all(x.lod == 0 and x.lodMask == 0 for x in m.meshes), rec)
            hidden_count += 1
        self.assertGreater(hidden_count, 0)
        # stock Usa hand ARCs lack loose BM/NM -> added automatically; Asia hand ARC textures replaced
        adds_l = pkg.pending_additions.get("uPl00HandLeftLeonUsa.arc", {})
        self.assertIn("data/chara/pl/pl0000/model/pl0000_10hand_bm.tex", adds_l)
        self.assertIn("data/chara/pl/pl0000/model/pl0000_10hand_nm.tex", adds_l)
        self.assertEqual(planned("uPl00HandLeftLeonAsia.arc", "data/chara/pl/pl0000/model/pl0012.mod"),
                         b"HAND-1-L" if by_bones[45] is self.disc["groups"][1] else b"HAND-0-L")
        self.assertEqual(planned("uPl00HandLeftLeonAsia.arc", "data/chara/pl/pl0000/model/pl0010_24_hand_bm.tex"),
                         b"HBMTEX")
        # body atlas / neutral normal textures are written across the texture arcs
        for arc, bm, nm in (("uPlTex0000_0.arc", "pl0000_10hand_bm.tex", "pl0000_10hand_nm.tex"),
                            ("uPlTex0010_0.arc", "pl0010_24_hand_bm.tex", "pl0010_24_hand_nm.tex")):
            vals = {p.name.lower(): d for p, d in plans[arc].items()}
            self.assertIn(bm, vals)
            self.assertIn(nm, vals)
            self.assertEqual(vals[nm], b"NTEX")


@unittest.skipUnless(SHERRY_MASTER.is_file(), "Sherry master zip missing")
class TestRe6SherryZipRegressionDiscovery(unittest.TestCase):
    def test_single_51_bone_group_and_local_hand_templates(self):
        with tempfile.TemporaryDirectory() as td:
            arcs = M.extract_master_arcs(SHERRY_MASTER, Path(td) / "arcs", target="sherry")
            self.assertEqual(len(arcs), 29)
            disc = M.discover_target_package(arcs, "sherry")
            self.assertEqual(len(disc["groups"]), 1)
            g = disc["groups"][0]
            self.assertEqual(g["bone_count"], 51)
            self.assertEqual(len(g["fn_ids"]), 51)
            self.assertEqual(g["hand_mode"], "separate_17bone_hands")
            self.assertEqual(set(g["variants"]), {"asia", "europe", "monitor", "snow"})
            self.assertTrue(g["hand_templates"]["L"]["has_local_bm"])
            self.assertTrue(g["hand_templates"]["R"]["has_local_bm"])
            self.assertEqual(g["hand_mode"], M.choose_finger_routing(g["fn_ids"], True))


@unittest.skipUnless(STOCK.is_dir(), "RE6 retail DX9 directory missing")
class TestRe6DynamicMaterialStockAda(unittest.TestCase):
    def test_ada_active_material_and_hand_textures_discovered_from_mrl(self):
        with tempfile.TemporaryDirectory() as td:
            arcs = M.extract_master_arcs(STOCK, Path(td) / "arcs", target="ada")
            self.assertEqual(len(arcs), 9)
            self.assertIn("uPl06AdaA.arc", arcs)
            self.assertNotIn("uPl06AdaB.arc", arcs)
            disc = M.discover_target_package(arcs, "ada")
            self.assertEqual(len(disc["groups"]), 1)
            g = disc["groups"][0]
            self.assertEqual(g["bone_count"], 51)
            self.assertEqual(g["hand_mode"], "separate_17bone_hands")
            self.assertNotEqual(g["active_mat_hash"], 0x68B3D093)
            mod = load_core()["mod211"].Mod211.parse(g["representative"]["blob"])
            self.assertIn(g["active_mat_hash"], mod.materials)
            self.assertTrue(g["body_albedo_names"])
            self.assertTrue(g["body_normal_names"])
            self.assertTrue(g["hand_templates"]["L"]["bm_name"].endswith(".tex"))
            self.assertFalse(g["hand_templates"]["L"]["has_local_bm"])


@unittest.skipUnless(WAR_EXPORT.is_dir() and WAR_PRESET.is_file() and LEON_BASE.is_dir(),
                     "Warfarin export / preset / Leon baseline fixtures missing")
class TestRe6BodyBindingModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = load_core()
        preset = json.loads(WAR_PRESET.read_text("utf-8"))
        cls.src = SourceData(WAR_EXPORT, preset)
        cls.parts = classify_parts(cls.src)
        # Use the retail Usa 54-bone body as a skeleton donor; build a body_fingers variant
        # by renaming 8 non-core accessory fn ids to finger fn ids 24..31.
        import shutil
        cls.tmp_root = Path(tempfile.mkdtemp(prefix="re6bind_"))
        arcs = M.extract_master_arcs(LEON_BASE, cls.tmp_root / "arcs", target="leon")
        disc = M.discover_target_package(arcs, "leon")
        g54 = next(g for g in disc["groups"] if g["bone_count"] == 54)
        blob = g54["representative"]["blob"]
        m = cls.core["mod211"].Mod211.parse(blob)
        table = m.bone_table()
        byfn = {row[0]: i for i, row in enumerate(table)}
        src_fns = [76, 77, 78, 79, 80, 81, 82, 83]
        new_fns = list(range(24, 32))
        bones = bytearray(m.bones)
        remap = bytearray(m.remap)
        for old, new in zip(src_fns, new_fns):
            idx = byfn[old]
            remap[old] = 0xFF
            remap[new] = idx
            bones[idx * 24] = new
        m.bones = bytes(bones); m.remap = bytes(remap)
        cls.finger_blob = m.serialize()
        cls.plain_blob = g54["representative"]["blob"]
        cls.target = target_from_master_body(cls.finger_blob, name="test:finger-target")
        cls.rig = AdaptiveRig(cls.src, cls.target, strategy="fit_target",
                              face_materials=cls.parts["groups"]["face"])
        cls.res = cls.rig.transform()
        # body atlas including hand materials (required for body_fingers / wrist_fold)
        strategies = {i: "opaque" for i in range(len(cls.src.materials))}
        cls.atlas = build_atlas(cls.src, cls.parts, strategies, atlas_size=1024, gutter=8,
                                highlight_cap=232)
        doc = cls.core["model"].from_mod(m)
        cls.active_hash = B._detect_active_material(doc, cls.core["model"])

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    def test_body_fingers_binds_finger_chains_and_folds_missing_aux(self):
        blob, rep = B.build_body(self.src, self.res, self.target, self.finger_blob, self.atlas,
                                 self.parts, aux=True, active_mat_hash=self.active_hash,
                                 hand_mode="body_fingers")
        self.assertEqual(rep["bones"], 54)
        self.assertEqual(rep["hand_mode"], "body_fingers")
        self.assertGreater(len(rep["finger_route_bones"]), 0)
        used_fn = {r["fn_id"]: r["vertices"] for r in rep["used_bones"]}
        for route in rep["finger_route_bones"]:
            self.assertGreater(used_fn.get(route["fn_id"], 0), 0, route)
        # Usa 54 has no hair fn 58/59/60/130..134 and no chest 120..123 -> folded safely
        self.assertIn(58, rep["aux_folded"])
        self.assertIn(120, rep["aux_folded"])
        self.assertGreater(len(rep["aux_folded"]), 0)
        self.assertEqual((rep["unweighted_vertices"], rep["negative_weights"]), (0, 0))
        self.assertLessEqual(rep["max_influences"], 4)
        self.assertEqual(rep["live_vertices"], len(self.src.v))

    def test_wrist_fold_mode_folds_all_fingers_and_keeps_weights_valid(self):
        blob, rep = B.build_body(self.src, self.res, self.target, self.plain_blob, self.atlas,
                                 self.parts, aux=True, active_mat_hash=self.active_hash,
                                 hand_mode="wrist_fold")
        self.assertEqual(rep["hand_mode"], "wrist_fold")
        self.assertEqual(rep["finger_route_bones"], [])
        used_fn = {r["fn_id"]: r["vertices"] for r in rep["used_bones"]}
        self.assertGreater(used_fn.get(8, 0) + used_fn.get(13, 0), 0)
        self.assertEqual((rep["unweighted_vertices"], rep["negative_weights"]), (0, 0))
        self.assertLessEqual(rep["max_influences"], 4)
        self.assertLess(abs(rep["weight_sum_min"] - 1.0), 2e-4)
        self.assertLess(abs(rep["weight_sum_max"] - 1.0), 2e-4)


class TestNoLegacyHardcodes(unittest.TestCase):
    def test_re6_code_has_no_51_bone_or_material_hardcode(self):
        files = [ROOT / "toolkit/re6" / f for f in
                 ("master.py", "bind.py", "package.py", "pipeline.py", "readback.py")]
        for p in files:
            txt = p.read_text("utf-8")
            self.assertNotIn("68B3D093", txt.upper(), str(p))
            self.assertNotIn("== 51", txt, str(p))
            self.assertNotIn("ada51", txt, str(p))


if __name__ == "__main__":
    unittest.main()
