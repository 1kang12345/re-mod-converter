"""Master package (RE6 MOD zip or extracted arc dir) access helpers."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from .re6core import load_core


def extract_master_arcs(master_path, out_dir):
    """Extract every `.arc` member of a RE6 master zip into out_dir; returns {name: path}."""
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    master_path = Path(master_path)
    arcs = {}
    if master_path.is_dir():
        for p in sorted(master_path.rglob("*.arc")):
            dst = out / p.name
            if not dst.exists() or dst.stat().st_size != p.stat().st_size:
                shutil.copyfile(p, dst)
            arcs[p.name] = dst
    else:
        with zipfile.ZipFile(master_path) as z:
            for n in z.namelist():
                if n.lower().endswith(".arc"):
                    name = Path(n).name
                    dst = out / name
                    data = z.read(n)
                    dst.write_bytes(data)
                    arcs[name] = dst
    if not arcs:
        raise RuntimeError(f"no .arc entries found in master {master_path}")
    return arcs


def arc_entries(path):
    core = load_core()
    return core["arc"].read_table(path)


def read_entry(arc_path, tail=None):
    """Read the entry whose name ends with `tail` (or the sole .mod if tail is None)."""
    core = load_core(); arc = core["arc"]
    rows = arc.read_table(arc_path)
    matches = []
    for row in rows:
        name, rest = row[0], row[1:]
        if tail is None:
            matches.append((name, rest))
        elif name.lower().endswith("/" + tail.lower()) or name.lower() == tail.lower():
            matches.append((name, rest))
    if len(matches) != 1:
        raise RuntimeError(f"{arc_path}: expected 1 entry matching {tail!r}, found {len(matches)}")
    name, rest = matches[0]
    return name, arc.read_entry(arc_path, *rest)


def arc_names(arc_path):
    return [r[0] for r in arc_entries(arc_path)]


def find_body_arc_and_mod(arcs):
    """Return (arc_name, arc_path, mod_member_name, mod_blob) of the master 51-bone body."""
    core = load_core(); mod211 = core["mod211"]
    for name, path in sorted(arcs.items()):
        low = name.lower()
        if "hand" in low or "tex" in low:
            continue
        try:
            rows = arc_entries(path)
        except Exception:
            continue
        for row in rows:
            nm = row[0]
            if not nm.lower().endswith(".mod"):
                continue
            try:
                blob = core["arc"].read_entry(path, *row[1:])
                m = mod211.Mod211.parse(blob)
            except Exception:
                continue
            if m.boneCount == 51:
                return name, path, nm, blob
    raise RuntimeError("no 51-bone body .mod found in master arcs")


def find_hand_templates(arcs):
    """Locate 17-bone hand templates in extracted master arcs (prefer Europe region)."""
    core = load_core(); mod211 = core["mod211"]
    regions = ["europe", "asia", "monitor", "snow", ""]
    out = {}
    for side, token in (("L", "handleft"), ("R", "handright")):
        cands = [(n, p) for n, p in arcs.items() if token in n.lower()]
        if not cands:
            raise RuntimeError(f"master has no hand arc for side {side}")
        def rank(item):
            low = item[0].lower()
            for i, r in enumerate(regions):
                if r and r in low:
                    return i
            return len(regions)
        cands.sort(key=rank)
        name, path = cands[0]
        rows = arc_entries(path)
        mod_row = next(r for r in rows if r[0].lower().endswith(".mod"))
        mod_blob = core["arc"].read_entry(path, *mod_row[1:])
        m = mod211.Mod211.parse(mod_blob)
        if m.boneCount != 17:
            raise RuntimeError(f"hand template {name} has {m.boneCount} bones, expected 17")
        out[side] = dict(arc_name=name, arc_path=path, mod_name=mod_row[0], mod_blob=mod_blob,
                         mod211=m)
    return out
