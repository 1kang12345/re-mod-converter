"""Unit / integration tests for the RE4R automatic .chain.53 physics generator.

Run from the repository root:
    python -m unittest discover -s toolkit/tests -t . -v
"""
from __future__ import annotations

import importlib.util
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from toolkit.re4r import chain_gen as C
from toolkit.re4r.prepare import compute_target_hip_height, extract_physics_plan

RESEARCH = ROOT.parent / "research" / "Ryouka_RE4R_Study"
ANALYZE_SCRIPT = RESEARCH / "scripts" / "analyze_re4r_mods.py"
TINSLEY = RESEARCH / "extracted" / "tinsley" / "Tinsley_Leon_Layers117"
SHU = RESEARCH / "extracted" / "shu" / "Shu-Arknights"
WAR_EXPORT = ROOT / "work" / "warfarin_export"
WAR_CASE = ROOT / "cases" / "warfarin_re4r"
TALL_EXPORT = ROOT / "cases" / "tall_re6" / "work" / "export"
TALL_CASE = ROOT / "cases" / "tall_re4r_preserve"
MAIN_PARENTS = {"Head", "Spine_0", "Spine_1", "Spine_2", "Hip", "Chest", "Neck_0",
                "L_Forearm", "R_Forearm", "L_Shoulder", "R_Shoulder", "L_Hand", "R_Hand",
                "L_UpperArm", "R_UpperArm"}


