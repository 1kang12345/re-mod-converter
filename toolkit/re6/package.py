"""Generic RE6 packaging: master-zip driven ARC repack, MRL constant patch, Fluffy ZIP assembly.

Only whitelisted files inside the extracted master ARCs are changed:
  * 51-bone body `.mod` files            -> generated body mod
  * 17-bone hand `.mod` files            -> generated hand mods
  * body atlas albedo `.tex` (MAT3)      -> generated 4096 BC1 atlas
  * hand BM/NM `.tex`                    -> generated hand atlas / neutral NM
  * body normal `.tex` (MAT3 normal)     -> neutral flat BC3 normal map
  * MAT3 material blocks in `.mrl`       -> retail constant block copied from stock arcs
Everything else is copied byte-for-byte.
"""
from __future__ import annotations

import re
import shutil
import struct
import subprocess
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..common.io_utils import ARCTOOL, ensure_dir, sha256_bytes, sha256_file, write_json
from .re6core import load_core


def _contents(path):
    """Parse ARC entries purely in Python -> list of (virtual_path, hash, type, sha256(data))."""
    b = Path(path).read_bytes()
    assert b[:6] == b"ARC\0\x07\0", path
    num = struct.unpack_from("<H", b, 6)[0]
    for i in range(num):
        k, h, csize, flags, off = struct.unpack_from("<64sIIII", b, 8 + 80 * i)
        k = k.split(b"\0")[0].decode("ascii").replace("\\", "/")
        data = b[off:off + csize]
        assert len(data) == csize
        try:
            data = zlib.decompress(data)
        except zlib.error:
            assert len(data) == (flags & 0x1FFFFFFF)
        assert len(data) == (flags & 0x1FFFFFFF)
        yield (k, h, flags >> 29, sha256_bytes(data))


def _compare(ref, new, allowed):
    core = load_core(); arc = core["arc"]
    t1 = list(_contents(ref)); t2 = list(_contents(new))
    assert len(t1) == len(t2), (Path(ref).name, len(t1), len(t2))
    delta = {}
    for (k1, h1, ty1, d1), (k2, h2, ty2, d2) in zip(t1, t2):
        assert (k1, h1) == (k2, h2), (Path(ref).name, k1, k2)
        if d1 != d2:
            path = k1.lower() + "." + arc.EXT_OF_HASH[h1]
            assert path in allowed and allowed[path] == d2, (Path(ref).name, path, sorted(allowed)[:6])
            delta[path] = d2
    assert delta == allowed, (Path(ref).name, set(allowed) - set(delta))
    return len(t1)


