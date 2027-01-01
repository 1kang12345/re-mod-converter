"""Universal RE6 pipeline CLI: source_export -> assistant preset -> adaptive rig -> atlas -> bind -> package -> readback.

Usage:
  python -m toolkit.re6.pipeline --source <model.pmx> --target <character> --master <master.zip> --out <dir>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

from ..assistant import make_plan
from ..common.adaptive_rig import AdaptiveRig, classify_parts, target_from_roles
from ..common.io_utils import ROOT, ensure_dir, run_blender, sha256_file, write_json
from ..common.source import SourceData, canonical_role
from . import bind as B
from . import master as M
from .atlas import build_atlas, build_bc1_tex, neutral_normal_tex, probe_tex
from .package import MasterPackage
from .readback import readback_zip
from .re6core import load_core

RE6_FN_ROLES = {0: "root", 15: "hips", 1: "spine_0", 2: "spine_1", 3: "neck", 4: "head",
                5: "r_clavicle", 6: "r_humerus", 7: "r_forearm", 8: "r_wrist",
                10: "l_clavicle", 11: "l_humerus", 12: "l_forearm", 13: "l_wrist",
                16: "r_femur", 17: "r_tibia", 18: "r_ankle", 19: "r_ball",
                20: "l_femur", 21: "l_tibia", 22: "l_ankle", 23: "l_ball"}


def target_from_master_body(master_mod_blob):
    core = load_core()
    ref = core["mod211"].Mod211.parse(master_mod_blob)
    doc = core["model"].from_mod(ref)
    tb = core["model"].bind_positions(doc.bones)
    byfn = {b.fn_id: b.index for b in doc.bones}
    mapping = {role: tb[byfn[fn]] for fn, role in RE6_FN_ROLES.items()}
    return target_from_roles(mapping, name="re6:ada51-master")


def parse_translucent_overrides(spec):
    out = {}
    if not spec:
        return out
    for item in spec.split(","):
        if not item.strip():
            continue
        k, v = item.split("=", 1)
        out[k.strip().lower()] = v.strip().lower()
    return out


def run_pipeline(source_pmx, target_char, master_zip, out_dir, name=None, version="0.3-universal",
                 strategy="fit_target", translucent="", stock_arc_dir=None, reuse_export=False,
                 skip_readback=False, do_assistant=True, do_7z=True, author="Universal toolkit"):
    t_start = time.time()
    source_pmx = str(Path(source_pmx).resolve())
    master_zip = str(Path(master_zip).resolve())
    out = ensure_dir(out_dir)
    work = ensure_dir(out / "work")
    reports = ensure_dir(out / "reports")
    logs = ensure_dir(out / "logs")
    dist = ensure_dir(out / "dist")
    name = name or Path(source_pmx).stem.replace(".", "_") + "_RE6_" + target_char
    log = {}

    # 1) source export (Blender + MMD Tools)
    export_dir = work / "export"
    if not (reuse_export and (export_dir / "source.json").is_file()):
        print("[re6] exporting PMX via Blender ...", flush=True)
        run_blender(ROOT / "toolkit/re6/source_export.py", [source_pmx, str(export_dir)], log_path=logs / "source_export.log")
    log["source_export"] = dict(dir=str(export_dir), log=str(logs / "source_export.log"))

    # 2) semantic bone preset from re6-mod-assistant (read-only planning tool)
    print("[re6] requesting semantic bone map from re6-mod-assistant ...", flush=True)
    preset, preset_path, plan = make_plan(source_pmx, target_char, game="re6", master=master_zip,
                                          out_dir=reports, log_path=logs / "assistant_plan.log")
    log["preset"] = dict(path=preset_path, copy=str(reports / "preset.json"),
                         direct=len(preset.get("directMap", {})), fold=len(preset.get("foldToAncestorMap", {})),
                         unresolved=len(preset.get("unresolved", [])))

    # 3) extract master arcs + inspect templates
    print("[re6] extracting master arcs ...", flush=True)
    master_arcs_dir = work / "master_arcs"
    arcs = M.extract_master_arcs(master_zip, master_arcs_dir)
    body_arc_name, body_arc_path, body_mod_name, master_body_blob = M.find_body_arc_and_mod(arcs)
    target = target_from_master_body(master_body_blob)

    # 4) adaptive rig
    src = SourceData(export_dir, preset)
    roles, unmapped = src.resolve_roles()
    if unmapped:
        raise RuntimeError(f"unmapped weighted bones after parent fallback: {unmapped[:10]}")
    parts = classify_parts(src)
    sheet_overrides = {mi: ("skip" if "glass" in src.materials[mi]["name"].lower() else "opaque")
                       for mi in parts["translucent"]}
    cli_over = parse_translucent_overrides(translucent)
    for k, v in cli_over.items():
        matched = False
        for mi in parts["translucent"]:
            if str(mi) == k or src.materials[mi]["name"].lower() == k or (parts["texture_info"][mi]["tex"] or "").lower() == k:
                sheet_overrides[mi] = v; matched = True
        if not matched and k not in ("skip", "opaque", "keep"):
            raise RuntimeError(f"--translucent entry {k!r} does not match any translucent material")
    strategies = dict(sheet_overrides)
    for mi in range(len(src.materials)):
        strategies.setdefault(mi, "opaque")
    for mi in parts["hand_materials"]:
        strategies[mi] = "skip"
    hand_side_excluded = [mi for mi in parts["hand_materials"]]
    print(f"[re6] posture={rig_pose(src, target, parts)}", flush=True)
    rig = AdaptiveRig(src, target, strategy=strategy, face_materials=parts["groups"]["face"])
    res = rig.transform()
    log["rig"] = res.info
    log["rig"]["proportions"] = rig.proportions
    log["parts"] = dict(hand_materials={str(k): v for k, v in parts["hand_materials"].items()},
                        translucent={str(k): v for k, v in parts["translucent"].items()},
                        strategies={str(k): v for k, v in strategies.items()},
                        groups={k: [src.materials[i]["name"] for i in v] for k, v in parts["groups"].items()})

    # 5) master package wrapper (discovers templates)
    stock = stock_arc_dir
    if not stock:
        env = os.environ.get("CONV_RE6_STOCK_ARCS")
        game_stock = Path(r"D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9")
        stock = env if env else (str(game_stock) if game_stock.is_dir() else None)
    pkg = MasterPackage(arcs, work / "arcwork", stock_arc_dir=stock, logs_dir=logs / "arc")
    log["master"] = dict(body_arc=body_arc_name, body_mod=body_mod_name, arcs=len(arcs),
                         atlas_bm_names=sorted(pkg.atlas_bm_names), nm_names=sorted(pkg.nm_names),
                         hand_arcs=pkg.hand_arcs, stock_arc_dir=stock)

    # 6) atlas + textures
    print("[re6] building dynamic atlas ...", flush=True)
    atlas = build_atlas(src, parts, strategies, atlas_size=4096, gutter=12, highlight_cap=232,
                        out_preview=None)
    from PIL import Image
    Image.fromarray(atlas["canvas"][:, :, :3]).save(reports / "re6_body_atlas.png")
    write_json(reports / "materials.json", atlas["table"])
    write_json(reports / "atlas_stats.json", atlas["stats"])
    body_tex, dds = build_bc1_tex(atlas["canvas"], pkg.bm_template, quality=20)
    log["atlas"] = atlas["stats"]
    log["body_tex"] = probe_tex(body_tex)

    # 7) body bind
    print("[re6] binding 51-bone body ...", flush=True)
    body_mod, body_report = B.build_body(src, res, target, master_body_blob, atlas, parts, aux=True)
    log["body"] = body_report

    # 8) hands
    print("[re6] binding 17-bone hands ...", flush=True)
    ht = M.find_hand_templates(arcs)
    hands = B.build_hands(src, rig, res, target, parts,
                          {s: dict(mod_blob=ht[s]["mod_blob"]) for s in ("L", "R")})
    hand_tex_bm, _ = build_bc1_tex(hands["L"]["atlas"]["canvas"], pkg.hand_template["L"]["bm_blob"], quality=20)
    hand_tex_nm = neutral_normal_tex(pkg.hand_template["L"]["nm_blob"])
    neutral_nm = neutral_normal_tex(pkg.nm_template)
    Image.fromarray(hands["L"]["atlas"]["canvas"][:, :, :3]).save(reports / "re6_hand_atlas.png")
    write_json(reports / "hands.json", {s: {k: v for k, v in hands[s].items() if k not in ("mod_blob", "atlas")} for s in "LR"})
    log["hands"] = {s: {k: v for k, v in hands[s].items() if k not in ("mod_blob", "atlas")} for s in "LR"}
    log["hand_tex"] = dict(bm=probe_tex(hand_tex_bm), nm=probe_tex(hand_tex_nm), body_nm=probe_tex(neutral_nm))

    # 9) package
    outputs = dict(body_mod=body_mod, body_tex=body_tex,
                   hand_L_mod=hands["L"]["mod_blob"], hand_R_mod=hands["R"]["mod_blob"],
                   hand_tex_bm=hand_tex_bm, hand_tex_nm=hand_tex_nm, neutral_nm=neutral_nm)
    print("[re6] planning ARC changes ...", flush=True)
    plans = pkg.plan_changes(outputs)
    modinfo = "\n".join([
        f"name={name}",
        f"version={version}",
        f"description=Replace {target_char} with {Path(source_pmx).stem} (RE6 universal toolkit: 51-bone body + 17-bone hands, dynamic 4096 atlas).",
        f"author={author}", "category=character", "",
    ])
    readme = (f"{name} ({version})\n"
              f"Source: {Path(source_pmx).name}\nTarget: {target_char}\n"
              f"Body: 51 bones (48 weighted incl. twist/chest/back/hair aux), 17-bone independent hands L/R.\n"
              f"Atlas: dynamic 4096 BC1, highlight cap 232; neutral normal maps G=128/A=128.\n"
              f"Offline candidate only - not installed by this toolkit.\n")
    print("[re6] repacking ARCs ...", flush=True)
    pack = pkg.pack(plans, out / "package" / name, name, modinfo, readme, repack_root=work / "repack")
    for k, v in pack["manifest"].items():
        log.setdefault("arc_manifest", {})[k] = v
    log["package"] = {k: v for k, v in pack.items() if k != "manifest"}
    log["zip"] = pack["zip_path"]

    # 10) readback audit
    if not skip_readback:
        print("[re6] readback audit ...", flush=True)
        rb = readback_zip(pack["zip_path"], work / "readback", name, arcs, pack, logs_dir=logs,
                          do_7z=do_7z, do_assistant=do_assistant, game="re6", target=target_char,
                          master_zip=master_zip)
        log["readback"] = {k: v for k, v in rb.items() if k != "arcs"}
        log["readback"]["arc_count"] = len(rb["arcs"])
    log["elapsed_s"] = round(time.time() - t_start, 1)
    log["zip_sha256"] = pack["zip_sha256"]
    write_json(reports / "pipeline.json", log)
    print(f"[re6] DONE {pack['zip_path']} ({pack['zip_bytes']} bytes) in {log['elapsed_s']}s", flush=True)
    return log


def rig_pose(src, target, parts):
    return "n/a"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Universal RE6 conversion pipeline")
    ap.add_argument("--source", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--master", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default=None)
    ap.add_argument("--version", default="0.3-universal")
    ap.add_argument("--proportion", choices=["fit_target", "preserve_proportion"], default="fit_target")
    ap.add_argument("--translucent", default="", help="comma list name=skip|opaque|keep, e.g. glass=skip")
    ap.add_argument("--stock-arc-dir", default=None)
    ap.add_argument("--reuse-export", action="store_true")
    ap.add_argument("--skip-readback", action="store_true")
    ap.add_argument("--no-assistant", action="store_true")
    ap.add_argument("--no-7z", action="store_true")
    args = ap.parse_args(argv)
    log = run_pipeline(args.source, args.target, args.master, args.out, name=args.name, version=args.version,
                       strategy=args.proportion, translucent=args.translucent, stock_arc_dir=args.stock_arc_dir,
                       reuse_export=args.reuse_export, skip_readback=args.skip_readback,
                       do_assistant=not args.no_assistant, do_7z=not args.no_7z)
    print(json.dumps({"zip": log["zip"], "sha256": log["zip_sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
