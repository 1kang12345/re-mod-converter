"""Thin wrapper around the read-only `re6-mod-assistant` CLI (plan / verify / inspect)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from .common.io_utils import ASSISTANT_CLI, ensure_dir, run

TARGET_ALIASES = {
    "re6": {"里昂": "leon", "海伦娜": "helena", "克里斯": "chris", "皮尔斯": "piers", "杰克": "jake",
            "雪莉": "sherry", "艾达": "ada", "特工": "agent"},
    "re4r": {"里昂": "leon", "阿什莉": "ashley", "艾达": "ada", "路易斯": "luis", "克劳萨": "krauser",
             "汉克": "hunk", "威斯克": "wesker"},
}


def _find_presets(obj):
    found = []
    if isinstance(obj, dict):
        for v in obj.values():
            found.extend(_find_presets(v))
    elif isinstance(obj, list):
        for v in obj:
            found.extend(_find_presets(v))
    elif isinstance(obj, str) and obj.lower().endswith(".json"):
        p = Path(obj)
        if p.is_file():
            try:
                d = json.loads(p.read_text("utf-8"))
                if isinstance(d, dict) and "directMap" in d and "foldToAncestorMap" in d:
                    found.append(str(p))
            except Exception:
                pass
    return found


def make_plan(source_pmx, target, game="re6", master=None, out_dir=None, log_path=None):
    """Run `plan --write-preset --json`; returns (preset_dict, preset_path, plan_json)."""
    cmd = ["node", str(ASSISTANT_CLI), "plan", "--source", str(source_pmx), "--target", str(target),
           "--game", game, "--write-preset", "--json"]
    if master:
        cmd += ["--master", str(master)]
    proc = run(cmd, timeout=600, log_path=log_path)
    text = proc.stdout.decode("utf-8", "replace").strip()
    # The CLI prints human text followed by a JSON document; take the last JSON object.
    start = text.find("{")
    plan = None
    while start != -1:
        try:
            plan = json.loads(text[start:])
            break
        except Exception:
            start = text.find("{", start + 1)
    if plan is None:
        raise RuntimeError("could not parse assistant plan JSON:\n" + text[-1500:])
    presets = _find_presets(plan)
    if not presets:
        # Fall back: newest bone_map json in the assistant plans folder.
        plans_dir = Path(os.environ.get("USERPROFILE", "~")) / "RE6ModAssistant" / "plans"
        cands = sorted(plans_dir.glob("*bone_map*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            presets = [str(cands[0])]
    if not presets:
        raise RuntimeError("assistant plan did not yield a preset JSON:\n" + json.dumps(plan, ensure_ascii=False)[:1200])
    preset_path = Path(presets[-1])
    preset = json.loads(preset_path.read_text("utf-8"))
    if out_dir is not None:
        out = ensure_dir(out_dir)
        (out / "preset.json").write_text(json.dumps(preset, ensure_ascii=False, indent=2), "utf-8")
        (out / "assistant_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), "utf-8")
    return preset, str(preset_path), plan


def verify_package(candidate_zip, game, target=None, master=None, installed_ini=None, json_path=None, log_path=None):
    cmd = ["node", str(ASSISTANT_CLI), "verify", "--candidate", str(candidate_zip), "--game", game, "--json"]
    if target:
        cmd += ["--target", str(target)]
    if master:
        cmd += ["--master", str(master)]
    if installed_ini:
        cmd += ["--installed-ini", str(installed_ini)]
    proc = run(cmd, timeout=600, log_path=log_path, check=False)
    text = proc.stdout.decode("utf-8", "replace")
    start = text.find("{")
    res = None
    while start != -1:
        try:
            res = json.loads(text[start:])
            break
        except Exception:
            start = text.find("{", start + 1)
    if res is None:
        res = {"ok": False, "raw": text[-2000:]}
    if json_path:
        Path(json_path).write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    return res
