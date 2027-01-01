"""Generate the optional generic RE4R cutscene-guard Fluffy addon.

The addon bundles two standalone REFramework autorun scripts adapted from the generic
cutscene guard template: ``Cutscene_Neck.lua`` (neck joint clamp) and
``Cutscene_Feet.lua`` (foot-sole lift). Tune via the CFG block in each script.
"""
from __future__ import annotations

import re
from pathlib import Path

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "cutscene_guard_generic.lua"


def _set_cfg_value(cfg: str, key: str, literal: str) -> str:
    pat = re.compile(r"(\b" + re.escape(key) + r"\s*=\s*)([^,\n]+)(,)")
    new, n = pat.subn(lambda m: m.group(1) + literal + m.group(3), cfg, count=1)
    if n != 1:
        raise RuntimeError(f"cutscene guard template CFG key {key!r} not found")
    return new


def _adapt_lua(template_text: str, log_tag: str, enable_neck: bool, enable_foot: bool,
               height_scale: float = 1.0) -> str:
    m = re.search(r"local CFG = \{.*?\n\}\n", template_text, flags=re.S)
    if not m:
        raise RuntimeError("cutscene guard template: CFG block not found")
    cfg = m.group(0)
    cfg = _set_cfg_value(cfg, "logTag", f'"{log_tag}"')
    cfg = _set_cfg_value(cfg, "enableNeck", "true" if enable_neck else "false")
    cfg = _set_cfg_value(cfg, "enableFootLift", "true" if enable_foot else "false")
    cfg = _set_cfg_value(cfg, "neckScale", f"{float(height_scale):.4f}")
    out = template_text[:m.start()] + cfg + template_text[m.end():]
    header = (f"-- Generated RE4R cutscene guard script: {log_tag}\n"
              f"-- Adapted from the generic Cutscene Guard template; requires REFramework.\n")
    return header + out


def write_cutscene_guard_addon(component_dir, name: str, version: str, author: str,
                               preview_bytes: bytes, physics_plan=None, height_scale: float = 1.0):
    """Create the Fluffy addon directory with modinfo.ini + preview + two Lua scripts."""
    d = Path(component_dir)
    d.mkdir(parents=True, exist_ok=True)
    auto = d / "reframework" / "autorun"
    auto.mkdir(parents=True, exist_ok=True)
    template = TEMPLATE_PATH.read_text("utf-8")
    neck_lua = _adapt_lua(template, "[RE4R Cutscene Neck]", True, False, height_scale)
    feet_lua = _adapt_lua(template, "[RE4R Cutscene Feet]", False, True, height_scale)
    (auto / "Cutscene_Neck.lua").write_text(neck_lua, "utf-8")
    (auto / "Cutscene_Feet.lua").write_text(feet_lua, "utf-8")
    (d / "preview.png").write_bytes(preview_bytes)
    desc = ("Generic cutscene protection addon: Cutscene_Neck (neck clamp) + "
            "Cutscene_Feet (foot-sole lift). Requires REFramework and the main mod.")
    (d / "modinfo.ini").write_text("\n".join([
        f"name={name} (Cutscene Guard)", f"version={version}", f"description={desc}",
        "screenshot=preview.png", f"author={author}", "category=character",
        f"addonfor={name}", ""]), encoding="utf-8")
    return dict(component=name + " (Cutscene Guard)",
                files=["modinfo.ini", "preview.png",
                       "reframework/autorun/Cutscene_Neck.lua",
                       "reframework/autorun/Cutscene_Feet.lua"])
