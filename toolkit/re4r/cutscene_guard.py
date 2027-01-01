"""Generate the optional generic RE4R cutscene-guard Fluffy addon.

Upgraded with automatic mesh-measured 8-point sole probes (2 Foot + 2 Toe per side in
bone-local coordinates) and per-cutscene lift locking to eliminate camera-cut bounce.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "cutscene_guard_generic.lua"

DEFAULT_SOLE_PROBES = {
    "L": {
        "foot": [[0.0, -0.089, -0.061], [0.0, -0.089, 0.008]],
        "toe": [[0.0, -0.028, 0.009], [0.0, -0.021, 0.081]],
    },
    "R": {
        "foot": [[0.0, -0.089, -0.061], [0.0, -0.089, 0.008]],
        "toe": [[0.0, -0.028, 0.009], [0.0, -0.021, 0.081]],
    },
}


def compute_foot_sole_probes(
    verts_world: np.ndarray,
    weights: np.ndarray,
    bone_names: List[str],
    template_bones: List[dict],
) -> dict:
    """Measure 8 sole contact probe points (2 Foot + 2 Toe per side) in bone-local coords.

    For each side (L/R) and bone (Foot/Toe), collects vertices weighted >= 0.35 to that
    bone, takes the bottom-most sole vertices (within 12 mm of the lowest Y), and picks the
    rear-most (min Z) and front-most (max Z) contact points relative to the bone's world
    position. Falls back cleanly to defaults if a bone has no weighted vertices.
    """
    pos = np.asarray(verts_world, dtype=np.float64)
    W = np.asarray(weights, dtype=np.float64)
    name_to_col = {str(n): i for i, n in enumerate(bone_names)}
    bone_pos = {str(b["name"]): np.asarray(b["p"], dtype=np.float64) for b in template_bones}

    out: Dict[str, Dict[str, List[List[float]]]] = {}
    measured_sides = 0
    for side in ("L", "R"):
        side_out: Dict[str, List[List[float]]] = {}
        side_ok = True
        for kind, bname in (("foot", f"{side}_Foot"), ("toe", f"{side}_Toe")):
            col = name_to_col.get(bname)
            bp = bone_pos.get(bname)
            if col is None or bp is None:
                side_out[kind] = [list(pt) for pt in DEFAULT_SOLE_PROBES[side][kind]]
                side_ok = False
                continue
            mask = W[:, col] >= 0.35
            if not np.any(mask):
                mask = W[:, col] > 0.05
            # Reject stray non-foot cloth/ribbon vertices far above/away from the foot/toe joint
            if np.any(mask):
                rel = pos - bp
                plausible = (
                    (rel[:, 1] >= -0.25) & (rel[:, 1] <= 0.08)
                    & (np.abs(rel[:, 0]) <= 0.25) & (np.abs(rel[:, 2]) <= 0.35)
                )
                mask = mask & plausible
            if not np.any(mask):
                side_out[kind] = [list(pt) for pt in DEFAULT_SOLE_PROBES[side][kind]]
                side_ok = False
                continue
            pts = pos[mask]
            y_min = float(pts[:, 1].min())
            sole_pts = pts[pts[:, 1] <= y_min + 0.012]
            if len(sole_pts) < 2:
                sole_pts = pts
            # Rear-most (heel/ball-back) and front-most (arch/toe-tip) contact points
            i_rear = int(np.argmin(sole_pts[:, 2]))
            i_front = int(np.argmax(sole_pts[:, 2]))
            p_rear = (sole_pts[i_rear] - bp).tolist()
            p_front = (sole_pts[i_front] - bp).tolist()
            side_out[kind] = [
                [round(float(x), 5) for x in p_rear],
                [round(float(x), 5) for x in p_front],
            ]
        out[side] = side_out
        if side_ok:
            measured_sides += 1

    return dict(probes=out, measured_sides=measured_sides)


def _format_sole_probes_lua(probes: dict) -> str:
    def fmt_pair(pair):
        return ", ".join(f"{{ {p[0]:.5f}, {p[1]:.5f}, {p[2]:.5f} }}" for p in pair)
    lines = ["{"]
    for side in ("L", "R"):
        s = probes[side]
        lines.append(f"        {side} = {{")
        lines.append(f"            foot = {{ {fmt_pair(s['foot'])} }},")
        lines.append(f"            toe  = {{ {fmt_pair(s['toe'])} }},")
        lines.append("        },")
    lines.append("    }")
    return "\n".join(lines)


def _set_cfg_value(cfg: str, key: str, literal: str) -> str:
    pat = re.compile(r"(\b" + re.escape(key) + r"\s*=\s*)([^,\n]+)(,)")
    new, n = pat.subn(lambda m: m.group(1) + literal + m.group(3), cfg, count=1)
    if n != 1:
        raise RuntimeError(f"cutscene guard template CFG key {key!r} not found")
    return new


def _replace_sole_probes(cfg: str, probes: dict) -> str:
    pat = re.compile(r"(\bsoleProbes\s*=\s*)\{.*?\n    \}(,)", flags=re.S)
    block = _format_sole_probes_lua(probes)
    new, n = pat.subn(lambda m: m.group(1) + block + m.group(2), cfg, count=1)
    if n != 1:
        raise RuntimeError("cutscene guard template CFG block 'soleProbes' not found")
    return new


def _adapt_lua(
    template_text: str,
    log_tag: str,
    enable_neck: bool,
    enable_foot: bool,
    height_scale: float = 1.0,
    sole_probes: Optional[dict] = None,
    lock_per_cutscene: bool = True,
    marker_bone: Optional[str] = None,
) -> str:
    m = re.search(r"local CFG = \{.*?\n\}\n", template_text, flags=re.S)
    if not m:
        raise RuntimeError("cutscene guard template: CFG block not found")
    cfg = m.group(0)
    cfg = _set_cfg_value(cfg, "logTag", f'"{log_tag}"')
    cfg = _set_cfg_value(cfg, "enableNeck", "true" if enable_neck else "false")
    cfg = _set_cfg_value(cfg, "enableFootLift", "true" if enable_foot else "false")
    cfg = _set_cfg_value(cfg, "neckScale", f"{float(height_scale):.4f}")
    cfg = _set_cfg_value(cfg, "lockPerCutscene", "true" if lock_per_cutscene else "false")
    if marker_bone:
        cfg = _set_cfg_value(cfg, "marker", f'"{marker_bone}"')
    if sole_probes:
        cfg = _replace_sole_probes(cfg, sole_probes)
    out = template_text[:m.start()] + cfg + template_text[m.end():]
    header = (
        f"-- Generated RE4R cutscene guard script: {log_tag}\n"
        f"-- Auto-calibrated from converted mesh geometry; requires REFramework.\n"
    )
    return header + out


def write_cutscene_guard_addon(
    component_dir,
    name: str,
    version: str,
    author: str,
    preview_bytes: bytes,
    physics_plan=None,
    height_scale: float = 1.0,
    sole_probes: Optional[dict] = None,
    lock_per_cutscene: bool = True,
    marker_bone: Optional[str] = None,
):
    """Create the Fluffy addon directory with modinfo.ini + preview + two Lua scripts."""
    d = Path(component_dir)
    d.mkdir(parents=True, exist_ok=True)
    auto = d / "reframework" / "autorun"
    auto.mkdir(parents=True, exist_ok=True)
    template = TEMPLATE_PATH.read_text("utf-8")
    probes_map = None
    if sole_probes:
        probes_map = sole_probes.get("probes", sole_probes)
    neck_lua = _adapt_lua(
        template, "[RE4R Cutscene Neck]", True, False, height_scale,
        sole_probes=probes_map, lock_per_cutscene=lock_per_cutscene, marker_bone=marker_bone,
    )
    feet_lua = _adapt_lua(
        template, "[RE4R Cutscene Feet]", False, True, height_scale,
        sole_probes=probes_map, lock_per_cutscene=lock_per_cutscene, marker_bone=marker_bone,
    )
    (auto / "Cutscene_Neck.lua").write_text(neck_lua, "utf-8")
    (auto / "Cutscene_Feet.lua").write_text(feet_lua, "utf-8")
    (d / "preview.png").write_bytes(preview_bytes)
    desc = (
        "Auto-calibrated cutscene protection addon: Cutscene_Neck (neck clamp) + "
        "Cutscene_Feet (8-point mesh sole probe lift). Requires REFramework and the main mod."
    )
    (d / "modinfo.ini").write_text("\n".join([
        f"name={name} (Cutscene Guard)", f"version={version}", f"description={desc}",
        "screenshot=preview.png", f"author={author}", "category=character",
        f"addonfor={name}", "",
    ]), encoding="utf-8")
    return dict(
        component=name + " (Cutscene Guard)",
        files=[
            "modinfo.ini",
            "preview.png",
            "reframework/autorun/Cutscene_Neck.lua",
            "reframework/autorun/Cutscene_Feet.lua",
        ],
        has_measured_probes=bool(probes_map),
        lock_per_cutscene=bool(lock_per_cutscene),
    )
