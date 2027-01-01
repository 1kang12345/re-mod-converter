"""Universal RE6 pipeline CLI: source_export -> assistant preset -> adaptive rig ->
target discovery -> signature-grouped bind -> atlas -> package -> readback.

Supports either a third-party master ZIP (``--master``) or a retail ARC directory
(``--master-dir``) as the target baseline.  Every unique target skeleton signature
(boneCount, fn_id set, active material, finger routing mode) gets its own bind and
body .mod; generated mods are written back to the matching target ARCs.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from pathlib import Path

import numpy as np

from ..assistant import make_plan
from ..common.adaptive_rig import AdaptiveRig, classify_parts, target_from_roles
from ..common.io_utils import ROOT, ensure_dir, run_blender, write_json
from ..common.source import SourceData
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


def target_from_master_body(master_mod_blob, name="re6-master"):
    core = load_core()
    ref = core["mod211"].Mod211.parse(master_mod_blob)
    doc = core["model"].from_mod(ref)
    tb = core["model"].bind_positions(doc.bones)
    byfn = {b.fn_id: b.index for b in doc.bones}
    missing = [fn for fn in RE6_FN_ROLES if fn not in byfn]
    if missing:
        raise RuntimeError(f"target skeleton lacks core body fn ids: {missing}")
    mapping = {role: tb[byfn[fn]] for fn, role in RE6_FN_ROLES.items()}
    # Some retail skeletons place the toe/ball joint on the ground plane (y=0); the
    # fit_target y-warp needs a strictly lower ground anchor to stay monotonic.
    ball_min = min(float(mapping["l_ball"][1]), float(mapping["r_ball"][1]))
    ankle_min = min(float(mapping["l_ankle"][1]), float(mapping["r_ankle"][1]))
    ground = min(0.0, ankle_min)
    ground = min(ground, ball_min - 0.01)
    return target_from_roles(mapping, name=name, ground_y=ground)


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


def _hands_log(hands):
    return {s: {k: v for k, v in rec.items() if k not in ("mod_blob", "atlas")}
            for s, rec in hands.items()}


def _hand_atlas(src, parts, gutter=12, highlight_cap=232):
    hand_mats = list(parts["hand_materials"].keys())
    if not hand_mats:
        return None
    hstrat = {i: ("skip" if i not in hand_mats else "opaque") for i in range(len(src.materials))}
    return build_atlas(src, parts=None, strategies=hstrat, atlas_size=1024, gutter=gutter,
                       highlight_cap=highlight_cap)


def run_pipeline(source_pmx, target_char, master_zip=None, out_dir=None, name=None,
                 version="0.4-universal", strategy="fit_target", translucent="",
                 stock_arc_dir=None, reuse_export=False, skip_readback=False,
                 do_assistant=True, do_7z=True, author="Universal toolkit",
                 master_dir=None, render=False, render_shots=None, render_samples=16):
    t_start = time.time()
    source_pmx = str(Path(source_pmx).resolve())
    if master_dir:
        master_input = str(Path(master_dir).resolve())
        stock_hide = True
    elif master_zip:
        master_input = str(Path(master_zip).resolve())
        stock_hide = Path(master_input).is_dir()
    else:
        raise RuntimeError("RE6 requires --master <zip> or --master-dir <retail ARC directory>")
    target_n = M.normalize_target(target_char)
    out = ensure_dir(out_dir)
    work = ensure_dir(out / "work")
    reports = ensure_dir(out / "reports")
    logs = ensure_dir(out / "logs")
    dist = ensure_dir(out / "dist")
    name = name or Path(source_pmx).stem.replace(".", "_") + "_RE6_" + target_n
    log = {"target": target_n, "master_input": master_input, "stock_baseline": stock_hide}

    # 1) source export (Blender + MMD Tools)
    export_dir = work / "export"
    if not (reuse_export and (export_dir / "source.json").is_file()):
        print("[re6] exporting PMX via Blender ...", flush=True)
        run_blender(ROOT / "toolkit/re6/source_export.py", [source_pmx, str(export_dir)],
                    log_path=logs / "source_export.log")
    log["source_export"] = dict(dir=str(export_dir), log=str(logs / "source_export.log"))

    # 2) semantic bone preset from re6-mod-assistant (read-only planning tool)
    print("[re6] requesting semantic bone map from re6-mod-assistant ...", flush=True)
    preset, preset_path, plan = make_plan(source_pmx, target_n, game="re6", master=master_input,
                                          out_dir=reports, log_path=logs / "assistant_plan.log")
    log["preset"] = dict(path=preset_path, copy=str(reports / "preset.json"),
                         direct=len(preset.get("directMap", {})), fold=len(preset.get("foldToAncestorMap", {})),
                         unresolved=len(preset.get("unresolved", [])))

    # 3) extract target master arcs + discover skeleton/material/hand signatures
    print("[re6] extracting target master arcs ...", flush=True)
    master_arcs_dir = work / "master_arcs"
    arcs = M.extract_master_arcs(master_input, master_arcs_dir, target=target_n)
    discovery = M.discover_target_package(arcs, target_n)
    write_json(reports / "re6_target_discovery.json", M.discovery_summary(discovery))
    target_spec = M.target_spec(target_n)
    slot = discovery["slot"]

    # 4) source data / semantic parts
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
    log["parts"] = dict(hand_materials={str(k): v for k, v in parts["hand_materials"].items()},
                        translucent={str(k): v for k, v in parts["translucent"].items()},
                        groups={k: [src.materials[i]["name"] for i in v] for k, v in parts["groups"].items()})

    # 5) master package wrapper (extracts ARCs to unpack/ for editing)
    stock = stock_arc_dir
    if not stock:
        env = os.environ.get("CONV_RE6_STOCK_ARCS")
        game_stock = Path(r"D:\Steam\steamapps\common\Resident Evil 6\nativePC\arc\DX9")
        if env:
            stock = env
        elif stock_hide:
            stock = master_input
        else:
            stock = str(game_stock) if game_stock.is_dir() else None
    print("[re6] unpacking master ARCs ...", flush=True)
    pkg = MasterPackage(arcs, work / "arcwork", stock_arc_dir=stock, logs_dir=logs / "arc",
                        discovery=discovery, target=target_n, stock_hide=stock_hide)
    log["master"] = dict(master_input=master_input, stock_baseline=stock_hide,
                         target_spec=target_spec, slot=slot,
                         groups=M.discovery_summary(discovery)["groups"],
                         hand_arcs=pkg.hand_arcs,
                         atlas_bm_names=sorted(pkg.atlas_bm_names), nm_names=sorted(pkg.nm_names),
                         body_bm_template=pkg.bm_name, body_nm_template=pkg.nm_name,
                         support_mod_count=len(discovery["support_mods"]), stock_arc_dir=stock)

    # 6) atlases per required finger-routing mode
    modes = sorted({g["hand_mode"] for g in discovery["groups"]})
    atlas_by_mode = {}
    for mode in modes:
        strategies = dict(sheet_overrides)
        for mi in range(len(src.materials)):
            strategies.setdefault(mi, "opaque")
        if mode == "separate_17bone_hands":
            for mi in parts["hand_materials"]:
                strategies[mi] = "skip"
        print(f"[re6] building dynamic body atlas for mode={mode} ...", flush=True)
        atlas = build_atlas(src, parts, strategies, atlas_size=4096, gutter=12, highlight_cap=232,
                            out_preview=None)
        body_tex, _ = build_bc1_tex(atlas["canvas"], pkg.bm_template, quality=20)
        atlas_by_mode[mode] = dict(atlas=atlas, body_tex=body_tex, strategies=strategies)
        tag = "" if len(modes) == 1 else "_" + mode
        from PIL import Image
        Image.fromarray(atlas["canvas"][:, :, :3]).save(reports / f"re6_body_atlas{tag}.png")
        write_json(reports / f"materials{tag}.json", atlas["table"])
        write_json(reports / f"atlas_stats{tag}.json", atlas["stats"])
    primary_mode = modes[0]
    primary_atlas = atlas_by_mode[primary_mode]["atlas"]
    log["atlas"] = primary_atlas["stats"]
    log["body_tex"] = probe_tex(atlas_by_mode[primary_mode]["body_tex"])

    hand_atlas = _hand_atlas(src, parts)
    if hand_atlas is not None:
        from PIL import Image
        Image.fromarray(hand_atlas["canvas"][:, :, :3]).save(reports / "re6_hand_atlas.png")
    neutral_nm = neutral_normal_tex(pkg.nm_template)
    log["hand_tex"] = dict(body_nm=probe_tex(neutral_nm))
    if hand_atlas is not None:
        log["hand_tex"]["atlas_materials"] = hand_atlas["stats"]["materials_packed"]

    # 7) bind each unique skeleton signature once
    groups_out = []
    log["groups"] = []
    for gi, g in enumerate(discovery["groups"]):
        sig = g["signature"]
        sig_json = g["signature_json"]
        mode = g["hand_mode"]
        print(f"[re6] binding group {gi + 1}/{len(discovery['groups'])}: bones={g['bone_count']} "
              f"fn={len(g['fn_ids'])} active_mat={g['active_mat_hash']:#x} hand_mode={mode} "
              f"variants={g['variants']}", flush=True)
        rep = g["representative"]
        target = target_from_master_body(rep["blob"], name=f"re6:{target_n}:{g['bone_count']}b")
        rig = AdaptiveRig(src, target, strategy=strategy, face_materials=parts["groups"]["face"])
        res = rig.transform()
        write_json(reports / f"rig_group_{gi}.json", res.info)
        ad = atlas_by_mode[mode]
        body_mod, body_report = B.build_body(
            src, res, target, rep["blob"], ad["atlas"], parts, aux=True,
            active_mat_hash=g["active_mat_hash"], hand_mode=mode)
        group_rec = dict(
            index=gi, signature=list(sig_json), bone_count=g["bone_count"], fn_ids=g["fn_ids"],
            active_mat_hash=g["active_mat_hash"], hand_mode=mode, variants=g["variants"],
            members=[dict(arc=m["arc"], mod=m["mod_name"], is_menu=m["is_menu"]) for m in g["members"]],
            rig=dict(strategy=res.info["strategy"], scale=res.info["scale"],
                     pose=res.info["pose"], average_arm_drop_deg=res.info["average_arm_drop_deg"],
                     head_anchor_error=res.info["head_anchor_error"],
                     head_anchor_src=res.info["head_anchor_src"],
                     head_anchor_dst=res.info["head_anchor_dst"],
                     props=None if "proportions" not in res.info else res.info["proportions"],
                     shoulder_blend=res.info["shoulder_blend"]),
            body=body_report,
        )
        group_rec["rig"]["proportions"] = rig.proportions
        out_rec = dict(signature=sig, body_mod=body_mod, body_tex=ad["body_tex"], body_report=body_report,
                       hands=None, hand_tex_bm=None, hand_tex_nm=None)
        if mode == "separate_17bone_hands":
            tmpl = pkg.hand_template_by_group[sig]
            hand_inputs = {s: dict(mod_blob=tmpl[s]["mod_blob"], material_hash=tmpl[s]["material_hash"],
                                   bm_name=tmpl[s]["bm_name"], nm_name=tmpl[s]["nm_name"])
                           for s in ("L", "R")}
            if hand_atlas is not None:
                rig._hand_atlas_cache = hand_atlas
            print(f"[re6] binding independent 17-bone hands for group {gi} ...", flush=True)
            hands = B.build_hands(src, rig, res, target, parts, hand_inputs)
            bm_tmpl = tmpl["L"]["bm_blob"]
            nm_tmpl = tmpl["L"]["nm_blob"]
            hand_tex_bm, _ = build_bc1_tex(hands["L"]["atlas"]["canvas"], bm_tmpl, quality=20)
            hand_tex_nm = neutral_normal_tex(nm_tmpl)
            group_rec["hands"] = _hands_log(hands)
            group_rec["hand_tex"] = dict(bm=probe_tex(hand_tex_bm), nm=probe_tex(hand_tex_nm))
            out_rec["hands"] = {s: dict(mod_blob=hands[s]["mod_blob"],
                                        material_hash=hands[s]["material_hash"],
                                        bm_name=hands[s]["bm_name"], nm_name=hands[s]["nm_name"])
                                for s in ("L", "R")}
            out_rec["hand_tex_bm"] = hand_tex_bm
            out_rec["hand_tex_nm"] = hand_tex_nm
            write_json(reports / f"hands_group_{gi}.json", _hands_log(hands))
        else:
            group_rec["hands"] = None
        groups_out.append(out_rec)
        log["groups"].append(group_rec)
    # convenience mirrors for the primary group (backward compatible report shape)
    primary_group = log["groups"][0]
    log["body"] = primary_group["body"]
    log["rig"] = primary_group["rig"]
    log["hands"] = primary_group.get("hands")
    log["hand_tex"] = dict(log["hand_tex"])
    if primary_group.get("hand_tex"):
        log["hand_tex"].update(primary_group["hand_tex"])

    # 8) package
    print("[re6] planning ARC changes ...", flush=True)
    outputs = dict(groups=groups_out,
                   body_tex=groups_out[0]["body_tex"], neutral_nm=neutral_nm,
                   hand_tex_bm=groups_out[0].get("hand_tex_bm"),
                   hand_tex_nm=groups_out[0].get("hand_tex_nm"))
    plans = pkg.plan_changes(outputs)
    mode_desc = "+".join(modes)
    mode_counts = {}
    for gr in log["groups"]:
        mode_counts[gr["hand_mode"]] = mode_counts.get(gr["hand_mode"], 0) + 1
    modinfo = "\n".join([
        f"name={name}",
        f"version={version}",
        f"description=Replace {target_n} with {Path(source_pmx).stem} (RE6 universal toolkit: target-skeleton adaptive bodies={len(groups_out)}, hand routing={mode_desc}, dynamic 4096 atlas).",
        f"author={author}", "category=character", "",
    ])
    readme_lines = [
        f"{name} ({version})",
        f"Source: {Path(source_pmx).name}",
        f"Target: {target_n} (slot uPl{slot:02d})",
        f"Baseline: {'retail ARC directory' if stock_hide else 'third-party master ZIP'}",
        "Skeleton groups:",
    ]
    for gr in log["groups"]:
        readme_lines.append(
            f"  - {gr['bone_count']} bones / {len(gr['fn_ids'])} fn ids / active material {gr['active_mat_hash']:#x} / "
            f"{gr['hand_mode']} / arcs={[m['arc'] for m in gr['members']]}")
    readme_lines += [
        f"Body atlas: dynamic 4096 BC1, highlight cap 232; active materials={sorted(hex(h) for h in pkg.active_hashes()) if hasattr(pkg, 'active_hashes') else [hex(g['active_mat_hash']) for g in discovery['groups']]}",
        "Normal maps: neutral flat BC3 G=128/A=128; hand arcs: 17-bone L/R where required.",
        "Offline candidate only - not installed by this toolkit.",
    ]
    print("[re6] repacking ARCs ...", flush=True)
    pack = pkg.pack(plans, out / "package" / name, name, modinfo, "\n".join(readme_lines) + "\n",
                    repack_root=work / "repack")
    for k, v in pack["manifest"].items():
        log.setdefault("arc_manifest", {})[k] = v
    log["package"] = {k: v for k, v in pack.items() if k != "manifest"}
    log["zip"] = pack["zip_path"]

    # 9) readback audit
    if not skip_readback:
        print("[re6] readback audit ...", flush=True)
        # For a retail-dir baseline the assistant must compare against the selected target
        # arc set (not the whole 3000+ file game DX9 directory).
        verify_master = str(master_arcs_dir) if stock_hide else master_input
        rb = readback_zip(pack["zip_path"], work / "readback", name, arcs, pack, logs_dir=logs,
                          do_7z=do_7z, do_assistant=do_assistant, game="re6", target=target_n,
                          master_zip=verify_master)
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
    ap.add_argument("--master", default=None)
    ap.add_argument("--master-dir", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default=None)
    ap.add_argument("--version", default="0.4-universal")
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
                       do_assistant=not args.no_assistant, do_7z=not args.no_7z, master_dir=args.master_dir)
    print(json.dumps({"zip": log["zip"], "sha256": log["zip_sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
