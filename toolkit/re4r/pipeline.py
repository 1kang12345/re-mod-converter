"""Universal RE4R pipeline CLI: source_export -> assistant preset -> adaptive rig -> mesh/mdf/texture
generation (Blender) -> Fluffy main + LIL_TOON addon staging -> readback/render -> ZIP audit.

Usage:
  python -m toolkit.re4r.pipeline --source <model.pmx> --target <character> --master <master.zip> --out <dir>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
import zipfile
from pathlib import Path

from ..assistant import make_plan, verify_package
from ..common.adaptive_rig import AdaptiveRig, classify_parts, target_from_roles
from ..common.io_utils import ROOT, ensure_dir, run_blender, sha256_file, write_json
from ..common.source import SourceData
from ..re6.pipeline import parse_translucent_overrides
from .package import audit_zip, find_master_components, stage_package, zip_package
from .prepare import prepare_re4r, sanitize_key
from .slots import SLOT_BY_TARGET, normalize_target, resolve_slot


def extract_zip(zip_path, dest):
    dest = ensure_dir(dest)
    with zipfile.ZipFile(zip_path) as z:
        for n in z.namelist():
            if n.endswith("/"):
                continue
            p = dest / n
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.is_file() or p.stat().st_size != z.getinfo(n).file_size:
                p.write_bytes(z.read(n))
    return dest


def build_target_from_template(template_info):
    p = {b["name"]: b["p"] for b in template_info["templates"]["body"]["bones"]}
    T = {"hips": p["Hip"], "spine_0": p["Spine_0"], "spine_1": p["Spine_1"], "neck": p["Neck_0"], "head": p["Head"]}
    finger_map = [("thumb", "Thumb"), ("index", "IndexF"), ("middle", "MiddleF"),
                  ("ring", "RingF"), ("little", "PinkyF")]
    for S, s in (("L", "l"), ("R", "r")):
        T[f"{s}_clavicle"] = p[f"{S}_Shoulder"]; T[f"{s}_humerus"] = p[f"{S}_UpperArm"]
        T[f"{s}_forearm"] = p[f"{S}_Forearm"]; T[f"{s}_wrist"] = p[f"{S}_Hand"]
        T[f"{s}_femur"] = p[f"{S}_Thigh"]; T[f"{s}_tibia"] = p[f"{S}_Shin"]
        T[f"{s}_ankle"] = p[f"{S}_Foot"]; T[f"{s}_ball"] = p[f"{S}_Toe"]
        for fn, tn in finger_map:
            for j in range(3):
                bname = f"{S}_{tn}{j + 1}"
                if bname in p:
                    T[f"{s}_hand_{fn}_{j}"] = p[bname]
    # Align the head directly via the target Head joint (face_center=None) so the neck sits
    # seamlessly inside the torso/collar instead of being pulled up/forward by a master's face bbox.
    return target_from_roles(T, face_center=None, name="re4r:humanoid-template")


def run_pipeline(source_pmx, target_char, master_zip, out_dir, name=None, version="0.3-RC3",
                 strategy="fit_target", translucent="", reuse_export=False, reuse_templates=False,
                 skip_render=False, samples=32, shots=None, installed_ini=None, do_assistant=True,
                 author="Universal toolkit", render_only=False, physics="auto",
                 liltoon_shadow="pink", cutscene_guard=False, head_scale="auto", guard_bones="auto"):
    t0 = time.time()
    source_pmx = str(Path(source_pmx).resolve()); master_zip = str(Path(master_zip).resolve())
    out = ensure_dir(out_dir); work = ensure_dir(out / "work"); reports = ensure_dir(out / "reports")
    logs = ensure_dir(out / "logs"); dist = ensure_dir(out / "dist"); compare = ensure_dir(out / "compare")
    # Cap prefix length to 16 ASCII chars so nested Fluffy/RE4R texture paths stay safely under Windows MAX_PATH (260)
    prefix = (sanitize_key(Path(source_pmx).stem) or "Char")[:16]
    tgt_l = normalize_target(str(target_char))
    slot = None  # resolved from target + extracted master slot directories below
    name = name or f"{prefix}_RE4R_{tgt_l.upper()}_v{version}"
    addon_name = f"{name} (LILTOON)"
    guard_name = f"{name} (Cutscene Guard)" if cutscene_guard else None
    log = {}
    if render_only and (reports / "pipeline.json").is_file():
        log = json.loads((reports / "pipeline.json").read_text("utf-8"))

    # 1) source export
    export_dir = work / "export"
    if not (reuse_export and (export_dir / "source.json").is_file()):
        print("[re4r] exporting PMX via Blender ...", flush=True)
        run_blender(ROOT / "toolkit/re6/source_export.py", [source_pmx, str(export_dir)], log_path=logs / "source_export.log")

    # 2) master extraction + template info
    master_extract = work / "master_extract"
    if not (master_extract).is_dir() or not any(master_extract.iterdir()):
        print("[re4r] extracting master zip ...", flush=True)
        extract_zip(master_zip, master_extract)
    master_name, master_main, master_addon_dir_name, master_addon = find_master_components(master_extract)
    slot = resolve_slot(target_char, master_main, default="cha0")
    templ_json = work / "template_info.json"
    if not (reuse_templates and templ_json.is_file()):
        print("[re4r] extracting template skeleton/materials (Blender) ...", flush=True)
        run_blender(ROOT / "toolkit/re4r/bl_extract.py", [str(master_main), str(templ_json), slot],
                    log_path=logs / "extract_templates.log")
    template_info = json.loads(templ_json.read_text("utf-8"))
    log["master"] = dict(zip=master_zip, main=master_name, addon=master_addon_dir_name, slot=slot,
                         template_bones=template_info["templates"]["body"]["bonesCount"],
                         face_center=template_info["face_center"])

    prep = work / "prep"; work_pkg = work / "pkg"
    if not render_only:
        # 3) assistant preset
        print("[re4r] requesting semantic bone map from re6-mod-assistant ...", flush=True)
        preset, preset_path, plan = make_plan(source_pmx, target_char, game="re4r", master=master_zip,
                                              out_dir=reports, log_path=logs / "assistant_plan.log")
        log["preset"] = dict(path=preset_path, direct=len(preset.get("directMap", {})),
                             fold=len(preset.get("foldToAncestorMap", {})), unresolved=len(preset.get("unresolved", [])))
        # 4) adaptive rig
        src = SourceData(export_dir, preset)
        roles, unmapped = src.resolve_roles()
        if unmapped:
            raise RuntimeError(f"unmapped weighted bones after parent fallback: {unmapped[:10]}")
        parts = classify_parts(src)
        strategies = {}
        for mi, rec in parts["translucent"].items():
            strategies[mi] = "opaque"
        for mi, reason in (parts.get("auto_skip") or {}).items():
            strategies[mi] = "skip"
            print(f"[re4r] auto-skip material [{mi}] {src.materials[mi]['name']!r}: {reason}", flush=True)
        cli_over = parse_translucent_overrides(translucent)
        for k, v in cli_over.items():
            matched = False
            for mi in range(len(src.materials)):
                if mi not in parts["translucent"] and mi not in (parts.get("auto_skip") or {}):
                    continue
                if str(mi) == k or src.materials[mi]["name"].lower() == k or (parts["texture_info"][mi]["tex"] or "").lower() == k:
                    strategies[mi] = v; matched = True
            if not matched and k not in ("skip", "opaque", "keep"):
                raise RuntimeError(f"--translucent entry {k!r} matches no translucent material")
        for mi in range(len(src.materials)):
            strategies.setdefault(mi, "opaque")
        target = build_target_from_template(template_info)
        active_face_mats = [mi for mi in parts["groups"]["face"] if strategies.get(mi) != "skip"]
        rig = AdaptiveRig(src, target, strategy=strategy, face_materials=active_face_mats,
                          head_scale=head_scale)
        res = rig.transform()
        log["rig"] = res.info; log["rig"]["proportions"] = rig.proportions
        log["parts"] = dict(translucent={str(k): v for k, v in parts["translucent"].items()},
                            auto_skip={str(k): v for k, v in (parts.get("auto_skip") or {}).items()},
                            strategies={str(k): v for k, v in strategies.items()},
                            groups={k: [src.materials[i]["name"] for i in v] for k, v in parts["groups"].items()},
                            hand_materials={str(k): v for k, v in parts["hand_materials"].items()})
        print(f"[re4r] posture={rig.proportions['pose']} drop={rig.proportions['average_arm_drop_deg']:.1f}deg "
              f"strategy={strategy} scale={res.info['scale']:.5f} head_scale={res.info['head_scale']:.3f} "
              f"head_anchor_err={res.info['head_anchor_error']:.2e}", flush=True)
        # 5) prepare meshes + textures
        if prep.exists():
            shutil.rmtree(prep)
        prep.mkdir(parents=True)
        meta = prepare_re4r(prep, src, res, parts, template_info, prefix, strategies,
                            model_name=src.meta.get("name"), physics=physics, slot=slot,
                            guard_bones=guard_bones)
        log["prepare"] = dict(textures=len(meta["textures"]), uv_regression=meta["uv_regression"],
                              face_normal_smoothing=meta["face_normal_smoothing"],
                              groups={k: len(meta["kinds"][k]["submeshes"]) for k in meta["kinds"]},
                              material_names={k: meta["kinds"][k]["materials"] for k in meta["kinds"]},
                              guard_bones=dict(enabled=bool((meta.get("guard_bones") or {}).get("enabled")),
                                               planned=int((meta.get("guard_bones") or {}).get("planned_count", 0))),
                              foot_sole_probes=meta.get("foot_sole_probes"),
                              physics=meta.get("physics", {}).get("counts"),
                              physics_scale=meta.get("physics", {}).get("collision_scale"))
        if meta.get("physics", {}).get("enabled"):
            pm = meta["physics"]
            log["physics"] = dict(
                enabled=True, counts=pm["counts"], collision_scale=pm["collision_scale"],
                target_hip_height=pm["target_hip_height"], root_gap_threshold=pm["root_gap_threshold"],
                files=pm["files"], validation=pm["validation"],
                chains=[dict(chain_id=c["chain_id"], kind=c["kind"], preset=c["preset"],
                             mesh=c["mesh"], root_parent=c["root_parent"], end_name=c["end_name"],
                             nodeCount=c["nodeCount"], source_bones=[b["name"] for b in c["source_bones"]])
                        for c in pm["chains"]],
                links=pm["links"])
        else:
            log["physics"] = dict(enabled=False)
        # 6) Blender: write meshes, convert textures, build MDFs
        print("[re4r] writing .mesh files (Blender) ...", flush=True)
        run_blender(ROOT / "toolkit/re4r/bl_write_meshes.py", [str(prep), str(prep / "mesh_out"), slot],
                    log_path=logs / "write_meshes.log")
        print("[re4r] converting textures PNG -> BC7 DDS -> .tex (Blender) ...", flush=True)
        run_blender(ROOT / "toolkit/re4r/bl_convert_textures.py", [str(prep), str(prep / "tex_out"), str(prep / "tex_dds")], log_path=logs / "convert_textures.log")
        print("[re4r] building base + LIL_TOON MDFs (Blender) ...", flush=True)
        run_blender(ROOT / "toolkit/re4r/bl_build_mdfs.py", [str(prep), str(master_main),
                                                             str(master_addon or master_main), str(prep / "mdf_out"),
                                                             str(templ_json), str(liltoon_shadow), slot],
                    log_path=logs / "build_mdfs.log")
        # 7) stage package
        print("[re4r] staging Fluffy main + addon ...", flush=True)
        physics_tag = " + auto physics chains" if physics == "auto" else ""
        guard_tag = " + Cutscene Guard addon" if cutscene_guard else ""
        manifest = stage_package(prep, master_extract, work_pkg, name, addon_name=addon_name, version=version,
                                 description=f"Replace {tgt_l} ({slot}) with {src.meta.get('name') or prefix}. Static body/face/hair{physics_tag}{guard_tag}; LILTOON addon optional.",
                                 author=author, slot=slot, cutscene_guard=cutscene_guard)
        log["stage"] = {k: (len(v) if isinstance(v, list) else v) for k, v in manifest.items() if k not in ("files",)}
        # 8) installed simulation (Fluffy order: main then addon overwrites, then guard files)
        sim = work / "installed_sim"
        if sim.exists():
            shutil.rmtree(sim)
        shutil.copytree(work_pkg / name, sim)
        for f in (work_pkg / addon_name).rglob("*"):
            if f.is_file():
                dst = sim / f.relative_to(work_pkg / addon_name)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)
        if cutscene_guard and guard_name:
            # guard dir is a separate Fluffy component; keep sim focused on the visual main+addon overlay
            pass
    else:
        sim = work / "installed_sim"
        addon_name = f"{name} (LILTOON)"
        assert sim.is_dir(), "render_only requires an existing installed_sim"
        extra_only = [d.name for d in work_pkg.iterdir() if d.is_dir() and d.name not in (name, addon_name)] if work_pkg.is_dir() else []
        if extra_only and not guard_name:
            guard_name = extra_only[0]

    # 9) Blender readback + renders
    if not skip_render:
        print("[re4r] Blender readback + Cycles renders ...", flush=True)
        args = dict(prep_dir=str(prep), installed_sim=str(sim), readback_dir=str(out / "readback"),
                    out_dir=str(compare), shots=shots or ["front", "back", "three_quarter", "face_detail", "pose_fingers", "hand_fingers_detail"],
                    samples=samples, slot=slot)
        args_json = work / "render_args.json"
        write_json(args_json, args)
        run_blender(ROOT / "toolkit/re4r/render_readback.py", [str(args_json)], log_path=logs / "render_readback.log", timeout=3600)
        rb = json.loads((out / "readback" / "readback_report.json").read_text("utf-8"))
        log["readback"] = {k: v for k, v in rb.items() if k not in ("tex_roundtrip",)}
        log["readback"]["tex_roundtrip_count"] = len(rb.get("tex_roundtrip", []))
    # 10) preview + zip + audit
    front_png = compare / "front.png"
    if front_png.is_file():
        for top in (name, addon_name):
            d = work_pkg / top
            if d.is_dir():
                shutil.copyfile(front_png, d / "preview.png")
    print("[re4r] zipping + final audit ...", flush=True)
    zip_path = dist / f"{name}.zip"
    extra_comps = [guard_name] if (guard_name and (work_pkg / guard_name).is_dir()) else []
    zip_package(work_pkg, name, addon_name, zip_path, extra_components=extra_comps)
    prep_for_audit = prep if prep.is_dir() else None
    audit = audit_zip(zip_path, work_pkg, name, addon_name, prep_dir=prep_for_audit,
                      installed_ini=installed_ini, prefix=prefix, extra_addons=extra_comps, slot=slot)
    if extra_comps:
        log["cutscene_guard"] = dict(component=extra_comps[0],
                                     files=["reframework/autorun/Cutscene_Neck.lua",
                                            "reframework/autorun/Cutscene_Feet.lua"])
    log["zip"] = str(zip_path); log["zip_sha256"] = sha256_file(zip_path); log["zip_bytes"] = zip_path.stat().st_size
    log["audit"] = {k: v for k, v in audit.items() if k not in ("mesh_build_report", "texture_conversion", "uv_regression")}
    if do_assistant:
        v = verify_package(zip_path, game="re4r", target=None, master=master_zip, installed_ini=installed_ini,
                           json_path=reports / "verify_re4r.json", log_path=logs / "assistant_verify.log")
        log["assistant_verify"] = {k: v.get(k) for k in ("ok", "passed", "status", "warn", "fail", "pass")}
    log["elapsed_s"] = round(time.time() - t0, 1)
    write_json(reports / "pipeline.json", log)
    print(f"[re4r] DONE {zip_path} ({log['zip_bytes']} bytes) in {log['elapsed_s']}s", flush=True)
    return log


def main(argv=None):
    ap = argparse.ArgumentParser(description="Universal RE4R conversion pipeline")
    ap.add_argument("--source", required=True); ap.add_argument("--target", required=True)
    ap.add_argument("--master", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--name", default=None); ap.add_argument("--version", default="0.2-RC2")
    ap.add_argument("--proportion", choices=["fit_target", "preserve_proportion"], default="fit_target")
    ap.add_argument("--translucent", default="")
    ap.add_argument("--reuse-export", action="store_true"); ap.add_argument("--reuse-templates", action="store_true")
    ap.add_argument("--skip-render", action="store_true"); ap.add_argument("--samples", type=int, default=32)
    ap.add_argument("--shots", default=None, help="comma list of shots")
    ap.add_argument("--installed-ini", default=None)
    ap.add_argument("--no-assistant", action="store_true")
    ap.add_argument("--render-only", action="store_true")
    ap.add_argument("--physics", choices=["auto", "off"], default="auto",
                    help="RE4R: auto-generate .chain.53 physics from weighted PMX bone chains, or off")
    ap.add_argument("--liltoon-shadow", choices=["pink", "neutral"], default="pink",
                    help="RE4R LILTOON shadow tint preset (default pink = Timeless anti-dirty skin shadow)")
    ap.add_argument("--cutscene-guard", action="store_true",
                    help="RE4R: bundle optional Cutscene Guard addon (Cutscene_Neck / Cutscene_Feet Lua)")
    ap.add_argument("--head-scale", default="auto",
                    help="RE4R: isotropic head scale multiplier ('auto', 'none', or float in [0.65, 1.35])")
    ap.add_argument("--guard-bones", choices=["auto", "on", "off"], default="auto",
                    help="RE4R: insert closed-form 44 zero-weight guard bones into body mesh (default auto)")
    args = ap.parse_args(argv)
    log = run_pipeline(args.source, args.target, args.master, args.out, name=args.name, version=args.version,
                       strategy=args.proportion, translucent=args.translucent, reuse_export=args.reuse_export,
                       reuse_templates=args.reuse_templates, skip_render=args.skip_render, samples=args.samples,
                       shots=[s.strip() for s in args.shots.split(",")] if args.shots else None,
                       installed_ini=args.installed_ini, do_assistant=not args.no_assistant,
                       render_only=args.render_only, physics=args.physics,
                       liltoon_shadow=args.liltoon_shadow, cutscene_guard=args.cutscene_guard,
                       head_scale=args.head_scale, guard_bones=args.guard_bones)
    print(json.dumps({"zip": log.get("zip"), "sha256": log.get("zip_sha256")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
