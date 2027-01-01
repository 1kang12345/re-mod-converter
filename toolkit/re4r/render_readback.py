"""Blender script: RE4R readback audit + Cycles preview renders.

- reads the installed simulation (main + addon overlay) through RE Mesh Editor (loadMaterials/MDF/tex)
- decodes final `.tex` files back to DDS -> PNG and compares against the source PNGs
- verifies weights / normals / UV layers and runs the upright-UV regression check in Blender
- builds preview materials from the decoded PNGs and renders front/back/three-quarter/face/pose/hand shots

Usage: blender -b --python-exit-code 1 -P toolkit/re4r/render_readback.py -- <args.json>
"""
from __future__ import annotations

import builtins
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

ARGS = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text("utf-8"))
PREP = Path(ARGS["prep_dir"])
SIM = Path(ARGS["installed_sim"])
RB = Path(ARGS["readback_dir"]); RB.mkdir(parents=True, exist_ok=True)
OUT = Path(ARGS["out_dir"]); OUT.mkdir(parents=True, exist_ok=True)
META = json.loads((PREP / "prepared.json").read_text("utf-8"))
TEXCONV = json.loads((PREP / "texture_conversion.json").read_text("utf-8"))
PREFIX = META["prefix"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


# ------------------------------------------------------------------ 1) decode final .tex -> dds -> png
sys.path.insert(0, r"D:\tools\blender\portable\scripts\addons")
from RE_Mesh_Editor.modules.tex.re_tex_utils import convertTexFileToDDS
from Modding_Toolkit.core import texconv_native as tcn


def decode_textures():
    rdds = RB / "readback_dds"; rpng = RB / "readback_png"
    rdds.mkdir(parents=True, exist_ok=True); rpng.mkdir(parents=True, exist_ok=True)
    tex_dir = SIM / "natives/STM" / META["tex_rel_dir"]
    report = []
    for t in TEXCONV:
        tex_path = tex_dir / t["tex"]
        assert tex_path.is_file(), tex_path
        dds = rdds / (t["key"] + ".dds")
        info = convertTexFileToDDS(str(tex_path), str(dds))
        if not dds.is_file():
            cands = list(rdds.glob(t["key"] + "*.dds")); assert cands, (t["key"], info); dds = cands[0]
        png_out = tcn.convert_to_png(str(dds), str(rpng), verbose=False)
        pngp = rpng / (t["key"] + ".png")
        if not pngp.is_file():
            alt = list(rpng.glob(t["key"] + "*.png")) + list(rdds.glob(t["key"] + "*.png"))
            assert alt, (t["key"], png_out); pngp = alt[0]
        assert pngp.is_file() and pngp.stat().st_size > 0
        # pixel roundtrip check using Blender's image loader (no PIL inside Blender)
        src_img = bpy.data.images.load(t["png"], check_existing=False)
        rb_img = bpy.data.images.load(str(pngp), check_existing=False)
        try:
            sw, sh = src_img.size; rw, rh = rb_img.size
            assert (sw, sh) == (rw, rh) == (t["width"], t["height"]), (t["key"], (sw, sh), (t["width"], t["height"]))
            a = np.array(src_img.pixels[:], dtype=np.float32).reshape(sh, sw, 4)[..., :3]
            b = np.array(rb_img.pixels[:], dtype=np.float32).reshape(rh, rw, 4)[..., :3]
            mae = float(np.abs(a - b).mean() * 255.0)
            same_orient = float(np.abs(a - b).mean()); flipped = float(np.abs(a[::-1] - b).mean())
            assert same_orient <= flipped + 1e-6, (t["key"], same_orient, flipped)
        finally:
            bpy.data.images.remove(src_img); bpy.data.images.remove(rb_img)
        report.append(dict(key=t["key"], tex=t["tex"], tex_sha256=sha(tex_path.read_bytes()), dds=str(dds),
                           png=str(pngp), width=t["width"], height=t["height"], mips=t["mips"], format=t["format"],
                           roundtrip_mae_0_255=round(mae, 3)))
        print(f"[readback] tex {t['key']}: dds={dds.stat().st_size} png={pngp.stat().st_size} mae={mae:.2f}")
    return report, rpng


TEXRT, RPNG = decode_textures()

# ------------------------------------------------------------------ 2) Blender import through RE Mesh Editor
bpy.ops.wm.read_homefile(use_empty=True)
if "RE_Mesh_Editor" not in bpy.context.preferences.addons:
    bpy.ops.preferences.addon_enable(module="RE_Mesh_Editor")
prefs = bpy.context.preferences.addons["RE_Mesh_Editor"].preferences
cache = RB / "tex_cache"; cache.mkdir(parents=True, exist_ok=True)
prefs.textureCachePath = str(cache)
try:
    prefs.useDDS = True
except Exception:
    pass
prefs.showConsole = False
from RE_Mesh_Editor.modules import gen_functions as _gf
from RE_Mesh_Editor.modules.mesh import file_re_mesh as _fm
from RE_Mesh_Editor.modules.mdf import file_re_mdf as _fd


def _read_string_fix(fo):
    buf = bytearray()
    while True:
        c = fo.read(1)
        if not c or c == b"\x00":
            break
        buf.extend(c)
    return buf.decode("utf-8", "replace")


_gf.read_string = _read_string_fix; _fm.read_string = _read_string_fix; _fd.read_string = _read_string_fix
from RE_Mesh_Editor.modules.mesh.blender_re_mesh import importREMeshFile

warnings = []
_orig_print = builtins.print


def _cap(*a, **k):
    s = " ".join(str(x) for x in a)
    if ("WARNING:" in s) or ("Could not" in s and ("texture" in s.lower() or "material" in s.lower())) or ("Traceback" in s):
        warnings.append(s)
    _orig_print(*a, **k)


SLOT = ARGS.get("slot", "cha0")
REL = {kind: f"natives/STM/_Chainsaw/Character/ch/{SLOT}/{SLOT}00/{sub}/{SLOT}00_{sub}.mesh.221108797"
       for kind, sub in (("body", "00"), ("face", "10"), ("hair", "20"))}
base_opts = {"clearScene": True, "createCollections": True, "loadMaterials": True, "loadMDFData": True,
             "loadShellFur": False, "loadUnusedTextures": False, "loadUnusedProps": False,
             "useBackfaceCulling": False, "reloadCachedTextures": False, "mdfPath": "", "importAllLODs": False,
             "importBlendShapes": False, "rotate90": True, "mergeArmature": "", "importArmatureOnly": False,
             "mergeGroups": False, "importShadowMeshes": False, "importOcclusionMeshes": False,
             "importBoundingBoxes": False}
builtins.print = _cap
try:
    for kind in ("body", "face", "hair"):
        opts = dict(base_opts)
        opts["clearScene"] = (kind == "body")
        if kind != "body":
            cands = [a.name for a in bpy.data.armatures]
            if cands:
                opts["mergeArmature"] = cands[0]
        importREMeshFile(str(SIM / REL[kind]), opts)
finally:
    builtins.print = _orig_print

meshes = [o for o in bpy.data.objects if o.type == "MESH"]
arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = max(arms, key=lambda a: len(a.data.bones))
expected_mesh_count = sum(len(META["kinds"][k]["submeshes"]) for k in ("body", "face", "hair"))
maxinfl = 0; maxsumerr = 0.0; unweighted = 0; neg = 0
for o in meshes:
    assert o.data.has_custom_normals, o.name
    assert len(o.data.uv_layers) >= 1, o.name
    assert any(m.type == "ARMATURE" for m in o.modifiers), o.name
    for v in o.data.vertices:
        grp = [g for g in v.groups if g.weight > 1e-8]
        s = sum(g.weight for g in grp)
        maxinfl = max(maxinfl, len(grp)); maxsumerr = max(maxsumerr, abs(s - 1.0))
        if not grp: unweighted += 1
        if any(g.weight < 0 for g in v.groups): neg += 1
assert len(meshes) == expected_mesh_count, (len(meshes), expected_mesh_count)
assert unweighted == 0 and neg == 0 and maxinfl <= 4 and maxsumerr < 0.01, (unweighted, neg, maxinfl, maxsumerr)

# ---- physics bone / weight verification (auto-generated .chain.53 chains)
PHYS = META.get("physics") or {}
phys_report = {"enabled": bool(PHYS.get("enabled"))}
if PHYS.get("enabled"):
    expected_bones = [b["name"] for b in PHYS.get("bones", [])]
    weighted_expected = [b["name"] for b in PHYS.get("bones", []) if b.get("weighted")]
    end_bones = [b["name"] for b in PHYS.get("bones", []) if b.get("is_end")]
    arm_bone_names = {b.name for b in arm.data.bones}
    missing_arm = [n for n in expected_bones if n not in arm_bone_names]
    assert not missing_arm, ("physics bones missing from imported armature", missing_arm[:8])
    group_counts = {}
    group_weight_sum = {}
    for o in meshes:
        vg_names = [g.name for g in o.vertex_groups]
        for v in o.data.vertices:
            for g in v.groups:
                if g.weight > 1e-6:
                    nm = vg_names[g.group]
                    group_counts[nm] = group_counts.get(nm, 0) + 1
                    group_weight_sum[nm] = group_weight_sum.get(nm, 0.0) + float(g.weight)
    missing_weights = [n for n in weighted_expected if group_counts.get(n, 0) == 0]
    assert not missing_weights, ("physics bones have empty vertex groups", missing_weights[:8])
    end_with_weights = [n for n in end_bones if group_counts.get(n, 0) > 0]
    assert not end_with_weights, ("_End bones must carry zero skin weight", end_with_weights[:8])
    phys_report.update(
        expectedBones=len(expected_bones),
        presentInArmature=len(expected_bones) - len(missing_arm),
        weightedBones=len(weighted_expected),
        weightedBonesWithVertices=len(weighted_expected) - len(missing_weights),
        endBones=len(end_bones),
        endBonesWithZeroWeight=len(end_bones) - len(end_with_weights),
        armatureBoneCount=len(arm.data.bones),
        perBoneVertexCounts={n: group_counts.get(n, 0) for n in weighted_expected},
    )
    print(f"[readback] physics: bones={len(expected_bones)} in_armature={phys_report['presentInArmature']} "
          f"weighted_nonempty={phys_report['weightedBonesWithVertices']}/{len(weighted_expected)} "
          f"end_zero_weight={phys_report['endBonesWithZeroWeight']}/{len(end_bones)}")

# material → texture key map
name_to_key = {}
for kind in ("body", "face", "hair"):
    for sp in META["kinds"][kind]["submeshes"]:
        name_to_key[sp["name"]] = sp["texture_key"]


def find_material_name(mname):
    if mname in name_to_key:
        return mname
    base = mname.split(".")[0]
    if base in name_to_key:
        return base
    for k in name_to_key:
        if k in mname:
            return k
    return None


# ------------------------------------------------------------------ 3) in-Blender upright UV regression
uv_check = {}
face_key = None
face_mat_name = None
if META.get("face_primary_material") is not None:
    for sp in META["kinds"]["face"]["submeshes"]:
        if sp["source_index"] == META["face_primary_material"]:
            face_key = sp["texture_key"]
            face_mat_name = sp["name"]
if face_key:
    img = bpy.data.images.load(str(RPNG / (face_key + ".png")), check_existing=False)
    try:
        Wd, Hd = int(img.size[0]), int(img.size[1])
        px = np.array(img.pixels[:], dtype=np.float32).reshape(Hd, Wd, 4)  # row 0 = bottom in Blender pixels
        for o in meshes:
            if not o.data.materials:
                continue
            m_matched = find_material_name(o.data.materials[0].name) or ""
            if m_matched != face_mat_name and name_to_key.get(m_matched) != face_key:
                continue
            me = o.data; ul = me.uv_layers[0].data
            zs = np.array([(o.matrix_world @ v.co).z for v in me.vertices])
            z0, z1 = float(zs.min()), float(zs.max()); hh = max(z1 - z0, 1e-6)
            dark_heights = []
            flip_heights = []
            for poly in me.polygons:
                for li, vi in zip(poly.loop_indices, poly.vertices):
                    u, v = ul[li].uv
                    # Blender sampling: pixel row = v * (H-1) from bottom; alpha texture sampling
                    r = int(np.clip(v * (Hd - 1), 0, Hd - 1)); c = int(np.clip((u % 1.0) * (Wd - 1), 0, Wd - 1))
                    col = px[r, c]
                    if float(col[0] + col[1] + col[2]) < 0.35:      # linear ~ dark
                        dark_heights.append(float((zs[vi] - z0) / hh))
                    r2 = int(np.clip((1.0 - v) * (Hd - 1), 0, Hd - 1))
                    col2 = px[r2, c]
                    if float(col2[0] + col2[1] + col2[2]) < 0.35:
                        flip_heights.append(float((zs[vi] - z0) / hh))
            uv_check = dict(material=face_key, dark_loops=len(dark_heights),
                            dark_high_fraction=float(np.mean([h > 0.85 for h in dark_heights])) if dark_heights else 0.0,
                            dark_mean_height=float(np.mean(dark_heights)) if dark_heights else None,
                            flipped_dark_loops=len(flip_heights),
                            flipped_high_fraction=float(np.mean([h > 0.85 for h in flip_heights])) if flip_heights else 0.0)
            if dark_heights:
                assert uv_check["dark_high_fraction"] < 0.05, ("imported face UVs are vertically flipped", uv_check)
            uv_check["status"] = "upright"
            break
    finally:
        bpy.data.images.remove(img)
assert uv_check.get("status") == "upright", "face UV regression check did not run"

# ------------------------------------------------------------------ 4) preview materials from decoded PNGs
img_by_key = {}
for k in sorted(set(name_to_key.values())):
    p = RPNG / (k + ".png")
    assert p.is_file(), p
    img_by_key[k] = bpy.data.images.load(str(p), check_existing=True)
newmats = {}
for name, key in name_to_key.items():
    mat = bpy.data.materials.get("PREVIEW__" + name) or bpy.data.materials.new("PREVIEW__" + name)
    mat.use_nodes = True
    nt = mat.node_tree; nt.nodes.clear(); L = nt.links.new
    tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = img_by_key[key]; tex.interpolation = "Linear"; tex.location = (-420, 120)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled"); bsdf.location = (0, 80)
    bsdf.inputs["Roughness"].default_value = 0.72
    if "Specular IOR Level" in bsdf.inputs: bsdf.inputs["Specular IOR Level"].default_value = 0.25
    if "Metallic" in bsdf.inputs: bsdf.inputs["Metallic"].default_value = 0.0
    L(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if "Emission Color" in bsdf.inputs:
        L(tex.outputs["Color"], bsdf.inputs["Emission Color"]); bsdf.inputs["Emission Strength"].default_value = 0.28
    outnode = nt.nodes.new("ShaderNodeOutputMaterial"); outnode.location = (320, 80)
    L(bsdf.outputs["BSDF"], outnode.inputs["Surface"])
    newmats[name] = mat
missing_mats = []
for o in meshes:
    if not o.data.materials:
        missing_mats.append(o.name); continue
    for i, m in enumerate(list(o.data.materials)):
        nm = m.name if m else ""
        match = find_material_name(nm)
        if match is None:
            missing_mats.append((o.name, nm)); continue
        o.data.materials[i] = newmats[match]
assert not missing_mats, missing_mats[:8]

# ------------------------------------------------------------------ 5) scene, lights, camera, renders
scene = bpy.context.scene
world = bpy.data.worlds.get("PreviewWorld") or bpy.data.worlds.new("PreviewWorld")
scene.world = world; world.use_nodes = True
bg = world.node_tree.nodes.get("Background"); bg.inputs[0].default_value = (0.16, 0.18, 0.23, 1.0); bg.inputs[1].default_value = 0.9
for o in list(bpy.data.objects):
    if o.type in ("LIGHT", "CAMERA"):
        bpy.data.objects.remove(o, do_unlink=True)


def add_sun(name, d, energy):
    data = bpy.data.lights.new(name, "SUN"); data.energy = energy; data.angle = math.radians(20)
    o = bpy.data.objects.new(name, data); scene.collection.objects.link(o)
    dirv = Vector(d).normalized()
    o.rotation_euler = Vector((0, 0, -1)).rotation_difference(dirv).to_euler()
    return o


add_sun("KeyFront", (0.35, 0.7, -0.8), 2.6); add_sun("FillFront", (-0.5, 0.6, -0.3), 1.0)
add_sun("KeyBack", (-0.3, -0.7, -0.8), 2.2); add_sun("FillBack", (0.5, -0.6, -0.2), 0.9)
camdata = bpy.data.cameras.new("PreviewCam"); camdata.type = "ORTHO"
cam = bpy.data.objects.new("PreviewCam", camdata); scene.collection.objects.link(cam); scene.camera = cam
scene.render.engine = "CYCLES"
samples = int(ARGS.get("samples", 32))
scene.cycles.samples = samples
scene.cycles.max_bounces = 2; scene.cycles.diffuse_bounces = 1; scene.cycles.glossy_bounces = 1
scene.cycles.transparent_max_bounces = 2
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGBA"
scene.render.film_transparent = False
scene.view_settings.view_transform = "Standard"; scene.view_settings.look = "None"
scene.render.resolution_percentage = 100
scene.render.threads_mode = "FIXED"; scene.render.threads = int(ARGS.get("threads", 8))

# dynamic framing from model bounds (Blender world: Z is up after rotate90)
all_pts = []
for o in meshes:
    mw = o.matrix_world
    verts = list(o.data.vertices)
    step = max(1, len(verts) // 400)
    all_pts.append(np.array([tuple(mw @ v.co) for v in verts[::step]]))
P_all = np.concatenate(all_pts, axis=0)
zmin, zmax = float(P_all[:, 2].min()), float(P_all[:, 2].max())
H = max(zmax - zmin, 1e-3)
K = H / 1.775
zmid = 0.5 * (zmin + zmax)
print(f"[readback] model bounds z=({zmin:.3f},{zmax:.3f}) H={H:.3f} meshes={len(meshes)} arm_bones={len(arm.data.bones)}")


def render(name, w, h, target, offset, size):
    cam.location = Vector(target) + Vector(offset)
    cam.rotation_euler = (-Vector(offset)).to_track_quat("-Z", "Y").to_euler()
    cam.data.ortho_scale = size
    scene.render.resolution_x = w; scene.render.resolution_y = h
    scene.render.filepath = str(OUT / (name + ".png"))
    bpy.ops.render.render(write_still=True)
    print("rendered", name, w, h, file=sys.stdout)


shots = ARGS.get("shots") or ["front", "back", "three_quarter", "face_detail", "pose_fingers", "hand_fingers_detail"]
shot_info = {}
for shot in shots:
    if shot == "front":
        render("front", 900, 1200, (0, 0, zmid), (0, -6, 0.04), 2.05 * K)
    elif shot == "back":
        render("back", 900, 1200, (0, 0, zmid), (0, 6, 0.04), 2.05 * K)
    elif shot == "three_quarter":
        render("three_quarter", 900, 1200, (0, 0, zmid), (2.1, -5.6, 0.35) if K > 0.9 else (2.1 * K, -5.6, 0.35 * K), 2.06 * K)
    elif shot == "face_detail":
        render("face_detail", 900, 900, (0, 0, zmin + 0.812 * H), (0, -6, 0.03), 0.58 * K)

# ---------------- pose: curl fingers, bend arms/head
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()


def turn_world(name, deg, axis):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return False
    M = arm.matrix_world @ pb.matrix
    head = M.translation.copy()
    R = Matrix.Translation(head) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-head)
    pb.matrix = arm.matrix_world.inverted() @ (R @ M)
    bpy.context.view_layer.update()
    return True


def wpos(name):
    pb = arm.pose.bones[name]
    return (arm.matrix_world @ pb.matrix).translation.copy()


rest_tip = wpos("L_MiddleF3")
posed_bones = []
for n in ["L_IndexF1", "L_IndexF2", "L_IndexF3", "L_MiddleF1", "L_MiddleF2", "L_MiddleF3",
          "L_RingF1", "L_RingF2", "L_RingF3", "L_PinkyF1", "L_PinkyF2", "L_PinkyF3"]:
    ang = 40 if n.endswith("F1") else (52 if n.endswith("F2") else 34)
    posed_bones.append((n, turn_world(n, ang, "Y")))
for n, ang in [("L_Thumb1", 22), ("L_Thumb2", 28), ("L_Thumb3", 22)]:
    posed_bones.append((n, turn_world(n, ang, "Y")))
for n in ["R_IndexF1", "R_IndexF2", "R_IndexF3", "R_MiddleF1", "R_MiddleF2", "R_MiddleF3",
          "R_RingF1", "R_RingF2", "R_RingF3", "R_PinkyF1", "R_PinkyF2", "R_PinkyF3"]:
    ang = 40 if n.endswith("F1") else (52 if n.endswith("F2") else 34)
    posed_bones.append((n, turn_world(n, -ang, "Y")))
for n, ang in [("R_Thumb1", -22), ("R_Thumb2", -28), ("R_Thumb3", -22)]:
    posed_bones.append((n, turn_world(n, ang, "Y")))
curl_tip = wpos("L_MiddleF3")
for n, deg, ax in [("L_Forearm", 42, "Y"), ("R_UpperArm", -28, "Y"), ("R_Forearm", -38, "Y"), ("Head", 10, "Z"), ("Spine_1", 4, "Z")]:
    posed_bones.append((n, turn_world(n, deg, ax)))
assert all(ok for _, ok in posed_bones), posed_bones
pose_tip = wpos("L_MiddleF3")
hand_target = wpos("L_MiddleF1")
if "pose_fingers" in shots:
    render("pose_fingers", 1000, 1200, (0, 0, zmid), (1.7, -5.8, 0.35), 2.06 * K)
if "hand_fingers_detail" in shots:
    render("hand_fingers_detail", 900, 760, tuple(hand_target), (0.25, -3, 0.10), 0.36 * K)

report = dict(meshes=len(meshes), armatures=[(a.name, len(a.data.bones)) for a in arms],
              meshVertices=int(sum(len(o.data.vertices) for o in meshes)),
              meshPolygons=int(sum(len(o.data.polygons) for o in meshes)),
              materialsWithPreview=len(name_to_key), maxInfluences=maxinfl, maxWeightSumError=maxsumerr,
              unweightedVertices=unweighted, negativeWeights=neg, warnings=warnings,
              uv_upright_check=uv_check, tex_roundtrip=TEXRT, bounds_z=[zmin, zmax], scale_k=K,
              physics=phys_report,
              pose_check=dict(rest_L_MiddleF3=list(rest_tip), curled_L_MiddleF3=list(curl_tip),
                              posed_L_MiddleF3=list(pose_tip), posed_bones=posed_bones),
              shots=shots, samples=samples)
(RB / "readback_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
try:
    bpy.ops.wm.save_as_mainfile(filepath=str(RB / "readback.blend"), compress=True)
except Exception as e:
    print("[readback] blend save skipped", e)
print("[readback] READBACK+RENDER OK", flush=True)