def _run_arc(cwd, action, filename, log_path=None, timeout=600):
    args = [str(ARCTOOL), "-RE6", "-pc", "-txt"]
    if action == "pack":
        args += ["-v", "7", "-c", Path(filename).stem, filename + ".txt"]
    else:
        args += ["-x", filename]
    res = subprocess.run(args, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    if log_path:
        Path(log_path).write_bytes(res.stdout)
    if res.returncode != 0:
        raise RuntimeError(f"ARCtool {action} {filename} failed ({res.returncode}):\n{res.stdout[-1200:].decode('utf-8', 'replace')}")
    if action == "pack":
        out = Path(cwd) / filename
        assert out.is_file() and out.stat().st_size > 100, (filename, res.stdout[-600:])
    else:
        stem = Path(filename).stem
        assert (Path(cwd) / stem).is_dir(), (filename, res.stdout[-600:])
    return res.stdout


class MasterPackage:
    """Extracted, read-only view of a RE6 master MOD zip (arcs unpacked into our work dir)."""

    def __init__(self, arcs, work_dir, stock_arc_dir=None, logs_dir=None, max_workers=1):
        self.arcs = dict(sorted(arcs.items()))
        self.work = ensure_dir(work_dir)
        self.unpack = ensure_dir(self.work / "unpack")
        self.logs = ensure_dir(logs_dir) if logs_dir else None
        self.stock_arc_dir = Path(stock_arc_dir) if stock_arc_dir else None
        core = load_core()
        self.core = core
        for name, p in self.arcs.items():
            shutil.copyfile(p, self.unpack / name)
        for name in self.arcs:
            stem = Path(name).stem
            if (self.unpack / (name + ".txt")).is_file() and (self.unpack / stem).is_dir():
                continue
            log = (self.logs / f"extract_{name}.log") if self.logs else None
            _run_arc(self.unpack, "extract", name, log_path=log)
        self.manifests = {}
        for name in self.arcs:
            stem = Path(name).stem
            lines = (self.unpack / (name + ".txt")).read_text("ascii", errors="replace").splitlines()
            self.manifests[name] = lines
        self.files = {name: [self.unpack / Path(name).stem / rel for rel in rels] for name, rels in self.manifests.items()}
        self._discover()

    # ------------------------------------------------------------------ discovery
    def _discover(self):
        core = self.core
        mod211, mrl = core["mod211"], core["mrl"]
        self.body_arcs = {}       # arc -> [Path]
        self.hand_arcs = {"L": [], "R": []}
        self.mods = []            # (arc, path, is_body)
        for name in self.files:
            low = name.lower()
            if "handleft" in low:
                self.hand_arcs["L"].append(name)
            if "handright" in low:
                self.hand_arcs["R"].append(name)
        for name, files in self.files.items():
            for f in files:
                if f.suffix.lower() != ".mod":
                    continue
                try:
                    m = mod211.Mod211.parse(f.read_bytes())
                except Exception:
                    continue
                has_mat3 = False
                try:
                    doc = core["model"].from_mod(m)
                    has_mat3 = any(h == 0x68B3D093 for h in doc.materials)
                except Exception:
                    pass
                is_body = (m.boneCount == 51 and has_mat3)
                self.mods.append((name, f, is_body))
                if is_body:
                    self.body_arcs.setdefault(name, []).append(f)
        assert self.body_arcs, "no 51-bone body mod found"
        assert self.hand_arcs["L"] and self.hand_arcs["R"], "master needs HandLeft/HandRight arcs"
        self.hand_arcs_all = set(self.hand_arcs["L"]) | set(self.hand_arcs["R"])
        # Discover the body-atlas material/tone variants from texture arcs:
        # each `uPlTex<ID>_<n>.arc` carries its body material in `pl<ID>_<n>.mrl`.
        # The primary albedo (role['albedo'][0]) is the body atlas texture; the common
        # `pl_Blood_BM` second albedo is never touched.  Normal map comes from role['normal'][0].
        self.atlas_bm_names = set()
        self.nm_names = set()
        self.mrl_entries = []     # (arc, path, albedo_base)
        self.tex_arc_for = {}     # albedo_base -> [(arc_name, mrl_path)]
        all_files_by_arc = {name: {f.name.lower(): f for f in files} for name, files in self.files.items()}
        for name in sorted(self.files):
            stem = Path(name).stem
            low = name.lower()
            target_mrl = None
            if low.startswith("upltex"):
                expected = "pl" + stem[6:].lower() + ".mrl"
                if expected in all_files_by_arc[name]:
                    target_mrl = all_files_by_arc[name][expected]
            if target_mrl is not None:
                if self._register_mrl_atlas(name, target_mrl, record=True):
                    base = self.mrl_entries[-1][2]
                    self.tex_arc_for.setdefault(base, []).append((name, target_mrl))
        for arc_name, mods in self.body_arcs.items():
            for f in mods:
                mrl_name = f.with_suffix(".mrl").name.lower()
                cand = all_files_by_arc[arc_name].get(mrl_name)
                if cand is not None:
                    self._register_mrl_atlas(arc_name, cand, record=True)
        assert self.atlas_bm_names, "could not discover MAT3 atlas albedo texture in master"
        # template textures
        self.bm_template = None
        for name, files in self.files.items():
            for f in files:
                if f.name.lower() in self.atlas_bm_names:
                    self.bm_template = f.read_bytes()
                    break
            if self.bm_template:
                break
        self.nm_template = None
        for name, files in self.files.items():
            for f in files:
                if f.name.lower() in self.nm_names:
                    self.nm_template = f.read_bytes()
                    break
            if self.nm_template:
                break
        assert self.bm_template and self.nm_template, "master atlas / normal template missing"
        # hand arc template files (prefer Europe region archive as the template reference)
        self.hand_template = {}
        for side in ("L", "R"):
            cands = sorted(self.hand_arcs[side], key=lambda n: (0 if "europe" in n.lower() else 1, n))
            arc = cands[0]
            files = self.files[arc]
            mods = [f for f in files if f.suffix.lower() == ".mod"]
            assert len(mods) == 1, (arc, mods)
            bm = [f for f in files if f.name.lower().endswith("_bm.tex")]
            nm = [f for f in files if f.name.lower().endswith("_nm.tex")]
            assert bm and nm, (arc, [f.name for f in files])
            self.hand_template[side] = dict(arc=arc, arcs=cands, mod=mods[0], mod_blob=mods[0].read_bytes(),
                                            bm=bm[0], bm_blob=bm[0].read_bytes(),
                                            nm=nm[0], nm_blob=nm[0].read_bytes())

    def _register_mrl_atlas(self, arc_name, mrl_path, record=True):
        core = self.core; mrl = core["mrl"]
        all_basenames = {f.name.lower() for files in self.files.values() for f in files}
        try:
            ma = mrl.parse(mrl_path.read_bytes())
        except Exception:
            return False
        if not getattr(ma, "materials", None):
            return False
        for mat in ma.materials:
            if mat.name != 0x68B3D093:
                continue
            role = mrl.roles(ma, mat)
            alb = role.get("albedo", [])
            if not alb:
                continue
            base = Path(str(alb[0])).name.lower() + ".tex"
            if base not in all_basenames:
                continue
            self.atlas_bm_names.add(base)
            nrm = role.get("normal", [])
            if nrm:
                nbase = Path(str(nrm[0])).name.lower() + ".tex"
                if nbase in all_basenames:
                    self.nm_names.add(nbase)
            if record:
                self.mrl_entries.append((arc_name, mrl_path, base))
            return True
        return False

    def stock_mrl(self, arc_name, member_path):
        """Read the same-named member from the retail stock arcs directory (read-only)."""
        if not self.stock_arc_dir:
            return None
        root = self.stock_arc_dir
        candidates = [root / arc_name, root / "nativePC" / "arc" / "DX9" / arc_name]
        arc_path = next((c for c in candidates if c.is_file()), None)
        if arc_path is None:
            return None
        core = self.core; arc = core["arc"]
        tail = Path(member_path).name
        rows = arc.read_table(arc_path)
        for row in rows:
            if row[0].lower().endswith("/" + tail.lower()):
                return arc.read_entry(arc_path, *row[1:])
        return None

    # ---------------------------------------------------------------- change plans
    def plan_changes(self, outputs):
        """Compute {arc_name: {Path: new_bytes}} for all whitelisted files."""
        core = self.core; mrl = core["mrl"]
        plans = {name: {} for name in self.arcs}
        # bodies / atlas / neutral normal (skip all hand arcs)
        body_mods = {f.name.lower() for lst in self.body_arcs.values() for f in lst}
        for name, files in self.files.items():
            if name in self.hand_arcs_all:
                continue
            for f in files:
                if f.suffix.lower() == ".mod" and f.name.lower() in body_mods:
                    plans[name][f] = outputs["body_mod"]
                low = f.name.lower()
                if low in self.atlas_bm_names:
                    plans[name][f] = outputs["body_tex"]
                if low in self.nm_names:
                    plans[name][f] = outputs["neutral_nm"]
        # hands: every regional hand arc gets the rebuilt hand model + atlas + neutral NM
        for side in ("L", "R"):
            t = self.hand_template[side]
            bm_name = t["bm"].name.lower(); nm_name = t["nm"].name.lower()
            for arc in self.hand_arcs[side]:
                files = {f.name.lower(): f for f in self.files[arc]}
                mods = [f for f in self.files[arc] if f.suffix.lower() == ".mod"]
                assert len(mods) == 1 and bm_name in files and nm_name in files, (arc, list(files))
                plans[arc][mods[0]] = outputs[f"hand_{side}_mod"]
                plans[arc][files[bm_name]] = outputs["hand_tex_bm"]
                plans[arc][files[nm_name]] = outputs["hand_tex_nm"]
        # MRL constant block patch from stock arcs
        mrl_patched = 0
        self.mrl_patch_report = []
        for arc_name, f, albedo_base in self.mrl_entries:
            if arc_name in self.hand_arcs_all:
                continue
            if arc_name not in plans:
                continue
            data = f.read_bytes()
            ma = mrl.parse(data)
            # Retail reference: the stock texture arc whose main MRL references the same atlas
            # albedo (prefer the arc family matching the albedo prefix, e.g. pl0520* -> uPlTex0520*).
            cands = self.tex_arc_for.get(albedo_base, [])
            set_id = albedo_base[2:6].lower() if albedo_base.lower().startswith("pl") else albedo_base.split("_")[0].lower()
            cands = sorted(cands, key=lambda c: (0 if c[0].lower().startswith("upltex" + set_id) else 1, c[0]))
            stock_blob = None
            stock_ref = None
            for c_arc, c_mrl in cands:
                stock_blob = self.stock_mrl(c_arc, c_mrl)
                if stock_blob is not None:
                    stock_ref = (c_arc, c_mrl.name)
                    break
            if stock_blob is None:
                self.mrl_patch_report.append(dict(arc=arc_name, mrl=f.name, skipped="no stock arc"))
                continue
            retail = mrl.parse(stock_blob)
            def active(mod):
                for mat in mod.materials:
                    if mat.name != 0x68B3D093:
                        continue
                    role = mrl.roles(mod, mat)
                    alb = role.get("albedo", [])
                    if alb and Path(str(alb[0])).name.lower() + ".tex" == albedo_base:
                        return mat
                return None
            hand = active(ma); other = active(retail)
            if hand is None or other is None:
                self.mrl_patch_report.append(dict(arc=arc_name, mrl=f.name, skipped="no active material"))
                continue
            hand.block = other.block
            changed = mrl.serialize(ma)
            assert len(changed) == len(data), (arc_name, f.name, len(changed), len(data))
            plans[arc_name][f] = changed
            mrl_patched += 1
            self.mrl_patch_report.append(dict(arc=arc_name, mrl=f.name, albedo=albedo_base, patched=True))
        self.mrl_patched = mrl_patched
        return plans

    # ------------------------------------------------------------------ packing
    def pack(self, plans, stage_dir, name, modinfo, readme, repack_root=None):
        stage = ensure_dir(stage_dir)
        dx = ensure_dir(stage / "nativePC" / "arc" / "DX9")
        repack_root = ensure_dir(repack_root or (self.work / "repack"))
        manifest = {}

        def rebuild(arc_name):
            master_arc = self.arcs[arc_name]
            dest = dx / arc_name
            plan = plans.get(arc_name, {})
            allowed = {}
            if not plan:
                shutil.copyfile(master_arc, dest)
            else:
                root = self.unpack / Path(arc_name).stem
                sandbox = repack_root / Path(arc_name).stem
                if sandbox.exists():
                    shutil.rmtree(sandbox)
                ensure_dir(sandbox)
                sb_root = sandbox / Path(arc_name).stem
                shutil.copytree(root, sb_root)
                shutil.copyfile(self.unpack / (arc_name + ".txt"), sandbox / (arc_name + ".txt"))
                for p, data in plan.items():
                    rel = p.relative_to(root)
                    dst = sb_root / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(data)
                    allowed[rel.as_posix().lower()] = sha256_bytes(data)
                log = (self.logs / f"pack_{arc_name}.log") if self.logs else None
                _run_arc(sandbox, "pack", arc_name, log_path=log)
                shutil.copyfile(sandbox / arc_name, dest)
            entries = _compare(master_arc, dest, allowed)
            return arc_name, dict(entries=entries, changed=allowed, master=sha256_file(master_arc),
                                  candidate=sha256_file(dest))
        for arc_name in sorted(self.arcs):
            n, rec = rebuild(arc_name)
            manifest[n] = rec
        (stage / "modinfo.ini").write_text(modinfo, encoding="utf-8")
        (stage / "Readme.txt").write_text(readme, encoding="utf-8")
        zip_path = stage.parent / (name + ".zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for p in sorted(stage.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(stage.parent).as_posix())
        return dict(manifest=manifest, zip_path=str(zip_path), stage_dir=str(stage),
                    zip_sha256=sha256_file(zip_path), zip_bytes=zip_path.stat().st_size,
                    mrl_patched=self.mrl_patched, mrl_patch_report=self.mrl_patch_report)
