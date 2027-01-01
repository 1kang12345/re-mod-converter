"""RE4R character slot path resolution (shared by pipeline, Blender helpers and audits).

Slot directory names follow the retail convention ``ch/chaN/chaN00`` where the mesh /
MDF / chain filenames use ``chaN00_00`` (body), ``chaN00_10`` (face) and ``chaN00_20``
(hair).  Nothing here changes the existing Leon (``cha0``) behaviour: ``cha0`` is the
default when no target/master information is supplied.
"""
from __future__ import annotations

import re
from pathlib import Path

SLOT_BY_TARGET = {
    "leon": "cha0", "ashley": "cha1", "luis": "cha2", "ada": "cha3",
    "krauser": "cha4", "hunk": "cha5", "wesker": "cha6",
}
TARGET_ALIASES = {
    "里昂": "leon", "阿什莉": "ashley", "艾达": "ada", "路易斯": "luis",
    "克劳萨": "krauser", "汉克": "hunk", "威斯克": "wesker",
}
KIND_SUB = {"body": "00", "face": "10", "hair": "20"}
MESH_VERSION = "221108797"
MDF_VERSION = "32"
CHAIN_VERSION = "53"


def normalize_target(target):
    key = str(target or "").strip().lower()
    return TARGET_ALIASES.get(key, key)


def normalize_slot(value, default=None):
    """Map target name or slot identifier to ``chaN``."""
    if value is None:
        if default is not None:
            return default
        raise ValueError("cannot resolve RE4R slot from None")
    raw = str(value).strip().lower()
    norm = normalize_target(raw)
    if norm in SLOT_BY_TARGET:
        return SLOT_BY_TARGET[norm]
    m = re.fullmatch(r"cha([0-6])", raw)
    if m:
        return f"cha{m.group(1)}"
    m = re.fullmatch(r"cha([0-6])00", raw)
    if m:
        return f"cha{m.group(1)}"
    if default is not None:
        return default
    raise ValueError(f"unsupported RE4R target/slot: {value!r}")


def slot_base(slot):
    slot = normalize_slot(slot)
    return f"{slot}00"


def _version_suffix(kind, version=None):
    if kind == "mesh":
        return f".mesh.{version or MESH_VERSION}"
    if kind == "mdf":
        return f".mdf2.{version or MDF_VERSION}"
    if kind == "chain":
        return f".chain.{version or CHAIN_VERSION}"
    raise ValueError(kind)


def rel_path(slot, sub, kind, version=None):
    """Relative native path under ``natives/STM`` for one character component."""
    slot = normalize_slot(slot)
    base = slot_base(slot)
    if kind == "chain":
        return (f"natives/STM/_Chainsaw/Character/ch/{slot}/{base}_{sub}.chain.{version or CHAIN_VERSION}")
    if kind == "mesh":
        return f"natives/STM/_Chainsaw/Character/ch/{slot}/{base}/{sub}/{base}_{sub}.mesh.{version or MESH_VERSION}"
    if kind == "mdf":
        return f"natives/STM/_Chainsaw/Character/ch/{slot}/{base}/{sub}/{base}_{sub}.mdf2.{version or MDF_VERSION}"
    raise ValueError(kind)


def mesh_rel(slot, kind, version=None):
    return rel_path(slot, KIND_SUB[kind], "mesh", version=version)


def mdf_rel(slot, kind, version=None):
    return rel_path(slot, KIND_SUB[kind], "mdf", version=version)


def chain_rel(slot, kind="body", version=None):
    sub = "20" if kind == "hair" else "00"
    return rel_path(slot, sub, "chain", version=version)


def chain_canonical(slot, kind="body"):
    """Filename stem used inside prepared chain_out (e.g. cha300_00 / cha300_20)."""
    slot = normalize_slot(slot)
    return f"{slot}00_{'20' if kind == 'hair' else '00'}"


def classify_slot(slot_dir, sub, slot):
    """Classify a master native mesh/MDF slot path for target ``slot``."""
    slot = normalize_slot(slot)
    base = slot_base(slot)
    if sub == "00" and slot_dir in {f"{base}", f"{base[:-1]}1", f"{base[:-1]}2", f"{base[:-1]}3"}:
        return "body"
    if (slot_dir == base and sub in ("10", "13")) or (slot_dir == base[:-1] + "5" and sub == "10"):
        return "face"
    if slot_dir == base and sub == "20":
        return "hair"
    return None


def detect_slots(master_main):
    """Detect character slot directories present in an extracted master tree."""
    root = Path(master_main)
    found = set()
    if not root.is_dir():
        return found
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        parts = p.parts
        if "Character" in parts and "ch" in parts:
            i = parts.index("ch")
            if i + 1 < len(parts) and re.fullmatch(r"cha[0-6]", parts[i + 1]):
                found.add(parts[i + 1])
    return found


def resolve_slot(target, master_main=None, default=None):
    """Resolve target slot from target name and the actual extracted master tree.

    * explicit ``chaN`` target always wins when it exists in the master (or no master given);
    * known character targets use the retail slot map, verified against the master;
    * if only one character slot exists in the master, it is selected automatically.
    """
    raw = str(target).strip().lower() if target is not None else ""
    norm = normalize_target(raw)
    if re.fullmatch(r"cha[0-6](00)?", raw):
        want = normalize_slot(raw)
    elif norm in SLOT_BY_TARGET:
        want = SLOT_BY_TARGET[norm]
    else:
        want = default
    found = detect_slots(master_main) if master_main else set()
    if want:
        if not found or want in found:
            return want
        raise RuntimeError(
            f"target={target!r} maps to slot {want}, but master only contains slots {sorted(found)}")
    if len(found) == 1:
        return next(iter(found))
    if default:
        return normalize_slot(default)
    raise RuntimeError(f"could not resolve RE4R character slot for target={target!r}; master slots={sorted(found)}")
