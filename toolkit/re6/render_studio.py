"""Blender script: render a readback-extracted RE6 body (+ optional 17-bone hand mods)
with atlas textures, and emit a compact reimport audit JSON.

Uses the clean single-sided loader (parse .mod, strip duplicated backfaces, rebuild via
the RE6 Model Editor Blender importer).

Usage:
  blender -b --python-exit-code 1 -P toolkit/re6/render_studio.py -- <args.json>
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, r"D:\tools\blender\portable\extensions\user_default\re6_model_editor")
sys.path.insert(0, r"D:\tools\arctool\codex-gui")
from core import tex as re6tex, mod211, model, validate
from bl_ext.user_default.re6_model_editor.blender import importer

ARGS = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text("utf-8"))
OUT = Path(ARGS["out"]); OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = OUT.parent / ("_cache_" + OUT.stem); CACHE.mkdir(parents=True, exist_ok=True)


def make_material(name, tex_path):
    dds = CACHE / (name + ".dds")
    dds.write_bytes(re6tex.to_dds(Path(tex_path).read_bytes()))
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.68
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.08
    im = bpy.data.images.load(str(dds), check_existing=True)
    im.colorspace_settings.name = "sRGB"
    tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = im; tn.location = (-420, 200)
    nt.links.new(tn.outputs["Color"], bsdf.inputs["Base Color"])
    return m


def first_half(p):
    k = len(p.pos) // 2; h = len(p.faces) // 2
    assert np.array_equal(p.faces[:h, ::-1] + k, p.faces[h:]), "expected paired backfaces"
    assert all(np.array_equal(a[:k], a[k:]) for a in (p.pos, p.uvs[0], p.ids, p.w))
    return model.Part(p.name, p.pos[:k], p.faces[:h], nrm=p.nrm[:k], uvs=[p.uvs[0][:k]],
                      ids=p.ids[:k], w=p.w[:k])


bpy.ops.wm.read_homefile(use_empty=True)
scene = bpy.context.scene
for o in list(scene.objects):
    bpy.data.objects.remove(o, do_unlink=True)


def load_model(blob_path, name, coll, mat):
    blob = Path(blob_path).read_bytes()
    m = mod211.Mod211.parse(blob)
    errs = validate.validate(m)
    assert not errs, (name, errs[:3])
    doc = model.from_mod(m)
    arm, bnames = importer.create_armature(doc, name, coll, "OCTAHEDRAL", 4.0)
    arm.show_in_front = False
    cnt = 0; parts = 0
    for j, p in enumerate(doc.parts):
        part = first_half(p)
        obj = importer.create_mesh_object(part, f"{name}_{j}", bnames, arm, mat, coll, None)
        assert obj.data.has_custom_normals
        cnt += len(part.faces); parts += 1
    return dict(bones=len(doc.bones), parts=parts, triangles=cnt, sha256=m is not None)


audit = {"models": {}}
for key, mat_key, side_key in (("body_mod", "body_tex", "body"),
                               ("hand_left_mod", "hand_tex", "hand_left"),
                               ("hand_right_mod", "hand_tex", "hand_right")):
    p = ARGS.get(key)
    if not p:
        continue
    coll = bpy.data.collections.new(key)
    scene.collection.children.link(coll)
    mat = make_material(Path(p).stem + "_mat", ARGS[mat_key])
    rec = load_model(p, key, coll, mat)
    audit["models"][side_key] = rec
    print(f"[re6.render] loaded {key}: bones={rec['bones']} parts={rec['parts']} tris={rec['triangles']}")

# Independent hand mods live in wrist-local space (root at origin), exactly like the
# retail HandLeft/HandRight ARCs.  When previewing outside the engine, attach each hand
# collection to the target body wrist joint (fn 13 left / fn 8 right) for a faithful view.
armatures = [o for o in scene.objects if o.type == "ARMATURE"]
if armatures:
    body_arm = max(armatures, key=lambda o: len(o.data.bones))
    for key, fn_id in (("hand_left_mod", 13), ("hand_right_mod", 8)):
        coll = bpy.data.collections.get(key)
        if coll is None:
            continue
        bname = f"RE6Bone_{fn_id:03d}"
        if bname not in body_arm.data.bones:
            continue
        delta = body_arm.matrix_world @ body_arm.data.bones[bname].head_local
        for o in coll.all_objects:
            if o.parent is None:
                o.location = o.location + delta
    bpy.context.view_layer.update()

meshes = [o for o in scene.objects if o.type == "MESH"]
pts = []
for o in meshes:
    mw = o.matrix_world
    vs = list(o.data.vertices); step = max(1, len(vs) // 500)
    pts.append(np.array([tuple(mw @ v.co) for v in vs[::step]]))
P = np.concatenate(pts, axis=0)
zmin, zmax = float(P[:, 2].min()), float(P[:, 2].max())
H = max(zmax - zmin, 1e-3)
xmin, xmax = float(P[:, 0].min()), float(P[:, 0].max())
audit["bounds"] = dict(z=[zmin, zmax], x=[xmin, xmax], height=H)
print(f"[re6.render] bounds z=({zmin:.3f},{zmax:.3f}) H={H:.3f}")

scene.render.engine = "CYCLES"
scene.cycles.samples = int(ARGS.get("samples", 24))
scene.cycles.max_bounces = 3; scene.cycles.diffuse_bounces = 2
scene.cycles.use_denoising = True
scene.view_settings.view_transform = "Standard"; scene.view_settings.look = "None"
scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGB"
scene.render.threads_mode = "FIXED"; scene.render.threads = 8
world = bpy.data.worlds.new("W"); scene.world = world; world.use_nodes = True
bg = world.node_tree.nodes.get("Background"); bg.inputs[0].default_value = (0.16, 0.18, 0.23, 1.0); bg.inputs[1].default_value = 0.9


def add_sun(name, d, energy):
    data = bpy.data.lights.new(name, "SUN"); data.energy = energy; data.angle = math.radians(20)
    o = bpy.data.objects.new(name, data); scene.collection.objects.link(o)
    o.rotation_euler = Vector((0, 0, -1)).rotation_difference(Vector(d).normalized()).to_euler()


add_sun("KeyFront", (0.35, 0.7, -0.8), 2.6); add_sun("FillFront", (-0.5, 0.6, -0.3), 1.0)
add_sun("KeyBack", (-0.3, -0.7, -0.8), 1.8); add_sun("FillBack", (0.5, -0.6, -0.2), 0.8)
camdata = bpy.data.cameras.new("Cam"); camdata.type = "ORTHO"
cam = bpy.data.objects.new("Cam", camdata); scene.collection.objects.link(cam); scene.camera = cam


def region_center_scale(coll_name):
    coll = bpy.data.collections.get(coll_name)
    if coll is None:
        return None, None
    objs = [o for o in coll.all_objects if o.type == "MESH"]
    if not objs:
        return None, None
    vv = []
    for o in objs:
        mw = o.matrix_world
        vv.extend([mw @ v.co for v in o.data.vertices])
    arr = np.array([tuple(v) for v in vv])
    lo, hi = arr.min(0), arr.max(0)
    center = Vector(((lo[0] + hi[0]) * 0.5, (lo[1] + hi[1]) * 0.5, (lo[2] + hi[2]) * 0.5))
    ext = float(np.max(hi - lo))
    return center, max(ext * 2.3, 0.18 * H)


pose = ARGS.get("shot", ARGS.get("pose", "front"))
zmid = 0.5 * (zmin + zmax)
s3 = H / 1.92
if pose == "back":
    target = Vector((0.0, 0.0, zmid)); offset = Vector((-0.35, 5.8, 0.10 * s3)); ortho = 1.12 * H
elif pose == "three_quarter":
    target = Vector((0.0, 0.0, zmid)); offset = Vector((2.0 * s3, -5.6 * s3, 0.35 * s3)); ortho = 1.14 * H
elif pose == "face":
    target = Vector((0.0, 0.0, zmin + 0.875 * H)); offset = Vector((0.65, -5.0, 0.22)); ortho = 0.36 * H
elif pose in ("hands", "hand_left", "hand_right"):
    key = "hand_right_mod" if pose == "hand_right" else "hand_left_mod"
    center, size = region_center_scale(key)
    if center is None:
        center, size = Vector((0.0, 0.0, zmin + 0.60 * H)), 0.35 * H
    target = center; offset = Vector((0.45, -1.9, 4.6)); ortho = size
elif pose == "hands_wide":
    target = Vector((0.0, 0.0, zmin + 0.62 * H)); offset = Vector((0.0, -6.0, 0.10)); ortho = 0.90 * H
else:
    target = Vector((0.0, 0.0, zmid)); offset = Vector((0.0, -6.0, 0.04 * s3)); ortho = 1.10 * H
cam.location = target + offset
cam.rotation_euler = (-Vector(offset)).to_track_quat("-Z", "Y").to_euler()
cam.data.ortho_scale = ortho
scene.render.resolution_x = int(ARGS.get("width", 900)); scene.render.resolution_y = int(ARGS.get("height", 1200))
scene.render.resolution_percentage = 100
scene.render.filepath = str(OUT)
bpy.ops.render.render(write_still=True)
audit["shot"] = pose; audit["out"] = str(OUT); audit["ortho_scale"] = ortho
if ARGS.get("audit_json"):
    Path(ARGS["audit_json"]).write_text(json.dumps(audit, ensure_ascii=False, indent=2), "utf-8")
print("[re6.render] rendered", OUT)
