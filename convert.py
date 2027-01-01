#!/usr/bin/env python
"""Unified universal 3D character MOD converter entry (RE6 + RE4R).

Examples:
  python convert.py --game re4r --source <model.pmx> --target leon  --master <shu_master.zip> --out <dir>
  python convert.py --game re6  --source <model.pmx> --target sherry --master <re6_master.zip> --out <dir> --stock-arc-dir <retail_arc_dir>

All code is body-type adaptive and character-agnostic: joints are measured from the semantic bone map,
sub-parts are split by vertex weights, the RE6 atlas is dynamically packed and the RE4R UB is written
in the engine's own V-down convention (fixing the RC1 vertical flip).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Universal RE6/RE4R PMX -> MOD conversion pipeline")
    ap.add_argument("--game", required=True, choices=["re6", "re4r"])
    ap.add_argument("--source", required=True, help="source PMX path")
    ap.add_argument("--target", required=True, help="target character (e.g. leon / sherry)")
    ap.add_argument("--master", default=None, help="master MOD zip (RE6 third-party master or RE4R Fluffy master)")
    ap.add_argument("--master-dir", default=None, help="RE6 retail ARC directory baseline (alternative to --master)")
    ap.add_argument("--out", required=True, help="output case directory")
    ap.add_argument("--name", default=None, help="output MOD / zip name")
    ap.add_argument("--version", default=None, help="MOD version string")
    ap.add_argument("--proportion", choices=["fit_target", "preserve_proportion"], default="fit_target",
                    help="body-type strategy (fit_target aligns joints to target skeleton; preserve_proportion keeps source head/body & leg ratio)")
    ap.add_argument("--translucent", default="", help="comma list material=skip|opaque|keep, e.g. glass=skip")
    ap.add_argument("--stock-arc-dir", default=None, help="RE6 retail ARC directory (for MRL constant-block patch)")
    ap.add_argument("--samples", type=int, default=32, help="RE4R preview render samples")
    ap.add_argument("--shots", default=None, help="RE4R preview shots comma list")
    ap.add_argument("--skip-render", action="store_true", help="RE4R: skip Blender readback renders")
    ap.add_argument("--skip-readback", action="store_true", help="RE6: skip readback audit")
    ap.add_argument("--reuse-export", action="store_true")
    ap.add_argument("--reuse-templates", action="store_true")
    ap.add_argument("--installed-ini", default=None, help="RE4R Fluffy installed.ini (read-only conflict audit)")
    ap.add_argument("--no-assistant", action="store_true", help="skip assistant verify step")
    ap.add_argument("--no-7z", action="store_true")
    ap.add_argument("--render-only", action="store_true", help="RE4R: only re-render/zip from existing work dir")
    ap.add_argument("--physics", choices=["auto", "off"], default="auto",
                    help="RE4R: auto-extract PMX hair/skirt/cape physics into .chain.53 + embedded skeleton (default auto)")
    ap.add_argument("--liltoon-shadow", choices=["pink", "neutral"], default="pink",
                    help="RE4R: LILTOON skin shadow tint (default pink = Timeless anti-dirty pale-pink shadow)")
    ap.add_argument("--cutscene-guard", action="store_true",
                    help="RE4R: also package the optional Cutscene Guard addon (Cutscene_Neck / Cutscene_Feet Lua)")
    ap.add_argument("--head-scale", default="auto",
                    help="RE4R: isotropic head scale ('auto' caps oversized anime heads to ~7.8-8.2 head ratio, 'none', or float)")
    ap.add_argument("--guard-bones", choices=["auto", "on", "off"], default="auto",
                    help="RE4R: insert closed-form 44 zero-weight guard bones into body mesh (default auto)")
    args = ap.parse_args(argv)
    if args.game == "re6":
        from toolkit.re6.pipeline import run_pipeline
        log = run_pipeline(args.source, args.target, args.master, args.out, name=args.name,
                           version=args.version or "0.4-universal", strategy=args.proportion,
                           translucent=args.translucent, stock_arc_dir=args.stock_arc_dir,
                           reuse_export=args.reuse_export, skip_readback=args.skip_readback,
                           do_assistant=not args.no_assistant, do_7z=not args.no_7z,
                           master_dir=args.master_dir)
        print(json.dumps({"game": "re6", "zip": log["zip"], "sha256": log["zip_sha256"], "report": str(Path(args.out) / "reports" / "pipeline.json")}, ensure_ascii=False))
    else:
        if not args.master:
            ap.error("--master is required for --game re4r")
        from toolkit.re4r.pipeline import run_pipeline
        shots = [s.strip() for s in args.shots.split(",")] if args.shots else None
        log = run_pipeline(args.source, args.target, args.master, args.out, name=args.name,
                           version=args.version or "0.3-RC3", strategy=args.proportion,
                           translucent=args.translucent, reuse_export=args.reuse_export,
                           reuse_templates=args.reuse_templates, skip_render=args.skip_render,
                           samples=args.samples, shots=shots, installed_ini=args.installed_ini,
                           do_assistant=not args.no_assistant, render_only=args.render_only,
                           physics=args.physics, liltoon_shadow=args.liltoon_shadow,
                           cutscene_guard=args.cutscene_guard, head_scale=args.head_scale,
                           guard_bones=args.guard_bones)
        print(json.dumps({"game": "re4r", "zip": log.get("zip"), "sha256": log.get("zip_sha256"), "report": str(Path(args.out) / "reports" / "pipeline.json")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
