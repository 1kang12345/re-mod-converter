"""Blender script: render a readback-extracted RE6 body (+ optional 17-bone hand mods) with atlas textures.

Uses the same clean single-sided loading approach as the RC3 studio: parse .mod, strip the duplicated
back-face half, rebuild armature + mesh objects through the RE6 Model Editor Blender importer.

Usage: blender -b --python-exit-code 1 -P toolkit/re6/render_studio.py -- <args.json>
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
    return model.Part(p.name, p.pos[:k], p.faces[:h], nrm=p.nrm[:k], uvs=[p.uvs[0][:k]], ids=p.ids[:k], w=p.w[:k])


bpy.ops.wm.read_homefile(use_empty=True)
scene = bpy.context.scene
for o in list(scene.objects):
    bpy.data.objects.remove(o, do_unlink=True)


def load_model(blob_path, name, coll, mat):
    blob = Path(blob_path).read_bytes()
    m = mod211.Mod211.parse(blob)
    assert not validate.validate(m), validate.validate(m)
    doc = model.from_mod(m)
    arm, bnames = importer.create_armature(doc, name, coll, "OCTAHEDRAL", 4.0)
    arm.show_in_front = False
    cnt = 0
    for j, p in enumerate(doc.parts):
        part = first_half(p)
        obj = importer.create_mesh_object(part, f"{name}_{j}", bnames, arm, mat, coll, None)
        assert obj.data.has_custom_normals
        cnt += len(part.faces)
    return m, doc, arm, cnt


for key, mat_key in (("body_mod", "body_tex"), ("hand_left_mod", "hand_tex"), ("hand_right_mod", "hand_tex")):
    p = ARGS.get(key)
    if not p:
        continue
    coll = bpy.data.collections.new(key)
    scene.collection.children.link(coll)
    mat = make_material(Path(p).stem + "_mat", ARGS[mat_key])
    m, doc, arm, tris = load_model(p, key, coll, mat)
    print(f"[re6.render] loaded {key}: bones={len(doc.bones)} parts={len(doc.parts)} tris={tris}")

meshes = [o for o in scene.objects if o.type == "MESH"]
pts = []
for o in meshes:
    mw = o.matrix_world
    vs = list(o.data.vertices); step = max(1, len(vs) // 500)
    pts.append(np.array([tuple(mw @ v.co) for v in vs[::step]]))
P = np.concatenate(pts, axis=0)
zmin, zmax = float(P[:, 2].min()), float(P[:, 2].max())
H = max(zmax - zmin, 1e-3)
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
zmid = 0.5 * (zmin + zmax)
pose = ARGS.get("pose", "front")
s3 = H / 1.92
offset = (2.0 * s3, -5.6 * s3, 0.35 * s3) if pose == "three_quarter" else (0.0, -6.0, 0.04 * s3)
target = Vector((0.0, 0.0, zmid))
cam.location = target + Vector(offset)
cam.rotation_euler = (-Vector(offset)).to_track_quat("-Z", "Y").to_euler()
cam.data.ortho_scale = 1.10 * H
scene.render.resolution_x = int(ARGS.get("width", 900)); scene.render.resolution_y = int(ARGS.get("height", 1200))
scene.render.resolution_percentage = 100
scene.render.filepath = str(OUT)
bpy.ops.render.render(write_still=True)
print("[re6.render] rendered", OUT)
