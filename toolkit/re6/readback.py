"""RE6 readback audit: unpack final ZIP, ARCtool-extract each ARC, verify hashes and whitelist deltas,
re-parse `.mod` files with mod211/validate, optional 7z test and assistant `verify`."""
from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import numpy as np

from ..assistant import verify_package
from ..common.io_utils import SEVENZIP, ensure_dir, read_json, run, sha256_bytes, sha256_file, write_json
from .package import _compare, _contents, _run_arc
from .re6core import load_core


def readback_zip(zip_path, work_dir, name, master_arcs, pack_report, logs_dir=None,
                 do_7z=True, do_assistant=True, game="re6", target=None, master_zip=None):
    core = load_core()
    mod211, validate = core["mod211"], core["validate"]
    work = ensure_dir(work_dir)
    if (work / "unpacked").exists():
        shutil.rmtree(work / "unpacked")
    dest = ensure_dir(work / "unpacked")
    manifest = pack_report["manifest"]
    with zipfile.ZipFile(zip_path) as z:
        assert z.testzip() is None, "zip CRC error"
        names = [n for n in z.namelist() if not n.endswith("/")]
        top = name
        expected = {f"{top}/nativePC/arc/DX9/{k}" for k in manifest} | {f"{top}/modinfo.ini", f"{top}/Readme.txt"}
        assert set(names) == expected, (len(names), sorted(set(names) ^ expected)[:6])
        for n in names:
            rel = n.split("/", 1)[1]
            p = dest / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(z.read(n))
    dx = dest / "nativePC" / "arc" / "DX9"
    report = {"zip": str(zip_path), "sha256": sha256_file(zip_path), "bytes": Path(zip_path).stat().st_size,
              "fileCount": len(names), "arcs": {}}
    # ARCtool extract every arc and verify every file hash & whitelist delta
    for arc_name in sorted(manifest):
        arc_path = dx / arc_name
        assert sha256_file(arc_path) == manifest[arc_name]["candidate"], arc_name
        log = (Path(logs_dir) / f"readback_extract_{arc_name}.log") if logs_dir else None
        _run_arc(dx, "extract", arc_name, log_path=log)
        added = manifest[arc_name].get("added") or {}
        count = _compare(master_arcs[arc_name], arc_path, manifest[arc_name]["changed"], added=added)
        assert count == manifest[arc_name]["entries"], (arc_name, count)
        listing = (dx / (arc_name + ".txt")).read_text("ascii", errors="replace").splitlines()
        entries = list(_contents(arc_path))
        assert len(listing) == len(entries), (arc_name, len(listing), len(entries))
        for (vpath, h, ty, digest), rel in zip(entries, listing):
            p = dx / Path(arc_name).stem / rel
            assert p.is_file() and sha256_file(p) == digest, (arc_name, rel)
        report["arcs"][arc_name] = dict(entries=count, changed=len(manifest[arc_name]["changed"]),
                                        added=len(added), sha256=sha256_file(arc_path))
    # re-parse every changed or added .mod with mod211 + validate
    mod_checks = []
    for arc_name, rec in manifest.items():
        all_mods = dict(rec["changed"])
        all_mods.update(rec.get("added") or {})
        for rel, digest in all_mods.items():
            if not rel.endswith(".mod"):
                continue
            p = dx / Path(arc_name).stem / rel
            assert p.is_file() and sha256_file(p) == digest, (arc_name, rel)
            m = mod211.Mod211.parse(p.read_bytes())
            errs = validate.validate(m)
            # Hidden support mods inherit retail validation issues (e.g. cs_pl0000 weight sum);
            # they are still safe because every draw pass is suppressed and triangles collapsed.
            is_hidden = bool(m.meshes) and all(x.lod == 0 and x.lodMask == 0 for x in m.meshes)
            if is_hidden and m.faces.size >= 3:
                tri = m.faces.reshape(-1, 3)
                is_hidden = bool((tri[:, 1] == tri[:, 0]).all() and (tri[:, 2] == tri[:, 0]).all())
            if errs and not is_hidden:
                raise AssertionError((arc_name, rel, errs[:3]))
            dec = [mod211.decode_vertices(m, i) for i in range(len(m.meshes))]
            max_infl = max(int((d["w"] > 0).sum(1).max()) for d in dec)
            min_w = min(float(d["w"].min()) for d in dec)
            sum_err = max(float(abs(d["w"].sum(1) - 1).max()) for d in dec)
            if not is_hidden:
                assert max_infl <= 4 and min_w >= -1e-7 and sum_err < 1e-5, (rel, max_infl, min_w, sum_err)
            rec2 = dict(arc=arc_name, mod=rel, bones=m.boneCount, meshes=len(m.meshes),
                        vertices=sum(int(x.vertexCount) for x in m.meshes), triangles=int(m.faces.size // 3),
                        max_influences=max_infl, min_weight=min_w, weight_sum_error=sum_err,
                        hidden=is_hidden, inherited_mod211_errors=errs if is_hidden else [])
            mod_checks.append(rec2)
    report["mod_checks"] = mod_checks
    if do_7z and SEVENZIP.is_file():
        log = (Path(logs_dir) / "7z_test.log") if logs_dir else None
        proc = run([str(SEVENZIP), "t", str(zip_path)], log_path=log)
        assert b"Everything is Ok" in proc.stdout
        report["7z_ok"] = True
    if do_assistant:
        v = verify_package(zip_path, game=game, target=target, master=master_zip, json_path=work / "assistant_verify.json")
        report["assistant_verify"] = {k: v.get(k, None) for k in ("ok", "passed", "status", "pass", "warn", "fail")}
        report["assistant_verify_ok"] = bool(v.get("ok") or v.get("passed"))
    write_json(work / "readback_report.json", report)
    return report
