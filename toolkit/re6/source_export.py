"""Generic PMX -> source.npz / source.json exporter (runs inside Blender with MMD Tools).

Usage (from the repository root)::

    blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- <model.pmx> <out_dir>

Outputs in ``<out_dir>``:

- ``source.json`` — model name/credit, per-material records (name, texture file,
  diffuse, two-sided flag, triangle range, UV/space bounds) and per-bone records
  (index, name, parent, position, weighted vertex hits, weight mass).
- ``source.npz`` — ``v, n, uv, faces, ids, weights``: vertices/normals with MMD
  coordinates mirrored to ``[x, y, -z]``; faces re-oriented to agree with vertex
  normals; up to 4 bone ids/weights per vertex (BDEF1/2/4, SDEF), weights
  normalised. No welding, no IK, no physics, no morphs.

This module only runs inside Blender (``bpy`` + the MMD Tools extension); the
rest of the toolkit is plain Python.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from bl_ext.user_default.mmd_tools.core import pmx


def export_pmx(pmx_path, out_dir):
    pmx_path = Path(pmx_path).resolve()
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    p = pmx.load(str(pmx_path))
    n_vertices = len(p.vertices)
    data = dict(
        name=p.name, name_e=p.name_e, credit=p.comment, credit_e=p.comment_e,
        materials=[], bones=[],
    )
    v = np.array([x.co for x in p.vertices]) * [1, 1, -1]
    n = np.array([x.normal for x in p.vertices]) * [1, 1, -1]
    uv = np.array([x.uv for x in p.vertices])
    faces = np.array(p.faces)
    # Re-orient faces so the majority agrees with the authored vertex normals.
    d = np.cross(v[faces[:, 1]] - v[faces[:, 0]], v[faces[:, 2]] - v[faces[:, 0]])
    if np.sum(np.sum(d * n[faces].mean(1), axis=1) > 0) < len(faces) / 2:
        faces = faces[:, ::-1]
    weights = np.zeros((n_vertices, 4))
    ids = np.zeros_like(weights, dtype=np.int32)
    for i, x in enumerate(p.vertices):
        w = x.weight
        if w.type == 0:      # BDEF1
            ws = [1]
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
    start = 0
    for a in p.materials:
        end = start + a.vertex_count // 3
        ix = np.unique(faces[start:end])
        data['materials'].append(dict(
            name=a.name,
            tex=Path(p.textures[a.texture].path).name if a.texture != -1 else None,
            diffuse=list(a.diffuse),
            two_sided=a.is_double_sided,
            start=start, end=end, n=len(ix),
            uv=[uv[ix].min(0).tolist(), uv[ix].max(0).tolist()],
            box=[v[ix].min(0).tolist(), v[ix].max(0).tolist()],
        ))
        start = end
    if start != len(faces):
        raise ValueError(f"material face ranges cover {start} of {len(faces)} triangles")
    for i, b in enumerate(p.bones):
        data['bones'].append(dict(
            index=i, name=b.name, parent=b.parent,
            p=(np.array(b.location) * [1, 1, -1]).tolist(),
            hits=int(((ids == i) & (weights > 0)).sum()),
            mass=float(weights[ids == i].sum()),
        ))
    (out / 'source.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf8')
    np.savez(out / 'source.npz', v=v, n=n, uv=uv, faces=faces, ids=ids, weights=weights)
    weighted = sum(1 for b in data['bones'] if b['hits'] > 0)
    print(f"[source_export] {pmx_path.name}: {n_vertices} vertices, {len(faces)} triangles, "
          f"{len(data['materials'])} materials, {len(data['bones'])} bones ({weighted} weighted) -> {out}")


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) < 2:
        raise SystemExit(
            'usage: blender -b --python-exit-code 1 -P toolkit/re6/source_export.py -- <model.pmx> <out_dir>'
        )
    export_pmx(argv[0], argv[1])