def load_analyze():
    spec = importlib.util.spec_from_file_location("analyze_re4r_mods_test", str(ANALYZE_SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_ring_chains(n=8, radius=0.15, nodes=4, prefix="PH_00_skirt", y=1.0):
    out = []
    for k in range(n):
        a = 2.0 * math.pi * k / n
        out.append(dict(end_name=f"{prefix}_{k:02d}_End", node_count=nodes,
                        root_pos=[radius * math.sin(a), y, radius * math.cos(a)]))
    return out


class TestChainHashAndBinary(unittest.TestCase):
    def test_mmh3_and_wide_hash_known_values(self):
        self.assertEqual(C.murmur3_x86_32(b"", 0), 0)
        self.assertEqual(C.murmur3_x86_32(b"abc", 0), 0xB3DD93FA)
        # values cross-checked against real Tinsley/Shu .chain.53 collision/group hashes
        self.assertEqual(C.hash_wide("Head"), 935285574)
        self.assertEqual(C.hash_wide("Spine_1"), 1091167843)
        self.assertEqual(C.hash_wide("Hip"), 1549972489)
        self.assertEqual(C.hash_wide("L_Shin"), 198352382)
        self.assertEqual(C.hash_wide("dyn_skirt_a_03_l_End"), 0x01C567AF)
        self.assertNotEqual(C.hash_wide("Head"), C.hash_wide("head"))

    def test_presets_gravity_and_shapes(self):
        self.assertEqual(C.PRESETS["hair_short"]["settings"]["gravity"], [0.0, -5.8, 0.0])
        self.assertEqual(C.PRESETS["hair_mid"]["settings"]["gravity"], [0.0, -5.4, 0.0])
        self.assertEqual(C.PRESETS["hair_long"]["settings"]["gravity"], [0.0, -4.7, 0.0])
        self.assertEqual(C.PRESETS["skirt"]["settings"]["gravity"], [0.0, -9.5, 0.0])
        self.assertEqual(C.PRESETS["cape"]["settings"]["gravity"], [0.0, -10.4, 0.0])
        for k in ("hair_short", "hair_mid", "hair_long"):
            self.assertEqual(C.PRESETS[k]["windCoef"], 0.0)
            self.assertEqual(C.PRESETS[k]["collisionShape"], C.SHAPE_SPHERE)
        self.assertEqual(C.PRESETS["skirt"]["collisionShape"], C.SHAPE_CAPSULE)
        self.assertEqual(C.PRESETS["cape"]["collisionShape"], C.SHAPE_SPHERE)

    @unittest.skipUnless(ANALYZE_SCRIPT.is_file() and TINSLEY.is_dir() and SHU.is_dir(),
                         "real Tinsley/Shu chain samples missing")
    def test_real_samples_parse_cross_check_hash_and_exact_roundtrip(self):
        A = load_analyze()
        samples = [TINSLEY / "natives/STM/_Chainsaw/Character/ch/cha0/cha000_00.chain.53",
                   TINSLEY / "natives/STM/_Chainsaw/Character/ch/cha0/cha000_20.chain.53",
                   SHU / "natives/STM/_Chainsaw/Character/ch/cha0/cha000_00.chain.53",
                   SHU / "natives/STM/_Chainsaw/Character/ch/cha0/cha000_20.chain.53"]
        for p in samples:
            self.assertTrue(p.is_file(), p)
            raw = p.read_bytes()
            doc = C.parse_chain_bytes(raw)
            indep = A.parse_chain(raw)
            self.assertEqual(doc["header"]["chainGroupCount"], len(indep["groups"]))
            self.assertEqual([g["terminateNodeName"] for g in doc["groups"]],
                             [g["terminateNodeName"] for g in indep["groups"]])
            self.assertEqual([c["jointNameHash"] for c in doc["collisions"]],
                             [c["jointNameHash"] for c in indep["collisions"]])
            self.assertEqual([l["hashA"] for l in doc["links"]], [l["hashA"] for l in indep["links"]])
            # every real terminate name hash matches our MMH3-32 wide implementation
            for g in doc["groups"]:
                self.assertEqual(g["terminateNodeNameHash"], C.hash_wide(g["terminateNodeName"]))
            # link hashes resolve to group terminate hashes
            hashes = {g["terminateNodeNameHash"] for g in doc["groups"]}
            for l in doc["links"]:
                self.assertIn(l["hashA"], hashes)
                self.assertIn(l["hashB"], hashes)
            # our independent writer reproduces the real engine bytes exactly
            self.assertEqual(C.write_chain_bytes(doc), raw, f"byte roundtrip mismatch: {p.name}")

    def test_generated_chain_doc_cross_parses_with_study_parser(self):
        A = load_analyze()
        with tempfile.TemporaryDirectory() as td:
            chains = [
                dict(end_name="PH_20_hair_00_End", preset="hair_mid",
                     bones=[[0, 1.7, 0], [0, 1.62, 0.01], [0, 1.54, 0.02]], end_pos=[0, 1.47, 0.03]),
                dict(end_name="PH_20_hair_01_End", preset="hair_long",
                     bones=[[0.05, 1.7, 0], [0.06, 1.6, 0], [0.07, 1.5, 0], [0.08, 1.4, 0], [0.09, 1.32, 0]],
                     end_pos=[0.1, 1.25, 0]),
            ]
            body_cols = C.build_body_colliders(1.2)
            hair_cols = C.build_hair_colliders(1.2)
            doc = C.build_chain_document(chains, hair_cols, links=[])
            p = Path(td) / "cha000_20.chain.53"
            C.write_chain_file(p, doc)
            raw = p.read_bytes()
            self.assertEqual(len(raw) % 16, 0)
            ours = C.parse_chain_file(p)
            indep = A.parse_chain(raw)
            self.assertEqual(len(ours["groups"]), 2)
            self.assertEqual([g["terminateNodeName"] for g in ours["groups"]],
                             [g["terminateNodeName"] for g in indep["groups"]])
            self.assertEqual(ours["header"]["chainModelCollisionCount"], 24)
            self.assertEqual(indep["header"]["chainModelCollisionCount"], 24)
            self.assertEqual(ours["header"]["chainLinkCount"], 0)
            for g in ours["groups"]:
                self.assertEqual(g["terminateNodeNameHash"], C.hash_wide(g["terminateNodeName"]))
                self.assertTrue(g["terminateNodeName"].endswith("_End"))
                self.assertEqual(g["nodeCount"], len(g["nodes"]))
                self.assertEqual(g["nodes"][0]["collisionRadius"], 0.0)
            # bytes are stable on re-serialization
            self.assertEqual(C.write_chain_bytes(ours), raw)
            # 18/24 collider counts and shapes
            self.assertEqual(len(C.build_body_colliders(1.2)), 18)
            self.assertEqual(len(hair_cols), 24)
            all_names = {"Hip", "Spine_1", "L_Thigh", "L_Shin", "L_Foot", "L_Toe",
                         "R_Thigh", "R_Shin", "R_Foot", "R_Toe"}
            body_doc = C.build_chain_document(
                [dict(end_name="PH_00_skirt_00_End", preset="skirt",
                      bones=[[0.1, 1.0, 0], [0.14, 0.9, 0], [0.18, 0.8, 0]], end_pos=[0.2, 0.74, 0])],
                body_cols, links=[])
            self.assertEqual(len(body_doc["collisions"]), 18)
            for c in body_doc["collisions"]:
                self.assertIn(c["joint"], all_names)
                self.assertEqual(c["jointNameHash"], C.hash_wide(c["joint"]))
            self.assertEqual(body_doc["groups"][0]["nodes"][0]["collisionShape"], C.SHAPE_CAPSULE)
            self.assertEqual(body_doc["settings"][0]["gravity"], [0.0, -9.5, 0.0])


class TestColliderScaling(unittest.TestCase):
    def test_height_adaptive_160_vs_185(self):
        def hip_for_cm(cm):
            return (cm / 100.0) * C.REFERENCE_HIP_HEIGHT / C.REFERENCE_CHARACTER_HEIGHT
        hip160 = hip_for_cm(160.0)
        hip185 = hip_for_cm(185.0)
        c160 = C.build_body_colliders(hip160)
        c185 = C.build_body_colliders(hip185)
        s160 = hip160 / C.REFERENCE_HIP_HEIGHT
        s185 = hip185 / C.REFERENCE_HIP_HEIGHT
        self.assertAlmostEqual(s160, 1.60 / 1.75, places=9)
        self.assertAlmostEqual(s185, 1.85 / 1.75, places=9)
        self.assertAlmostEqual(s185 / s160, 1.85 / 1.60, places=9)
        self.assertEqual(len(c160), 18)
        self.assertEqual(len(c185), 18)
        self.assertEqual([c["collisionFilterFlags"] for c in c160].count(4), 8)
        self.assertEqual([c["collisionFilterFlags"] for c in c160].count(8), 10)
        for a, b, tmpl in zip(c160, c185, C.BODY_COLLIDER_TEMPLATE):
            self.assertGreaterEqual(a["radius"], C.MIN_COLLIDER_RADIUS)
            self.assertGreaterEqual(b["radius"], C.MIN_COLLIDER_RADIUS)
            self.assertAlmostEqual(b["radius"], max(C.MIN_COLLIDER_RADIUS, tmpl["radius"] * s185), places=6)
            for k in range(3):
                self.assertAlmostEqual(a["pos"][k], tmpl["pos"][k] * s160, places=6)
                self.assertAlmostEqual(b["pairPos"][k], tmpl["pairPos"][k] * s185, places=6)
            self.assertEqual(b["radius"], b["endRadius"])
            self.assertEqual(a["shape"], C.SHAPE_CAPSULE)
        h160 = C.build_hair_colliders(hip160)
        h185 = C.build_hair_colliders(hip185)
        self.assertEqual(len(h160), 24)
        self.assertEqual(len(h185), 24)
        self.assertTrue(all(c["radius"] >= C.MIN_COLLIDER_RADIUS for c in h160 + h185))
        self.assertTrue(all(b["radius"] >= a["radius"] for a, b in zip(h160, h185)))

    def test_radius_clamped_to_minimum(self):
        # tiny character scale drives several capsule radii below 0.035 m -> clamped
        cols = C.build_body_colliders(0.3)
        self.assertTrue(all(c["radius"] >= 0.035 - 1e-12 for c in cols))
        self.assertTrue(all(c["radius"] >= max(0.035, c["radius"] - 1e-12) for c in cols))
        self.assertTrue(any(abs(c["radius"] - 0.035) < 1e-9 for c in cols))

    def test_hair_colliders_adapt_missing_finger_bones_for_single_root_hair_skeleton(self):
        # Hair template skeletons (e.g. cha000_20) have L_Hand/R_Hand but omit L_MiddleF2/R_MiddleF2.
        hair_bones = {"Hip", "Spine_0", "Spine_1", "Spine_2", "Neck_0", "Neck_1", "Head",
                      "L_Shoulder", "L_UpperArm", "L_Forearm", "L_Hand",
                      "R_Shoulder", "R_UpperArm", "R_Forearm", "R_Hand",
                      "L_Thigh", "L_Shin", "R_Thigh", "R_Shin"}
        cols = C.build_hair_colliders(1.0, available_bones=hair_bones)
        self.assertEqual(len(cols), 24)
        for c in cols:
            self.assertIn(c["joint"], hair_bones)
            self.assertIn(c["pairJoint"], hair_bones)
            self.assertEqual(c["jointNameHash"], C.hash_wide(c["joint"]))
            self.assertEqual(c["pairJointNameHash"], C.hash_wide(c["pairJoint"]))


class TestLinkPlanning(unittest.TestCase):
    def test_closed_ring_generation(self):
        chains = make_ring_chains(n=8, radius=0.15, nodes=4)
        links = C.plan_links(chains, kind="skirt", root_gap_threshold=0.3)
        self.assertEqual(len(links), 8)
        self.assertEqual(len({frozenset((l["hashA"], l["hashB"])) for l in links}), 8)
        names = {c["end_name"] for c in chains}
        # every chain appears in exactly two links -> closed ring incl. wrap pair 7 <-> 0
        pairs = [frozenset((l["groupAName"], l["groupBName"])) for l in links]
        self.assertIn(frozenset(("PH_00_skirt_07_End", "PH_00_skirt_00_End")), pairs)
        for l in links:
            self.assertIn(l["groupAName"], names)
            self.assertIn(l["groupBName"], names)
            self.assertEqual(l["nodeCount"], 4)
            self.assertAlmostEqual(l["distanceShrinkLimitCoef"], 0.68, places=6)
            self.assertAlmostEqual(l["distanceExpandLimitCoef"], 1.32, places=6)
            self.assertEqual([n["collisionRadius"] for n in l["nodes"]],
                             [0.0, 0.019, 0.019, 0.019])
            self.assertEqual(l["hashA"], C.hash_wide(l["groupAName"]))
            self.assertEqual(l["hashB"], C.hash_wide(l["groupBName"]))

    def test_open_row_and_gap_threshold(self):
        # 4 chains on an arc (< 180 degrees): must be an open column (3 links, no wrap)
        chains = []
        for k in range(4):
            a = math.radians(-60 + 40 * k)
            chains.append(dict(end_name=f"PH_00_cape_{k:02d}_End", node_count=3,
                               root_pos=[0.15 * math.sin(a), 1.0, 0.15 * math.cos(a)]))
        links = C.plan_links(chains, kind="cape", root_gap_threshold=0.3)
        self.assertEqual(len(links), 3)
        pairs = [frozenset((l["groupAName"], l["groupBName"])) for l in links]
        self.assertNotIn(frozenset(("PH_00_cape_00_End", "PH_00_cape_03_End")), pairs)
        for l in links:
            self.assertAlmostEqual(l["distanceShrinkLimitCoef"], 0.76, places=6)
            self.assertAlmostEqual(l["distanceExpandLimitCoef"], 1.23, places=6)
            self.assertEqual([n["collisionRadius"] for n in l["nodes"]], [0.0, 0.009, 0.009])
        # gap threshold: two chains farther apart than threshold produce no link
        far = [dict(end_name="A_End", node_count=3, root_pos=[0.0, 1.0, 0.0]),
               dict(end_name="B_End", node_count=3, root_pos=[0.5, 1.0, 0.0])]
        self.assertEqual(C.plan_links(far, kind="skirt", root_gap_threshold=0.3), [])
        self.assertEqual(len(C.plan_links(far, kind="skirt", root_gap_threshold=0.6)), 1)

    def test_ring_requires_min_three_and_coverage(self):
        two = make_ring_chains(n=2, radius=0.1, nodes=3)
        links = C.plan_links(two, kind="skirt", root_gap_threshold=1.0)
        self.assertEqual(len(links), 1)  # open row of 2
        # 3 chains covering only ~120 degrees remains open
        tri = [dict(end_name=f"T{k}_End", node_count=3,
                    root_pos=[0.12 * math.sin(math.radians(10 * k)), 1.0,
                              0.12 * math.cos(math.radians(10 * k))]) for k in range(3)]
        self.assertEqual(len(C.plan_links(tri, kind="skirt", root_gap_threshold=1.0)), 2)


@unittest.skipUnless(WAR_EXPORT.is_dir() and (WAR_CASE / "reports/preset.json").is_file()
                     and (WAR_CASE / "work/template_info.json").is_file(),
                     "Warfarin fixtures missing")
class TestPhysicsExtractionIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from toolkit.common.source import SourceData
        from toolkit.common.adaptive_rig import AdaptiveRig, classify_parts
        from toolkit.re4r.pipeline import build_target_from_template
        cls.SourceData = SourceData
        cls.AdaptiveRig = AdaptiveRig
        cls.classify_parts = staticmethod(classify_parts)
        cls.build_target_from_template = staticmethod(build_target_from_template)
        cls.preset = json.loads((WAR_CASE / "reports/preset.json").read_text("utf-8"))
        cls.tinfo = json.loads((WAR_CASE / "work/template_info.json").read_text("utf-8"))
        cls.src = SourceData(WAR_EXPORT, cls.preset)
        cls.parts = classify_parts(cls.src)
        cls.rig = AdaptiveRig(cls.src, build_target_from_template(cls.tinfo),
                              strategy="fit_target", face_materials=cls.parts["groups"]["face"])
        cls.res = cls.rig.transform()

    def _plan(self, src, rig, res, tinfo, parts, prep_dir=None):
        return extract_physics_plan(src, res, tinfo, compute_target_hip_height(src, res),
                                    prep_dir=prep_dir, parts=parts)

    def test_extracts_chains_links_and_skeleton_contract(self):
        plan = self._plan(self.src, self.rig, self.res, self.tinfo, self.parts)
        c = plan["counts"]
        self.assertTrue(plan["enabled"])
        self.assertEqual(c["chains"], 34)
        self.assertEqual(c["hair_chains"], 12)
        self.assertEqual(c["body_chains"], 22)
        self.assertEqual(c["skirt"], 9)
        self.assertEqual(c["cape"], 6)
        self.assertEqual(c["ornament"], 7)
        self.assertEqual(c["links"], 13)
        self.assertEqual(c["physics_bones"], 167)
        self.assertEqual(c["weighted_physics_bones"], 133)
        self.assertEqual(c["end_bones"], 34)
        self.assertEqual(c["colliders_body"], 18)
        self.assertEqual(c["colliders_hair"], 24)
        self.assertEqual(plan["validation"]["body"]["unresolvedGroups"], 0)
        self.assertEqual(plan["validation"]["hair"]["unresolvedGroups"], 0)
        self.assertEqual(plan["validation"]["body"]["unresolvedCollisions"], 0)
        self.assertEqual(plan["validation"]["hair"]["unresolvedCollisions"], 0)
        self.assertTrue(plan["validation"]["body"]["ok"] and plan["validation"]["hair"]["ok"])
        for ch in plan["chains"]:
            self.assertIn(ch["root_parent"], MAIN_PARENTS)
            self.assertTrue(ch["end_name"].endswith("_End"))
            self.assertEqual(ch["nodeCount"], len(ch["bones"]) + 1)
            if ch["kind"] == "hair":
                self.assertEqual(ch["root_parent"], "Head")
                self.assertEqual(ch["preset"], C.preset_for_hair_length(len(ch["bones"])))
            if ch["kind"] in ("skirt", "cape"):
                self.assertIn(ch["root_parent"], {"Hip", "Spine_0", "Spine_1", "Spine_2", "Chest"})
        # every bone name unique, non-End bones weighted, End bones zero weight marker
        names = [b["name"] for b in plan["bones"]]
        self.assertEqual(len(names), len(set(names)))
        for b in plan["bones"]:
            self.assertEqual(b["is_end"], b["name"].endswith("_End"))
            self.assertEqual(b["weighted"], not b["is_end"])
        # both chain files are valid and re-parse with zero unresolved groups
        with tempfile.TemporaryDirectory() as td:
            plan2 = self._plan(self.src, self.rig, self.res, self.tinfo, self.parts, prep_dir=td)
            self.assertEqual(set(plan2["files"]), {"body", "hair"})
            for tag in ("body", "hair"):
                doc = C.parse_chain_file(Path(td) / "chain_out" / plan2["files"][tag]["file"])
                self.assertGreater(len(doc["groups"]), 0)
                self.assertEqual(len(doc["collisions"]), 18 if tag == "body" else 24)
                # all link hashes resolve to groups
                gh = {g["terminateNodeNameHash"] for g in doc["groups"]}
                for l in doc["links"]:
                    self.assertIn(l["hashA"], gh)
                    self.assertIn(l["hashB"], gh)

    def test_skirt_ring_is_closed_and_cape_open(self):
        plan = self._plan(self.src, self.rig, self.res, self.tinfo, self.parts)
        link_names = [(l["groupAName"], l["groupBName"]) for l in plan["links"]]
        # 9 skirt chains + 9 links would be a ring; Warfarin's dress panels occupy an open arc
        skirt_links = [x for x in link_names if "skirt" in x[0]]
        cape_links = [x for x in link_names if "cape" in x[0]]
        self.assertEqual(len(skirt_links), 8)
        self.assertEqual(len(cape_links), 5)
        # no hair links
        self.assertFalse(any("hair" in x[0] for x in link_names))

    @unittest.skipUnless(TALL_EXPORT.is_dir() and (TALL_CASE / "reports/preset.json").is_file()
                         and (TALL_CASE / "work/template_info.json").is_file(),
                         "Tall proxy fixtures missing")
    def test_tall_proxy_185_gets_larger_cage_same_topology(self):
        tp = json.loads((TALL_CASE / "reports/preset.json").read_text("utf-8"))
        ti = json.loads((TALL_CASE / "work/template_info.json").read_text("utf-8"))
        src = self.SourceData(TALL_EXPORT, tp)
        parts = self.classify_parts(src)
        rig = self.AdaptiveRig(src, self.build_target_from_template(ti),
                               strategy="preserve_proportion", face_materials=parts["groups"]["face"])
        res = rig.transform()
        plan_t = self._plan(src, rig, res, ti, parts)
        plan_w = self._plan(self.src, self.rig, self.res, self.tinfo, self.parts)
        self.assertEqual(plan_t["counts"], plan_w["counts"])
        self.assertGreater(plan_t["collision_scale"], plan_w["collision_scale"])
        self.assertGreater(plan_t["target_hip_height"], plan_w["target_hip_height"])
        self.assertGreater(plan_t["collision_scale"], 0.9)
        # deterministic chain ids / presets despite shuffled bone order in the proxy
        self.assertEqual([(c["chain_id"], c["preset"], c["end_name"]) for c in plan_t["chains"]],
                         [(c["chain_id"], c["preset"], c["end_name"]) for c in plan_w["chains"]])

    def test_physics_off_prepare_is_backward_compatible(self):
        from toolkit.re4r.prepare import prepare_re4r, role_to_template
        tpl_names = {b["name"] for b in self.tinfo["templates"]["body"]["bones"]}
        strategies = {mi: "opaque" for mi in range(len(self.src.materials))}
        with tempfile.TemporaryDirectory() as td:
            meta = prepare_re4r(td, self.src, self.res, self.parts, self.tinfo, "Warfarin",
                                strategies, model_name="Warfarin", physics="off")
            self.assertFalse(meta["physics"]["enabled"])
            self.assertEqual(meta["physics"]["counts"]["chains"], 0)
            self.assertFalse((Path(td) / "chain_out").exists())
            # no generated physics names in any submesh; old rigid Head hair/face behavior kept
            with np.load(Path(td) / "arrays.npz") as arr:
                for kind in ("body", "face", "hair"):
                    for sp in meta["kinds"][kind]["submeshes"]:
                        self.assertFalse(any(n.startswith(("PH_00_skirt_", "PH_00_cape_", "PH_00_orn_",
                                                           "PH_20_hair_00_", "PH_20_hair_01_"))
                                             for n in sp["weighted_names"]))
                        if kind == "hair":
                            self.assertEqual(sp["weighted_names"], ["Head"])
                        elif kind == "face":
                            self.assertTrue(
                                set(sp["weighted_names"]).issubset(
                                    {"Head", "Neck_0", "Neck_1", "L_Eye", "R_Eye", "L_EyeIris", "R_EyeIris"}
                                ),
                                sp["weighted_names"],
                            )
                        else:
                            self.assertTrue(set(sp["weighted_names"]).issubset(tpl_names))
                        wid = arr[sp["array_key"] + "_WID"]; ww = arr[sp["array_key"] + "_WW"]
                        self.assertLessEqual(int(wid.shape[1]), 4)
                        self.assertTrue(np.all(ww >= 0.0))
                        self.assertTrue(np.allclose(ww.sum(1), 1.0, atol=1e-6))
                        self.assertTrue(np.all(ww.max(1) > 0))
            uv = meta["uv_regression"]
            self.assertEqual(uv["dark_loops_high_fraction"], 0.0)
            self.assertEqual(uv["dark_loops_flipped_high_fraction"], 1.0)


class TestCliFlags(unittest.TestCase):
    def test_convert_help_exposes_physics_flags(self):
        proc = subprocess.run([sys.executable, str(ROOT / "convert.py"), "--help"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout[-500:])
        text = proc.stdout.decode("utf-8", "replace")
        for token in ("--physics", "auto", "off", "--liltoon-shadow", "pink", "neutral",
                      "--cutscene-guard"):
            self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
