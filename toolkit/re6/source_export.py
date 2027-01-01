"""Generic PMX -> source.npz / source.json exporter (runs inside Blender with MMD Tools).

Usage (from the repository root)::

    blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- <model.pmx> <out_dir>

Outputs in ``<out_dir>``:

- ``source.json`` -- model name/credit, per-material records (name, texture file + absolute
  path, diffuse, alpha, two-sided flag, triangle range, UV/space bounds) and per-bone records
  (index, name, parent, position, weighted vertex hits, weight mass).
- ``source.npz`` -- ``v, n, uv, faces, ids, weights``: vertices/normals with MMD
  coordinates mirrored to ``[x, y, -z]``; faces re-oriented to agree with vertex
  normals; up to 4 bone ids/weights per vertex (BDEF1/2/4, SDEF), weights
  normalised. No welding, no IK, no physics, no morphs.

The NPZ layout is identical to the upstream ``re-mod-converter`` exporter; the JSON is a
superset (adds texture_abs, alpha, triangle_count) so downstream code can stay generic.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np


def _load_pmx_module():
    import addon_utils
    try:
        addon_utils.enable("bl_ext.user_default.mmd_tools", default_set=True)
    except Exception:
        pass
    from bl_ext.user_default.mmd_tools.core import pmx
    return pmx


def export_pmx(pmx_path, out_dir):
    pmx = _load_pmx_module()
    pmx_path = Path(pmx_path).resolve()
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    p = pmx.load(str(pmx_path))
    n_vertices = len(p.vertices)
    data = dict(
        name=p.name, name_e=p.name_e, credit=p.comment, credit_e=p.comment_e,
        pmx_path=str(pmx_path), sha256=hashlib.sha256(pmx_path.read_bytes()).hexdigest(),
        vertex_count=n_vertices, triangle_count=len(p.faces),
        materials=[], bones=[], textures=[],
    )
    v = np.array([x.co for x in p.vertices], dtype=np.float64) * [1, 1, -1]
    n = np.array([x.normal for x in p.vertices], dtype=np.float64) * [1, 1, -1]
    uv = np.array([x.uv for x in p.vertices], dtype=np.float64)
    faces = np.array(p.faces, dtype=np.int64)
    # Re-orient faces so the majority agrees with the authored vertex normals.
    d = np.cross(v[faces[:, 1]] - v[faces[:, 0]], v[faces[:, 2]] - v[faces[:, 0]])
    if np.sum(np.sum(d * n[faces].mean(1), axis=1) > 0) < len(faces) / 2:
        faces = faces[:, ::-1]
    weights = np.zeros((n_vertices, 4), dtype=np.float64)
    ids = np.zeros((n_vertices, 4), dtype=np.int64)
    for i, x in enumerate(p.vertices):
        w = x.weight
        if w.type == 0:      # BDEF1
            ws = [1.0]
        elif w.type == 1:    # BDEF2
            ws = [w.weights[0], 1 - w.weights[0]]
        elif w.type == 2:    # BDEF4
            ws = list(w.weights)
        elif w.type == 3:    # SDEF -> same two-bone weights for static skinning
            ws = [w.weights.weight, 1 - w.weights.weight]
        else:
            raise ValueError(f"unsupported PMX weight type {w.type} at vertex {i}")
        for j, (b, z) in enumerate(zip(w.bones, ws)):
            if z > 0:
                if not 0 <= b < len(p.bones):
                    raise ValueError(f"bone index out of range at vertex {i}: {b}")
                weights[i, j] = z
                ids[i, j] = b
    if np.min(weights.sum(1)) <= 0:
        raise ValueError("some vertices have no skin weight")
    weights = weights / weights.sum(1, keepdims=True)

    tex_paths = []
    for t in p.textures:
        tp = Path(str(t.path))
        if not tp.is_absolute():
            tp = (pmx_path.parent / tp)
        tex_paths.append(str(tp))
        data["textures"].append(dict(index=len(data["textures"]), path=str(t.path), abs=str(tp)))

    start = 0
    for a in p.materials:
        end = start + int(a.vertex_count) // 3
        ix = np.unique(faces[start:end]) if end > start else np.array([], dtype=np.int64)
        tp = tex_paths[a.texture] if a.texture != -1 else None
        data["materials"].append(dict(
            index=len(data["materials"]), name=a.name, name_e=a.name_e,
            tex=Path(tp).name if tp else None, texture_abs=tp,
            texture_index=int(a.texture), diffuse=[float(x) for x in a.diffuse],
            alpha=float(a.diffuse[3]) if len(a.diffuse) > 3 else 1.0,
            two_sided=bool(a.is_double_sided),
            start=int(start), end=int(end), triangle_count=int(end - start),
            face_start=int(start), face_count=int(end - start),
            n=int(len(ix)),
            uv=[uv[ix].min(0).tolist(), uv[ix].max(0).tolist()] if len(ix) else [[0, 0], [0, 0]],
            box=[v[ix].min(0).tolist(), v[ix].max(0).tolist()] if len(ix) else [[0, 0, 0], [0, 0, 0]],
        ))
        start = end
    if start != len(faces):
        raise ValueError(f"material face ranges cover {start} of {len(faces)} triangles")

    for i, b in enumerate(p.bones):
        data["bones"].append(dict(
            index=i, name=b.name, name_e=b.name_e, parent=int(b.parent),
            p=(np.array(b.location, dtype=np.float64) * [1, 1, -1]).tolist(),
            hits=int(((ids == i) & (weights > 0)).sum()),
            mass=float(weights[ids == i].sum()),
        ))
    (out / "source.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
    np.savez(out / "source.npz", v=v, n=n, uv=uv, faces=faces, ids=ids, weights=weights)
    weighted = sum(1 for b in data["bones"] if b["hits"] > 0)
    print(f"[source_export] {pmx_path.name}: {n_vertices} vertices, {len(faces)} triangles, "
          f"{len(data['materials'])} materials, {len(data['bones'])} bones ({weighted} weighted) -> {out}")


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) < 2:
        raise SystemExit(
            "usage: blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- <model.pmx> <out_dir>"
        )
    export_pmx(argv[0], argv[1])
