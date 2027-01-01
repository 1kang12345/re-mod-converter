"""Generic RE6 packaging: target-group driven ARC repack, MRL constant patch, Fluffy ZIP.

The packer is driven entirely by :func:`toolkit.re6.master.discover_target_package`:

* every unique target skeleton group writes its own generated body ``.mod``;
* body-atlas albedo/normal names are replaced across the target texture arcs using the
  names discovered from the target MRLs (never a hard-coded texture name);
* independent 17-bone hand arcs receive their group's hand ``.mod`` + hand BM/NM; stock
  hand arcs that lacked loose textures get the missing BM/NM entries added automatically;
* when the master is a retail ARC directory, unreplaced target support models (Head,
  AcHead, unused hands and menu face/hand models) are safely hidden;
* MRL active-material constant blocks are patched from the read-only retail ARC directory.

Everything else is copied byte-for-byte.
"""
from __future__ import annotations

import shutil
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path

from ..common.io_utils import ARCTOOL, ensure_dir, sha256_bytes, sha256_file, write_json
from .master import discover_target_package, hide_mod_blob, record_matches_body_group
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


def _compare(ref, new, allowed, added=None):
    """Verify the candidate ARC differs from `ref` only on whitelisted paths.

    `allowed` covers existing entries (virtual path -> sha256). `added` optionally covers
    new entries appended at the end of the ARC (virtual path -> sha256).
    """
    added = dict(added or {})
    core = load_core(); arc = core["arc"]
    t1 = list(_contents(ref)); t2 = list(_contents(new))
    assert len(t2) == len(t1) + len(added), (Path(ref).name, len(t1), len(t2), len(added))
    delta = {}
    for (k1, h1, ty1, d1), (k2, h2, ty2, d2) in zip(t1, t2):
        assert (k1, h1) == (k2, h2), (Path(ref).name, k1, k2)
        if d1 != d2:
            path = k1.lower() + "." + arc.EXT_OF_HASH[h1]
            assert path in allowed and allowed[path] == d2, (Path(ref).name, path, sorted(allowed)[:6])
            delta[path] = d2
    assert delta == allowed, (Path(ref).name, set(allowed) - set(delta))
    # additions (order follows the appended arc.txt lines)
    seen_added = {}
    for k, h, ty, d in t2[len(t1):]:
        path = k.lower() + "." + arc.EXT_OF_HASH[h]
        assert path in added and added[path] == d, (Path(ref).name, "unexpected added entry", path)
        seen_added[path] = d
    assert seen_added == added, (Path(ref).name, set(added) - set(seen_added))
    return len(t2)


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
    """Extracted, read-only view of a RE6 target package (ZIP or retail ARC dir)."""

    def __init__(self, arcs, work_dir, stock_arc_dir=None, logs_dir=None, max_workers=1,
                 discovery=None, target=None, stock_hide=False):
        self.arcs = dict(sorted(arcs.items()))
        self.work = ensure_dir(work_dir)
        self.unpack = ensure_dir(self.work / "unpack")
        self.logs = ensure_dir(logs_dir) if logs_dir else None
        self.stock_arc_dir = Path(stock_arc_dir) if stock_arc_dir else None
        self.stock_hide = bool(stock_hide)
        self.core = load_core()
        self.target = target
        self.discovery = discovery or discover_target_package(self.arcs, target)
        self.arc_contents = self.discovery["arc_contents"]
        self.mat_roles = self.discovery["mat_roles"]
        self.tex_set = set(self.discovery["tex_set"])
        self.tex_blobs = self.discovery["tex_blobs"]
        self.groups = self.discovery["groups"]
        self.groups_all = list(self.groups)
        self.hand_arcs_all = set(self.discovery["hand_arcs"]["L"]) | set(self.discovery["hand_arcs"]["R"])
        self.pending_additions = {}
        self.mrl_patch_report = []
        self.mrl_patched = 0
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
            lines = (self.unpack / (name + ".txt")).read_text("ascii", errors="replace").splitlines()
            self.manifests[name] = lines
        self.files = {name: [self.unpack / Path(name).stem / rel for rel in rels]
                      for name, rels in self.manifests.items()}
        self._discover()

    # ------------------------------------------------------------------ discovery
    def _discover(self):
        tex = self.core["tex"]
        # union of all body-atlas albedo/normal names across skeleton groups
        self.atlas_bm_names = set()
        self.nm_names = set()
        for g in self.groups:
            self.atlas_bm_names.update(g["body_albedo_names"])
            self.nm_names.update(g["body_normal_names"])
        assert self.atlas_bm_names, "could not discover body atlas albedo texture in target MRLs"
        # choose templates with the expected BC layout
        self.bm_template = None; self.bm_name = None
        for bn in sorted(self.atlas_bm_names):
            blob = self.tex_blobs.get(bn)
            if blob is None:
                continue
            try:
                t = tex.parse(blob)
            except Exception:
                continue
            if t.layout == "BC1":
                self.bm_template, self.bm_name = blob, bn
                break
        assert self.bm_template is not None, f"no BC1 atlas template among {sorted(self.atlas_bm_names)}"
        self.nm_template = None; self.nm_name = None
        for bn in sorted(self.nm_names):
            blob = self.tex_blobs.get(bn)
            if blob is None:
                continue
            try:
                t = tex.parse(blob)
            except Exception:
                continue
            if t.layout == "BC3":
                self.nm_template, self.nm_name = blob, bn
                break
        if self.nm_template is None:
            # fallback: any BC3 texture in the package
            for bn, blob in self.tex_blobs.items():
                try:
                    if tex.parse(blob).layout == "BC3":
                        self.nm_template, self.nm_name = blob, bn
                        break
                except Exception:
                    continue
        assert self.nm_template is not None, "target package has no BC3 normal-map template"
        # hand templates per group (only groups that use independent hands)
        self.hand_template_by_group = {}
        self.hand_arcs = {"L": [], "R": []}
        for side in ("L", "R"):
            self.hand_arcs[side] = sorted(n for n in self.arcs
                                          if self.discovery["arc_class"][n] == ("handL" if side == "L" else "handR"))
        for gi, g in enumerate(self.groups):
            rec = {}
            if g["hand_mode"] == "separate_17bone_hands":
                for side in ("L", "R"):
                    info = g["hand_templates"].get(side)
                    if info is None:
                        raise RuntimeError(f"group {gi} requires hand template side {side}")
                    bm_blob = self.tex_blobs.get(info["bm_name"])
                    nm_blob = self.tex_blobs.get(info["nm_name"]) if info.get("nm_name") else None
                    if bm_blob is None:
                        raise RuntimeError(f"hand template BM texture {info['bm_name']} missing")
                    if nm_blob is None:
                        raise RuntimeError(f"hand template NM texture {info['nm_name']} missing")
                    rec[side] = dict(
                        arc=info["arc_display"], mod_name=info["mod_name"], mod_blob=info["mod_blob"],
                        material_hash=info["material_hash"], bm_name=info["bm_name"], nm_name=info["nm_name"],
                        bm_blob=bm_blob, nm_blob=nm_blob, has_local_bm=info["has_local_bm"],
                    )
            self.hand_template_by_group[g["signature"]] = rec
        # legacy convenience (first group with hands)
        self.hand_template = {}
        for rec in self.hand_template_by_group.values():
            for side in ("L", "R"):
                if side in rec and side not in self.hand_template:
                    self.hand_template[side] = dict(
                        arc=rec[side]["arc"], mod_blob=rec[side]["mod_blob"],
                        bm_name=rec[side]["bm_name"], nm_name=rec[side]["nm_name"],
                        bm_blob=rec[side]["bm_blob"], nm_blob=rec[side]["nm_blob"],
                        material_hash=rec[side]["material_hash"])
        for side in ("L", "R"):
            assert side in self.hand_template, f"target package lacks 17-bone hand template side {side}"

    def _rel_key(self, f):
        """Path of an unpacked entry relative to its ARC root directory."""
        arc_stem = None
        for name in self.arcs:
            if f.is_relative_to(self.unpack / Path(name).stem):
                arc_stem = Path(name).stem
                break
        assert arc_stem is not None, f
        return f.relative_to(self.unpack / arc_stem).as_posix().lower()

    def stock_mrl(self, arc_name, member_path):
        """Read the same-named member from the retail stock arcs directory (read-only)."""
        if not self.stock_arc_dir:
            return None
        root = self.stock_arc_dir
        candidates = [root / arc_name, root / "nativePC" / "arc" / "DX9" / arc_name,
                      root / "arc" / "DX9" / arc_name]
        arc_path = next((c for c in candidates if c.is_file()), None)
        if arc_path is None:
            return None
        core = self.core; arc = core["arc"]
        tail = Path(str(member_path).replace("\\", "/")).name.lower()
        rows = arc.read_table(arc_path)
        for row in rows:
            if row[0].lower().endswith("/" + tail):
                return arc.read_entry(arc_path, *row[1:])
        return None

    def _files_by_name(self):
        out = {}
        for name, files in self.files.items():
            for f in files:
                out.setdefault(f.name.lower(), []).append((name, f))
        return out

    # ---------------------------------------------------------------- change plans
    def plan_changes(self, outputs):
        """Compute {arc_name: {Path: new_bytes}} + self.pending_additions."""
        core = self.core; mrl = core["mrl"]
        plans = {name: {} for name in self.arcs}
        self.pending_additions = {}
        by_name = self._files_by_name()
        groups_out = outputs["groups"]
        hand_arcs_all = set(self.hand_arcs_all)

        # ---- 1) bodies: each skeleton group writes its body mod to its own arcs
        for go in groups_out:
            sig = go["signature"]
            g = next(x for x in self.groups if x["signature"] == sig)
            for member in g["members"]:
                arc = member["arc"]
                p = self._find_file(arc, member["mod_name"])
                plans[arc][p] = go["body_mod"]
            # body atlas / neutral normal textures (never inside hand arcs)
            group_body_tex = go.get("body_tex", outputs["body_tex"])
            for arc, files in self.files.items():
                if arc in hand_arcs_all:
                    continue
                for f in files:
                    low = f.name.lower()
                    if low in g["body_albedo_names"]:
                        plans[arc][f] = group_body_tex
                    if low in g["body_normal_names"]:
                        plans[arc][f] = outputs["neutral_nm"]

        # ---- 2) independent 17-bone hands
        for go in groups_out:
            sig = go["signature"]
            g = next(x for x in self.groups if x["signature"] == sig)
            if g["hand_mode"] != "separate_17bone_hands":
                continue
            hands = go.get("hands") or {}
            tmpl_rec = self.hand_template_by_group[sig]
            for side in ("L", "R"):
                if side not in hands:
                    raise RuntimeError(f"group {sig} missing generated hand {side}")
                hand = hands[side]
                h = tmpl_rec[side]
                tmpl_bm_name = h["bm_name"]; tmpl_nm_name = h["nm_name"]
                for arc in g["hand_arcs"][side]:
                    mods = [f for f in self.files[arc] if f.suffix.lower() == ".mod"]
                    assert len(mods) == 1, (arc, [f.name for f in mods])
                    hand_mod_entry = mods[0]
                    plans[arc][hand_mod_entry] = hand["mod_blob"]
                    # resolve BM/NM names in this specific arc: prefer template names, then existing suffix maps
                    bm_target = self._match_name(files=self.files[arc], name=tmpl_bm_name, suffix="_bm.tex")
                    nm_target = self._match_name(files=self.files[arc], name=tmpl_nm_name, suffix="_nm.tex")
                    bm_blob = go.get("hand_tex_bm", outputs.get("hand_tex_bm"))
                    nm_blob = go.get("hand_tex_nm", outputs.get("hand_tex_nm"))
                    assert bm_blob is not None and nm_blob is not None
                    if bm_target is None:
                        rel = (hand_mod_entry.relative_to(self.unpack / Path(arc).stem).parent
                               / tmpl_bm_name.replace("\\", "/")).as_posix()
                        self.pending_additions.setdefault(arc, {})[rel.lower()] = bm_blob
                    else:
                        plans[arc][bm_target] = bm_blob
                    if nm_target is None:
                        rel = (hand_mod_entry.relative_to(self.unpack / Path(arc).stem).parent
                               / tmpl_nm_name.replace("\\", "/")).as_posix()
                        self.pending_additions.setdefault(arc, {})[rel.lower()] = nm_blob
                    else:
                        plans[arc][nm_target] = nm_blob

        # ---- 3) hidden support models
        # retail baseline: hide all unreplaced target support/head/menu-face/hand mods.
        # zip master: preserve its already-hidden supports, but hide active hand mods if
        # finger routing does not use independent hands.
        planned_rels = {(arc, self._rel_key(p)) for arc, d in plans.items() for p in d}
        if self.stock_hide:
            for rec in self.discovery["support_mods"]:
                arc = rec["arc"]
                p = self._find_file(arc, rec["mod_name"], required=False)
                if p is None:
                    continue
                if (arc, self._rel_key(p)) in planned_rels:
                    continue
                plans[arc][p] = hide_mod_blob(p.read_bytes())
        modes = {g["hand_mode"] for g in self.groups}
        if modes and "separate_17bone_hands" not in modes:
            for arc in hand_arcs_all:
                for f in self.files[arc]:
                    if f.suffix.lower() == ".mod":
                        plans[arc][f] = hide_mod_blob(f.read_bytes())

        # ---- 4) MRL active material constant-block patch from retail arcs
        # Establish which MRL records are actually body materials for each group:
        # body ARC own MRLs + texture-ARC body MRLs (never face/hand helper MRLs).
        texture_arcs = self.discovery["texture_arcs"]
        self.mrl_patch_report = []
        patched_count = 0
        for rec in self.discovery["mrl_records"]:
            arc_name = rec["arc"]
            ac = self.discovery["arc_class"][arc_name]
            if arc_name in hand_arcs_all or ac not in ("body", "menu", "texture"):
                continue
            matched_groups = [g for g in self.groups
                              if record_matches_body_group(g, rec, texture_arcs)]
            if not matched_groups:
                continue
            active_hashes = {int(g["active_mat_hash"]) for g in matched_groups}
            hit_hashes = [h for h in rec["by_mat"] if h in active_hashes]
            if not hit_hashes:
                continue
            p = self._find_file(arc_name, rec["path"], required=False)
            if p is None:
                continue
            data = p.read_bytes()
            try:
                ma = mrl.parse(data)
            except Exception:
                continue
            stock_blob = self.stock_mrl(arc_name, rec["path"])
            changed = False
            for active in hit_hashes:
                for mat in ma.materials:
                    if mat.name != active:
                        continue
                    stock_mat = None
                    if stock_blob is not None:
                        retail = mrl.parse(stock_blob)
                        stock_mat = next((m for m in retail.materials if m.name == active), None)
                    if stock_mat is None:
                        self.mrl_patch_report.append(dict(arc=arc_name, mrl=p.name, material=hex(active),
                                                          skipped="no stock material"))
                        continue
                    if mat.block != stock_mat.block:
                        mat.block = stock_mat.block
                        changed = True
            if changed:
                new_data = mrl.serialize(ma)
                assert len(new_data) == len(data), (arc_name, p.name, len(new_data), len(data))
                plans[arc_name][p] = new_data
                patched_count += 1
                self.mrl_patch_report.append(dict(arc=arc_name, mrl=p.name, patched=True,
                                                  materials=[hex(h) for h in hit_hashes]))
            else:
                self.mrl_patch_report.append(dict(arc=arc_name, mrl=p.name, patched=False,
                                                  materials=[hex(h) for h in hit_hashes]))
        self.mrl_patched = patched_count
        return plans

    def _find_file(self, arc, member_rel, required=True):
        target = str(member_rel).replace("\\", "/").lower()
        for f in self.files[arc]:
            if self._rel_key(f) == target:
                return f
        if required:
            raise RuntimeError(f"{arc}: unpacked member {member_rel!r} not found")
        return None

    @staticmethod
    def _match_name(files, name, suffix):
        low = str(name).lower()
        for f in files:
            if f.name.lower() == low:
                return f
        cands = [f for f in files if f.name.lower().endswith(suffix)]
        return cands[0] if len(cands) == 1 else None

    # ------------------------------------------------------------------ packing
    def pack(self, plans, stage_dir, name, modinfo, readme, repack_root=None):
        stage = ensure_dir(stage_dir)
        dx = ensure_dir(stage / "nativePC" / "arc" / "DX9")
        repack_root = ensure_dir(repack_root or (self.work / "repack"))
        manifest = {}
        for arc_name in sorted(self.arcs):
            dest = dx / arc_name
            plan = plans.get(arc_name, {})
            adds = self.pending_additions.get(arc_name, {})
            allowed = {}
            added_hashes = {}
            if not plan and not adds:
                shutil.copyfile(self.arcs[arc_name], dest)
            else:
                root = self.unpack / Path(arc_name).stem
                sandbox = repack_root / Path(arc_name).stem
                if sandbox.exists():
                    shutil.rmtree(sandbox)
                ensure_dir(sandbox)
                sb_root = sandbox / Path(arc_name).stem
                shutil.copytree(root, sb_root)
                txt_lines = list(self.manifests[arc_name])
                txt_path = sandbox / (arc_name + ".txt")
                shutil.copyfile(self.unpack / (arc_name + ".txt"), txt_path)
                for p, data in plan.items():
                    rel = p.relative_to(root)
                    dst = sb_root / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(data)
                    allowed[rel.as_posix().lower()] = sha256_bytes(data)
                if adds:
                    with txt_path.open("a", encoding="ascii", newline="\n") as fh:
                        for rel_low, data in sorted(adds.items()):
                            rel = Path(rel_low)
                            dst = sb_root / rel
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            dst.write_bytes(data)
                            fh.write(rel.as_posix().replace("/", "\\") + "\n")
                            added_hashes[rel.as_posix().lower()] = sha256_bytes(data)
                log = (self.logs / f"pack_{arc_name}.log") if self.logs else None
                _run_arc(sandbox, "pack", arc_name, log_path=log)
                shutil.copyfile(sandbox / arc_name, dest)
            entries = _compare(self.arcs[arc_name], dest, allowed, added=added_hashes)
            rec = dict(entries=entries, changed=allowed, added=added_hashes,
                       master=sha256_file(self.arcs[arc_name]), candidate=sha256_file(dest))
            manifest[arc_name] = rec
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
